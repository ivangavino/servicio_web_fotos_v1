from datetime import datetime

from pydantic import BaseModel, Field


class PrototypeCreate(BaseModel):
    codigo: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,99}$")
    descripcion: str = Field(min_length=1, max_length=1000)
    software_version: str | None = Field(default=None, max_length=64)
    credential_expires_at: datetime | None = None


class PrototypeCreated(BaseModel):
    prototipo_id: int
    codigo: str
    key_id: str
    secret: str
    warning: str = "El secreto se muestra una sola vez; almacenelo de forma segura."


class TerrainAuthorizationIn(BaseModel):
    terreno_id: int = Field(gt=0)
    expira_en: datetime | None = None
    autorizado_por: str | None = Field(default=None, max_length=255)


class CredentialRotationIn(BaseModel):
    expira_en: datetime | None = None
    revoke_previous: bool = True
