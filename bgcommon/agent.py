"""Wrap a plain Python handler as an NLIP specialist agent.

The wrapper does everything that is the same for every specialist: it checks
that the message is a valid bgcheck.task/v1, verifies the signed consent token,
calls the handler, optionally has a language model rewrite the summary,
validates the result against bgcheck.result/v1 and turns any failure into a
bgcheck.error/v1. The handler only answers the actual check.

Failure injection (for the evaluation). Initial values come from the
environment; with ADMIN_API=1 they can be changed at runtime through
POST /admin/chaos {"error_rate": .., "delay_ms": .., "malformed_rate": .., "seed": ..}
  error_rate      0..1  answer with a retryable UNAVAILABLE error
  malformed_rate  0..1  answer with a result that breaks the schema
  delay_ms        int   extra latency on every task
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import random
from typing import Awaitable, Callable

from fastapi import FastAPI
from nlip_sdk.nlip import NLIP_Message
from nlip_server.server import NLIP_Session, SafeApplication, setup_server

from . import consent, llm, trace
from .messages import RESULT, TASK, ProtocolError, error_message, parse_structured, structured, validate

log = logging.getLogger("uvicorn.error")

Handler = Callable[[dict], dict | Awaitable[dict]]
Summarizer = Callable[[dict, dict], str | Awaitable[str]]

SUMMARY_SYSTEM = (
    "You write one or two plain sentences summarising a background-check result for an HR reviewer. "
    "Use only the findings given. Do not add facts, advice or personal data. No preamble."
)


def default_summarizer(task: dict, out: dict) -> str:
    """Ask the configured model to phrase the summary; the caller falls back on failure."""
    text, _ = llm.complete(SUMMARY_SYSTEM, f"check: {task['check_type']}\nstatus: {out['status']}\n"
                                           f"findings: {out['findings']}\nrule summary: {out['summary']}")
    return text.strip()


def make_agent(*, agent_id: str, org: str, check_type: str, implementation: str,
               handler: Handler, summarizer: Summarizer | None = default_summarizer,
               model_label: Callable[[], str | None] = llm.describe) -> FastAPI:
    chaos = {
        "error_rate": float(os.environ.get("CHAOS_ERROR_RATE", "0")),
        "malformed_rate": float(os.environ.get("CHAOS_MALFORMED_RATE", "0")),
        "delay_ms": int(os.environ.get("CHAOS_DELAY_MS", "0")),
    }
    rng = random.Random(int(os.environ.get("CHAOS_SEED", "7")))

    async def run(msg: NLIP_Message) -> NLIP_Message:
        task_id = None
        try:
            task = parse_structured(msg, TASK)
            task_id = task["task_id"]
            if task["check_type"] != check_type:
                raise ProtocolError("UNSUPPORTED_CHECK", f"{agent_id} only performs '{check_type}' checks")

            token = msg.extract_authentication_token()
            if not token:
                raise ProtocolError("CONSENT_MISSING", "no token/authorization submessage carrying consent")
            consent.verify(consent.decode(token), check_type=check_type,
                           subject_ref=task["subject_ref"], purpose=task["purpose"])

            if chaos["delay_ms"]:
                await asyncio.sleep(chaos["delay_ms"] / 1000)
            if chaos["error_rate"] and rng.random() < chaos["error_rate"]:
                raise ProtocolError("UNAVAILABLE", "injected failure (chaos)", retryable=True)

            out = handler(task)
            if inspect.isawaitable(out):
                out = await out

            model = None
            if summarizer is not None and llm.provider() != "mock":
                try:
                    text = await asyncio.to_thread(summarizer, task, out)  # model calls block
                    if inspect.isawaitable(text):
                        text = await text
                    if text and len(text) <= 600:
                        out["summary"], model = text, model_label()
                except Exception as exc:  # model down or garbage: keep the rule-based summary
                    log.warning("summary model failed, using rules: %s", exc)

            result = {
                "task_id": task_id,
                "case_id": task["case_id"],
                "check_type": check_type,
                **out,
                "provenance": {"agent": agent_id, "org": org, "implementation": implementation, "model": model},
            }
            if chaos["malformed_rate"] and rng.random() < chaos["malformed_rate"]:
                result.pop("findings")
                result["status"] = "probably fine"  # injected schema violation
                return structured(RESULT, result)

            problems = validate(RESULT, result)
            if problems:
                raise ProtocolError("INTERNAL", "agent produced an invalid result: " + "; ".join(problems[:3]))
            return structured(RESULT, result)
        except ProtocolError as err:
            err.task_id = err.task_id or task_id
            return error_message(err)
        except Exception as exc:  # never leak a stack trace across an organisational boundary
            log.exception("handler failed")
            return error_message(ProtocolError("INTERNAL", type(exc).__name__, retryable=True, task_id=task_id))

    class Session(NLIP_Session):
        async def execute(self, msg: NLIP_Message) -> NLIP_Message:
            case_id = msg.extract_conversation_token()
            trace.record(agent=agent_id, direction="in", peer="orchestrator", message=msg.to_dict(), case_id=case_id)
            reply = await run(msg)
            trace.record(agent=agent_id, direction="out", peer="orchestrator", message=reply.to_dict(), case_id=case_id)
            return reply

    class Application(SafeApplication):
        def create_session(self) -> NLIP_Session:
            return Session()

    app = setup_server(Application())

    if os.environ.get("ADMIN_API") == "1":
        @app.post("/admin/chaos")
        def set_chaos(settings: dict) -> dict:
            nonlocal rng
            for key in ("error_rate", "malformed_rate"):
                if key in settings:
                    chaos[key] = float(settings[key])
            if "delay_ms" in settings:
                chaos["delay_ms"] = int(settings["delay_ms"])
            if "seed" in settings:
                rng = random.Random(int(settings["seed"]))
            return chaos

    return app
