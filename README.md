# nlip-bgcheck

A privacy-preserving employment background check carried out by independently
built AI agents from different organisations, talking only through **NLIP**
(ECMA-430). Built for the SafeOSE '27 Open-Source AI Security Hackathon, Area 5.

An employer must check a job applicant with three outside organisations. Each
one should receive **only the fields its check needs**, and only while the
applicant's consent covers it. NLIP gives every party the same envelope, so
agents written in different languages, on different frameworks and models, can
be swapped, retried and composed without per-pair glue code.

```
HR user ──NLIP──▶ Orchestrator (employer) ──NLIP──┬──▶ Credit bureau agent       (Python)
                   policy + consent               ├──▶ Driving records agent     (TypeScript, no SDK)
                                                  └──▶ Identity verification     (Python, rules, no LLM)
```

## Run it

Needs Docker. Everything else runs in containers.

```powershell
docker compose up --build -d
python scripts/smoke.py          # 8 end-to-end scenarios; needs: pip install httpx
```

Ask for a check yourself:

```powershell
curl.exe -s -X POST http://localhost:8100/nlip/ -H "content-type: application/json" -d '{\"format\":\"text\",\"subformat\":\"english\",\"content\":\"Run a background check on CAND-0007\"}'
```

Every NLIP message any agent sends or receives is appended to `traces/messages.jsonl`.

### Without Docker (Python agents only)

```powershell
py -3.13 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest
```

The driving agent needs Node ≥ 22.18: `node agents/driving_ts/server.ts`.

## Repository layout

| Path | What |
|---|---|
| `schemas/` | JSON Schemas for every payload (`bgcheck.request/task/result/report/error/consent v1`) |
| `bgcommon/` | Shared Python helpers: NLIP message building, schema validation, consent tokens, client, agent wrapper |
| `agents/orchestrator/` | Employer agent: data minimisation, parallel delegation, retries, report |
| `agents/credit/` | Credit bureau agent |
| `agents/identity/` | Identity verification agent (rules only) |
| `agents/driving_ts/` | Driving-records agent in TypeScript, implementing NLIP without the SDK |
| `config/policy.json` | Which applicant fields each check may receive |
| `config/agents.json` | Agent registry (NLIP has no discovery, see `docs/findings.md`) |
| `data/generate.py` | Deterministic synthetic data; SSNs use never-issued 9xx area numbers |
| `docs/findings.md` | Running log of gaps in the standard and SDK issues |

## Message conventions

| Purpose | NLIP `format` / `subformat` | Notes |
|---|---|---|
| HR request | `text` or `structured / bgcheck.request/v1` | |
| Task to a specialist | `structured / bgcheck.task/v1` | subject holds only policy-allowed fields |
| Consent | submessage `token / authorization` | `v1.<base64url JSON>.unsigned` (signing planned) |
| Case correlation | submessage `token / conversation` | the case id; echoed by every agent |
| Result | `structured / bgcheck.result/v1` | `remarks` = untrusted free text from source records |
| Failure | `error / bgcheck.error/v1` | `code` + `retryable` drive recovery |

## Failure injection

Python agents read `CHAOS_ERROR_RATE` (0–1), `CHAOS_DELAY_MS` and `CHAOS_SEED`.
For example, `CREDIT_CHAOS_ERROR_RATE=0.5 docker compose up -d credit`.

## Status

Day 1 of 7: all agents talk NLIP end to end with deterministic logic.
Next: LLM-backed agents (Claude orchestrator, LangChain + GPT credit agent,
Ollama in the TypeScript agent), a fallback credit agent, the privacy gate,
signed consent, the ad-hoc REST baseline and the evaluation harness.

All data is synthetic. No real person is represented.
