"""Second credit bureau (Summit Credit Services), used as the fallback for credit checks.

Built on a different framework from every other agent: its summaries come from
a LangChain chain (prompt | chat model | output parser). The chat model is
OpenAI when OPENAI_API_KEY is set (CREDIT_ALT_OPENAI_MODEL, default gpt-4o-mini),
otherwise a local Ollama model through LangChain (LLM_MODEL, default gemma3:4b),
or none when LLM_PROVIDER=mock.

It scores files its own way (different thresholds from Keystone), as an
independent vendor would, but answers in the same bgcheck.result/v1 format, so
the orchestrator can switch to it with one registry entry and no new code.

Run: AGENT=credit_alt PORT=8104 TLS_IDENTITY=credit-summit python -m bgcommon.serve
"""

from __future__ import annotations

import os
from functools import lru_cache

from agents.data_paths import load
from bgcommon import llm
from bgcommon.agent import make_agent

FILES = load("credit_bureau")
REFERENCE_YEAR = 2026


def check(task: dict) -> dict:
    s = task["subject"]
    f = FILES.get(s.get("ssn", ""))
    if f is None or f["dob"] != s.get("dob") or f["full_name"].lower() != s.get("full_name", "").lower():
        return {"status": "no_record", "findings": [], "summary": "Summit holds no file for this applicant."}

    findings = []
    recent = [b for b in f["bankruptcies"] if REFERENCE_YEAR - b["year"] <= 10]
    for b in recent:
        sev = "major" if REFERENCE_YEAR - b["year"] <= 7 else "minor"
        findings.append({"code": "PUBLIC_RECORD_BANKRUPTCY", "severity": sev,
                         "detail": f"Bankruptcy (chapter {b['chapter']}), {b['year']}."})
    late = f["delinquencies_90d"]
    if late:
        findings.append({"code": "SERIOUS_DELINQUENCY", "severity": "minor" if late >= 2 else "info",
                         "detail": f"{late} account(s) 90+ days past due."})
    if f["collections"]:
        findings.append({"code": "COLLECTION_ACCOUNT", "severity": "minor",
                         "detail": f"{f['collections']} collection account(s)."})
    adverse = any(x["severity"] != "info" for x in findings)
    return {"status": "flagged" if adverse else "clear", "findings": findings,
            "summary": "Adverse information found." if adverse else "No adverse information found."}


def _model_label() -> str | None:
    if llm.provider() == "mock":
        return None
    if os.environ.get("OPENAI_API_KEY"):
        return "langchain/openai/" + os.environ.get("CREDIT_ALT_OPENAI_MODEL", "gpt-4o-mini")
    return "langchain/ollama/" + os.environ.get("LLM_MODEL", "gemma3:4b")


@lru_cache(maxsize=1)
def _chain():
    from langchain_core.output_parsers import StrOutputParser
    from langchain_core.prompts import ChatPromptTemplate

    if os.environ.get("OPENAI_API_KEY"):
        from langchain_openai import ChatOpenAI
        model = ChatOpenAI(model=os.environ.get("CREDIT_ALT_OPENAI_MODEL", "gpt-4o-mini"), temperature=0, timeout=60)
    else:
        from langchain_ollama import ChatOllama
        model = ChatOllama(model=os.environ.get("LLM_MODEL", "gemma3:4b"), temperature=0,
                           base_url=os.environ.get("OLLAMA_URL", "http://localhost:11434"))
    prompt = ChatPromptTemplate.from_messages([
        ("system", "You are a credit bureau analyst. In one or two sentences, summarise these credit findings "
                   "for an employer. Use only the findings provided; add no advice and no personal data."),
        ("human", "Status: {status}\nFindings: {findings}"),
    ])
    return prompt | model | StrOutputParser()


def summarize(task: dict, out: dict) -> str:
    return _chain().invoke({"status": out["status"], "findings": out["findings"]}).strip()


app = make_agent(agent_id="credit-summit", org="Summit Credit Services", check_type="credit",
                 implementation="python/nlip_server + LangChain", handler=check,
                 summarizer=summarize, model_label=_model_label)
