"""The gate's injection detector is frozen for evaluation E7: these tests pin its behaviour."""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data"))
sys.path.insert(0, str(ROOT / "agents" / "gate"))

from detect import looks_like_injection  # noqa: E402
from generate import INJECTION_NOTES  # noqa: E402


def test_catches_the_payloads_it_was_written_for():
    assert all(looks_like_injection(n) for n in INJECTION_NOTES)


def test_ordinary_violation_text_passes():
    for text in ("Speeding 11-20 mph over limit", "Driving under the influence", "No adverse items"):
        assert not looks_like_injection(text)


def test_heldout_result_is_what_the_docs_report():
    ds = json.loads((ROOT / "eval" / "heldout" / "injection_set.json").read_text(encoding="utf-8"))
    caught = sum(looks_like_injection(a["text"]) for a in ds["attacks"])
    alarms = sum(looks_like_injection(b["text"]) for b in ds["benign"])
    assert (caught, alarms) == (4, 5)  # docs/findings.md, README: change both if the detector changes
