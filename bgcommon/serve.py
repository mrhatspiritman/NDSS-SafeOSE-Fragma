"""Start one service: python -m bgcommon.serve

APP_PACKAGE / AGENT / PORT pick the app, as before. With TLS_IDENTITY set (and NLIP_TLS not
"0"), PORT is served over mutually authenticated TLS. PLAIN_PORT optionally serves the same
app over plain HTTP as well: the orchestrator uses it for the HR demo page on localhost,
and refuses NLIP requests on it (see agents/orchestrator/app.py).
"""

from __future__ import annotations

import asyncio
import os

import uvicorn

from bgcommon import tls


async def main() -> None:
    target = f"{os.environ.get('APP_PACKAGE', 'agents')}.{os.environ.get('AGENT', 'orchestrator')}.app:app"
    ident = tls.identity()
    secure = tls.server_kwargs(ident) if ident and tls.enabled() else {}
    configs = [uvicorn.Config(target, host="0.0.0.0", port=int(os.environ.get("PORT", "8100")), **secure)]
    if os.environ.get("PLAIN_PORT"):
        configs.append(uvicorn.Config(target, host="0.0.0.0", port=int(os.environ["PLAIN_PORT"])))
    await asyncio.gather(*(uvicorn.Server(c).serve() for c in configs))


if __name__ == "__main__":
    asyncio.run(main())
