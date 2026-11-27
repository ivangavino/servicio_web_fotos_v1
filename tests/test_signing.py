import hashlib

from app.core.security import build_canonical_request, sign_canonical
from raspberry_client.signing import HMACSigner


def test_server_canonicalization_vector() -> None:
    canonical = build_canonical_request(
        signature_version="QA-HMAC-SHA256-V1",
        method="post",
        path="/api/v1/mildiu/sesiones",
        query="z=ultimo&a=hola%20mundo&a=1",
        device_id="PROT-001",
        key_id="key-test-001",
        timestamp="1795788000",
        nonce="abcdefghijklmnopqrstuv",
        content_type="Application/JSON; Charset=UTF-8",
        content_sha256=hashlib.sha256(b'{"ok":true}').hexdigest(),
    )
    assert canonical == (
        "QA-HMAC-SHA256-V1\nPOST\n/api/v1/mildiu/sesiones\n"
        "a=1&a=hola%20mundo&z=ultimo\nPROT-001\nkey-test-001\n1795788000\n"
        "abcdefghijklmnopqrstuv\napplication/json;charset=UTF-8\n"
        "4062edaf750fb8074e7e83e0c9028c94e32468a8b6f1614774328ef045150f93"
    )
    assert sign_canonical("test-secret", canonical) == (
        "0f52788e699ee3509fb83b8ba69c5841fbfd080b85397014ce74b93953db8e2e"
    )


def test_client_and_server_create_same_signature(monkeypatch) -> None:
    monkeypatch.setattr("raspberry_client.signing.time.time", lambda: 1795788000)
    monkeypatch.setattr(
        "raspberry_client.signing.secrets.token_urlsafe", lambda _: "abcdefghijklmnopqrstuv"
    )
    body = b'{"ok":true}'
    signer = HMACSigner("PROT-001", "key-test-001", "test-secret", "QA-HMAC-SHA256-V1")
    headers = signer.headers(
        "POST",
        "/api/v1/mildiu/sesiones",
        "z=ultimo&a=hola%20mundo&a=1",
        "Application/JSON; Charset=UTF-8",
        body,
    )
    canonical = build_canonical_request(
        signature_version=headers["X-Signature-Version"],
        method="POST",
        path="/api/v1/mildiu/sesiones",
        query="z=ultimo&a=hola%20mundo&a=1",
        device_id=headers["X-Device-ID"],
        key_id=headers["X-Key-ID"],
        timestamp=headers["X-Timestamp"],
        nonce=headers["X-Nonce"],
        content_type="Application/JSON; Charset=UTF-8",
        content_sha256=headers["X-Content-SHA256"],
    )
    assert headers["X-Signature"] == sign_canonical("test-secret", canonical)
