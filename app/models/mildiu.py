import enum
import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SessionStatus(str, enum.Enum):
    REGISTERED = "REGISTERED"
    RECEIVING = "RECEIVING"
    VALIDATING = "VALIDATING"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class FileStatus(str, enum.Enum):
    PENDING = "PENDING"
    RECEIVED = "RECEIVED"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"


class Classification(str, enum.Enum):
    HEALTHY = "HEALTHY"
    MILDEW = "MILDEW"
    POSSIBLE_MILDEW = "POSSIBLE_MILDEW"
    DISCARDED = "DISCARDED"


class GeoValidationStatus(str, enum.Enum):
    INSIDE_PLOT = "INSIDE_PLOT"
    WITHIN_TOLERANCE = "WITHIN_TOLERANCE"
    OUTSIDE_PLOT = "OUTSIDE_PLOT"
    INVALID_GEOLOCATION = "INVALID_GEOLOCATION"
    NO_GEOLOCATION = "NO_GEOLOCATION"


class Terrain(Base):
    """Mapeo minimo de la tabla preexistente; el modulo no crea esta tabla."""

    __tablename__ = "terrenos"
    terreno_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    propietario_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    descripcion: Mapped[str] = mapped_column(Text, nullable=False)
    direccion: Mapped[str | None] = mapped_column(Text)
    area: Mapped[float] = mapped_column(Float, nullable=False)
    poligono: Mapped[Any] = mapped_column(Geometry("POLYGON", srid=4326), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Prototype(Base):
    __tablename__ = "mildiu_prototipos"

    prototipo_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    descripcion: Mapped[str] = mapped_column(Text, nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    software_version: Mapped[str | None] = mapped_column(String(64))
    registrado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    ultima_comunicacion_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    credentials: Mapped[list["PrototypeCredential"]] = relationship(back_populates="prototype")


class PrototypeCredential(Base):
    __tablename__ = "mildiu_prototipos_credenciales"

    credencial_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    prototipo_id: Mapped[int] = mapped_column(
        ForeignKey("mildiu_prototipos.prototipo_id", ondelete="RESTRICT"), nullable=False
    )
    key_id: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    secreto_cifrado: Mapped[str] = mapped_column(Text, nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expira_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revocado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    prototype: Mapped[Prototype] = relationship(back_populates="credentials")


class PrototypeTerrain(Base):
    __tablename__ = "mildiu_prototipos_terrenos"
    __table_args__ = (UniqueConstraint("prototipo_id", "terreno_id"),)

    autorizacion_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    prototipo_id: Mapped[int] = mapped_column(
        ForeignKey("mildiu_prototipos.prototipo_id", ondelete="RESTRICT"), nullable=False
    )
    terreno_id: Mapped[int] = mapped_column(
        ForeignKey("terrenos.terreno_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False
    )
    activo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    autorizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expira_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    autorizado_por: Mapped[str | None] = mapped_column(String(255))


class Session(Base):
    __tablename__ = "mildiu_sesiones"
    __table_args__ = (
        CheckConstraint("fin_en >= inicio_en", name="intervalo_valido"),
        CheckConstraint("duracion_segundos >= 0", name="duracion_no_negativa"),
        CheckConstraint("distancia_metros >= 0", name="distancia_no_negativa"),
        Index("ix_mildiu_sesiones_terreno_inicio", "terreno_id", "inicio_en"),
    )

    sesion_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    prototipo_id: Mapped[int] = mapped_column(
        ForeignKey("mildiu_prototipos.prototipo_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    terreno_id: Mapped[int] = mapped_column(
        ForeignKey("terrenos.terreno_id", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    inicio_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    fin_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duracion_segundos: Mapped[int] = mapped_column(Integer, nullable=False)
    distancia_metros: Mapped[float] = mapped_column(Float, nullable=False)
    modelo_version: Mapped[str] = mapped_column(String(64), nullable=False)
    software_version: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    estado: Mapped[SessionStatus] = mapped_column(
        SAEnum(SessionStatus, name="mildiu_session_status"), nullable=False, index=True
    )
    observaciones: Mapped[str | None] = mapped_column(Text)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    registrado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    statistics: Mapped["SessionStatistics"] = relationship(
        back_populates="session", cascade="all, delete-orphan", uselist=False
    )
    files: Mapped[list["SessionFile"]] = relationship(back_populates="session")


class SessionStatistics(Base):
    __tablename__ = "mildiu_sesiones_estadisticas"
    __table_args__ = (
        CheckConstraint("total_procesadas <= total_capturadas", name="procesadas_capturadas"),
        CheckConstraint(
            "total_no_procesadas = total_capturadas - total_procesadas",
            name="no_procesadas_consistente",
        ),
        CheckConstraint(
            "total_procesadas = total_validas + descartadas", name="procesadas_consistente"
        ),
        CheckConstraint(
            "total_validas = sin_mildiu + con_mildiu + posible_mildiu",
            name="clasificaciones_consistentes",
        ),
        CheckConstraint(
            "total_validas = georreferenciadas_validas + sin_georreferenciacion_valida",
            name="georreferenciacion_consistente",
        ),
    )
    sesion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones.sesion_id", ondelete="CASCADE"), primary_key=True
    )
    total_capturadas: Mapped[int] = mapped_column(Integer, nullable=False)
    total_procesadas: Mapped[int] = mapped_column(Integer, nullable=False)
    total_no_procesadas: Mapped[int] = mapped_column(Integer, nullable=False)
    total_validas: Mapped[int] = mapped_column(Integer, nullable=False)
    sin_mildiu: Mapped[int] = mapped_column(Integer, nullable=False)
    con_mildiu: Mapped[int] = mapped_column(Integer, nullable=False)
    posible_mildiu: Mapped[int] = mapped_column(Integer, nullable=False)
    descartadas: Mapped[int] = mapped_column(Integer, nullable=False)
    georreferenciadas_validas: Mapped[int] = mapped_column(Integer, nullable=False)
    sin_georreferenciacion_valida: Mapped[int] = mapped_column(Integer, nullable=False)

    session: Mapped[Session] = relationship(back_populates="statistics")


class SessionFile(Base):
    __tablename__ = "mildiu_sesiones_archivos"
    __table_args__ = (
        UniqueConstraint("sesion_id", "nombre_original"),
        CheckConstraint("tamano_bytes >= 0", name="tamano_no_negativo"),
    )
    archivo_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    sesion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones.sesion_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    nombre_original: Mapped[str] = mapped_column(String(255), nullable=False)
    nombre_almacenado: Mapped[str | None] = mapped_column(String(255))
    ruta_almacenamiento: Mapped[str | None] = mapped_column(Text)
    tipo_producto: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    tamano_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    obligatorio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    estado: Mapped[FileStatus] = mapped_column(
        SAEnum(FileStatus, name="mildiu_file_status"), nullable=False, index=True
    )
    recibido_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadatos: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    session: Mapped[Session] = relationship(back_populates="files")


class Trajectory(Base):
    __tablename__ = "mildiu_trayectorias"
    trayectoria_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sesion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones.sesion_id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    geometria: Mapped[Any] = mapped_column(Geometry("MULTILINESTRING", srid=4326), nullable=False)
    distancia_metros: Mapped[float] = mapped_column(Float, nullable=False)
    distancia_dentro_terreno_metros: Mapped[float] = mapped_column(Float, nullable=False)
    distancia_fuera_terreno_metros: Mapped[float] = mapped_column(Float, nullable=False)
    estado_validacion: Mapped[str] = mapped_column(String(64), nullable=False)
    metadatos: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    registrado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Detection(Base):
    __tablename__ = "mildiu_detecciones"
    __table_args__ = (
        UniqueConstraint("sesion_id", "imagen_uuid"),
        CheckConstraint(
            "confianza IS NULL OR (confianza >= 0 AND confianza <= 1)", name="confianza"
        ),
        CheckConstraint(
            "precision_gnss_metros IS NULL OR precision_gnss_metros >= 0", name="precision_gnss"
        ),
    )
    deteccion_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sesion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones.sesion_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    imagen_uuid: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    capturado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ubicacion: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326))
    latitud_original: Mapped[float | None] = mapped_column(Float)
    longitud_original: Mapped[float | None] = mapped_column(Float)
    clasificacion: Mapped[Classification] = mapped_column(
        SAEnum(Classification, name="mildiu_classification"), nullable=False, index=True
    )
    confianza: Mapped[float | None] = mapped_column(Float)
    precision_gnss_metros: Mapped[float | None] = mapped_column(Float)
    estado_gnss: Mapped[str | None] = mapped_column(String(64))
    estado_validacion_geoespacial: Mapped[GeoValidationStatus] = mapped_column(
        SAEnum(GeoValidationStatus, name="mildiu_geo_status"), nullable=False
    )
    distancia_terreno_metros: Mapped[float | None] = mapped_column(Float)
    es_representativa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    metadatos: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class RepresentativeImage(Base):
    __tablename__ = "mildiu_imagenes_representativas"
    imagen_representativa_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    sesion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones.sesion_id", ondelete="RESTRICT"), nullable=False
    )
    deteccion_id: Mapped[int] = mapped_column(
        ForeignKey("mildiu_detecciones.deteccion_id", ondelete="RESTRICT"), nullable=False
    )
    archivo_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones_archivos.archivo_id", ondelete="RESTRICT"), nullable=False
    )
    __table_args__ = (UniqueConstraint("deteccion_id", "archivo_id"),)


class GeospatialProduct(Base):
    __tablename__ = "mildiu_productos_geoespaciales"
    producto_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sesion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones.sesion_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    archivo_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("mildiu_sesiones_archivos.archivo_id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    tipo_producto: Mapped[str] = mapped_column(String(64), nullable=False)
    sistema_referencia: Mapped[str] = mapped_column(String(64), nullable=False, default="EPSG:4326")
    extension_geografica: Mapped[Any | None] = mapped_column(Geometry("POLYGON", srid=4326))
    resolucion_espacial: Mapped[float | None] = mapped_column(Float)
    metodo_generacion: Mapped[str | None] = mapped_column(String(255))
    parametros_generacion: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    leyenda: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    generado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadatos: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ReceptionEvent(Base):
    __tablename__ = "mildiu_eventos_recepcion"
    evento_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    prototipo_id: Mapped[int | None] = mapped_column(
        ForeignKey("mildiu_prototipos.prototipo_id", ondelete="SET NULL")
    )
    sesion_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mildiu_sesiones.sesion_id", ondelete="SET NULL"), index=True
    )
    archivo_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("mildiu_sesiones_archivos.archivo_id", ondelete="SET NULL")
    )
    tipo_evento: Mapped[str] = mapped_column(String(64), nullable=False)
    resultado: Mapped[str] = mapped_column(String(32), nullable=False)
    codigo_error: Mapped[str | None] = mapped_column(String(64))
    registrado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    metadatos: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
