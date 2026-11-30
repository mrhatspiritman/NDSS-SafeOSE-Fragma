"""Baseline employer orchestrator: one hand-written adapter per vendor API (no NLIP).

POST /check {"candidate_id": "CAND-0007"}  ->  the same report shape as the NLIP orchestrator,
so the evaluation can compare outcomes directly.

Each vendor needs its own request shape, date format, consent placement, error
mapping and result translation. The code between "ADAPTER BEGIN" and
"ADAPTER END" markers is what the evaluation counts as per-vendor glue.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid

import httpx
from fastapi import FastAPI

from agents.data_paths import load

app = FastAPI(title="Baseline orchestrator (REST glue)")
CANDIDATES = load("employer_candidates")
CREDIT_URL = os.environ.get("CREDIT_URL", "http://localhost:8201")
CREDIT2_URL = os.environ.get("CREDIT2_URL", "http://localhost:8204")
DMV_URL = os.environ.get("DMV_URL", "http://localhost:8202")
IDV_URL = os.environ.get("IDV_URL", "http://localhost:8203")
TIMEOUT_S = 30


class VendorError(Exception):
    def __init__(self, code: str, message: str, retryable: bool):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


def provenance(agent: str, org: str) -> dict:
    return {"agent": agent, "org": org, "implementation": "baseline REST", "model": None}


# ADAPTER BEGIN keystone-credit
async def keystone_credit(c: dict, case_id: str) -> dict:
    body = {"applicant": {"name": {"first": c["first_name"], "last": c["last_name"]},
                          "birthDate": "{1}/{2}/{0}".format(*c["dob"].split("-")),
                          "ssn": c["ssn"].replace("-", ""),
                          "currentAddress": {"line1": c["address"]["street"], "city": c["address"]["city"],
                                             "region": c["address"]["state"], "postal": c["address"]["zip"]}},
            "permissiblePurpose": "EMPLOYMENT", "applicantRef": c["candidate_id"]}
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as http:
        r = await http.post(f"{CREDIT_URL}/v2/credit/inquiry", json=body,
                            headers={"X-Api-Consent": c["consent_token"]})
    if r.status_code == 403:
        err = r.json()
        code = "CONSENT_EXPIRED" if "expired" in err.get("msg", "") else "CONSENT_SCOPE" \
            if "cover" in err.get("msg", "") else "CONSENT_INVALID"
        raise VendorError(code, err.get("msg", ""), False)
    if r.status_code == 400:
        raise VendorError("BAD_REQUEST", r.json().get("msg", ""), False)
    if r.status_code >= 500:
        raise VendorError("UNAVAILABLE", r.text[:200], True)
    data = r.json()
    findings = [{"code": a["type"], "severity": a["level"].lower(), "detail": a["text"]} for a in data["alerts"]]
    status = "no_record" if not data["hit"] else \
        "flagged" if any(f["severity"] != "info" for f in findings) else "clear"
    return {"check_type": "credit", "status": status, "findings": findings,
            "summary": f"Keystone risk tier {data['riskTier']}.",
            "provenance": provenance("credit-primary", "Keystone Credit Bureau")}
# ADAPTER END keystone-credit


# ADAPTER BEGIN summit-credit
async def summit_credit(c: dict, case_id: str) -> dict:
    body = {"subject": {"fullName": f"{c['first_name']} {c['last_name']}", "dob": c["dob"].replace("-", ""),
                        "taxId": c["ssn"], "ref": c["candidate_id"]}, "purpose": "employment"}
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as http:
        r = await http.post(f"{CREDIT2_URL}/api/reports", json=body,
                            headers={"X-Summit-Consent": c["consent_token"]})
    if r.status_code in (403, 422):
        fault = r.json()["fault"]
        desc = fault["description"]
        code = "BAD_REQUEST" if r.status_code == 422 else "CONSENT_EXPIRED" if "expired" in desc else \
            "CONSENT_SCOPE" if "cover" in desc else "CONSENT_INVALID"
        raise VendorError(code, desc, False)
    if r.status_code >= 500:
        raise VendorError("UNAVAILABLE", r.text[:200], True)
    rep = r.json()["report"]
    sev = {0: "info", 1: "minor", 2: "major"}
    findings = [{"code": i["category"], "severity": sev[i["weight"]], "detail": i["note"]} for i in rep["items"]]
    status = {"NOFILE": "no_record", "ADVERSE": "flagged", "NONE": "clear"}[rep["status"]]
    return {"check_type": "credit", "status": status, "findings": findings,
            "summary": f"Summit report status {rep['status']}.",
            "provenance": provenance("credit-summit", "Summit Credit Services")}
# ADAPTER END summit-credit


# ADAPTER BEGIN state-dmv
async def state_dmv(c: dict, case_id: str) -> dict:
    url = f"{DMV_URL}/mvr/v1/{c['license_state']}/{c['license_number']}"
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as http:
        r = await http.get(url, params={"dob": c["dob"].replace("-", ""), "ref": c["candidate_id"]},
                           headers={"Authorization": f"Consent {c['consent_token']}"})
    if r.status_code == 404:
        return {"check_type": "driving", "status": "no_record", "findings": [],
                "summary": "No driving record.", "provenance": provenance("driving-dmv", "State Motor Vehicle Records")}
    if r.status_code == 401:
        detail = r.json().get("detail", "")
        code = "CONSENT_EXPIRED" if "expired" in detail else "CONSENT_SCOPE" if "cover" in detail else "CONSENT_INVALID"
        raise VendorError(code, detail, False)
    if r.status_code >= 500:
        raise VendorError("UNAVAILABLE", r.text[:200], True)
    data = r.json()
    sev = {"HIGH": "major", "MED": "minor", "NONE": "info"}
    findings = [{"code": e["kind"], "severity": sev[e["weight"]],
                 "detail": f"{e['when']}: {e['desc']}" if e["when"] else e["desc"]} for e in data["events"]]
    result = {"check_type": "driving", "findings": findings,
              "status": "flagged" if any(f["severity"] != "info" for f in findings) else "clear",
              "summary": f"Licence {data['driver']['status'].lower()}.",
              "provenance": provenance("driving-dmv", "State Motor Vehicle Records")}
    if data.get("remarks"):
        result["remarks"] = data["remarks"]
    return result
# ADAPTER END state-dmv


# ADAPTER BEGIN civic-idv
async def civic_idv(c: dict, case_id: str) -> dict:
    body = {"fullName": f"{c['first_name']} {c['last_name']}", "dateOfBirth": c["dob"], "ssnLast4": c["ssn"][-4:],
            **c["address"], "applicantRef": c["candidate_id"]}
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as http:
        r = await http.post(f"{IDV_URL}/verify", json=body, params={"consent": c["consent_token"]})
    if r.status_code == 400:
        reason = r.json().get("reason", "")
        code = "CONSENT_EXPIRED" if "expired" in reason else "CONSENT_SCOPE" if "cover" in reason else "CONSENT_INVALID"
        raise VendorError(code, reason, False)
    if r.status_code >= 500:
        raise VendorError("UNAVAILABLE", r.text[:200], True)
    data = r.json()
    detail = {"DOB": ("DOB_MISMATCH", "major", "Date of birth does not match the identity record."),
              "ADDRESS": ("ADDRESS_MISMATCH", "minor", "Address is not in the identity record's address history.")}
    findings = [dict(zip(("code", "severity", "detail"), detail[x])) for x in data["reasons"]]
    status = {"PASS": "clear", "FAIL": "flagged", "NO_MATCH": "no_record"}[data["result"]]
    return {"check_type": "identity", "status": status, "findings": findings, "summary": f"IDV result {data['result']}.",
            "provenance": provenance("identity-registry", "Civic Identity Verification")}
# ADAPTER END civic-idv


VENDORS = {"credit": [keystone_credit, summit_credit], "driving": [state_dmv], "identity": [civic_idv]}


async def run_check(check_type: str, c: dict, case_id: str) -> tuple[dict | None, dict | None, list]:
    steps, last = [], VendorError("UNAVAILABLE", "no vendor", True)
    for vendor in VENDORS[check_type]:
        for attempt in (1, 2):
            started = time.perf_counter()
            try:
                result = await vendor(c, case_id)
                steps.append({"check_type": check_type, "agent_id": vendor.__name__, "attempt": attempt, "outcome": "ok",
                              "latency_ms": round((time.perf_counter() - started) * 1000, 1), "fields_sent": []})
                return result | {"task_id": f"TASK-{uuid.uuid4().hex[:10]}", "case_id": case_id}, None, steps
            except httpx.HTTPError as exc:
                last = VendorError("UNAVAILABLE", type(exc).__name__, True)
            except VendorError as exc:
                last = exc
            except (KeyError, ValueError, TypeError) as exc:  # vendor changed its response shape
                last = VendorError("SCHEMA_INVALID", f"{vendor.__name__}: {type(exc).__name__}", True)
            steps.append({"check_type": check_type, "agent_id": vendor.__name__, "attempt": attempt,
                          "outcome": f"error:{last.code}", "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                          "fields_sent": []})
            if not last.retryable:
                return None, {"code": last.code, "message": last.message, "retryable": False}, steps
    return None, {"code": last.code, "message": last.message, "retryable": last.retryable}, steps


@app.post("/check")
async def check(body: dict) -> dict:
    c = CANDIDATES.get(str(body.get("candidate_id", "")).upper())
    if c is None:
        return {"error": "UNKNOWN_SUBJECT"}
    case_id = f"CASE-{uuid.uuid4().hex[:8]}"
    checks = ["credit", "driving", "identity"]
    outcomes = await asyncio.gather(*(run_check(t, c, case_id) for t in checks))
    results = [r for r, _, _ in outcomes if r]
    errors = [{"check_type": t, "error": e} for t, (_, e, _) in zip(checks, outcomes) if e]
    status = "complete" if not errors else ("partial" if results else "failed")
    return {"case_id": case_id, "candidate_id": c["candidate_id"], "status": status, "results": results,
            "errors": errors, "trace": [s for _, _, st in outcomes for s in st]}


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "agent": "baseline-orchestrator"}
