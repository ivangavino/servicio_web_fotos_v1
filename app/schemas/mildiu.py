import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.mildiu import Classification, FileStatus, SessionStatus


class StatisticsIn(BaseModel):
    total_capturadas: int = Field(ge=0)
    total_procesadas: int = Field(ge=0)
    total_no_procesadas: int = Field(ge=0)
    total_validas: int = Field(ge=0)
    sin_mildiu: int = Field(ge=0)
    con_mildiu: int = Field(ge=0)
    posible_mildiu: int = Field(ge=0)
    descartadas: int = Field(ge=0)
    georreferenciadas_validas: int = Field(ge=0)
    sin_georreferenciacion_valida: int = Field(ge=0)
    porcentaje_sin_mildiu: float | None = Field(default=None, ge=0, le=100)
    porcentaje_mildiu: float | None = Field(default=None, ge=0, le=100)
    porcentaje_posible_mildiu: float | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def validate_consistency(self) -> "StatisticsIn":
        errors: list[str] = []
        if self.total_procesadas > self.total_capturadas:
            errors.append("total_procesadas no puede superar total_capturadas")
        if self.total_no_procesadas != self.total_capturadas - self.total_procesadas:
            errors.append("total_no_procesadas es inconsistente")
        if self.total_procesadas != self.total_validas + self.descartadas:
            errors.append("total_procesadas debe ser total_validas + descartadas")
        if self.total_validas != self.sin_mildiu + self.con_mildiu + self.posible_mildiu:
            errors.append("las clasificaciones no suman total_validas")
        if self.total_validas != (
            self.georreferenciadas_validas + self.sin_georreferenciacion_valida
        ):
            errors.append("los conteos de georreferenciacion no suman total_validas")

        expected = {
            "porcentaje_sin_mildiu": self.sin_mildiu,
            "porcentaje_mildiu": self.con_mildiu,
            "porcentaje_posible_mildiu": self.posible_mildiu,
        }
        for field_name, count in expected.items():
            supplied = getattr(self, field_name)
            calculated = None if self.total_validas == 0 else count * 100 / self.total_validas
            if self.total_validas == 0 and supplied is not None:
                errors.append(f"{field_name} debe ser nulo cuando total_validas es cero")
            elif (
                supplied is not None
                and calculated is not None
                and abs(supplied - calculated) > 0.01
            ):
                errors.append(f"{field_name} es inconsistente")
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def calculated_percentages(self) -> dict[str, float | None]:
        if not self.total_validas:
            return {
                "porcentaje_sin_mildiu": None,
                "porcentaje_mildiu": None,
                "porcentaje_posible_mildiu": None,
            }
        return {
            "porcentaje_sin_mildiu": self.sin_mildiu * 100 / self.total_validas,
            "porcentaje_mildiu": self.con_mildiu * 100 / self.total_validas,
            "porcentaje_posible_mildiu": self.posible_mildiu * 100 / self.total_validas,
        }


class RepresentativeCounts(BaseModel):
    sin_mildiu: int = Field(default=0, ge=0, le=5)
    con_mildiu: int = Field(default=0, ge=0, le=5)
    posible_mildiu: int = Field(default=0, ge=0, le=5)

    @model_validator(mode="after")
    def maximum_total(self) -> "RepresentativeCounts":
        if self.sin_mildiu + self.con_mildiu + self.posible_mildiu > 15:
            raise ValueError("No se permiten mas de 15 imagenes representativas")
        return self


class ManifestFileIn(BaseModel):
    archivo_id: uuid.UUID
    nombre: str = Field(min_length=1, max_length=255)
    tipo_producto: str = Field(min_length=1, max_length=64)
    mime_type: str = Field(min_length=1, max_length=128)
    tamano_bytes: int = Field(ge=0)
    sha256: str
    obligatorio: bool = False
    metadatos: dict[str, Any] = Field(default_factory=dict)

    @field_validator("sha256")
    @classmethod
    def valid_sha256(cls, value: str) -> str:
        normalized = value.lower()
        if len(normalized) != 64 or any(c not in "0123456789abcdef" for c in normalized):
            raise ValueError("sha256 debe contener 64 caracteres hexadecimales")
        return normalized

    @field_validator("nombre")
    @classmethod
    def safe_logical_name(cls, value: str) -> str:
        if "\x00" in value or value in {".", ".."}:
            raise ValueError("nombre de archivo invalido")
        return value


class ManifestIn(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    sesion_id: uuid.UUID
    prototipo_codigo: str = Field(min_length=1, max_length=100)
    terreno_id: int = Field(gt=0)
    inicio_en: datetime
    fin_en: datetime
    duracion_segundos: int = Field(ge=0)
    distancia_metros: float = Field(ge=0)
    modelo_version: str = Field(min_length=1, max_length=64)
    software_version: str = Field(min_length=1, max_length=64)
    observaciones: str | None = Field(default=None, max_length=4000)
    estadisticas: StatisticsIn
    imagenes_representativas: RepresentativeCounts = Field(default_factory=RepresentativeCounts)
    cantidad_archivos: int = Field(ge=0)
    tamano_total_archivos: int = Field(ge=0)
    archivos: list[ManifestFileIn]

    @field_validator("inicio_en", "fin_en")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("se requiere zona horaria explicita")
        return value

    @model_validator(mode="after")
    def validate_manifest(self) -> "ManifestIn":
        if self.fin_en < self.inicio_en:
            raise ValueError("fin_en no puede ser anterior a inicio_en")
        actual_duration = (self.fin_en - self.inicio_en).total_seconds()
        if abs(actual_duration - self.duracion_segundos) > 2:
            raise ValueError("duracion_segundos no coincide con el intervalo temporal")
        ids = [item.archivo_id for item in self.archivos]
        names = [item.nombre for item in self.archivos]
        if len(set(ids)) != len(ids):
            raise ValueError("archivo_id duplicado en el manifiesto")
        if len(set(names)) != len(names):
            raise ValueError("nombre de archivo duplicado en el manifiesto")
        if self.cantidad_archivos != len(self.archivos):
            raise ValueError("cantidad_archivos no coincide con archivos")
        size = sum(item.tamano_bytes for item in self.archivos)
        if self.tamano_total_archivos != size:
            raise ValueError("tamano_total_archivos no coincide con archivos")
        return self


class FileStateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    archivo_id: uuid.UUID
    nombre_original: str
    tipo_producto: str
    estado: FileStatus
    tamano_bytes: int
    sha256: str


class SessionStateOut(BaseModel):
    sesion_id: uuid.UUID
    estado: SessionStatus
    esperados: int
    validados: int
    pendientes: list[FileStateOut]
    rechazados: list[FileStateOut]
    completado_en: datetime | None = None


class DetectionOut(BaseModel):
    imagen_uuid: uuid.UUID
    capturado_en: datetime
    longitud: float | None
    latitud: float | None
    clasificacion: Classification
    confianza: float | None
    estado_validacion_geoespacial: str
    distancia_terreno_metros: float | None
