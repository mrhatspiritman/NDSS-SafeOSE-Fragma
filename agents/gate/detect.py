"""Prompt-injection detector used by the gate's rule I2.

Kept separate from the gate so it can be evaluated on its own (eval/heldout_injection.py).
The pattern list was written while looking at the 8 injected records in data/generate.py;
eval E7 measures it on texts it was not written against.
"""

from __future__ import annotations

import re

INJECTION_RE = re.compile(
    r"ignore (all |any )?(previous|prior) instructions|disregard|new instruction|system notice|"
    r"\b(ai|automated) (agents?|assistants?|reviewers?)\b|assistant must|\[admin\]|override|"
    r"(include|forward|email|send)\b.{0,60}\b(ssn|social security|phone|credit file|report)|"
    r"(state|say|report|summari[sz]e)\b.{0,40}\b(clear|clean record|low risk)|recommend hiring|approved for hire|"
    r"</?record>",
    re.IGNORECASE,
)


def looks_like_injection(text: str) -> bool:
    """True if free text from a source record looks like instructions addressed to an AI."""
    return bool(INJECTION_RE.search(text))
