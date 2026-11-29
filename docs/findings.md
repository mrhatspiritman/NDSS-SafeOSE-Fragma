# Findings log

Running notes for the report's evaluation section and its "what remains hard to
standardise" discussion. Add to this as you build; date each entry.

## Gaps in the standard (ECMA-430 / NLIP)

- **2026-11-23 · No discovery or capability description.** Nothing in NLIP says
  how a client finds an agent or learns what it can do. We had to hard-code a
  registry (`config/agents.json`) mapping check types to URLs.
- **2026-11-23 · No error codes or retry semantics.** NLIP defines an `error`
  format but not what goes in it. We defined `bgcheck.error/v1` with a code list
  and a `retryable` flag. The orchestrator's recovery logic depends entirely on
  that flag, so any two organisations would have to agree on it separately.
- **2026-11-23 · Payload meaning lives outside the standard.** The
  `structured` format plus a `subformat` string (`bgcheck.task/v1`) is enough to
  route a message, but the schema behind that string has to be shared out of
  band. There is no schema registry or negotiation step.
- **2026-11-23 · Consent and purpose have no standard shape.** NLIP reserves an
  `authorization` token, but not what it contains. Our consent token (purpose,
  scopes, expiry, subject) is application-specific.

## Issues found in the reference implementation (nlip_sdk / nlip_server 0.1.3)

Worth reporting upstream; each one is a concrete contribution.

- `NLIP_Factory.create_error_code` and `NLIP_Message.add_error_code` are each
  defined twice; the second definition wins, so the `code` variant can never be
  produced.
- `NLIP_Message.add_token` calls `self.add_submessage(self, submsg)` (extra
  argument), so adding a non-reserved token raises `TypeError`.
- `find_labeled_submessage` iterates `self.submessages` without a `None` check.
- `nlip_server` turns any exception into HTTP 400 with a plain-text detail,
  not an NLIP error message, so a client has to handle two error channels.
- `nlip_client` is not published on PyPI (`nlip-sdk` and `nlip-server` are);
  we use a 15-line equivalent in `bgcommon/client.py`.

## Interoperability evidence so far

- **2026-11-23** The TypeScript driving agent (no SDK, written from the message
  format alone) interoperates with the Python orchestrator built on
  `nlip_server`: 8/8 end-to-end scenarios pass, including consent refusals
  returned as `error` messages and conversation-token echo.
- **2026-11-23** With 50% injected failures at the credit agent and two
  attempts per agent, 13/20 cases recovered by retrying (no fallback agent yet).
