"""Demo public-key infrastructure for TLS between the parties (ECMA-434 Profile 1).

One certificate authority, and one certificate per party. Each certificate names:
  - the party's NLIP agent id, as a URI   urn:nlip-agent:<id>   (what clients check: agent authentication)
  - its Docker service name and localhost (what TLS hostname verification checks)
and is valid for both server and client use, so every hop can be mutually authenticated.

Keys are Ed25519 derived from the seed and validity dates are fixed, so the output is
byte-identical on every run. DEMO ONLY: the private keys are published in this repository.

Usage: python data/make_pki.py [--seed 4242]   (also run by data/generate.py)
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import pathlib
from datetime import datetime, timezone

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

OUT = pathlib.Path(__file__).resolve().parent / "generated" / "pki"
URI_PREFIX = "urn:nlip-agent:"
NOT_BEFORE = datetime(2026, 1, 1, tzinfo=timezone.utc)
NOT_AFTER = datetime(2028, 12, 31, tzinfo=timezone.utc)

# agent id -> Docker service name (None: a client only, never listens)
PARTIES = {
    "orchestrator": "orchestrator",
    "gate": "gate",
    "credit-primary": "credit",
    "credit-summit": "credit-summit",
    "driving-dmv": "driving",
    "identity-registry": "identity",
    "hr-client": None,
    "eval-harness": None,
}


def _key(label: str, seed: int) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(f"pki-{label}-{seed}".encode()).digest())


def _serial(label: str) -> int:
    return int.from_bytes(hashlib.sha256(label.encode()).digest()[:16], "big") >> 1


def _pem_key(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def make_ca(seed: int, name: str = "NLIP Background Check demo CA") -> tuple[Ed25519PrivateKey, x509.Certificate]:
    key = _key(name, seed)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(_serial(name))
            .not_valid_before(NOT_BEFORE).not_valid_after(NOT_AFTER)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                         content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, None))
    return key, cert


def make_leaf(agent_id: str, service: str | None, seed: int, ca_key, ca_cert) -> tuple[Ed25519PrivateKey, x509.Certificate]:
    key = _key(agent_id, seed)
    names: list[x509.GeneralName] = [x509.UniformResourceIdentifier(URI_PREFIX + agent_id)]
    if service:
        names += [x509.DNSName(service), x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, agent_id)]))
            .issuer_name(ca_cert.subject).public_key(key.public_key()).serial_number(_serial(agent_id))
            .not_valid_before(NOT_BEFORE).not_valid_after(NOT_AFTER)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]),
                           critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, None))
    return key, cert


def main(seed: int = 4242) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ca_key, ca_cert = make_ca(seed)
    (OUT / "ca.pem").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    for agent_id, service in PARTIES.items():
        key, cert = make_leaf(agent_id, service, seed, ca_key, ca_cert)
        (OUT / f"{agent_id}.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (OUT / f"{agent_id}-key.pem").write_bytes(_pem_key(key))
    print(f"wrote CA and {len(PARTIES)} certificates to {OUT}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=4242)
    main(ap.parse_args().seed)
