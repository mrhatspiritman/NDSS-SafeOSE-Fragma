# One entry point for everything. Usage:  .\run.ps1 <command> [args]
#
#   setup            create .venv and install Python dependencies (for tests, CLI, evaluation)
#   up               start all agents in Docker, offline mode (rules only, no models)
#   up-llm           start with local models through Ollama (must be running on this machine)
#   up-claude        as up-llm, but Claude is the orchestrator (needs $env:ANTHROPIC_API_KEY)
#   check <request>  run a background check, e.g.  .\run.ps1 check CAND-0007
#   ui               open the demo page in the browser
#   smoke            9 end-to-end scenarios
#   test             unit tests
#   eval             evaluation E1-E3, E5-E8 (offline, a few minutes)
#   eval-llm         prompt-injection evaluation E4 with three local models (slow)
#   report           rebuild summary.md and figures from results.json (no services needed)
#   logs [service]   follow container logs
#   down             stop everything
param([Parameter(Position = 0)][string]$Command = "help", [Parameter(Position = 1, ValueFromRemainingArguments)][string[]]$Rest)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"

function Wait-Healthy {
    # Agents only speak mutual TLS, so readiness is checked with the demo client certificate.
    if (Test-Path $py) { & $py scripts/wait_ready.py; return }
    for ($i = 0; $i -lt 90; $i++) {
        try { Invoke-WebRequest -UseBasicParsing "http://localhost:8100/health" -TimeoutSec 2 | Out-Null; break } catch { Start-Sleep 1 }
    }
    Write-Host "Demo page is up:  .\run.ps1 ui   (run .\run.ps1 setup for the CLI, tests and evaluation)"
}

switch ($Command) {
    "setup" { py -3.13 -m venv .venv; & $py -m pip install -q -r requirements.txt matplotlib }
    "up" { $env:LLM_PROVIDER = "mock"; docker compose --profile baseline up -d --build; Wait-Healthy }
    "up-llm" { $env:LLM_PROVIDER = "ollama"; docker compose --profile baseline up -d --build; Wait-Healthy }
    "up-claude" {
        if (-not $env:ANTHROPIC_API_KEY) { throw "Set `$env:ANTHROPIC_API_KEY first." }
        $env:LLM_PROVIDER = "ollama"; $env:ORCH_LLM_PROVIDER = "anthropic"
        docker compose --profile baseline up -d --build; Wait-Healthy
    }
    "check" { & $py scripts/check.py ($Rest -join " ") }
    "ui" { Start-Process "http://localhost:8100/ui" }
    "smoke" { & $py scripts/smoke.py }
    "test" { & $py -m pytest -q }
    "eval" { & $py eval/run_eval.py }
    "eval-llm" { & $py eval/run_eval.py --only E4 --with-llm --llm-models llama3.2 mistral:7b gemma3:4b }
    "report" { & $py eval/run_eval.py --report-only }
    "logs" { docker compose logs -f @Rest }
    "down" { docker compose --profile baseline down }
    default { Get-Content $PSCommandPath | Select-Object -Skip 1 -First 14 | ForEach-Object { $_ -replace '^# ?', '' } }
}
