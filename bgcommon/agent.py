"""Wrap a plain Python handler as an NLIP specialist agent.

The wrapper does everything that is the same for every specialist: it checks
that the message is a valid bgcheck.task/v1, checks the consent token, calls
the handler, validates the result against bgcheck.result/v1 and turns any
failure into a bgcheck.error/v1. The handler only answers the actual check.

Chaos settings for failure-injection experiments (all optional):
  CHAOS_ERROR_RATE  0..1  fraction of tasks answered with a retryable UNAVAILABLE
  CHAOS_DELAY_MS    int   extra latency added to every task
  CHAOS_SEED        int   RNG seed so runs are repeatable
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

from . import consent, trace
from .messages import RESULT, TASK, ProtocolError, error_message, parse_structured, structured, validate

log = logging.getLogger("uvicorn.error")

Handler = Callable[[dict], dict | Awaitable[dict]]


def make_agent(*, agent_id: str, org: str, check_type: str, implementation: str,
               handler: Handler, model: str | None = None) -> FastAPI:
    rng = random.Random(int(os.environ.get("CHAOS_SEED", "7")))
    error_rate = float(os.environ.get("CHAOS_ERROR_RATE", "0"))
    delay_ms = int(os.environ.get("CHAOS_DELAY_MS", "0"))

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

            if delay_ms:
                await asyncio.sleep(delay_ms / 1000)
            if error_rate and rng.random() < error_rate:
                raise ProtocolError("UNAVAILABLE", "injected failure (chaos)", retryable=True)

            out = handler(task)
            if inspect.isawaitable(out):
                out = await out
            result = {
                "task_id": task_id,
                "case_id": task["case_id"],
                "check_type": check_type,
                **out,
                "provenance": {"agent": agent_id, "org": org, "implementation": implementation, "model": model},
            }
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

    return setup_server(Application())
