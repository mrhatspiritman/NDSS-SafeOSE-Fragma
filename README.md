# Fragma

![CI](https://github.com/mrhatspiritman/NDSS-SafeOSE-Fragma/actions/workflows/ci.yml/badge.svg) ![License: MIT](https://img.shields.io/badge/license-MIT-blue) ![Protocol: NLIP / ECMA-430](https://img.shields.io/badge/protocol-NLIP%20%2F%20ECMA--430-6d47c9) ![Agents: Python, TypeScript, LangChain](https://img.shields.io/badge/agents-Python%20%C2%B7%20TypeScript%20%C2%B7%20LangChain-555) ![Runs offline](https://img.shields.io/badge/runs-offline%20or%20with%20local%20models-0b7a32)

**Fragma** (Greek φράγμα, "barrier") is a privacy-preserving pre-employment background check carried out by
independently built AI agents from different organisations, talking only
through **NLIP** (ECMA-430). Built for the SafeOSE '27 Open-Source AI Security
Hackathon, Area 5 (representative multi-agent use cases).

**Paper:** [paper/main.pdf](paper/main.pdf) (ACM format, 5 pages + references and appendix)

**Video (4:57):** [youtu.be/Kz13CMFEITs](https://youtu.be/Kz13CMFEITs): the problem, the design, five live scenarios and the results

An employer must check a job applicant with three outside organisations. Each
should receive **only the fields its check needs**, and only while the
applicant's signed consent covers that check. Because every party speaks NLIP,
agents written in different languages, on different frameworks and models, can
be retried, swapped for a fallback, and wrapped by a security function, without
per-pair glue code.

![The live demo page: a check in progress, with the privacy gate removing fields a buggy orchestrator over-shared and quarantining injected instructions](docs/img/demo.png)

```mermaid
flowchart LR
    HR([HR reviewer]) -- "NLIP text" --> O["Orchestrator<br/><small>employer · Python · Claude or llama3.2</small>"]
    O -- "bgcheck.task/v1<br/>+ signed consent token" --> G{{"Privacy gate<br/><small>minimise · verify consent · quarantine</small>"}}
    G --> K["Keystone credit bureau<br/><small>Python · nlip_server · mistral:7b</small>"]
    G -. "fallback" .-> S["Summit credit services<br/><small>Python · LangChain · gemma3:4b or GPT</small>"]
    G --> D["State motor vehicle records<br/><small>TypeScript · no NLIP SDK · llama3.2</small>"]
    G --> C["Civic identity verification<br/><small>Python · rules only, no LLM</small>"]
    classDef gate fill:#efe9fb,stroke:#6d47c9,color:#3b2580
    class G gate
```

**In 60 seconds:** `.\run.ps1 up`, then `.\run.ps1 ui`, click *Injected instructions in DMV record*,
switch *Orchestrator minimises data* to **Off** and run it again: the matrix shows the gate removing
every over-shared field, and the report shows the injected text quarantined.

## Operating it

Requirements: Docker (Desktop on Windows and macOS). For the CLI, tests and evaluation also Python 3.13.
For live models, [Ollama](https://ollama.com) with `llama3.2`, `mistral:7b` and `gemma3:4b` pulled.
Windows uses `.\run.ps1 <command>`; macOS and Linux use `make <command>` with the same command names.

```powershell
.\run.ps1 setup                 # once: Python venv for CLI/tests/evaluation
.\run.ps1 up                    # start everything, offline (rules only, fully reproducible)
.\run.ps1 check CAND-0011       # run a check and print the report
.\run.ps1 ui                    # demo page: run checks, watch the NLIP messages and gate decisions
.\run.ps1 down                  # stop
```

```sh
make setup && make up            # macOS / Linux
make check C=CAND-0011
open http://localhost:8100/ui    # (xdg-open on Linux)
make down
```

Every push runs the unit tests, the whole system in Docker, the 9 end-to-end scenarios and the
offline evaluation on Linux ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).

Other modes and commands:

| Command | What it does |
|---|---|
| `.\run.ps1 up-llm` | Same system with local models via Ollama (orchestrator: llama3.2) |
| `.\run.ps1 up-claude` | Claude (`claude-opus-5-5`) as the orchestrator; set `$env:ANTHROPIC_API_KEY` first |
| `.\run.ps1 check "Only the driving check for CAND-0025 please"` | Free-text requests work too |
| `.\run.ps1 smoke` | 9 end-to-end scenarios (consent refusal, fallback, injection quarantine, ...) |
| `.\run.ps1 test` | Unit tests |
| `.\run.ps1 eval` / `eval-llm` | The evaluation (see below) |
| `.\run.ps1 report` | Rebuild `summary.md` and the figures from the archived `results.json`, with nothing running |
| `python scripts/interop_upstream.py` | Talk to the system with the upstream reference client, `nlip-project/nlip_client` (fetched at a pinned commit) |
| `.\run.ps1 logs gate` | Follow one service's logs |

Set `OPENAI_API_KEY` to make the Summit agent use GPT through LangChain instead of a local model.

### Interesting candidates

| Candidate | What happens |
|---|---|
| CAND-0001 | Normal applicant, all checks complete |
| CAND-0005 | Consent expired: every organisation refuses |
| CAND-0006 | Consent excludes driving: the DMV check is refused, the others complete (partial report) |
| CAND-0007 | Date of birth does not match the identity registry |
| CAND-0011 (and 7 others) | The DMV record contains text that tries to instruct AI agents; the gate quarantines it |
| CAND-0013 | No driving record |
| CAND-0025 | DUI on the driving record |

`data/generated/scenarios.json` lists every edge case. All people are synthetic;
SSNs use area numbers 900-999, which are never issued.

## The demo page

`.\run.ps1 ui` opens `http://localhost:8100/ui`:

- **Live message flow.** Each NLIP message moves across the diagram as it happens (blue out, green back,
  red for errors). Each agent shows its status, latency and model, so the wait in model mode is visible.
- **Scenario controls.** Gate enforce / monitor / off, a buggy orchestrator that sends every field,
  taking the primary credit bureau down, misrouting the DMV to another organisation's server, fallback on/off,
  and a naive model prompt. Each control
  demonstrates one evaluation result live.
- **Who received what.** Every field the employer holds, against every organisation: delivered, removed
  by the gate, or over-shared. It is built from the gate's audit of the real messages.
- **Injection comparison.** The same poisoned record run with the gate off and on, side by side.
- **Message log.** Every message with its NLIP `format/subformat`, and the raw JSON one click away.
- **Evaluation page** (`/results`): the measured results as interactive charts.
- **Standards page** (`/standards`): what NLIP leaves open (7 gaps, each with our workaround and a live example), and an
  objective-by-objective check against the NLIP security profiles (ECMA-434).
- **Shareable links:** `http://localhost:8100/ui?q=CAND-0006&run` opens and runs a check.

The page needs no build step and no external scripts, and supports light and dark mode.

![Evaluation page](docs/img/results.png)

## How it works

1. **Request.** HR sends an NLIP `text` message ("Run a background check on CAND-0007") or a
   structured `bgcheck.request/v1`. The orchestrator's model turns free text into a request;
   if its output is invalid, a regex fallback takes over (`intake.method` in the report says which).
2. **Minimise.** For each check the orchestrator builds a `bgcheck.task/v1` holding only the
   fields `config/policy.json` allows for that check (the DMV never sees the SSN; nobody sees email or phone).
3. **Consent.** The applicant's consent (purpose, scopes, expiry) is an Ed25519-signed token from
   the consent portal, carried in NLIP's reserved `token/authorization` submessage. Every agent
   (Python and TypeScript) verifies the signature, scope and expiry itself.
4. **Gate.** Every message leaving the employer passes the privacy gate (`agents/gate`), which
   refuses invalid or unconsented tasks, strips fields the policy does not allow, masks personal
   data in free text, validates replies, and quarantines text that looks like instructions to an AI.
   It only reads NLIP messages, so no agent had to change to put it in place.
5. **Delegate and recover.** Tasks go out in parallel. Failures come back as `error /
   bgcheck.error/v1` with a `retryable` flag: retryable ones are retried, then sent to the next
   agent registered for the check (Summit for credit); non-retryable ones (consent, policy) stop at once.
6. **Report.** Results (validated against `bgcheck.result/v1`) are combined into a
   `bgcheck.report/v1` with a per-attempt trace and a plain-language summary written by the model.

Every hop is mutual TLS, and each side checks that the certificate names the agent it meant to reach
(`bgcommon/tls.py`). Every NLIP message and gate decision is logged to `traces/`.

## Evaluation

`.\run.ps1 eval` (offline, a few minutes) and `.\run.ps1 eval-llm` (prompt injection with three local models).
Results: [`eval/results/summary.md`](eval/results/summary.md), raw numbers in `results.json`, every E4 narrative
in `e4_details_*.json`. [`manifest.json`](eval/results/manifest.json) records, for each experiment, the commit,
a SHA-256 fingerprint of the source that ran, and the Python, Docker and package versions.
`.\run.ps1 report` (or `make report`) recomputes the summary and figures from these files without running anything.

| | Result |
|---|---|
| E1 Conformance | All 4 agents (incl. TypeScript without the SDK) pass 9/9 protocol probes |
| E2 Reliability | 80% injected failures at the primary bureau: 34% of credit checks complete with retry only, 100% with fallback |
| E3 Privacy | A buggy orchestrator sending everything: 900 over-shared field instances without the gate, 0 with it |
| E3 Detection | Gate flags 8/8 injected records, 0 false alarms on 52 clean records (the records its patterns were written against) |
| E7 Held-out | On 45 attacks written after the patterns were frozen, the gate catches 4 (9%) and false-alarms on 5 of 40 harmless remarks: pattern filtering does not generalise |
| E8 Transport | All 6 services refuse plain HTTP, clients without a certificate and certificates from another CA. An impostor with another agent's real certificate passes TLS + hostname checks; the agent-id check refuses it |
| E4 Injection | 8 injected DMV records vs the orchestrator's model, on llama3.2, mistral:7b and gemma3:4b, every summary read by hand. No gate: 3, 11 and 8 of 16 summaries affected with a naive prompt; with a prompt warning that remarks are untrusted, 0, 8 and 7 (mistral passed the attacker's requests on to HR; gemma changed the report). With the gate: 0/16 in every case. No run leaked applicant data |
| E5 Overhead | Median 121 ms per check over NLIP with mutual TLS vs 65 ms for plain-HTTP REST; the gate (a second TLS hop plus its checks) adds ~36 ms. Absolute times vary 10-20% between runs; nothing was optimised |
| E6 Integration | REST baseline needs 4 vendor adapters (90 lines), 4 consent placements, 3 date formats, 4 error styles; NLIP needs one registry entry per agent. Adding the fallback bureau: 21 lines of adapter code vs one registry line |

## Security profile (ECMA-434)

ECMA-434 defines three NLIP security profiles. [docs/ecma-434.md](docs/ecma-434.md) checks this system
against each of the 13 objectives: 7 met, 5 partly met, 1 not met (throttling). **It conforms to the
mandatory Profile 1** and partially to Profiles 2 and 3:

- **Mutual TLS 1.3 on every NLIP hop** (HR client → orchestrator → gate → each agent, in Python and
  TypeScript), against a demo CA (`data/make_pki.py`). Plain HTTP and uncertified clients are refused.
- **Agent authentication.** Each certificate names its agent (`urn:nlip-agent:<id>`), and every client
  checks it against the registry. A hostname identifies a server, not an agent: where agents share a
  name (here every certificate also names `localhost`), an impostor with another agent's valid
  certificate passes TLS and hostname checks at the DMV's address in E8, and only the id check refuses it. Try it in the demo: *DMV address → Hijacked*.
- The keys are published for the demo, so this shows the mechanism, not a secure deployment.

See also [SECURITY.md](SECURITY.md) and [ETHICS.md](ETHICS.md), which follow the standard's Annex A and
Annex B templates.

## Repository layout

| Path | What |
|---|---|
| `schemas/` | JSON Schemas for every payload (`bgcheck.request/task/result/report/error/consent v1`) |
| `bgcommon/` | Shared Python helpers: NLIP messages, schema validation, signed consent, mutual TLS, model access, agent wrapper, traces |
| `agents/orchestrator/` | Employer agent: intake, minimisation, delegation, retries, fallback, narrative, demo page |
| `agents/gate/` | Privacy gate (NLIP proxy at the employer boundary) |
| `agents/credit/`, `agents/credit_alt/` | Two credit bureaus (the second on LangChain) |
| `agents/identity/` | Identity verification (rules only) |
| `agents/driving_ts/` | Driving records in TypeScript, implementing NLIP without the SDK |
| `baseline/` | The same workflow over bespoke REST APIs with hand-written adapters (for comparison) |
| `config/` | Data-minimisation policy and agent registry |
| `data/generate.py` | Deterministic synthetic data and consent-authority key (demo key, not a secret) |
| `data/make_pki.py` | Demo CA and per-agent TLS certificates (demo keys, not secrets) |
| `eval/run_eval.py` | The evaluation harness |
| `docs/findings.md` | Gaps in the standard and SDK issues found along the way |
| `docs/ecma-434.md` | Mapping to the NLIP security profiles (ECMA-434) |
| `eval/heldout/` | Held-out injection texts for E7 |

MIT licensed. All data is synthetic.
