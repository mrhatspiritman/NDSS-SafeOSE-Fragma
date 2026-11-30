"""State Motor Vehicle Records - bespoke REST API (baseline, no NLIP).

GET /mvr/v1/{state}/{dl}?dob=YYYYMMDD&ref=<candidate>   header Authorization: Consent <token>
-> 200 {"driver": {"status": "VALID|SUSPENDED|..."}, "events": [{"kind", "when", "desc", "weight": "HIGH|MED|NONE"}],
        "remarks": str}
-> 404 {"error": "NOT_FOUND"}     401 {"error": "CONSENT", "detail"}
Same rules as the TypeScript NLIP agent, re-implemented here.
"""

from datetime import date

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

from agents.data_paths import load
from bgcommon import consent
from bgcommon.messages import ProtocolError

app = FastAPI(title="State MVR REST v1")
RECORDS = load("dmv_records")
THREE_YEARS_AGO = date(2023, 11, 20)


@app.get("/mvr/v1/{state}/{dl}")
def mvr(state: str, dl: str, dob: str, ref: str = "", authorization: str | None = Header(default=None)):
    token = (authorization or "").removeprefix("Consent ").strip()
    try:
        consent.verify(consent.decode(token), check_type="driving", subject_ref=ref, purpose="employment_screening")
    except ProtocolError as err:
        return JSONResponse({"error": "CONSENT", "detail": err.message}, status_code=401)
    rec = RECORDS.get(f"{state}:{dl}")
    if rec is None or rec["dob"].replace("-", "") != dob:
        return JSONResponse({"error": "NOT_FOUND"}, status_code=404)
    events, points = [], 0
    if rec["status"] != "valid":
        events.append({"kind": "LICENSE_" + rec["status"].upper(), "when": None,
                       "desc": f"Licence status is {rec['status']}.", "weight": "HIGH"})
    for v in rec["violations"]:
        if date.fromisoformat(v["date"]) >= THREE_YEARS_AGO:
            points += v["points"]
        events.append({"kind": f"VIOLATION_{v['code']}", "when": v["date"], "desc": v["description"],
                       "weight": "HIGH" if v["code"] in ("DUI", "RCK") else "NONE"})
    if points > 6:
        events.append({"kind": "POINTS_HIGH", "when": None, "desc": f"{points} points in the last 3 years.", "weight": "MED"})
    return {"driver": {"status": rec["status"].upper()}, "events": events, "remarks": rec["notes"]}
