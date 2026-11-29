"""Building, parsing and validating the application's NLIP messages.

Every application payload travels as an NLIP message whose `format` is
`structured` (or `error`) and whose `subformat` names one of our JSON Schemas,
e.g. `bgcheck.task/v1`. That subformat is the only thing a receiver needs to
know to interpret the content, whatever language or framework produced it.
"""

from __future__ import annotations

import json
import pathlib
from functools import lru_cache

from jsonschema import Draft202012Validator
from nlip_sdk.nlip import AllowedFormats, NLIP_Message
from referencing import Registry, Resource

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCHEMA_DIR = ROOT / "schemas"

REQUEST = "bgcheck.request/v1"
TASK = "bgcheck.task/v1"
RESULT = "bgcheck.result/v1"
REPORT = "bgcheck.report/v1"
ERROR = "bgcheck.error/v1"
CONSENT = "bgcheck.consent/v1"

_SCHEMA_FILES = {
    REQUEST: "request.v1.json",
    TASK: "task.v1.json",
    RESULT: "result.v1.json",
    REPORT: "report.v1.json",
    ERROR: "error.v1.json",
    CONSENT: "consent.v1.json",
}


@lru_cache(maxsize=1)
def _registry() -> Registry:
    resources = []
    for name in _SCHEMA_FILES.values():
        schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources)


@lru_cache(maxsize=None)
def _validator(kind: str) -> Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / _SCHEMA_FILES[kind]).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=_registry())


def validate(kind: str, content: object) -> list[str]:
    """Return a list of human-readable schema problems (empty if valid)."""
    problems = []
    for err in _validator(kind).iter_errors(content):
        where = "/".join(str(p) for p in err.absolute_path) or "<root>"
        problems.append(f"{where}: {err.message}")
    return problems


class ProtocolError(Exception):
    """A failure that is reported to the other side as a bgcheck.error/v1."""

    def __init__(self, code: str, message: str, *, retryable: bool = False, task_id: str | None = None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.retryable = retryable
        self.task_id = task_id

    def to_content(self) -> dict:
        return {"task_id": self.task_id, "code": self.code, "message": self.message, "retryable": self.retryable}

    @classmethod
    def from_content(cls, content: dict) -> "ProtocolError":
        return cls(content["code"], content["message"], retryable=content["retryable"], task_id=content.get("task_id"))


def _same(a: str | None, b: str) -> bool:
    return a is not None and a.lower() == b.lower()


def structured(kind: str, content: dict, *, auth: str | None = None, conversation: str | None = None) -> NLIP_Message:
    msg = NLIP_Message(format=AllowedFormats.structured, subformat=kind, content=content)
    if auth:
        msg.add_authentication_token(auth)
    if conversation:
        msg.add_conversation_token(conversation)
    return msg


def error_message(err: ProtocolError, *, conversation: str | None = None) -> NLIP_Message:
    # NLIP_Factory.create_error_code is defined twice in nlip_sdk 0.1.3 and the
    # second definition always emits subformat "text", so we build it directly.
    msg = NLIP_Message(format=AllowedFormats.error, subformat=ERROR, content=err.to_content())
    if conversation:
        msg.add_conversation_token(conversation)
    return msg


def is_error(msg: NLIP_Message) -> bool:
    return _same(msg.format, AllowedFormats.error)


def parse_error(msg: NLIP_Message) -> ProtocolError:
    """Turn an NLIP error message (ours or anyone's) into a ProtocolError."""
    content = msg.content
    if _same(msg.subformat, ERROR) and isinstance(content, dict) and not validate(ERROR, content):
        return ProtocolError.from_content(content)
    # A foreign error format: keep the text, assume it is not safe to retry.
    return ProtocolError("INTERNAL", f"unrecognised error ({msg.subformat}): {content}", retryable=False)


def parse_structured(msg: NLIP_Message, kind: str) -> dict:
    """Extract and validate the content of a structured message of `kind`."""
    if not _same(msg.format, AllowedFormats.structured) or not _same(msg.subformat, kind):
        raise ProtocolError("BAD_REQUEST", f"expected structured/{kind}, got {msg.format}/{msg.subformat}")
    if not isinstance(msg.content, dict):
        raise ProtocolError("SCHEMA_INVALID", f"{kind} content must be a JSON object")
    problems = validate(kind, msg.content)
    if problems:
        raise ProtocolError("SCHEMA_INVALID", f"{kind}: " + "; ".join(problems[:5]),
                            task_id=msg.content.get("task_id"))
    return msg.content
