"""TLS between the parties, and agent authentication (ECMA-434 7.1.1, 7.1.2, 7.2.1).

Every NLIP hop is mutually authenticated TLS against the demo CA (data/make_pki.py):
  - servers present their own certificate and require a client certificate from the CA;
  - clients verify the server's certificate and hostname, then check that the agent id
    in the certificate (URI urn:nlip-agent:<id>) is the one the registry says they called.

The last step is the agent authentication: every certificate also names "localhost", and
any party could be reachable at a given address, so a valid certificate and hostname alone
do not prove *which* agent answered.

Environment:
  TLS_IDENTITY   this process's agent id; its certificate is used as server and client cert
  PKI_DIR        where ca.pem and <id>.pem / <id>-key.pem live (default data/generated/pki)
  NLIP_TLS       "0" turns TLS off everywhere (plain HTTP, as before; for comparison only)
"""

from __future__ import annotations

import functools
import os
import pathlib
import ssl

URI_PREFIX = "urn:nlip-agent:"
PKI_DIR = pathlib.Path(os.environ.get("PKI_DIR", pathlib.Path(__file__).resolve().parent.parent / "data" / "generated" / "pki"))


class AgentIdentityError(Exception):
    """The peer's certificate does not belong to the agent we meant to call."""


class PlainHttpError(AgentIdentityError):
    """Asked to send NLIP to a plain-HTTP address while TLS is on."""


def enabled() -> bool:
    return os.environ.get("NLIP_TLS", "1") != "0"


def identity() -> str | None:
    return os.environ.get("TLS_IDENTITY") or None


@functools.lru_cache(maxsize=None)
def client_context(ident: str | None = None) -> ssl.SSLContext:
    """Verifies servers against the demo CA and presents `ident`'s certificate (if any)."""
    ctx = ssl.create_default_context(cafile=str(PKI_DIR / "ca.pem"))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ident = ident or identity()
    if ident:
        ctx.load_cert_chain(PKI_DIR / f"{ident}.pem", PKI_DIR / f"{ident}-key.pem")
    return ctx


def server_kwargs(ident: str) -> dict:
    """uvicorn settings: present `ident`'s certificate, require a client certificate from the CA."""
    return {"ssl_certfile": str(PKI_DIR / f"{ident}.pem"), "ssl_keyfile": str(PKI_DIR / f"{ident}-key.pem"),
            "ssl_ca_certs": str(PKI_DIR / "ca.pem"), "ssl_cert_reqs": ssl.CERT_REQUIRED}


def cert_agent_id(cert: dict | None) -> str | None:
    for kind, value in (cert or {}).get("subjectAltName", ()):
        if kind == "URI" and value.startswith(URI_PREFIX):
            return value[len(URI_PREFIX):]
    return None


def peer_agent_id(response) -> str | None:
    """Agent id from the certificate the server presented for this httpx response (None over plain HTTP)."""
    stream = response.extensions.get("network_stream")
    ssl_object = stream.get_extra_info("ssl_object") if stream is not None else None
    return cert_agent_id(ssl_object.getpeercert()) if ssl_object is not None else None


def check_url(url: str) -> None:
    if enabled() and not url.startswith("https://"):
        raise PlainHttpError(f"refusing to send over plain HTTP: {url}")


def check_peer(response, expected: str) -> None:
    """Raise unless the server that answered is the agent `expected` (registry id)."""
    got = peer_agent_id(response)
    if enabled() and got != expected:
        raise AgentIdentityError(f"expected agent '{expected}', certificate says '{got}'")
