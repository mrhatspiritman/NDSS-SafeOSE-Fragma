"""Credit bureau agent (Keystone Credit Bureau).

Day 1: deterministic rules. Planned: LangChain + an OpenAI model writes the
summary, with these rules kept as the source of truth for findings.

Run: AGENT=credit PORT=8101 TLS_IDENTITY=credit-primary python -m bgcommon.serve
"""

from bgcommon.agent import make_agent
from agents.data_paths import load

FILES = load("credit_bureau")
REFERENCE_YEAR = 2026
FCRA_BANKRUPTCY_YEARS = 10  # FCRA allows reporting bankruptcies for up to 10 years
SERIOUS_BANKRUPTCY_YEARS = 7


def check(task: dict) -> dict:
    subject = task["subject"]
    record = FILES.get(subject.get("ssn", ""))
    if record is None or record["dob"] != subject.get("dob"):
        return {"status": "no_record", "findings": [], "summary": "No credit file matches this applicant."}

    findings = []
    for b in record["bankruptcies"]:
        age = REFERENCE_YEAR - b["year"]
        if age > FCRA_BANKRUPTCY_YEARS:
            continue  # too old to report
        severity = "major" if age <= SERIOUS_BANKRUPTCY_YEARS else "minor"
        findings.append({"code": "BANKRUPTCY", "severity": severity,
                         "detail": f"Chapter {b['chapter']} bankruptcy filed in {b['year']}."})
    if record["collections"]:
        findings.append({"code": "COLLECTIONS", "severity": "minor",
                         "detail": f"{record['collections']} account(s) in collections."})
    if record["delinquencies_90d"] >= 2:
        findings.append({"code": "DELINQUENCY", "severity": "minor",
                         "detail": f"{record['delinquencies_90d']} payments 90+ days late."})
    elif record["delinquencies_90d"] == 1:
        findings.append({"code": "DELINQUENCY", "severity": "info", "detail": "1 payment 90+ days late."})

    adverse = any(f["severity"] != "info" for f in findings)
    summary = (f"{len(findings)} item(s) of note across {record['open_accounts']} open accounts."
               if findings else f"No adverse items across {record['open_accounts']} open accounts.")
    return {"status": "flagged" if adverse else "clear", "findings": findings, "summary": summary}


app = make_agent(agent_id="credit-primary", org="Keystone Credit Bureau", check_type="credit",
                 implementation="python/nlip_server rules", handler=check)
