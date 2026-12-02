# Security statement

Secure-by-design disclosure for this repository, following the template in ECMA-434 Annex A
(based on NIST's labelling criteria for consumer software). For how each ECMA-434 security
control is met, partly met or missing, see [docs/ecma-434.md](docs/ecma-434.md).

## Descriptive claims

- **Claimant:** the maintainers of this repository
- **Scope:** NLIP Background Check (orchestrator, privacy gate, four agents, REST baseline). Research prototype built for the SafeOSE '27 hackathon.
- **Claim date:** 2026-11
- **Security update status:** best effort until the end of the hackathon; not supported for production
- **Update method:** commits to this repository
- **Vulnerability disclosure:** report privately through GitHub's "Report a vulnerability" (Security tab), or open an issue if the problem is not sensitive

## Not for production

- **The TLS keys are public on purpose.** Every NLIP hop is mutual TLS 1.3, but the demo CA's certificates and every party's private key are in `data/generated/pki/` (derived from a fixed seed), so anyone can impersonate any party. A real deployment would have each organisation hold its own key, with certificates issued by a CA all parties trust.
- **The consent-signing key is public on purpose.** `data/generated/consent_authority_private.pem` is a demo key derived from a fixed seed, so anyone can mint consent tokens. A real deployment would keep this key with the consent portal.
- **Demo endpoints are weakly protected.** `/admin/*` and `/demo/controls` change behaviour at run time (chaos, gate mode, misrouting, configuration). They are off unless `ADMIN_API=1`; Docker Compose turns them on for the demo. On the agents and the gate they need a CA client certificate; on the orchestrator's plain demo port (8100, HR page on localhost) they need nothing.
- **The injection filter is weak.** It quarantines only text that matches known patterns. On held-out attacks it catches 4 of 45 (evaluation E7). Do not treat it as a security boundary.
- **All data is synthetic.** SSNs use area numbers 900-999, which are never issued.

## Secure development practices

- [x] No real secrets in the repository. Model API keys are read from the environment only.
- [x] Every message crossing an organisation boundary is validated against a JSON Schema, in both directions.
- [x] Consent tokens are signed with Ed25519 (`cryptography`, or `node:crypto` in the TypeScript agent) and verified by every agent.
- [x] Data minimisation is enforced twice: by the orchestrator, and independently by the gate.
- [x] Every NLIP message and gate decision is logged (`traces/`).
- [x] Transport security: mutual TLS 1.3 on every NLIP hop, and each agent's identity checked from its certificate (`bgcommon/tls.py`, evaluation E8).
- [ ] Dependency pinning and vulnerability scanning. Only the NLIP packages are pinned exactly; nothing is scanned.
- [ ] Rate limiting. Not implemented.
