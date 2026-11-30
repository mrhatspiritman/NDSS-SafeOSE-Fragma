"""Summit Credit Services - bespoke REST API (baseline, no NLIP). The fallback credit vendor.

POST /api/reports   header X-Summit-Consent: <token>
  {"subject": {"fullName", "dob": "YYYYMMDD", "taxId": "###-##-####", "ref"}, "purpose": "employment"}
-> 200 {"report": {"status": "ADVERSE|NONE|NOFILE", "items": [{"category", "weight": 0|1|2, "note"}]}}
-> 422/403 {"fault": {"code", "description"}}
"""

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

from agents.credit_alt.app import check
from bgcommon import consent
from bgcommon.messages import ProtocolError

app = FastAPI(title="Summit Credit REST")
WEIGHT = {"info": 0, "minor": 1, "major": 2}


@app.post("/api/reports")
def reports(body: dict, x_summit_consent: str | None = Header(default=None)):
    s = body.get("subject") or {}
    try:
        dob = s["dob"]
        task = {"check_type": "credit", "subject": {"full_name": s["fullName"], "dob": f"{dob[:4]}-{dob[4:6]}-{dob[6:]}",
                                                    "ssn": s["taxId"]}}
    except (KeyError, TypeError):
        return JSONResponse({"fault": {"code": "SUBJECT_INCOMPLETE", "description": "subject incomplete"}}, status_code=422)
    try:
        consent.verify(consent.decode(x_summit_consent or ""), check_type="credit",
                       subject_ref=s.get("ref", ""), purpose="employment_screening")
    except ProtocolError as err:
        return JSONResponse({"fault": {"code": "NO_AUTHORITY", "description": err.message}}, status_code=403)
    out = check(task)
    status = {"no_record": "NOFILE", "flagged": "ADVERSE", "clear": "NONE"}[out["status"]]
    return {"report": {"status": status, "items": [
        {"category": f["code"], "weight": WEIGHT[f["severity"]], "note": f["detail"]} for f in out["findings"]]}}
