"""The demo PKI: every party has a CA-signed certificate naming its agent id (ECMA-434 Profile 1)."""

import pytest
from cryptography import x509

from bgcommon import tls
from bgcommon.registry import AGENTS

SERVICE = {"credit-primary": "credit", "credit-summit": "credit-summit", "driving-dmv": "driving",
           "identity-registry": "identity", "gate": "gate", "orchestrator": "orchestrator"}


def load(name: str) -> x509.Certificate:
    return x509.load_pem_x509_certificate((tls.PKI_DIR / f"{name}.pem").read_bytes())


@pytest.mark.parametrize("agent_id", sorted(set(AGENTS) | {"gate", "orchestrator"}))
def test_certificate_names_the_agent_and_its_service(agent_id):
    cert, ca = load(agent_id), load("ca")
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.UniformResourceIdentifier) == [tls.URI_PREFIX + agent_id]
    assert SERVICE[agent_id] in san.get_values_for_type(x509.DNSName)
    cert.verify_directly_issued_by(ca)  # raises if not signed by the demo CA


def test_registry_addresses_are_all_https():
    assert all(a["url"].startswith("https://") for a in AGENTS.values())


def test_plain_http_is_refused_before_sending():
    with pytest.raises(tls.PlainHttpError):
        tls.check_url("http://localhost:8102/nlip/")


def test_agent_id_is_read_from_the_uri_san():
    cert = {"subjectAltName": (("DNS", "localhost"), ("URI", "urn:nlip-agent:driving-dmv"))}
    assert tls.cert_agent_id(cert) == "driving-dmv"
    assert tls.cert_agent_id({"subjectAltName": (("DNS", "driving"),)}) is None
