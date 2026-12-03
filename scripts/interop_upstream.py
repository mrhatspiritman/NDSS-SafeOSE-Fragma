"""Interoperability with the upstream reference client (nlip-project/nlip_client).

nlip_client is not published on PyPI, so this fetches it from GitHub at a pinned commit into
third_party/ (not committed) and talks to the running system with it:

  1. the client exactly as published   -> refused: it cannot be given a CA or a client
                                           certificate, and every NLIP endpoint here requires both
  2. the same client, subclassed only to pass TLS settings to httpx
                                         -> a full background check through the orchestrator, and a
                                           task sent straight to each outside agent, using the
                                           client's own message handling and conversation tracking

Usage (system running):  python scripts/interop_upstream.py      Exit code 0 = as expected.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import uuid

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bgcommon import tls  # noqa: E402

REPO = "https://github.com/nlip-project/nlip_client.git"
COMMIT = "b91edb72a387882ecdc912d5949e707d4727b203"  # 2025-05-07, latest at time of writing
DEST = ROOT / "third_party" / "nlip_client"
ORCH = "https://localhost:8443/nlip/"
AGENTS = {"credit-primary": ("https://localhost:8101/nlip/", "credit"),
          "credit-summit": ("https://localhost:8104/nlip/", "credit"),
          "driving-dmv": ("https://localhost:8102/nlip/", "driving"),
          "identity-registry": ("https://localhost:8103/nlip/", "identity")}


def fetch_client() -> None:
    if not (DEST / "nlip_client" / "nlip_client.py").exists():
        DEST.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", REPO, str(DEST)], check=True)
    subprocess.run(["git", "-C", str(DEST), "checkout", "--quiet", "--detach", COMMIT], check=True)
    sys.path.insert(0, str(DEST))


def main() -> int:
    fetch_client()
    from nlip_client.nlip_client import NLIP_HTTPX_Client  # the upstream class, unmodified
    from nlip_sdk.nlip import NLIP_Factory

    ok = True

    def report(name: str, passed: bool, detail: str) -> None:
        nonlocal ok
        ok &= passed
        print(f"{'ok  ' if passed else 'FAIL'}  {name:62s} {detail}")

    # 1. As published: no way to configure TLS, so the handshake fails.
    try:
        NLIP_HTTPX_Client.create_from_url(ORCH).send(NLIP_Factory.create_text("Run a background check on CAND-0001"))
        report("upstream client as published -> refused over mutual TLS", False, "was accepted")
    except (httpx.HTTPError, OSError) as exc:
        report("upstream client as published -> refused over mutual TLS", True, type(exc).__name__)

    # 2. Subclass that only supplies TLS settings; everything else is the upstream code.
    class TLSClient(NLIP_HTTPX_Client):
        def send(self, msg):
            msg = self.check_for_conversation(msg)
            with httpx.Client(verify=tls.client_context("hr-client")) as client:
                response = client.post(self.base_url, json=msg.to_dict(), timeout=120.0)
                self.last_peer = tls.peer_agent_id(response)
                return self.base_process_response(response)

    c = TLSClient(ORCH)  # not create_from_url: it ignores cls and returns the base class
    reply = c.send(NLIP_Factory.create_text("Run a background check on CAND-0006"))
    content = reply.content if isinstance(reply.content, dict) else {}
    report("orchestrator: free-text request -> bgcheck.report/v1", reply.subformat == "bgcheck.report/v1"
           and content.get("status") == "partial", f"status {content.get('status')}, peer {c.last_peer}")
    report("client picked up the conversation token from the reply",
           getattr(c, "conversation_id", None) == content.get("case_id"), str(getattr(c, "conversation_id", None)))

    c = json.loads((ROOT / "data" / "generated" / "employer_candidates.json").read_text())["CAND-0001"]
    policy = json.loads((ROOT / "config" / "policy.json").read_text())["checks"]
    every = {"full_name": f"{c['first_name']} {c['last_name']}", "dob": c["dob"], "ssn": c["ssn"],
             "ssn_last4": c["ssn"][-4:], "address": c["address"], "license_number": c["license_number"],
             "license_state": c["license_state"]}
    for agent, (url, check) in AGENTS.items():
        task = {"task_id": f"TASK-{uuid.uuid4().hex[:10]}", "case_id": "CASE-interop", "check_type": check,
                "purpose": "employment_screening", "subject_ref": "CAND-0001",
                "subject": {k: every[k] for k in policy[check]["fields"]},
                "requested_by": {"org": "interop-test", "agent": "upstream nlip_client"}}
        msg = NLIP_Factory.create_json(task)
        msg.subformat = "bgcheck.task/v1"
        msg.add_authentication_token(c["consent_token"])
        msg.add_conversation_token("CASE-interop")
        r = TLSClient(url).send(msg)
        good = r.subformat.lower() == "bgcheck.result/v1" and isinstance(r.content, dict) and r.content.get("task_id") == task["task_id"]
        report(f"{agent}: task from the upstream client -> result", good, f"{r.content.get('status') if good else r.subformat}")

    print("\nas expected" if ok else "\nUNEXPECTED RESULTS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
