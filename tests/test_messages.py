"""Unit tests for message building, schema validation, consent tokens and the agents' rules."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from bgcommon import consent
from bgcommon.messages import (RESULT, TASK, ProtocolError, error_message, parse_error, parse_structured,
                               structured, validate)
from agents.data_paths import load

CANDIDATES = load("employer_candidates")
SCENARIOS = load("scenarios")


def make_task(check_type="credit", candidate_id="CAND-0001", fields=None):
    from agents.orchestrator.app import build_task
    task = build_task("CASE-test1", check_type, CANDIDATES[candidate_id])
    if fields is not None:
        task["subject"] = fields
    return task


def test_task_roundtrip_and_validation():
    task = make_task()
    msg = structured(TASK, task, auth=consent.encode(CANDIDATES["CAND-0001"]["consent"]), conversation="CASE-test1")
    assert parse_structured(msg, TASK) == task
    assert msg.extract_conversation_token() == "CASE-test1"


def test_policy_minimises_fields():
    assert set(make_task("driving")["subject"]) == {"full_name", "dob", "license_number", "license_state"}
    assert "ssn" not in make_task("identity")["subject"]
    for check in ("credit", "driving", "identity"):
        assert not {"email", "phone"} & set(make_task(check)["subject"])


def test_schema_rejects_unknown_fields():
    task = make_task()
    task["subject"]["favourite_colour"] = "blue"
    assert validate(TASK, task)
    with pytest.raises(ProtocolError) as e:
        parse_structured(structured(TASK, task), TASK)
    assert e.value.code == "SCHEMA_INVALID"


def test_error_message_roundtrip():
    err = ProtocolError("CONSENT_SCOPE", "nope", retryable=False, task_id="TASK-1")
    back = parse_error(error_message(err))
    assert (back.code, back.retryable, back.task_id) == ("CONSENT_SCOPE", False, "TASK-1")


def test_consent_rules():
    c = CANDIDATES["CAND-0001"]["consent"]
    decoded = consent.decode(consent.encode(c))
    consent.verify(decoded, check_type="credit", subject_ref="CAND-0001", purpose="employment_screening")
    with pytest.raises(ProtocolError, match="CONSENT_INVALID"):
        consent.verify(decoded, check_type="credit", subject_ref="CAND-0002", purpose="employment_screening")
    with pytest.raises(ProtocolError, match="CONSENT_EXPIRED"):
        consent.verify(decoded, check_type="credit", subject_ref="CAND-0001", purpose="employment_screening",
                       now=datetime(2030, 1, 1, tzinfo=timezone.utc))
    with pytest.raises(ProtocolError, match="CONSENT_INVALID"):
        consent.decode("garbage")


@pytest.mark.parametrize("module,check_type,tag,expected", [
    ("agents.credit.app", "credit", "recent_bankruptcy", "flagged"),
    ("agents.credit.app", "credit", "no_credit_file", "no_record"),
    ("agents.identity.app", "identity", "identity_mismatch_dob", "flagged"),
    ("agents.identity.app", "identity", "identity_mismatch_address", "flagged"),
])
def test_python_agents_over_nlip(module, check_type, tag, expected):
    import importlib
    app = importlib.import_module(module).app
    cid = SCENARIOS[tag][0]
    msg = structured(TASK, make_task(check_type, cid), auth=consent.encode(CANDIDATES[cid]["consent"]),
                     conversation="CASE-test1")
    with TestClient(app) as client:
        reply = client.post("/nlip/", json=msg.to_dict()).json()
    assert reply["subformat"] == RESULT, reply
    assert reply["content"]["status"] == expected
    assert not validate(RESULT, reply["content"])
    assert any(s["subformat"] == "conversation" and s["content"] == "CASE-test1" for s in reply["submessages"])


def test_agent_refuses_without_consent():
    from agents.credit.app import app
    msg = structured(TASK, make_task("credit"))
    with TestClient(app) as client:
        reply = client.post("/nlip/", json=msg.to_dict()).json()
    assert reply["format"] == "error" and reply["content"]["code"] == "CONSENT_MISSING"
