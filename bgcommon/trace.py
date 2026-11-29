"""Append-only JSONL log of every NLIP message an agent sends or receives.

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


def _path() -> pathlib.Path:
    root = pathlib.Path(os.environ.get("TRACE_DIR", pathlib.Path(__file__).resolve().parent.parent / "traces"))
    root.mkdir(parents=True, exist_ok=True)
    return root / "messages.jsonl"


def record(*, agent: str, direction: str, peer: str, message: dict, case_id: str | None = None, **extra) -> None:
    entry = {"ts": time.time(), "agent": agent, "direction": direction, "peer": peer,
             "case_id": case_id, "message": message, **extra}
    line = json.dumps(entry, default=str)
    with _LOCK, _path().open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
