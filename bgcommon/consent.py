"""Candidate consent carried as an NLIP token/authorization submessage.

Token format: ``v1.<base64url(JSON consent)>.<base64url(Ed25519 signature)>``
The signature covers the ASCII bytes ``"v1." + <body segment>`` and is made by
the consent authority (the employer's consent portal) whose public key every
organisation holds. Any change to the consent (scopes, expiry, subject) after
signing makes the token invalid at every agent.

Set CONSENT_REQUIRE_SIGNATURE=0 to accept unsigned ``v1.<body>.unsigned``
tokens (only used to demonstrate what signing prevents).
"""

from __future__ import annotations

import base64
import json
import os
import pathlib
from datetime import datetime, timezone
from functools import lru_cache

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .messages import CONSENT, ProtocolError, validate

_DATA = pathlib.Path(os.environ.get("DATA_DIR", pathlib.Path(__file__).resolve().parent.parent / "data" / "generated"))
PUBLIC_KEY_FILE = pathlib.Path(os.environ.get("CONSENT_PUBLIC_KEY", _DATA / "consent_authority_public.pem"))


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _require_signature() -> bool:
    return os.environ.get("CONSENT_REQUIRE_SIGNATURE", "1") != "0"


@lru_cache(maxsize=1)
def _public_key() -> Ed25519PublicKey:
    return serialization.load_pem_public_key(PUBLIC_KEY_FILE.read_bytes())


def sign(consent: dict, private_key: Ed25519PrivateKey) -> str:
    problems = validate(CONSENT, consent)
    if problems:
        raise ValueError("invalid consent: " + "; ".join(problems))
    body = _b64e(json.dumps(consent, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = private_key.sign(f"v1.{body}".encode("ascii"))
    return f"v1.{body}.{_b64e(signature)}"


def encode_unsigned(consent: dict) -> str:
    body = _b64e(json.dumps(consent, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"v1.{body}.unsigned"


def decode(token: str) -> dict:
    try:
        version, body, sig = token.split(".")
        if version != "v1":
            raise ValueError(f"unknown token version {version}")
        consent = json.loads(_b64d(body))
    except Exception as exc:  # malformed token of any kind
        raise ProtocolError("CONSENT_INVALID", f"cannot decode consent token: {exc}") from exc

    if sig == "unsigned":
        if _require_signature():
            raise ProtocolError("CONSENT_INVALID", "consent token is not signed")
    else:
        try:
            _public_key().verify(_b64d(sig), f"v1.{body}".encode("ascii"))
        except (InvalidSignature, ValueError) as exc:
            raise ProtocolError("CONSENT_INVALID", "consent signature does not verify") from exc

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
