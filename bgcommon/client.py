"""Minimal async NLIP client.

The reference `nlip_client` package is not published on PyPI, so this mirrors
its behaviour (POST the message as JSON to the agent's /nlip/ endpoint, parse
the reply as an NLIP message) with an explicit timeout, over mutually
authenticated TLS (bgcommon/tls.py).
"""

from __future__ import annotations

import httpx
from nlip_sdk.nlip import NLIP_Message

from bgcommon import tls


async def send(url: str, msg: NLIP_Message, *, expect: str, timeout_s: float = 10.0) -> NLIP_Message:
    """Send `msg` to the agent registered as `expect`; raises tls.AgentIdentityError if someone else answers."""
    tls.check_url(url)
    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=False, verify=tls.client_context()) as client:
        response = await client.post(url, json=msg.to_dict())
        tls.check_peer(response, expect)
        response.raise_for_status()
        return NLIP_Message(**response.json())
