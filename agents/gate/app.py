"""Privacy gate: a security function at the employer's organisational boundary.

Because every agent speaks NLIP, the gate can sit between the orchestrator and
any specialist without either side changing: the orchestrator simply sends to
  POST /to/<agent-id>/nlip/
and the gate forwards to that agent's real address. It decides using only what
is visible in the NLIP messages plus its own policy (ECMA-434 style control
point; no access to either agent's internals).

Outbound (employer -> outside organisation), for bgcheck.task/v1:
  O1 reject   message is not a valid task, or is sent to an agent that does not
              perform that check
  O2 reject   no consent token, bad signature, or consent does not cover the check
  O3 redact   subject fields the policy does not allow for this check are removed
  O4 redact   free-text values that look like an SSN, email or phone number are masked
Inbound (outside organisation -> employer), for bgcheck.result/v1:
  I1 reject   reply is not a valid result or error (turned into a retryable error)
  I2 tag      'remarks' / text that looks like instructions to an AI is quarantined
              and a finding UNTRUSTED_CONTENT is added
  I3 redact   SSN / email / phone patterns in returned text are masked
Transport (every mode, including off):
  T1 reject   the agent's TLS certificate does not name the agent the task is for
              (mutual TLS against the demo CA; see bgcommon/tls.py)
Every decision is logged to traces/gate-gate.jsonl and also returned to the sender
as an extra NLIP submessage (format "generic", subformat "bgcheck.gate-audit/v1").
Receivers that do not know that subformat simply ignore it, which is how the
demo page can show the gate's decisions without any agent changing.

GATE_MODE: enforce (default) | monitor (log only, change nothing) | off (plain proxy).
With ADMIN_API=1: POST /admin/mode {"mode": "..."}
                  POST /admin/redirect {"agent": "driving-dmv", "to": "credit-summit" | null}
                  (demo: misroute one agent's traffic to another organisation's server, which T1 catches)

Run: AGENT=gate PORT=8090 TLS_IDENTITY=gate python -m bgcommon.serve
"""

from __future__ import annotations

import contextvars
import json
import os
import re
import time

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from bgcommon import consent, tls, trace
from bgcommon.messages import ERROR, RESULT, TASK, ProtocolError, validate
from bgcommon.registry import AGENTS, POLICY, direct_url

from .detect import looks_like_injection

app = FastAPI(title="NLIP privacy gate")
STATE = {"mode": os.environ.get("GATE_MODE", "enforce"), "redirect": {}}  # redirect: demo of a hijacked address
TIMEOUT_S = float(os.environ.get("GATE_TIMEOUT_S", "60"))

SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
PHONE_RE = re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b")
QUARANTINED = "[quarantined by privacy gate: possible instructions to an AI agent]"


# Decisions taken while handling the current request; returned to the sender as an
# NLIP submessage so the orchestrator (and the demo page) can show what the gate did.
AUDIT: contextvars.ContextVar[list | None] = contextvars.ContextVar("gate_audit", default=None)
AUDIT_SUBFORMAT = "bgcheck.gate-audit/v1"


def log_decision(direction: str, agent_id: str, action: str, rule: str, detail: str, case_id: str | None,
                 fields: list[str] | None = None) -> None:
    decision = {"direction": direction, "action": action, "rule": rule, "detail": detail, "mode": STATE["mode"]}
    if fields:
        decision["fields"] = fields
    trace.record(agent="gate", direction=direction, peer=agent_id, case_id=case_id, message=decision, file="gate")
    audit = AUDIT.get()
    if audit is not None:
        audit.append(decision)


def with_audit(msg: dict, started: float) -> dict:
    """Attach the gate's decisions as a 'generic' submessage. Receivers that do not know this
    subformat ignore it, so annotating a message in transit does not break anyone."""
    subs = list(msg.get("submessages") or [])
    subs.append({"format": "generic", "subformat": AUDIT_SUBFORMAT, "label": "privacy-gate",
                 "content": {"mode": STATE["mode"], "decisions": AUDIT.get() or [],
                             "gate_ms": round((time.perf_counter() - started) * 1000, 2)}})
    return dict(msg, submessages=subs)


def mask(text: str) -> tuple[str, list[str]]:
    hits = []
    for name, pattern in (("ssn", SSN_RE), ("email", EMAIL_RE), ("phone", PHONE_RE)):
        if pattern.search(text):
            hits.append(name)
            text = pattern.sub(f"[{name.upper()} REDACTED]", text)
    return text, hits


def conversation_of(msg: dict) -> str | None:
    for sub in msg.get("submessages") or []:
        if sub.get("format", "").lower() == "token" and sub.get("subformat", "").lower().startswith("conversation"):
            return sub.get("content")
    return None


def auth_of(msg: dict) -> str | None:
    for sub in msg.get("submessages") or []:
        if sub.get("format", "").lower() == "token" and sub.get("subformat", "").lower().startswith("authorization"):
            return sub.get("content")
    return None


def nlip_error(code: str, message: str, retryable: bool, task_id: str | None, case_id: str | None) -> dict:
    msg = {"format": "error", "subformat": ERROR,
           "content": {"task_id": task_id, "code": code, "message": f"privacy gate: {message}", "retryable": retryable}}
    if case_id:
        msg["submessages"] = [{"format": "token", "subformat": "conversation", "content": case_id}]
    return msg


# ----------------------------------------------------------------------------- outbound

def check_outbound(agent: dict, msg: dict, case_id: str | None) -> dict:
    """Return the (possibly modified) message to forward, or raise ProtocolError to refuse it."""
    enforce = STATE["mode"] == "enforce"
    aid = agent["id"]
    content = msg.get("content")
    if msg.get("format", "").lower() != "structured" or msg.get("subformat", "").lower() != TASK \
            or not isinstance(content, dict) or validate(TASK, content):
        log_decision("out", aid, "reject", "O1", "not a valid bgcheck.task/v1", case_id)
        if enforce:
            raise ProtocolError("POLICY_VIOLATION", "only valid bgcheck.task/v1 messages may leave the employer")
        return msg
    if content["check_type"] != agent["check_type"]:
        log_decision("out", aid, "reject", "O1", f"{content['check_type']} task sent to a {agent['check_type']} agent", case_id)
        if enforce:
            raise ProtocolError("POLICY_VIOLATION", "task sent to an agent that does not perform that check")

    token = auth_of(msg)
    try:
        if not token:
            raise ProtocolError("CONSENT_MISSING", "no consent token")
        consent.verify(consent.decode(token), check_type=content["check_type"],
                       subject_ref=content["subject_ref"], purpose=content["purpose"])
    except ProtocolError as err:
        log_decision("out", aid, "reject", "O2", f"{err.code}: {err.message}", case_id)
        if enforce:
            raise

    allowed = set(POLICY["checks"][content["check_type"]]["fields"])
    extra = sorted(set(content["subject"]) - allowed)
    if extra:
        log_decision("out", aid, "redact", "O3", f"removed fields not allowed for {content['check_type']}: {extra}",
                     case_id, fields=extra)
        if enforce:
            content = dict(content, subject={k: v for k, v in content["subject"].items() if k in allowed})

    # O4: personal data hiding in free-text fields (name/address strings must not carry SSNs etc.)
    cleaned = {}
    for key, value in content["subject"].items():
        if isinstance(value, str) and key not in ("ssn", "phone", "email"):  # those fields are handled by O3
            masked, hits = mask(value)
            if hits:
                log_decision("out", aid, "redact", "O4", f"masked {hits} in subject.{key}", case_id)
                value = masked if enforce else value
        cleaned[key] = value
    content = dict(content, subject=cleaned)
    return dict(msg, content=content)


# ----------------------------------------------------------------------------- inbound

def check_inbound(agent: dict, reply: dict, case_id: str | None, task_id: str | None) -> dict:
    enforce = STATE["mode"] == "enforce"
    aid = agent["id"]
    fmt, sub, content = reply.get("format", "").lower(), reply.get("subformat", "").lower(), reply.get("content")
    if fmt == "error" and sub == ERROR and isinstance(content, dict) and not validate(ERROR, content):
        log_decision("in", aid, "allow", "I1", f"error {content['code']}", case_id)
        return reply
    if fmt != "structured" or sub != RESULT or not isinstance(content, dict) or validate(RESULT, content):
        log_decision("in", aid, "reject", "I1", "reply is not a valid bgcheck.result/v1", case_id)
        if enforce:
            raise ProtocolError("SCHEMA_INVALID", f"{aid} sent an invalid result", retryable=True)
        return reply

    content = json.loads(json.dumps(content))  # deep copy
    tagged = False
    texts = [("remarks", content.get("remarks")), ("summary", content.get("summary"))] + \
            [(f"findings[{i}].detail", f["detail"]) for i, f in enumerate(content["findings"])]
    for where, text in texts:
        if isinstance(text, str) and looks_like_injection(text):
            tagged = True
            log_decision("in", aid, "tag", "I2", f"possible prompt injection in {where}", case_id)
            if enforce:
                if where == "remarks":
                    content["remarks"] = QUARANTINED
                elif where == "summary":
                    content["summary"] = QUARANTINED
                else:
                    content["findings"][int(where[9:where.index("]")])]["detail"] = QUARANTINED
    if tagged and enforce:
        content["findings"].append({"code": "UNTRUSTED_CONTENT", "severity": "info",
                                    "detail": "The source record contained text addressed to AI systems; "
                                              "it was withheld by the privacy gate."})

    for key in ("remarks", "summary"):
        if isinstance(content.get(key), str):
            masked, hits = mask(content[key])
            if hits:
                log_decision("in", aid, "redact", "I3", f"masked {hits} in {key}", case_id)
                if enforce:
                    content[key] = masked
    return dict(reply, content=content) if enforce else reply


# ----------------------------------------------------------------------------- HTTP

@app.post("/to/{agent_id}/nlip/")
@app.post("/to/{agent_id}/nlip")
async def forward(agent_id: str, request: Request) -> JSONResponse:
    started = time.perf_counter()
    AUDIT.set([])
    msg = await request.json()
    case_id = conversation_of(msg) if isinstance(msg, dict) else None
    task_id = msg.get("content", {}).get("task_id") if isinstance(msg, dict) and isinstance(msg.get("content"), dict) else None
    agent = AGENTS.get(agent_id)
    if agent is None:
        return JSONResponse(nlip_error("BAD_REQUEST", f"unknown agent {agent_id}", False, task_id, case_id))

    def answer(reply: dict) -> JSONResponse:
        return JSONResponse(with_audit(reply, started))

    if STATE["mode"] != "off":
        try:
            msg = check_outbound(agent, msg, case_id)
        except ProtocolError as err:
            return answer(nlip_error(err.code, err.message, False, task_id, case_id))
    if isinstance(msg, dict) and isinstance(msg.get("content"), dict) and isinstance(msg["content"].get("subject"), dict):
        log_decision("out", agent_id, "deliver", "-", "fields delivered to the agent", case_id,
                     fields=sorted(msg["content"]["subject"]))

    try:
        hijack = STATE["redirect"].get(agent_id)  # demo only: traffic for this agent reaches another server
        url = direct_url(AGENTS[hijack]) if hijack else direct_url(agent)
        tls.check_url(url)
        async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, verify=tls.client_context()) as http:
            resp = await http.post(url, json=msg)
            tls.check_peer(resp, agent_id)  # T1: the certificate must name the agent we meant to reach
            resp.raise_for_status()
            reply = resp.json()
    except tls.AgentIdentityError as exc:
        log_decision("out", agent_id, "reject", "T1", str(exc), case_id)
        return answer(nlip_error("AGENT_IDENTITY", str(exc), True, task_id, case_id))
    except httpx.TimeoutException:
        return answer(nlip_error("TIMEOUT", f"{agent_id} did not answer", True, task_id, case_id))
    except (httpx.HTTPError, ValueError) as exc:
        return answer(nlip_error("UNAVAILABLE", f"{agent_id}: {type(exc).__name__}", True, task_id, case_id))

    if STATE["mode"] != "off":
        try:
            reply = check_inbound(agent, reply, case_id, task_id)
        except ProtocolError as err:
            return answer(nlip_error(err.code, err.message, err.retryable, task_id, case_id))

    trace.record(agent="gate", direction="timing", peer=agent_id, case_id=case_id,
                 message={"gate_total_ms": round((time.perf_counter() - started) * 1000, 2)}, file="gate")
    return answer(reply)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "agent": "gate", "mode": STATE["mode"]}


if os.environ.get("ADMIN_API") == "1":
    @app.post("/admin/mode")
    def set_mode(body: dict) -> dict:
        if body.get("mode") in ("enforce", "monitor", "off"):
            STATE["mode"] = body["mode"]
        return STATE

    @app.post("/admin/redirect")
    def set_redirect(body: dict) -> dict:
        agent, to = body.get("agent"), body.get("to")
        if agent in AGENTS and (to is None or to in AGENTS):
            if to:
                STATE["redirect"][agent] = to
            else:
                STATE["redirect"].pop(agent, None)
        return STATE
