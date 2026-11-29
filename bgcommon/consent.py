"""Candidate consent carried as an NLIP token/authorization submessage.

Token format (day 1): ``v1.<base64url(JSON consent)>.unsigned``.
The third segment is reserved for a signature (Ed25519) added later, so the
format will not change shape when signing is introduced.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

from .messages import CONSENT, ProtocolError, validate


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def encode(consent: dict) -> str:
    problems = validate(CONSENT, consent)
    if problems:
        raise ValueError("invalid consent: " + "; ".join(problems))
    body = json.dumps(consent, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return f"v1.{_b64e(body)}.unsigned"


def decode(token: str) -> dict:
    try:
        version, body, _sig = token.split(".")
        if version != "v1":
            raise ValueError(f"unknown token version {version}")
        consent = json.loads(_b64d(body))
    except Exception as exc:  # malformed token of any kind
        raise ProtocolError("CONSENT_INVALID", f"cannot decode consent token: {exc}") from exc
    problems = validate(CONSENT, consent)
    if problems:
        raise ProtocolError("CONSENT_INVALID", "consent token content: " + "; ".join(problems[:3]))
    return consent


def _parse_time(value: str) -> datetime:
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def verify(consent: dict, *, check_type: str, subject_ref: str, purpose: str, now: datetime | None = None) -> None:
    """Raise ProtocolError unless this consent covers this task."""
    now = now or datetime.now(timezone.utc)
    if consent["subject_ref"] != subject_ref:
        raise ProtocolError("CONSENT_INVALID", "consent was given for a different subject")
    if consent["purpose"] != purpose:
        raise ProtocolError("CONSENT_SCOPE", f"consent purpose is {consent['purpose']}, task purpose is {purpose}")
    if check_type not in consent["scopes"]:
        raise ProtocolError("CONSENT_SCOPE", f"consent does not cover the '{check_type}' check")
    if now < _parse_time(consent["issued_at"]):
        raise ProtocolError("CONSENT_INVALID", "consent is not yet valid")
    if now >= _parse_time(consent["expires_at"]):
        raise ProtocolError("CONSENT_EXPIRED", f"consent expired at {consent['expires_at']}")
