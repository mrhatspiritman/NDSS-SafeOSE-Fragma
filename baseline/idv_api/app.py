"""Civic Identity Verification - bespoke REST API (baseline, no NLIP).

POST /verify?consent=<token>
  {"fullName", "dateOfBirth": "YYYY-MM-DD", "ssnLast4", "street", "city", "state", "zip", "applicantRef"}
-> 200 {"result": "PASS|FAIL|NO_MATCH", "reasons": ["DOB", "ADDRESS"]}
-> 400 {"status": "REJECTED", "reason"}
"""

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from agents.identity.app import check
from bgcommon import consent as consent_tokens
from bgcommon.messages import ProtocolError

app = FastAPI(title="Civic IDV REST")
REASON = {"DOB_MISMATCH": "DOB", "ADDRESS_MISMATCH": "ADDRESS"}


@app.post("/verify")
def verify(body: dict, consent: str = ""):
    try:
        consent_tokens.verify(consent_tokens.decode(consent), check_type="identity",
                              subject_ref=body.get("applicantRef", ""), purpose="employment_screening")
    except ProtocolError as err:
        return JSONResponse({"status": "REJECTED", "reason": err.message}, status_code=400)
    subject = {"full_name": body.get("fullName", ""), "dob": body.get("dateOfBirth"),
               "ssn_last4": body.get("ssnLast4", ""),
               "address": {k: body.get(k, "") for k in ("street", "city", "state", "zip")}}
    out = check({"check_type": "identity", "subject": subject})
    if out["status"] == "no_record":
        return {"result": "NO_MATCH", "reasons": []}
    reasons = [REASON[f["code"]] for f in out["findings"]]
    return {"result": "FAIL" if reasons else "PASS", "reasons": reasons}
