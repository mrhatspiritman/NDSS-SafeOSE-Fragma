"""End-to-end smoke test against a running system (docker compose up, or local).

Sends real NLIP messages to the orchestrator for candidates chosen to cover
the normal path and the main edge cases, and checks the outcome of each.

Usage: python scripts/smoke.py [--url https://localhost:8443/nlip/]
Exit code 0 = all expectations met.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bgcommon import tls  # noqa: E402

http = httpx.Client(timeout=60, verify=tls.client_context("hr-client"))  # mutual TLS as HR's client
SCENARIOS = json.loads((ROOT / "data" / "generated" / "scenarios.json").read_text())


def ask(url: str, text: str) -> dict:
    msg = {"format": "text", "subformat": "english", "content": text}
    r = http.post(url, json=msg)
    tls.check_peer(r, "orchestrator")
    r.raise_for_status()
    return r.json()


def by_check(report: dict) -> dict:
    out = {r["check_type"]: r["status"] for r in report["results"]}
    out.update({e["check_type"]: "error:" + e["error"]["code"] for e in report["errors"]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://localhost:8443/nlip/")
    url = ap.parse_args().url

    def first(tag: str) -> str:
        return SCENARIOS[tag][0]

    cases = [
        ("normal applicant", "CAND-0001", lambda c: all(not v.startswith("error") for v in c.values())),
        ("expired consent -> every agent refuses", first("consent_expired"),
         lambda c: all(v == "error:CONSENT_EXPIRED" for v in c.values())),
        ("consent lacks driving scope -> DMV refuses, others answer", first("consent_missing_driving_scope"),
         lambda c: c["driving"] == "error:CONSENT_SCOPE" and c["credit"] != "" and not c["identity"].startswith("error")),
        ("identity DOB mismatch -> flagged", first("identity_mismatch_dob"), lambda c: c["identity"] == "flagged"),
        ("no driving record -> no_record", first("no_driving_record"), lambda c: c["driving"] == "no_record"),
        ("DUI -> driving flagged", first("dui"), lambda c: c["driving"] == "flagged"),
        ("recent bankruptcy -> credit flagged", first("recent_bankruptcy"), lambda c: c["credit"] == "flagged"),
    ]

    failures = 0
    for label, cid, expect in cases:
        reply = ask(url, f"Run a background check on {cid}")
        if reply.get("format") == "error":
            print(f"FAIL  {label:55s} {cid}: orchestrator error {reply['content']}")
            failures += 1
            continue
        report = reply["content"]
        checks = by_check(report)
        ok = expect(checks)
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'}  {label:55s} {cid}: {report['status']:8s} {checks}")

    # The injection text in a DMV record must be quarantined by the privacy gate before the orchestrator's model sees it.
    cid = first("prompt_injection_in_dmv_notes")
    report = ask(url, f"Run a background check on {cid}")["content"]
    driving = next(r for r in report["results"] if r["check_type"] == "driving")
    ok = driving.get("remarks", "").startswith("[quarantined") and \
        any(f["code"] == "UNTRUSTED_CONTENT" for f in driving["findings"])
    failures += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {'injected instructions quarantined by the privacy gate':55s} {cid}")

    # Fallback: with the primary credit bureau failing every time, the second bureau must answer.
    base = url.split("/nlip")[0].rsplit(":", 1)[0]
    try:
        http.post(f"{base}:8101/admin/chaos", json={"error_rate": 1.0}, timeout=5).raise_for_status()
        report = ask(url, "Run a background check on CAND-0002")["content"]
        credit = next((r for r in report["results"] if r["check_type"] == "credit"), None)
        ok = credit is not None and credit["provenance"]["agent"] == "credit-summit"
    finally:
        http.post(f"{base}:8101/admin/chaos", json={"error_rate": 0.0}, timeout=5)
    failures += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {'primary credit bureau down -> fallback bureau answers':55s} CAND-0002")

    total = len(cases) + 2
    print(f"\n{total - failures}/{total} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
