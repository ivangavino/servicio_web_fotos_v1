import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import parse_qsl, quote

import redis.asyncio as redis
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import APIError
from app.db.session import get_db
from app.models.mildiu import Prototype, PrototypeCredential


def normalize_path(path: str) -> str:
    return quote(path or "/", safe="/-._~")


def canonical_query(query: str | bytes) -> str:
    if isinstance(query, bytes):
        query = query.decode("utf-8")
    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=False)
    encoded = [(quote(k, safe="-._~"), quote(v, safe="-._~")) for k, v in pairs]
    encoded.sort()
    return "&".join(f"{key}={value}" for key, value in encoded)


def normalize_content_type(value: str) -> str:
    if not value:
        return ""
    parts = [part.strip() for part in value.split(";")]
    media_type = parts[0].lower()
    parameters: list[tuple[str, str]] = []
    for part in parts[1:]:
        if not part:
            continue
        name, separator, parameter_value = part.partition("=")
        parameters.append((name.strip().lower(), parameter_value.strip() if separator else ""))
    parameters.sort()
    return ";".join([media_type, *(f"{name}={value}" for name, value in parameters)])


def build_canonical_request(
    *,
    signature_version: str,
    method: str,
    path: str,
    query: str | bytes,
    device_id: str,
    key_id: str,
    timestamp: str,
    nonce: str,
    content_type: str,
    content_sha256: str,
) -> str:
    return "\n".join(
        [
            signature_version.strip(),
            method.upper(),
            normalize_path(path),
            canonical_query(query),
            device_id.strip(),
            key_id.strip(),
            timestamp.strip(),
            nonce.strip(),
            normalize_content_type(content_type),
            content_sha256.lower().strip(),
        ]
    )


def sign_canonical(secret: str | bytes, canonical_request: str) -> str:
    key = secret.encode() if isinstance(secret, str) else secret
    return hmac.new(key, canonical_request.encode("utf-8"), hashlib.sha256).hexdigest()


class SecretCipher:
    def __init__(self, key: str | None) -> None:
        try:
            self._fernet = Fernet(key.encode()) if key else None
        except (TypeError, ValueError) as exc:
            raise APIError(
                503,
                "SECRET_STORE_UNAVAILABLE",
                "La clave maestra del almacen de secretos es invalida.",
            ) from exc

    def encrypt(self, secret: str) -> str:
        if not self._fernet:
            raise APIError(
                503, "SECRET_STORE_UNAVAILABLE", "El almacen de secretos no esta configurado."
            )
        return self._fernet.encrypt(secret.encode()).decode()

    def decrypt(self, encrypted: str) -> str:
        if not self._fernet:
            raise APIError(
                503, "SECRET_STORE_UNAVAILABLE", "El almacen de secretos no esta configurado."
            )
        try:
            return self._fernet.decrypt(encrypted.encode()).decode()
        except InvalidToken as exc:
            raise APIError(
                503, "SECRET_STORE_UNAVAILABLE", "No fue posible acceder a la credencial."
            ) from exc


def generate_device_secret() -> str:
    return secrets.token_urlsafe(32)


def get_redis_client(request: Request) -> redis.Redis:
    return request.app.state.redis


@dataclass(frozen=True)
class DevicePrincipal:
    prototype_id: int
    device_id: str
    key_id: str


async def authenticate_device(
    request: Request,
    x_device_id: str = Header(alias="X-Device-ID"),
    x_key_id: str = Header(alias="X-Key-ID"),
    x_timestamp: str = Header(alias="X-Timestamp"),
    x_nonce: str = Header(alias="X-Nonce"),
    x_content_sha256: str = Header(alias="X-Content-SHA256"),
    x_signature: str = Header(alias="X-Signature"),
    x_signature_version: str = Header(alias="X-Signature-Version"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DevicePrincipal:
    if x_signature_version != settings.mildiu_hmac_signature_version:
        raise APIError(401, "INVALID_SIGNATURE", "Version de firma no admitida.")
    try:
        timestamp = int(x_timestamp)
    except ValueError as exc:
        raise APIError(401, "INVALID_TIMESTAMP", "Timestamp invalido.") from exc
    if abs(int(time.time()) - timestamp) > settings.mildiu_timestamp_tolerance_seconds:
        raise APIError(401, "INVALID_TIMESTAMP", "Timestamp fuera de la ventana permitida.")
    if len(x_nonce) < 22 or len(x_nonce) > 256:
        raise APIError(401, "INVALID_NONCE", "Nonce invalido.")
    if len(x_content_sha256) != 64 or any(
        c not in "0123456789abcdef" for c in x_content_sha256.lower()
    ):
        raise APIError(401, "INVALID_CONTENT_HASH", "Hash de contenido invalido.")

    row = db.execute(
        select(PrototypeCredential, Prototype)
        .join(Prototype, Prototype.prototipo_id == PrototypeCredential.prototipo_id)
        .where(PrototypeCredential.key_id == x_key_id, Prototype.codigo == x_device_id)
    ).one_or_none()
    if row is None:
        raise APIError(401, "INVALID_SIGNATURE", "Credencial invalida.")
    credential, prototype = row
    now = datetime.now(UTC)
    if not prototype.activo:
        raise APIError(403, "DEVICE_INACTIVE", "El prototipo esta inactivo.")
    if not credential.activo or credential.revocado_en is not None:
        raise APIError(401, "CREDENTIAL_REVOKED", "La credencial fue revocada.")
    if credential.expira_en is not None and credential.expira_en <= now:
        raise APIError(401, "CREDENTIAL_EXPIRED", "La credencial expiro.")

    body = await request.body()
    if len(body) > settings.mildiu_max_file_size_bytes + 2 * 1024 * 1024:
        raise APIError(413, "REQUEST_TOO_LARGE", "Solicitud demasiado grande.")
    actual_content_hash = hashlib.sha256(body).hexdigest()
    if not hmac.compare_digest(actual_content_hash, x_content_sha256.lower()):
        raise APIError(401, "INVALID_CONTENT_HASH", "El cuerpo no coincide con su hash.")
    canonical = build_canonical_request(
        signature_version=x_signature_version,
        method=request.method,
        path=request.url.path,
        query=request.url.query,
        device_id=x_device_id,
        key_id=x_key_id,
        timestamp=x_timestamp,
        nonce=x_nonce,
        content_type=request.headers.get("content-type", ""),
        content_sha256=x_content_sha256,
    )
    secret = SecretCipher(
        settings.mildiu_credentials_master_key.get_secret_value()
        if settings.mildiu_credentials_master_key
        else None
    ).decrypt(credential.secreto_cifrado)
    expected = sign_canonical(secret, canonical)
    if not hmac.compare_digest(expected, x_signature.lower()):
        raise APIError(401, "INVALID_SIGNATURE", "Firma invalida.")

    redis_client = get_redis_client(request)
    try:
        nonce_key = f"mildiu:nonce:{x_device_id}:{x_nonce}"
        stored = await redis_client.set(
            nonce_key,
            str(getattr(request.state, "request_id", "unknown")),
            nx=True,
            ex=settings.mildiu_nonce_ttl_seconds,
        )
        if not stored:
            raise APIError(409, "NONCE_REUSED", "El nonce ya fue utilizado.")
        rate_key = f"mildiu:rate:{x_device_id}:{int(time.time()) // 60}"
        count = await redis_client.eval(
            """
            local current = redis.call('INCR', KEYS[1])
            if current == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
            return current
            """,
            1,
            rate_key,
            120,
        )
        if count > settings.mildiu_rate_limit:
            raise APIError(
                429, "RATE_LIMIT_EXCEEDED", "Limite de solicitudes excedido.", retryable=True
            )
    except APIError:
        raise
    except Exception as exc:
        raise APIError(
            503,
            "NONCE_STORE_UNAVAILABLE",
            "La proteccion anti-replay no esta disponible.",
            retryable=True,
        ) from exc

    prototype.ultima_comunicacion_en = now
    db.commit()
    return DevicePrincipal(prototype.prototipo_id, prototype.codigo, credential.key_id)


bearer = HTTPBearer(auto_error=False)


def require_platform_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    settings: Settings = Depends(get_settings),
) -> str:
    """Adaptador temporal: reemplazar por la dependencia RBAC existente de QuinuAlert."""
    if not settings.mildiu_admin_token:
        raise APIError(
            503, "USER_AUTH_UNAVAILABLE", "La autenticacion de plataforma no esta configurada."
        )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise APIError(401, "USER_AUTH_REQUIRED", "Se requiere autenticacion de plataforma.")
    expected = settings.mildiu_admin_token.get_secret_value()
    if not hmac.compare_digest(credentials.credentials, expected):
        raise APIError(403, "USER_NOT_AUTHORIZED", "El usuario no esta autorizado.")
    return "configured-admin"
