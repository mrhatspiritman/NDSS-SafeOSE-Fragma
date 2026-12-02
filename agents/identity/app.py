"""Identity verification agent (Civic Identity Verification).

Deliberately has no LLM: it shows that a plain rules service can take part in
the same NLIP conversation as model-driven agents.

It never receives the full SSN, only the last four digits, and looks the
person up by name + last four.

Run: AGENT=identity PORT=8103 TLS_IDENTITY=identity-registry python -m bgcommon.serve
"""

from bgcommon.agent import make_agent
from agents.data_paths import load

REGISTRY = load("identity_registry")
BY_NAME_LAST4 = {(r["full_name"].lower(), r["ssn"][-4:]): r for r in REGISTRY.values()}


def _norm(addr: dict) -> tuple:
    return tuple(str(addr.get(k, "")).strip().lower() for k in ("street", "city", "state", "zip"))


def check(task: dict) -> dict:
    s = task["subject"]
    record = BY_NAME_LAST4.get((s.get("full_name", "").lower(), s.get("ssn_last4", "")))
    if record is None:
        return {"status": "no_record", "findings": [],
                "summary": "No identity record matches this name and SSN ending."}

    findings = []
    if record["dob"] != s.get("dob"):
        findings.append({"code": "DOB_MISMATCH", "severity": "major",
                         "detail": "Date of birth does not match the identity record."})
    if "address" in s and _norm(s["address"]) not in {_norm(a) for a in record["address_history"]}:
        findings.append({"code": "ADDRESS_MISMATCH", "severity": "minor",
                         "detail": "Address is not in the identity record's address history."})
    if findings:
        return {"status": "flagged", "findings": findings, "summary": "Identity could not be fully verified."}
    return {"status": "clear", "findings": [], "summary": "Name, date of birth, SSN ending and address verified."}


app = make_agent(agent_id="identity-registry", org="Civic Identity Verification", check_type="identity",
                 implementation="python/nlip_server rules (no LLM)", handler=check)
