"""The static agent registry (config/agents.json) and data-minimisation policy (config/policy.json)."""

from __future__ import annotations

import json
import os
import pathlib

CONFIG_DIR = pathlib.Path(os.environ.get("CONFIG_DIR", pathlib.Path(__file__).resolve().parent.parent / "config"))
REGISTRY = json.loads((CONFIG_DIR / "agents.json").read_text(encoding="utf-8"))
POLICY = json.loads((CONFIG_DIR / "policy.json").read_text(encoding="utf-8"))
AGENTS = {a["id"]: a for a in REGISTRY["agents"]}


def direct_url(agent: dict) -> str:
    env = "AGENT_URL_" + agent["id"].upper().replace("-", "_")
    return os.environ.get(env, agent["url"])


def endpoints_for(check_type: str) -> list[dict]:
    return sorted((a for a in REGISTRY["agents"] if a["check_type"] == check_type), key=lambda a: a["priority"])
