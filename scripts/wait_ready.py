"""Wait until every service answers /health (agents over mutual TLS). Used by run.ps1 up."""

from __future__ import annotations

import pathlib
import sys
import time

import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from bgcommon import tls  # noqa: E402

SERVICES = {"http://localhost:8100": None, "https://localhost:8443": "orchestrator", "https://localhost:8090": "gate",
            "https://localhost:8101": "credit-primary", "https://localhost:8104": "credit-summit",
            "https://localhost:8102": "driving-dmv", "https://localhost:8103": "identity-registry"}


def main(timeout_s: float = 120) -> int:
    deadline = time.time() + timeout_s
    with httpx.Client(timeout=2, verify=tls.client_context("hr-client")) as http:
        for base, ident in SERVICES.items():
            while True:
                try:
                    r = http.get(f"{base}/health")
                    if ident:
                        tls.check_peer(r, ident)
                    break
                except (httpx.HTTPError, tls.AgentIdentityError) as exc:
                    if time.time() > deadline:
                        print(f"{base} not ready: {exc}")
                        return 1
                    time.sleep(1)
    print(r"All agents are up (NLIP over mutual TLS). Try:  .\run.ps1 check CAND-0007   or   .\run.ps1 ui")
    return 0


if __name__ == "__main__":
    sys.exit(main())
