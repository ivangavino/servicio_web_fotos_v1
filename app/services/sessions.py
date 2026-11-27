import hashlib
import json
import uuid
from datetime import UTC, datetime

from fastapi import UploadFile
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import APIError
from app.core.security import DevicePrincipal
from app.models.mildiu import (
    Classification,
    Detection,
    FileStatus,
    GeospatialProduct,
    PrototypeTerrain,
    ReceptionEvent,
    RepresentativeImage,
    SessionFile,
    SessionStatistics,
    SessionStatus,
    Terrain,
)
from app.models.mildiu import Session as MonitoringSession
from app.schemas.mildiu import FileStateOut, ManifestIn, SessionStateOut
from app.services.geospatial import GeospatialValidator
from app.services.storage import LocalStorage

DETECTION_TYPES = {"DETECCIONES", "DETECTIONS"}
UNLOCATED_DETECTION_TYPES = {"DETECCIONES_SIN_GEOLOCALIZACION", "UNLOCATED_DETECTIONS"}
TRAJECTORY_TYPES = {"TRAYECTORIA", "TRAJECTORY"}
REPRESENTATIVE_TYPES = {"IMAGEN_REPRESENTATIVA", "REPRESENTATIVE_IMAGE"}
GEOSPATIAL_PRODUCT_TYPES = {
    "MAPA_CALOR",
    "HEATMAP",
    "POSITIVIDAD",
    "COBERTURA",
    "DISTRIBUCION_SIN_MILDIU",
    "DISTRIBUCION_POSIBLE_MILDIU",
}


def _manifest_digest(manifest: ManifestIn) -> tuple[str, dict]:
    payload = manifest.model_dump(mode="json", exclude_none=False)
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest(), payload


class SessionService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.storage = LocalStorage(settings)
        self.geospatial = GeospatialValidator(settings)

    def register(
        self,
        db: Session,
        principal: DevicePrincipal,
        manifest: ManifestIn,
        request_id: uuid.UUID,
    ) -> tuple[MonitoringSession, bool]:
        if manifest.prototipo_codigo != principal.device_id:
            raise APIError(
                403, "DEVICE_NOT_AUTHORIZED", "El manifiesto pertenece a otro prototipo."
            )
        if len(manifest.archivos) > self.settings.mildiu_max_files_per_session:
            raise APIError(413, "TOO_MANY_FILES", "La sesion contiene demasiados archivos.")
        if (
            sum(item.tamano_bytes for item in manifest.archivos)
            > self.settings.mildiu_max_session_size_bytes
        ):
            raise APIError(413, "SESSION_TOO_LARGE", "La sesion excede el tamano permitido.")
        for declared in manifest.archivos:
            if declared.tamano_bytes > self.settings.mildiu_max_file_size_bytes:
                raise APIError(
                    413, "FILE_TOO_LARGE", f"{declared.nombre} excede el tamano permitido."
                )
            if declared.mime_type.lower() not in self.settings.mildiu_allowed_file_types:
                raise APIError(
                    415, "UNSUPPORTED_FILE_TYPE", f"Tipo no permitido: {declared.mime_type}"
                )

        terrain = db.get(Terrain, manifest.terreno_id)
        if terrain is None:
            raise APIError(404, "TERRENO_NOT_FOUND", "El terreno no existe.")
        if not terrain.activo:
            raise APIError(403, "TERRENO_INACTIVE", "El terreno esta inactivo.")
        now = datetime.now(UTC)
        authorized = db.scalar(
            select(PrototypeTerrain).where(
                PrototypeTerrain.prototipo_id == principal.prototype_id,
                PrototypeTerrain.terreno_id == manifest.terreno_id,
                PrototypeTerrain.activo.is_(True),
                (PrototypeTerrain.expira_en.is_(None) | (PrototypeTerrain.expira_en > now)),
            )
        )
        if authorized is None:
            raise APIError(
                403, "TERRENO_NOT_AUTHORIZED", "El prototipo no esta autorizado para el terreno."
            )

        digest, payload = _manifest_digest(manifest)
        existing = db.get(MonitoringSession, manifest.sesion_id)
        if existing:
            if (
                existing.prototipo_id == principal.prototype_id
                and existing.terreno_id == manifest.terreno_id
                and existing.manifest_sha256 == digest
            ):
                return existing, False
            raise APIError(
                409, "SESSION_CONFLICT", "El UUID de sesion ya existe con otro contenido."
            )

        session = MonitoringSession(
            sesion_id=manifest.sesion_id,
            prototipo_id=principal.prototype_id,
            terreno_id=manifest.terreno_id,
            inicio_en=manifest.inicio_en,
            fin_en=manifest.fin_en,
            duracion_segundos=manifest.duracion_segundos,
            distancia_metros=manifest.distancia_metros,
            modelo_version=manifest.modelo_version,
            software_version=manifest.software_version,
            schema_version=manifest.schema_version,
            estado=SessionStatus.REGISTERED,
            observaciones=manifest.observaciones,
            manifest_sha256=digest,
            manifest_json=payload,
        )
        stats = manifest.estadisticas
        session.statistics = SessionStatistics(
            **stats.model_dump(
                exclude={"porcentaje_sin_mildiu", "porcentaje_mildiu", "porcentaje_posible_mildiu"}
            )
        )
        for declared in manifest.archivos:
            session.files.append(
                SessionFile(
                    archivo_id=declared.archivo_id,
                    nombre_original=declared.nombre,
                    tipo_producto=declared.tipo_producto.upper(),
                    mime_type=declared.mime_type.lower(),
                    tamano_bytes=declared.tamano_bytes,
                    sha256=declared.sha256,
                    obligatorio=declared.obligatorio,
                    estado=FileStatus.PENDING,
                    metadatos=declared.metadatos,
                )
            )
        db.add(session)
        db.add(
            ReceptionEvent(
                request_id=request_id,
                prototipo_id=principal.prototype_id,
                sesion_id=manifest.sesion_id,
                tipo_evento="SESSION_REGISTERED",
                resultado="SUCCESS",
                metadatos={"terreno_id": manifest.terreno_id, "manifest_sha256": digest},
            )
        )
        db.commit()
        db.refresh(session)
        return session, True

    async def upload_file(
        self,
        db: Session,
        principal: DevicePrincipal,
        session_id: uuid.UUID,
        file_id: uuid.UUID,
        upload: UploadFile,
        request_id: uuid.UUID,
    ) -> SessionFile:
        session = db.scalar(
            select(MonitoringSession)
            .where(MonitoringSession.sesion_id == session_id)
            .with_for_update()
        )
        self._assert_owned(session, principal)
        if session.estado in {SessionStatus.REJECTED, SessionStatus.EXPIRED}:
            raise APIError(
                409, "SESSION_CONFLICT", "La sesion no admite archivos en su estado actual."
            )
        declared = db.scalar(
            select(SessionFile).where(
                SessionFile.archivo_id == file_id, SessionFile.sesion_id == session_id
            )
        )
        if declared is None:
            raise APIError(400, "FILE_NOT_DECLARED", "El archivo no figura en el manifiesto.")
        if declared.estado == FileStatus.VALIDATED:
            await self.storage.validate_retransmission(
                upload,
                expected_mime=declared.mime_type,
                expected_size=declared.tamano_bytes,
                expected_sha256=declared.sha256,
            )
            return declared
        if session.estado == SessionStatus.COMPLETED:
            raise APIError(
                409, "SESSION_CONFLICT", "La sesion completada no admite archivos nuevos."
            )
        stored = await self.storage.store_validated(
            upload=upload,
            terrain_id=session.terreno_id,
            device_code=principal.device_id,
            session_id=session.sesion_id,
            started_at=session.inicio_en,
            product_type=declared.tipo_producto,
            expected_mime=declared.mime_type,
            expected_size=declared.tamano_bytes,
            expected_sha256=declared.sha256,
        )
        declared.nombre_almacenado = stored.stored_name
        declared.ruta_almacenamiento = stored.relative_path
        declared.estado = FileStatus.VALIDATED
        declared.recibido_en = datetime.now(UTC)
        declared.validado_en = datetime.now(UTC)
        session.estado = SessionStatus.RECEIVING
        db.add(
            ReceptionEvent(
                request_id=request_id,
                prototipo_id=principal.prototype_id,
                sesion_id=session.sesion_id,
                archivo_id=declared.archivo_id,
                tipo_evento="FILE_VALIDATED",
                resultado="SUCCESS",
                metadatos={"bytes": stored.size, "sha256": stored.sha256},
            )
        )
        try:
            db.commit()
        except Exception:
            db.rollback()
            self.storage.resolve_private_path(stored.relative_path).unlink(missing_ok=True)
            raise
        db.refresh(declared)
        return declared

    def state(
        self, db: Session, principal: DevicePrincipal, session_id: uuid.UUID
    ) -> SessionStateOut:
        session = db.get(MonitoringSession, session_id)
        self._assert_owned(session, principal)
        files = list(db.scalars(select(SessionFile).where(SessionFile.sesion_id == session_id)))
        return SessionStateOut(
            sesion_id=session.sesion_id,
            estado=session.estado,
            esperados=len(files),
            validados=sum(item.estado == FileStatus.VALIDATED for item in files),
            pendientes=[
                FileStateOut.model_validate(item)
                for item in files
                if item.estado == FileStatus.PENDING
            ],
            rechazados=[
                FileStateOut.model_validate(item)
                for item in files
                if item.estado == FileStatus.REJECTED
            ],
            completado_en=session.completado_en,
        )

    def finalize(
        self,
        db: Session,
        principal: DevicePrincipal,
        session_id: uuid.UUID,
        request_id: uuid.UUID,
    ) -> MonitoringSession:
        session = db.scalar(
            select(MonitoringSession)
            .where(MonitoringSession.sesion_id == session_id)
            .with_for_update()
        )
        self._assert_owned(session, principal)
        if session.estado == SessionStatus.COMPLETED:
            return session
        if session.estado in {SessionStatus.REJECTED, SessionStatus.EXPIRED}:
            raise APIError(409, "SESSION_CONFLICT", "La sesion no se puede finalizar.")
        files = list(db.scalars(select(SessionFile).where(SessionFile.sesion_id == session_id)))
        pending = [str(item.archivo_id) for item in files if item.estado != FileStatus.VALIDATED]
        if pending:
            raise APIError(
                409,
                "SESSION_INCOMPLETE",
                "Existen archivos pendientes.",
                details={"pending_file_ids": pending},
            )
        session.estado = SessionStatus.VALIDATING
        db.flush()
        try:
            for item in files:
                if not item.ruta_almacenamiento:
                    raise APIError(
                        409, "SESSION_INCOMPLETE", "Un archivo validado no tiene almacenamiento."
                    )
                path = self.storage.resolve_private_path(item.ruta_almacenamiento)
                if not path.is_file():
                    raise APIError(
                        503, "STORAGE_UNAVAILABLE", "Falta un archivo almacenado.", retryable=True
                    )
                product_type = item.tipo_producto.upper()
                if product_type in DETECTION_TYPES:
                    self.geospatial.ingest_detection_file(db, session, path, georeferenced=True)
                elif product_type in UNLOCATED_DETECTION_TYPES:
                    self.geospatial.ingest_detection_file(db, session, path, georeferenced=False)
                elif product_type in TRAJECTORY_TYPES:
                    self.geospatial.ingest_trajectory(db, session, path)
            self._link_representative_images(db, session, files)
            self._index_geospatial_products(db, session, files)
            self._validate_detection_counts(db, session)
            session.estado = SessionStatus.COMPLETED
            session.completado_en = datetime.now(UTC)
            db.add(
                ReceptionEvent(
                    request_id=request_id,
                    prototipo_id=principal.prototype_id,
                    sesion_id=session.sesion_id,
                    tipo_evento="SESSION_COMPLETED",
                    resultado="SUCCESS",
                    metadatos={"terreno_id": session.terreno_id, "archivos": len(files)},
                )
            )
            db.commit()
            db.refresh(session)
            return session
        except Exception:
            db.rollback()
            raise

    def _validate_detection_counts(self, db: Session, session: MonitoringSession) -> None:
        detection_files = db.scalar(
            select(func.count())
            .select_from(SessionFile)
            .where(
                SessionFile.sesion_id == session.sesion_id,
                SessionFile.tipo_producto.in_(DETECTION_TYPES | UNLOCATED_DETECTION_TYPES),
            )
        )
        if not detection_files:
            return
        counts = dict(
            db.execute(
                select(Detection.classificacion, func.count())
                .where(Detection.sesion_id == session.sesion_id)
                .group_by(Detection.classificacion)
            ).all()
        )
        stats = session.statistics
        expected = {
            Classification.HEALTHY: stats.sin_mildiu,
            Classification.MILDEW: stats.con_mildiu,
            Classification.POSSIBLE_MILDEW: stats.posible_mildiu,
            Classification.DISCARDED: stats.descartadas,
        }
        if any(counts.get(category, 0) != count for category, count in expected.items()):
            raise APIError(
                422, "INVALID_STATISTICS", "Las detecciones no coinciden con las estadisticas."
            )

        located_valid = db.scalar(
            select(func.count())
            .select_from(Detection)
            .where(
                Detection.sesion_id == session.sesion_id,
                Detection.clasificacion != Classification.DISCARDED,
                Detection.ubicacion.is_not(None),
            )
        )
        unlocated_valid = db.scalar(
            select(func.count())
            .select_from(Detection)
            .where(
                Detection.sesion_id == session.sesion_id,
                Detection.clasificacion != Classification.DISCARDED,
                Detection.ubicacion.is_(None),
            )
        )
        if (
            located_valid != stats.georreferenciadas_validas
            or unlocated_valid != stats.sin_georreferenciacion_valida
        ):
            raise APIError(
                422,
                "INVALID_STATISTICS",
                "Los conteos de georreferenciacion no coinciden con las detecciones.",
            )

    def _link_representative_images(
        self, db: Session, session: MonitoringSession, files: list[SessionFile]
    ) -> None:
        representative_files = [
            item for item in files if item.tipo_producto.upper() in REPRESENTATIVE_TYPES
        ]
        expected = session.manifest_json.get("imagenes_representativas", {})
        expected_by_class = {
            Classification.HEALTHY: int(expected.get("sin_mildiu", 0)),
            Classification.MILDEW: int(expected.get("con_mildiu", 0)),
            Classification.POSSIBLE_MILDEW: int(expected.get("posible_mildiu", 0)),
        }
        actual_by_class = dict.fromkeys(expected_by_class, 0)
        if len(representative_files) > self.settings.mildiu_max_representative_images:
            raise APIError(422, "TOO_MANY_REPRESENTATIVE_IMAGES", "Hay demasiadas imagenes.")
        for item in representative_files:
            try:
                image_uuid = uuid.UUID(str(item.metadatos["imagen_uuid"]))
                category = Classification(str(item.metadatos["clasificacion"]))
            except (KeyError, TypeError, ValueError) as exc:
                raise APIError(
                    422,
                    "INVALID_REPRESENTATIVE_IMAGE",
                    "Faltan metadatos de una imagen representativa.",
                ) from exc
            if category not in actual_by_class:
                raise APIError(
                    422,
                    "INVALID_REPRESENTATIVE_IMAGE",
                    "Una imagen representativa tiene una clasificacion no permitida.",
                )
            detection = db.scalar(
                select(Detection).where(
                    Detection.sesion_id == session.sesion_id,
                    Detection.imagen_uuid == image_uuid,
                )
            )
            if detection is None or detection.clasificacion != category:
                raise APIError(
                    422,
                    "INVALID_REPRESENTATIVE_IMAGE",
                    "La imagen no coincide con una deteccion de la misma sesion.",
                )
            detection.es_representativa = True
            db.add(
                RepresentativeImage(
                    sesion_id=session.sesion_id,
                    deteccion_id=detection.deteccion_id,
                    archivo_id=item.archivo_id,
                )
            )
            actual_by_class[category] += 1
        if any(actual_by_class[key] != expected_by_class[key] for key in expected_by_class):
            raise APIError(
                422,
                "INVALID_REPRESENTATIVE_IMAGE",
                "Las imagenes representativas no coinciden con el manifiesto.",
            )
        if any(count > 5 for count in actual_by_class.values()):
            raise APIError(
                422,
                "TOO_MANY_REPRESENTATIVE_IMAGES",
                "Una categoria supera cinco imagenes.",
            )
        db.flush()

    def _index_geospatial_products(
        self, db: Session, session: MonitoringSession, files: list[SessionFile]
    ) -> None:
        for item in files:
            if item.tipo_producto.upper() not in GEOSPATIAL_PRODUCT_TYPES:
                continue
            metadata = item.metadatos or {}
            bbox = metadata.get("extension_geografica")
            geometry = None
            if bbox is not None:
                if (
                    not isinstance(bbox, list)
                    or len(bbox) != 4
                    or not all(isinstance(value, (int, float)) for value in bbox)
                ):
                    raise APIError(422, "INVALID_GEOSPATIAL_DATA", "Extension geografica invalida.")
                west, south, east, north = map(float, bbox)
                if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                    raise APIError(
                        422,
                        "INVALID_GEOSPATIAL_DATA",
                        "Extension geografica fuera de rango.",
                    )
                wkt = (
                    f"POLYGON(({west} {south},{east} {south},{east} {north},"
                    f"{west} {north},{west} {south}))"
                )
                geometry = WKTElement(wkt, srid=4326)
                influence = max(
                    self.settings.mildiu_geospatial_tolerance_meters,
                    float(metadata.get("radio_influencia_metros", 0)),
                )
                reasonable = db.scalar(
                    text(
                        """
                        SELECT ST_DWithin(
                            poligono::geography,
                            ST_GeomFromText(:wkt, 4326)::geography,
                            :tolerance
                        )
                        FROM terrenos WHERE terreno_id = :terrain_id
                        """
                    ),
                    {"wkt": wkt, "tolerance": influence, "terrain_id": session.terreno_id},
                )
                if not reasonable:
                    raise APIError(
                        422,
                        "INVALID_GEOSPATIAL_DATA",
                        "La extension del producto no corresponde al terreno.",
                    )
            generated_at = metadata.get("generado_en")
            if generated_at:
                try:
                    generated_at = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
                except ValueError as exc:
                    raise APIError(
                        422, "INVALID_GEOSPATIAL_DATA", "Fecha de producto invalida."
                    ) from exc
            db.add(
                GeospatialProduct(
                    sesion_id=session.sesion_id,
                    archivo_id=item.archivo_id,
                    tipo_producto=item.tipo_producto,
                    sistema_referencia=metadata.get("sistema_referencia", "EPSG:4326"),
                    extension_geografica=geometry,
                    resolucion_espacial=metadata.get("resolucion_espacial"),
                    metodo_generacion=metadata.get("metodo_generacion"),
                    parametros_generacion=metadata.get("parametros_generacion", {}),
                    leyenda=metadata.get("leyenda", {}),
                    generado_en=generated_at,
                    metadatos=metadata,
                )
            )
        db.flush()

    @staticmethod
    def _assert_owned(session: MonitoringSession | None, principal: DevicePrincipal) -> None:
        if session is None:
            raise APIError(404, "SESSION_NOT_FOUND", "La sesion no existe.")
        if session.prototipo_id != principal.prototype_id:
            raise APIError(404, "SESSION_NOT_FOUND", "La sesion no existe.")
