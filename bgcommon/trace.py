"""Append-only JSONL logs of every NLIP message an agent sends or receives.

traces/messages-<agent>.jsonl  every NLIP message, as sent/received by that agent
traces/gate-gate.jsonl         privacy-gate decisions and timings

Used by the demo viewer and by the evaluation (e.g. counting which personal
fields reached which organisation). Set TRACE_DIR to change the location.
"""

from __future__ import annotations

import json
import os
import pathlib
import threading
import time

_LOCK = threading.Lock()


def trace_dir() -> pathlib.Path:
    root = pathlib.Path(os.environ.get("TRACE_DIR", pathlib.Path(__file__).resolve().parent.parent / "traces"))
    root.mkdir(parents=True, exist_ok=True)
    return root


def record(*, agent: str, direction: str, peer: str, message: dict, case_id: str | None = None,
           file: str = "messages", **extra) -> None:
    entry = {"ts": time.time(), "agent": agent, "direction": direction, "peer": peer,
             "case_id": case_id, "message": message, **extra}
    line = json.dumps(entry, default=str)
    # One file per agent: several containers share the traces volume, and
    # concurrent appends to one file on a bind mount can interleave.
    with _LOCK, (trace_dir() / f"{file}-{agent}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
