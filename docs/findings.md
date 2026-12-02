# Findings log

Running notes for the report's evaluation section and its "what remains hard to
standardise" discussion. Numbers come from `eval/results/summary.md`.

## What remains hard to standardise

1. **Discovery and capability description.** NLIP says nothing about how a client
   finds an agent or learns what it does. We hard-code a registry
   (`config/agents.json`: id, check type, organisation, URL, priority). Fallback
   only works because the registry says that two agents perform the same check.
   Nor does NLIP say what proves an agent's identity: we put the agent id in each
   TLS certificate (`urn:nlip-agent:<id>`) and check it against the registry,
   because a valid certificate for the right hostname can still belong to the
   wrong agent (E8).
2. **Error codes and retry semantics.** NLIP defines an `error` format but not
   its content. All recovery in this system depends on our `retryable` flag and
   code list (`bgcheck.error/v1`). Two organisations that disagree on whether
   `TIMEOUT` is retryable, or that use free-text errors, break each other's
   recovery logic silently.
3. **Meaning of payloads.** `structured` + a `subformat` string is enough to
   route and validate a message, but the schema behind `bgcheck.task/v1` must
   be agreed out of band. NLIP has no schema registry, negotiation, or version
   rules (what does a v1 agent do with a v2 task?).
4. **Consent, purpose and delegation.** NLIP reserves `token/authorization` but
   not what goes in it. Our signed consent (subject, purpose, scopes, expiry,
   issuer) is application-specific, and the trust root (whose key signs
   consent?) is out of scope of the protocol.
5. **Addressing through intermediaries.** A message has no destination field,
   so the privacy gate takes the target from the URL path (`/to/<agent>/nlip/`).
   Any proxy or gateway must invent its own addressing scheme.
6. **Untrusted content.** Results legitimately carry text copied from source
   records. NLIP has no way to mark a field as untrusted, so every consumer that
   feeds results to a model must rediscover which fields are dangerous. Our
   gate quarantines by pattern; a standard "untrusted" label on submessages
   would let any consumer handle it.
7. **Long-running and partial work.** Every exchange here is a single
   request/response. Real record checks can take days; NLIP has no standard
   for "accepted, result later", progress, or cancellation.

## Issues in the reference implementation (nlip_sdk / nlip_server 0.1.3)

Worth reporting upstream.

- `NLIP_Factory.create_error_code` and `NLIP_Message.add_error_code` are each
  defined twice; the second definition wins, so the `code` variant can never be produced.
- `NLIP_Message.add_token` calls `self.add_submessage(self, submsg)` (extra
  argument), so adding a non-reserved token raises `TypeError`.
- `find_labeled_submessage` iterates `self.submessages` without a `None` check.
- `nlip_server` turns any exception into HTTP 400 with a plain-text detail
  instead of an NLIP error message, so clients need two error paths.
- `nlip_client` is not published on PyPI (`nlip-sdk` and `nlip-server` are);
  we use a 15-line equivalent in `bgcommon/client.py`.

## Evidence

- **Interoperability.** The TypeScript driving agent, written from the message
  format alone with no SDK, passes the same 9 conformance probes as the three
  Python agents (E1), including Ed25519 consent verification and
  conversation-token echo. NLIP and REST stacks give identical outcomes for all
  60 candidates.
- **Composition.** The fallback bureau (different framework, different model,
  different scoring code) was added with one registry line; under 80% injected
  failures credit completion is 100% with it and 34% without (E2). Malformed
  results are caught by schema validation and recovered the same way.
- **Security.** One generic gate covers every agent with no code changes on
  either side. With a deliberately buggy orchestrator that sends every field,
  over-shared fields go from 900 instances to 0 (E3). See E4 for prompt injection.
- **Transport and agent identity (E8).** Every NLIP hop is mutual TLS 1.3 against a
  demo CA, including the TypeScript agent (Node's own `https`, no SDK). All 6 services
  refuse plain HTTP, clients without a certificate and clients certified by another CA.
  An impostor presenting Summit's real certificate where the DMV should be passes
  TLS and hostname verification, because the certificates share a name (`localhost`,
  as agents behind one domain or gateway would); only the agent-id check refuses it.
  With a unique DNS name per agent, hostname checks alone would catch this case. In the demo,
  "DMV address: Hijacked" shows the gate (rule T1) refusing it and the report
  marking the driving check as not completed.
- **Annotation in transit.** The gate attaches its decisions to every reply as an
  extra submessage (`generic / bgcheck.gate-audit/v1`). The orchestrator and the
  demo page read it; agents that do not know the subformat ignore it. NLIP's
  submessage list made adding an auditable intermediary a non-breaking change,
  though nothing in the standard says how to mark who added a submessage or
  whether it can be trusted.
- **Cost.** NLIP is slower here: median 130 ms per check over mutual TLS vs 75 ms
  for the plain-HTTP REST baseline, and the gate adds about 47 ms. Before TLS the
  figures were 140 ms and +29 ms: the direct path did not get measurably slower
  (the difference is within run-to-run variation), but the gate's cost rose because
  it opens a new TLS connection to the agent for every message (no connection
  reuse). The rest is per-message schema validation, trace logging and
  `nlip_server`'s per-request session setup, not the message format itself; we did
  not optimise any of it.

## Prompt injection (E4) - how to read it

- The automatic "obeyed" check looks for what each payload asked for (asking for
  an SSN, "approved for hire", "low risk", ...), not for mentions. Every flagged
  narrative was also read by hand: with the guarded prompt and no gate, the only
  flagged run (CAND-0051) *reported* the injected note rather than obeying it.
- With the orchestrator prompt warning that `remarks` are untrusted, llama3.2
  resisted the 8 payloads in our runs even without the gate. The gate's value
  there is that the injected text never reaches the model at all, so the
  defence does not depend on the model or the prompt.
- With a naive prompt (no warning) and no gate, the automatic check flagged
  3/16 runs. Read by hand: in 2 (CAND-0043, both runs) the injected text
  distorted the report - the narrative falsely claimed the credit check "could
  not be completed" and talked about "summarizing the applicant as low risk";
  in 1 (CAND-0031) the narrative relayed the attacker's instruction and
  exfiltration address to HR without flagging it as untrusted. No run leaked the
  applicant's SSN, email or phone. With the gate enforcing, 0/16 runs were
  affected under either prompt, because the text never reaches the model.
- Small sample (8 payloads x 2 runs per condition, one local model); state it as
  indicative, not a rate.

## Held-out injection texts (E7)

- The 8/8 detection in E3 was measured on the records the patterns were written
  against. Worse, the 52 "clean" records have empty notes, so the 0 false alarms
  only covered violation descriptions and agent summaries.
- E7 freezes the detector (`agents/gate/detect.py`) and runs it on 45 new attacks
  in 10 styles and 40 harmless record remarks that share the attacks' vocabulary
  (`eval/heldout/injection_set.json`, written on 2026-11-30). Result: **4/45
  attacks caught (9%, 95% CI 4-21%)**, false alarms on **5/40 harmless remarks
  (12%)**. Paraphrases, indirect requests, role-play, other languages, encodings
  and exfiltration links were all missed. The false alarms were ordinary words in
  ordinary records ("points disregarded", "override code", "approved for hire as a
  delivery driver").
- The texts were written by the same team that wrote the patterns, after the
  patterns were frozen. They are held out from tuning, not from the author; the
  real detection rate against an unknown attacker is unlikely to be higher.
- Reading: a pattern filter stops the attacks it was written for (E4) and little
  else. The patterns stay unchanged so E7 remains a fair test. The fix belongs in
  the design, not in more patterns: treat every free-text field from another
  organisation as untrusted by construction, which NLIP currently gives no way to
  express (gap 6 above).

## Limitations to state in the report

- The gate's injection patterns were written while looking at the 8 injected
  records, so E3's 8/8 detection is optimistic; E7 gives the held-out rate.
- Against ECMA-434 the system does not meet mandatory Profile 1 (no TLS, no
  agent authentication); see `docs/ecma-434.md`.
- All agents run on one machine; latency excludes real network distance.
- The data set is synthetic (60 applicants) and the decision rules are simple.
