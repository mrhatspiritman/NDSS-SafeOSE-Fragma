"""Employer-side orchestrator agent (Northwind Logistics).

Accepts an HR request over NLIP (plain text such as "Run a background check on
CAND-0007", or structured bgcheck.request/v1), then:
  1. looks up the candidate and their consent,
  2. builds one bgcheck.task/v1 per check, containing only the fields the
     data-minimisation policy allows for that check,
  3. sends the tasks to the specialist agents in parallel over NLIP, with
     retries and fallback to another agent for the same check,
  4. returns a bgcheck.report/v1.

Day 1: planning is deterministic. Planned: Claude decides which checks to run
and writes the final narrative, with this code kept as the execution layer.

Run: uvicorn agents.orchestrator.app:app --port 8100
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import time
import uuid

import httpx
from nlip_sdk.nlip import AllowedFormats, NLIP_Message
from nlip_server.server import NLIP_Session, SafeApplication, setup_server

from agents.data_paths import load
from bgcommon import client, consent, trace
from bgcommon.messages import (REPORT, REQUEST, RESULT, TASK, ProtocolError, error_message, is_error,
                               parse_error, parse_structured, structured, validate)

AGENT_ID = "orchestrator"
CONFIG_DIR = pathlib.Path(os.environ.get("CONFIG_DIR", pathlib.Path(__file__).resolve().parents[2] / "config"))
POLICY = json.loads((CONFIG_DIR / "policy.json").read_text(encoding="utf-8"))
REGISTRY = json.loads((CONFIG_DIR / "agents.json").read_text(encoding="utf-8"))
CANDIDATES = load("employer_candidates")
CANDIDATE_RE = re.compile(r"CAND-\d{4}", re.IGNORECASE)


def agent_url(agent: dict) -> str:
    env = "AGENT_URL_" + agent["id"].upper().replace("-", "_")
    return os.environ.get(env, agent["url"])


def endpoints_for(check_type: str) -> list[dict]:
    return sorted((a for a in REGISTRY["agents"] if a["check_type"] == check_type), key=lambda a: a["priority"])


def subject_view(candidate: dict) -> dict:
    """Every field the employer holds, in task-schema names. The policy picks from this."""
    return {
        "full_name": f"{candidate['first_name']} {candidate['last_name']}",
        "dob": candidate["dob"],
        "ssn": candidate["ssn"],
        "ssn_last4": candidate["ssn"][-4:],
        "address": candidate["address"],
        "license_number": candidate["license_number"],
        "license_state": candidate["license_state"],
        "email": candidate["email"],
        "phone": candidate["phone"],
    }


def build_task(case_id: str, check_type: str, candidate: dict) -> dict:
    allowed = POLICY["checks"][check_type]["fields"]
    everything = subject_view(candidate)
    return {
        "task_id": f"TASK-{uuid.uuid4().hex[:10]}",
        "case_id": case_id,
        "check_type": check_type,
        "purpose": POLICY["purpose"],
        "subject_ref": candidate["candidate_id"],
        "subject": {k: everything[k] for k in allowed},
        "requested_by": POLICY["employer"],
    }


async def dispatch(case_id: str, check_type: str, candidate: dict, token: str) -> tuple[dict | None, dict | None, list]:
    """Run one check: try each agent for it in priority order, retrying retryable failures."""
    retry = REGISTRY["retry"]
    steps: list[dict] = []
    last_error = ProtocolError("UNAVAILABLE", f"no agent registered for '{check_type}'", retryable=True)

    for agent in endpoints_for(check_type):
        url = agent_url(agent)
        for attempt in range(1, retry["attempts_per_agent"] + 1):
            task = build_task(case_id, check_type, candidate)
            msg = structured(TASK, task, auth=token, conversation=case_id)
            step = {"check_type": check_type, "agent_id": agent["id"], "attempt": attempt,
                    "fields_sent": sorted(task["subject"])}
            trace.record(agent=AGENT_ID, direction="out", peer=agent["id"], message=msg.to_dict(), case_id=case_id)
            started = time.perf_counter()
            try:
                reply = await client.send(url, msg, timeout_s=retry["timeout_s"])
                trace.record(agent=AGENT_ID, direction="in", peer=agent["id"], message=reply.to_dict(), case_id=case_id)
                if is_error(reply):
                    raise parse_error(reply)
                result = parse_structured(reply, RESULT)
                if result["task_id"] != task["task_id"]:
                    raise ProtocolError("SCHEMA_INVALID", "result answers a different task", retryable=True)
                step.update(outcome="ok", latency_ms=round((time.perf_counter() - started) * 1000, 1))
                steps.append(step)
                return result, None, steps
            except ProtocolError as err:
                last_error = err
                if err.code == "SCHEMA_INVALID":
                    err.retryable = True  # a different agent may answer correctly
            except httpx.TimeoutException:
                last_error = ProtocolError("TIMEOUT", f"{agent['id']} did not answer in {retry['timeout_s']}s", retryable=True)
            except (httpx.HTTPError, ValueError) as exc:
                last_error = ProtocolError("UNAVAILABLE", f"{agent['id']}: {type(exc).__name__}", retryable=True)

            step.update(outcome=f"error:{last_error.code}", latency_ms=round((time.perf_counter() - started) * 1000, 1))
            steps.append(step)
            if not last_error.retryable:
                # Consent or policy refusals will not change by asking again or asking someone else.
                return None, last_error.to_content() | {"task_id": task["task_id"]}, steps
            if attempt < retry["attempts_per_agent"]:
                await asyncio.sleep(retry["backoff_ms"] * attempt / 1000)

    return None, last_error.to_content(), steps


def parse_request(msg: NLIP_Message) -> dict:
    if msg.format and msg.format.lower() == AllowedFormats.text:
        found = CANDIDATE_RE.search(str(msg.content))
        if not found:
            raise ProtocolError("BAD_REQUEST", "no candidate id (e.g. CAND-0007) in the request")
        return {"candidate_id": found.group(0).upper()}
    return parse_structured(msg, REQUEST)


async def run_case(msg: NLIP_Message) -> NLIP_Message:
    request = parse_request(msg)
    candidate = CANDIDATES.get(request["candidate_id"])
    if candidate is None:
        raise ProtocolError("UNKNOWN_SUBJECT", f"no applicant {request['candidate_id']}")
    checks = request.get("checks") or list(POLICY["checks"])
    case_id = f"CASE-{uuid.uuid4().hex[:8]}"
    token = consent.encode(candidate["consent"])

    outcomes = await asyncio.gather(*(dispatch(case_id, c, candidate, token) for c in checks))

    results, errors, steps = [], [], []
    for check_type, (result, error, check_steps) in zip(checks, outcomes):
        steps.extend(check_steps)
        if result is not None:
            results.append(result)
        else:
            errors.append({"check_type": check_type, "error": error})

    status = "complete" if not errors else ("partial" if results else "failed")
    report = {"case_id": case_id, "candidate_id": candidate["candidate_id"], "status": status,
              "results": results, "errors": errors, "trace": steps}
    problems = validate(REPORT, report)
    if problems:
        raise ProtocolError("INTERNAL", "orchestrator built an invalid report: " + "; ".join(problems[:3]))
    return structured(REPORT, report, conversation=case_id)


class OrchestratorSession(NLIP_Session):
    async def execute(self, msg: NLIP_Message) -> NLIP_Message:
        trace.record(agent=AGENT_ID, direction="in", peer="hr-user", message=msg.to_dict())
        try:
            reply = await run_case(msg)
        except ProtocolError as err:
            reply = error_message(err)
        trace.record(agent=AGENT_ID, direction="out", peer="hr-user", message=reply.to_dict(),
                     case_id=reply.extract_conversation_token())
        return reply


class OrchestratorApp(SafeApplication):
    def create_session(self) -> NLIP_Session:
        return OrchestratorSession()


app = setup_server(OrchestratorApp())
