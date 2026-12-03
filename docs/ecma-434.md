# Mapping to ECMA-434 (NLIP security profiles)

ECMA-434, 1st edition (December 2025), defines three *agent security profiles*. Each is a
checklist of *security countermeasures and objectives* (SCOs):

- **Profile 1** is mandatory for any NLIP implementation that goes to production.
- **Profile 2** is recommended for enterprise deployments.
- **Profile 3** is recommended for service providers.

Partial conformance with Profile 2 means all of Profile 1 plus at least one Profile 2 SCO.
Partial conformance with Profile 3 adds at least one Profile 3 SCO. The standard says *what*
each SCO must achieve and leaves *how* to implementers. Proofs of concept are exempt from the
profiles (clause 6), but this repository is meant to show what an implementation would look
like, so we map it against all three anyway.

The clause numbers below are ECMA-434's. The descriptions of what each clause asks for are our
paraphrases, not the standard's wording. Rule ids (O1-O4, I1-I3, T1) refer to the privacy gate,
`agents/gate/app.py`.

## Status by SCO

| Clause | SCO (paraphrased) | Status | Where in this system | Evidence |
|---|---|---|---|---|
| 7.1.1 | TLS with message integrity between clients and agents, and between agents | Met | Every NLIP hop is TLS 1.3 against a demo CA (`data/make_pki.py`, `bgcommon/tls.py`): HR client → orchestrator (port 8443) → gate → each agent, in Python and in TypeScript. Plain HTTP is refused on every agent, and the orchestrator refuses NLIP on its plain demo port (8100) | E8: 6/6 services refuse plain HTTP and clients without a CA certificate |
| 7.1.2 | Clients authenticate the agents they talk to (for example, by certificate) | Met | Each certificate names its agent id (`urn:nlip-agent:<id>`). Every client checks that the certificate that answers names the agent the registry says it called; the gate's rule T1 does this for every outside agent | E8: another agent's valid certificate at the DMV's address passes TLS and hostname checks but is refused by the id check; demo control "DMV address: Hijacked" |
| 7.1.3 | Ethical-by-design principles plus a public ethics statement | Met (statement) | [`ETHICS.md`](../ETHICS.md) | - |
| 7.2.1 | Agents authenticate their clients (for example, OAuth) | Met (by certificate) | Mutual TLS: every agent requires a client certificate from the CA, and separately verifies the applicant's signed consent. Agents do not yet restrict *which* certified client may call them | E8: client certificates from another CA are refused; E1 consent probes |
| 7.2.2 | Clients are authorised before privacy-sensitive actions or data access | Met | Consent scopes, purpose and expiry are checked twice: by the gate (O2) and by each agent, before any record is read | E1; CAND-0005 and CAND-0006 in the demo |
| 7.2.3 | Agents do not misuse their privileges on behalf of low-privileged clients (confused deputy) | Partly | Each task is bound to one check type and one consent scope. The gate rejects tasks sent to the wrong kind of agent (O1). Agents return only their own check's result | E1 probe "wrong check type" (agent side) |
| 7.2.4 | Behaviour traceable across multi-agent chains, auditable, cost-aware | Partly | `token/conversation` carries one case id end to end. Every message is logged per agent in `traces/`. The gate attaches its decisions to every reply (`bgcheck.gate-audit/v1`). **No cost accounting** | E3 is computed from these traces |
| 7.2.5 | Throttling against flooding and denial of service | **Not met** | No rate limits anywhere | - |
| 7.2.6 | Regulatory compliance when collecting and sharing personal data | Partly (technical measures only) | Per-check field allow-list (`config/policy.json`) enforced by the orchestrator and again by the gate (O3). Personal data masked in free text (O4, I3). Purpose-bound, expiring consent. No legal review | E3: over-shared fields 900 → 0 |
| 7.2.7 | Secure-by-design disclosure | Met (statement) | [`SECURITY.md`](../SECURITY.md), following the standard's Annex A template | - |
| 7.3.1 | Detect or filter malicious content before it reaches a model prompt, including indirect injection from other agents | Partly | Gate rule I2 quarantines free text that looks like instructions. The orchestrator prompt marks `remarks` as untrusted | E4: on 3 models, up to 11/16 summaries affected without the gate, 0/16 with it, on the 8 known payloads. **E7: only 4/45 held-out attacks detected** |
| 7.3.2 | Limit, monitor and validate agent behaviour at run time | Met | Every task and reply is validated against JSON Schema at the gate (O1, I1). Bounded retries and timeouts. Gate modes enforce / monitor / off | E1, E2 (malformed results caught and recovered) |
| 7.3.3 | Check outputs to clients for leaked secrets or internal information | Partly | Replies are masked for SSN, email and phone (I3), and the report carries no raw records. `nlip_server` returns exception text in HTTP 400 bodies (see `docs/findings.md`), which is internal information | E4: no run leaked applicant identifiers |

## What this means for conformance

- **Profile 1: conformant** (7.1.1, 7.1.2, 7.1.3), as of commit "Mutual TLS and agent
  authentication". Before it, every hop was plain HTTP and nothing stopped a party inside the
  network from impersonating the DMV.
- **Profile 2: partially conformant.** All of Profile 1 plus 7.2.1, 7.2.2 and 7.2.7 met;
  7.2.3, 7.2.4 and 7.2.6 in part; 7.2.5 (throttling) missing.
- **Profile 3: partially conformant.** Adds 7.3.2 met; 7.3.1 and 7.3.3 in part.

Caveats that a production deployment would have to fix:

- The CA and every private key are published in this repository (demo only), so anyone with the
  repository can mint a certificate for any agent. A real deployment would have each
  organisation hold its own key, with certificates issued by a CA all parties trust.
- The HR demo page and the `/admin/*` and `/demo/controls` endpoints on the orchestrator's plain
  port (8100) are unauthenticated; they exist only for the demo (`ADMIN_API=1`).
- The orchestrator authenticates the gate, and the gate authenticates the agent. The orchestrator
  cannot verify the end agent itself; it relies on the gate's audit submessage, which is not signed.

## Observations on the standard

1. **SCOs are objectives, not tests.** Clause 7.3.1 asks for countermeasures that "detect or
   filter" injected content, but sets no bar for how well they must work. Our gate meets the
   wording of 7.3.1 and still misses 41 of 45 held-out attacks (E7). A profile without a test
   procedure can be met on paper by a weak filter.
2. **Intermediaries are not addressed.** The SCOs are written for an agent and its client. A
   gateway that rewrites messages between organisations (our gate) has no defined place. Our
   answer to 7.1.2 is a chain: the orchestrator authenticates the gate, and the gate
   authenticates the agent. The orchestrator then has to trust the gate's word about who
   answered. NLIP has no way for the end agent to sign its reply so that the originator can check
   it through an intermediary.
3. **Consent is not client authentication.** 7.2.1 and 7.2.2 assume the client is the party
   being authorised. In delegated work the authority comes from a third party (the applicant).
   ECMA-430 reserves `token/authorization` but neither standard says what it carries. This is
   the same gap as item 4 in `docs/findings.md`.
4. **Untrusted content needs a label, not only a filter.** 7.3.1 names other agents as a
   source of untrusted content, but ECMA-430 has no way to mark a submessage as untrusted. Each
   receiver therefore has to detect injected text on its own, which E7 shows is unreliable.
5. **Data minimisation is left to regulation.** 7.2.6 points to regulations such as GDPR but
   asks nothing of the protocol. A field-level "purpose" or "allowed recipients" annotation would
   let a gateway enforce minimisation without application-specific policy files.
6. **Agent identity is not defined.** 7.1.2 asks clients to authenticate agents "for example by
   certificate", but neither ECMA-430 nor ECMA-434 says what identity a certificate should prove.
   A hostname identifies a server, not an agent: when agents share a name (one domain, a
   gateway, a shared host; here every certificate also names `localhost`), E8 shows a real,
   CA-issued certificate for a *different* agent passing TLS and hostname verification at the
   DMV's address. We put the agent id in a URI
   subject-alternative name (`urn:nlip-agent:<id>`) and check it against the registry, an
   invented convention that other implementations would not know.
