import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import APIError
from app.core.security import SecretCipher, generate_device_secret, require_platform_user
from app.db.session import get_db
from app.models.mildiu import Prototype, PrototypeCredential, PrototypeTerrain, Terrain
from app.schemas.admin import (
    CredentialRotationIn,
    PrototypeCreate,
    PrototypeCreated,
    TerrainAuthorizationIn,
)

router = APIRouter(
    prefix="/api/v1/mildiu/admin",
    tags=["Administracion de prototipos"],
    dependencies=[Depends(require_platform_user)],
)


def _cipher(settings: Settings) -> SecretCipher:
    return SecretCipher(
        settings.mildiu_credentials_master_key.get_secret_value()
        if settings.mildiu_credentials_master_key
        else None
    )


def _new_credential(
    prototype: Prototype, settings: Settings, expires_at: datetime | None
) -> tuple[PrototypeCredential, str]:
    secret = generate_device_secret()
    key_id = f"key-{secrets.token_hex(12)}"
    credential = PrototypeCredential(
        prototipo_id=prototype.prototipo_id,
        key_id=key_id,
        secreto_cifrado=_cipher(settings).encrypt(secret),
        activo=True,
        expira_en=expires_at,
    )
    return credential, secret


@router.post("/prototipos", status_code=status.HTTP_201_CREATED)
def create_prototype(
    payload: PrototypeCreate,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if db.scalar(select(Prototype).where(Prototype.codigo == payload.codigo)):
        raise APIError(409, "DEVICE_CONFLICT", "El codigo de prototipo ya existe.")
    prototype = Prototype(
        codigo=payload.codigo,
        descripcion=payload.descripcion,
        software_version=payload.software_version,
        activo=True,
    )
    db.add(prototype)
    db.flush()
    credential, secret = _new_credential(prototype, settings, payload.credential_expires_at)
    db.add(credential)
    db.commit()
    db.refresh(credential)
    result = PrototypeCreated(
        prototipo_id=prototype.prototipo_id,
        codigo=prototype.codigo,
        key_id=credential.key_id,
        secret=secret,
    )
    return {
        "success": True,
        "data": result.model_dump(),
        "request_id": str(request.state.request_id),
    }


@router.post("/prototipos/{prototype_id}/credenciales/rotar")
def rotate_credential(
    prototype_id: int,
    payload: CredentialRotationIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    prototype = db.get(Prototype, prototype_id)
    if prototype is None:
        raise APIError(404, "DEVICE_NOT_FOUND", "El prototipo no existe.")
    if payload.revoke_previous:
        previous = db.scalars(
            select(PrototypeCredential).where(
                PrototypeCredential.prototipo_id == prototype_id,
                PrototypeCredential.activo.is_(True),
            )
        )
        now = datetime.now(UTC)
        for credential in previous:
            credential.activo = False
            credential.revocado_en = now
    credential, secret = _new_credential(prototype, settings, payload.expira_en)
    db.add(credential)
    db.commit()
    return {
        "success": True,
        "data": {
            "key_id": credential.key_id,
            "secret": secret,
            "warning": "El secreto se muestra una sola vez.",
        },
        "request_id": str(request.state.request_id),
    }


@router.post("/prototipos/{prototype_id}/credenciales/{key_id}/revocar")
def revoke_credential(
    prototype_id: int,
    key_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    credential = db.scalar(
        select(PrototypeCredential).where(
            PrototypeCredential.prototipo_id == prototype_id, PrototypeCredential.key_id == key_id
        )
    )
    if credential is None:
        raise APIError(404, "CREDENTIAL_NOT_FOUND", "La credencial no existe.")
    credential.activo = False
    credential.revocado_en = datetime.now(UTC)
    db.commit()
    return {"success": True, "data": {"revoked": True}, "request_id": str(request.state.request_id)}


@router.put("/prototipos/{prototype_id}/terrenos")
def authorize_terrain(
    prototype_id: int,
    payload: TerrainAuthorizationIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    prototype = db.get(Prototype, prototype_id)
    terrain = db.get(Terrain, payload.terreno_id)
    if prototype is None:
        raise APIError(404, "DEVICE_NOT_FOUND", "El prototipo no existe.")
    if terrain is None:
        raise APIError(404, "TERRENO_NOT_FOUND", "El terreno no existe.")
    if not terrain.activo:
        raise APIError(403, "TERRENO_INACTIVE", "El terreno esta inactivo.")
    authorization = db.scalar(
        select(PrototypeTerrain).where(
            PrototypeTerrain.prototipo_id == prototype_id,
            PrototypeTerrain.terreno_id == payload.terreno_id,
        )
    )
    if authorization is None:
        authorization = PrototypeTerrain(
            prototipo_id=prototype_id,
            terreno_id=payload.terreno_id,
        )
        db.add(authorization)
    authorization.activo = True
    authorization.expira_en = payload.expira_en
    authorization.autorizado_por = payload.autorizado_por
    db.commit()
    return {
        "success": True,
        "data": {"prototipo_id": prototype_id, "terreno_id": payload.terreno_id, "activo": True},
        "request_id": str(request.state.request_id),
    }


@router.delete("/prototipos/{prototype_id}/terrenos/{terrain_id}")
def revoke_terrain(
    prototype_id: int,
    terrain_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    authorization = db.scalar(
        select(PrototypeTerrain).where(
            PrototypeTerrain.prototipo_id == prototype_id,
            PrototypeTerrain.terreno_id == terrain_id,
        )
    )
    if authorization is None:
        raise APIError(404, "AUTHORIZATION_NOT_FOUND", "La autorizacion no existe.")
    authorization.activo = False
    db.commit()
    return {"success": True, "data": {"activo": False}, "request_id": str(request.state.request_id)}
