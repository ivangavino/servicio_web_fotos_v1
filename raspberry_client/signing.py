import hashlib
import hmac
import secrets
import time
from urllib.parse import parse_qsl, quote


def _canonical_query(query: str) -> str:
    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=False)
    encoded = [(quote(k, safe="-._~"), quote(v, safe="-._~")) for k, v in pairs]
    encoded.sort()
    return "&".join(f"{key}={value}" for key, value in encoded)


def _content_type(value: str) -> str:
    if not value:
        return ""
    parts = [part.strip() for part in value.split(";")]
    media_type = parts[0].lower()
    parameters = []
    for part in parts[1:]:
        if not part:
            continue
        name, separator, parameter_value = part.partition("=")
        parameters.append((name.strip().lower(), parameter_value.strip() if separator else ""))
    parameters.sort()
    return ";".join([media_type, *(f"{name}={value}" for name, value in parameters)])


class HMACSigner:
    def __init__(self, device_id: str, key_id: str, secret: str, version: str) -> None:
        self.device_id = device_id
        self.key_id = key_id
        self.secret = secret
        self.version = version

    def headers(
        self, method: str, path: str, query: str, content_type: str, body: bytes
    ) -> dict[str, str]:
        timestamp = str(int(time.time()))
        nonce = secrets.token_urlsafe(24)
        content_hash = hashlib.sha256(body).hexdigest()
        canonical = "\n".join(
            [
                self.version,
                method.upper(),
                quote(path or "/", safe="/-._~"),
                _canonical_query(query),
                self.device_id,
                self.key_id,
                timestamp,
                nonce,
                _content_type(content_type),
                content_hash,
            ]
        )
        signature = hmac.new(
            self.secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return {
            "X-Device-ID": self.device_id,
            "X-Key-ID": self.key_id,
            "X-Timestamp": timestamp,
            "X-Nonce": nonce,
            "X-Content-SHA256": content_hash,
            "X-Signature": signature,
            "X-Signature-Version": self.version,
        }
