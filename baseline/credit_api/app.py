"""Keystone Credit Bureau - bespoke REST API (baseline, no NLIP).

POST /v2/credit/inquiry      header X-Api-Consent: <token>
  {"applicant": {"name": {"first", "last"}, "birthDate": "MM/DD/YYYY", "ssn": "#########",
                 "currentAddress": {"line1", "city", "region", "postal"}},
   "permissiblePurpose": "EMPLOYMENT"}
-> 200 {"inquiryId", "hit": bool, "alerts": [{"type", "level": "INFO|MINOR|MAJOR", "text"}], "riskTier"}
-> 403 {"errorCode": "E403-CONSENT", "msg"}     400 {"errorCode": "E400", "msg"}
"""

import uuid

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

from agents.credit.app import check
from bgcommon import consent
from bgcommon.messages import ProtocolError

app = FastAPI(title="Keystone Credit REST v2")


@app.post("/v2/credit/inquiry")
def inquiry(body: dict, x_api_consent: str | None = Header(default=None)):
    a = body.get("applicant") or {}
    try:
        m, d, y = a["birthDate"].split("/")
        ssn = a["ssn"]
        task = {"check_type": "credit", "subject": {
            "full_name": f"{a['name']['first']} {a['name']['last']}", "dob": f"{y}-{m}-{d}",
            "ssn": f"{ssn[:3]}-{ssn[3:5]}-{ssn[5:]}"}}
    except (KeyError, ValueError, AttributeError):
        return JSONResponse({"errorCode": "E400", "msg": "malformed applicant"}, status_code=400)
    if body.get("permissiblePurpose") != "EMPLOYMENT":
        return JSONResponse({"errorCode": "E403-PURPOSE", "msg": "purpose not permitted"}, status_code=403)
    try:
        consent.verify(consent.decode(x_api_consent or ""), check_type="credit",
                       subject_ref=body.get("applicantRef", ""), purpose="employment_screening")
    except ProtocolError as err:
        return JSONResponse({"errorCode": "E403-CONSENT", "msg": err.message}, status_code=403)

    out = check(task)
    tier = "HIGH" if any(f["severity"] == "major" for f in out["findings"]) else \
        "ELEVATED" if out["status"] == "flagged" else "LOW"
    return {"inquiryId": uuid.uuid4().hex[:12], "hit": out["status"] != "no_record",
            "alerts": [{"type": f["code"], "level": f["severity"].upper(), "text": f["detail"]} for f in out["findings"]],
            "riskTier": tier}
