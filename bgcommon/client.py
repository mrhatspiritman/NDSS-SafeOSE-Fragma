"""Minimal async NLIP client.

The reference `nlip_client` package is not published on PyPI, so this mirrors
its behaviour (POST the message as JSON to the agent's /nlip/ endpoint, parse
the reply as an NLIP message) with an explicit timeout.
"""

from __future__ import annotations

import httpx
from nlip_sdk.nlip import NLIP_Message


async def send(url: str, msg: NLIP_Message, *, timeout_s: float = 10.0) -> NLIP_Message:
    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=True) as client:
        response = await client.post(url, json=msg.to_dict())
        response.raise_for_status()
        return NLIP_Message(**response.json())
