import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_session_service
from app.core.config import Settings, get_settings
from app.core.errors import APIError
from app.core.security import require_platform_user
from app.db.session import get_db
from app.models.mildiu import (
    Classification,
    Detection,
    SessionFile,
    SessionStatistics,
    SessionStatus,
    Trajectory,
)
from app.models.mildiu import Session as MonitoringSession
from app.services.sessions import SessionService

router = APIRouter(
    prefix="/api/v1/mildiu",
    tags=["Consulta de resultados"],
    dependencies=[Depends(require_platform_user)],
)


def success(request: Request, data: object) -> dict:
    return {"success": True, "data": data, "request_id": str(request.state.request_id)}


def _session_dict(item: MonitoringSession, include_manifest: bool = False) -> dict:
    result = {
        "sesion_id": str(item.sesion_id),
        "prototipo_id": item.prototipo_id,
        "terreno_id": item.terreno_id,
        "inicio_en": item.inicio_en.isoformat(),
        "fin_en": item.fin_en.isoformat(),
        "duracion_segundos": item.duracion_segundos,
        "distancia_metros": item.distancia_metros,
        "modelo_version": item.modelo_version,
        "software_version": item.software_version,
        "schema_version": item.schema_version,
        "estado": item.estado.value,
        "observaciones": item.observaciones,
        "completado_en": item.completado_en.isoformat() if item.completado_en else None,
    }
    if include_manifest:
        result["manifest"] = item.manifest_json
    return result


def _time_bounds(
    *,
    period: str | None,
    reference_date: date | None,
    start: datetime | None,
    end: datetime | None,
    timezone_name: str,
) -> tuple[datetime | None, datetime | None]:
    if start is not None and (start.tzinfo is None or start.utcoffset() is None):
        raise APIError(422, "INVALID_DATE_RANGE", "desde requiere una zona horaria explicita.")
    if end is not None and (end.tzinfo is None or end.utcoffset() is None):
        raise APIError(422, "INVALID_DATE_RANGE", "hasta requiere una zona horaria explicita.")
    if not period:
        return start, end
    reference_date = reference_date or datetime.now(ZoneInfo(timezone_name)).date()
    if period == "day":
        local_start = datetime.combine(reference_date, time.min, ZoneInfo(timezone_name))
        local_end = local_start + timedelta(days=1)
    elif period == "week":
        monday = reference_date - timedelta(days=reference_date.weekday())
        local_start = datetime.combine(monday, time.min, ZoneInfo(timezone_name))
        local_end = local_start + timedelta(days=7)
    elif period == "month":
        local_start = datetime(
            reference_date.year, reference_date.month, 1, tzinfo=ZoneInfo(timezone_name)
        )
        local_end = (
            datetime(reference_date.year + 1, 1, 1, tzinfo=ZoneInfo(timezone_name))
            if reference_date.month == 12
            else datetime(
                reference_date.year, reference_date.month + 1, 1, tzinfo=ZoneInfo(timezone_name)
            )
        )
    else:
        raise APIError(422, "INVALID_PERIOD", "Periodo debe ser day, week o month.")
    return local_start.astimezone(UTC), local_end.astimezone(UTC)


def _apply_session_filters(
    statement,
    *,
    terrain_id: int | None,
    prototype_id: int | None,
    status: SessionStatus | None,
    start: datetime | None,
    end: datetime | None,
):
    if terrain_id is not None:
        statement = statement.where(MonitoringSession.terreno_id == terrain_id)
    if prototype_id is not None:
        statement = statement.where(MonitoringSession.prototipo_id == prototype_id)
    if status is not None:
        statement = statement.where(MonitoringSession.estado == status)
    if start is not None:
        statement = statement.where(MonitoringSession.inicio_en >= start)
    if end is not None:
        statement = statement.where(MonitoringSession.inicio_en < end)
    return statement


@router.get("/sesiones")
def list_sessions(
    request: Request,
    terreno_id: int | None = None,
    prototipo_id: int | None = None,
    estado: SessionStatus | None = SessionStatus.COMPLETED,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    periodo: str | None = None,
    fecha_referencia: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    start, end = _time_bounds(
        period=periodo,
        reference_date=fecha_referencia,
        start=desde,
        end=hasta,
        timezone_name=settings.mildiu_display_timezone,
    )
    base = _apply_session_filters(
        select(MonitoringSession),
        terrain_id=terreno_id,
        prototype_id=prototipo_id,
        status=estado,
        start=start,
        end=end,
    )
    count_statement = _apply_session_filters(
        select(func.count()).select_from(MonitoringSession),
        terrain_id=terreno_id,
        prototype_id=prototipo_id,
        status=estado,
        start=start,
        end=end,
    )
    total = db.scalar(count_statement) or 0
    rows = db.scalars(
        base.order_by(MonitoringSession.inicio_en.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return success(
        request,
        {
            "items": [_session_dict(item) for item in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        },
    )


@router.get("/sesiones/{session_id}")
def session_detail(session_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> dict:
    item = db.get(MonitoringSession, session_id)
    if item is None:
        raise APIError(404, "SESSION_NOT_FOUND", "La sesion no existe.")
    return success(request, _session_dict(item, include_manifest=True))


@router.get("/sesiones/{session_id}/estadisticas")
def session_statistics(
    session_id: uuid.UUID, request: Request, db: Session = Depends(get_db)
) -> dict:
    item = db.get(SessionStatistics, session_id)
    if item is None:
        raise APIError(404, "SESSION_NOT_FOUND", "La sesion no existe.")
    valid = item.total_validas
    data = {
        column: getattr(item, column)
        for column in (
            "total_capturadas",
            "total_procesadas",
            "total_no_procesadas",
            "total_validas",
            "sin_mildiu",
            "con_mildiu",
            "posible_mildiu",
            "descartadas",
            "georreferenciadas_validas",
            "sin_georreferenciacion_valida",
        )
    }
    data.update(
        {
            "porcentaje_sin_mildiu": item.sin_mildiu * 100 / valid if valid else None,
            "porcentaje_mildiu": item.con_mildiu * 100 / valid if valid else None,
            "porcentaje_posible_mildiu": item.posible_mildiu * 100 / valid if valid else None,
        }
    )
    return success(request, data)


@router.get("/sesiones/{session_id}/trayectoria")
def session_trajectory(
    session_id: uuid.UUID, request: Request, db: Session = Depends(get_db)
) -> dict:
    row = (
        db.execute(
            select(
                Trajectory.distancia_metros,
                Trajectory.distancia_dentro_terreno_metros,
                Trajectory.distancia_fuera_terreno_metros,
                Trajectory.estado_validacion,
                Trajectory.metadatos,
                func.ST_AsGeoJSON(Trajectory.geometria).label("geometry"),
            ).where(Trajectory.sesion_id == session_id)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise APIError(404, "TRAJECTORY_NOT_FOUND", "La trayectoria no esta disponible.")
    data = dict(row)
    import json

    data["geometry"] = json.loads(data["geometry"])
    return success(request, data)


@router.get("/sesiones/{session_id}/detecciones")
def session_detections(
    session_id: uuid.UUID,
    request: Request,
    clasificacion: Classification | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    statement = select(
        Detection.imagen_uuid,
        Detection.capturado_en,
        Detection.longitud_original.label("longitud"),
        Detection.latitud_original.label("latitud"),
        Detection.clasificacion,
        Detection.confianza,
        Detection.estado_validacion_geoespacial,
        Detection.distancia_terreno_metros,
        Detection.es_representativa,
        Detection.metadatos,
    ).where(Detection.sesion_id == session_id)
    count_statement = (
        select(func.count()).select_from(Detection).where(Detection.sesion_id == session_id)
    )
    if clasificacion:
        statement = statement.where(Detection.clasificacion == clasificacion)
        count_statement = count_statement.where(Detection.clasificacion == clasificacion)
    total = db.scalar(count_statement) or 0
    rows = db.execute(
        statement.order_by(Detection.capturado_en).offset((page - 1) * page_size).limit(page_size)
    ).mappings()
    items = []
    for row in rows:
        item = dict(row)
        item["imagen_uuid"] = str(item["imagen_uuid"])
        item["capturado_en"] = item["capturado_en"].isoformat()
        item["clasificacion"] = item["clasificacion"].value
        item["estado_validacion_geoespacial"] = item["estado_validacion_geoespacial"].value
        items.append(item)
    return success(request, {"items": items, "page": page, "page_size": page_size, "total": total})


@router.get("/sesiones/{session_id}/mapas")
def session_maps(session_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> dict:
    rows = db.execute(
        select(SessionFile).where(
            SessionFile.sesion_id == session_id,
            SessionFile.tipo_producto.in_(["MAPA_CALOR", "HEATMAP", "POSITIVIDAD", "COBERTURA"]),
        )
    ).scalars()
    return success(request, [_file_metadata(item) for item in rows])


@router.get("/sesiones/{session_id}/imagenes")
def session_images(session_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> dict:
    rows = db.execute(
        select(SessionFile).where(
            SessionFile.sesion_id == session_id,
            SessionFile.mime_type.in_(["image/jpeg", "image/png"]),
        )
    ).scalars()
    return success(request, [_file_metadata(item) for item in rows])


def _file_metadata(item: SessionFile) -> dict:
    return {
        "archivo_id": str(item.archivo_id),
        "nombre": item.nombre_original,
        "tipo_producto": item.tipo_producto,
        "mime_type": item.mime_type,
        "tamano_bytes": item.tamano_bytes,
        "sha256": item.sha256,
        "estado": item.estado.value,
        "metadatos": item.metadatos,
    }


@router.get("/archivos/{file_id}", response_class=FileResponse)
def download_file(
    file_id: uuid.UUID,
    db: Session = Depends(get_db),
    service: SessionService = Depends(get_session_service),
) -> FileResponse:
    item = db.get(SessionFile, file_id)
    if item is None or not item.ruta_almacenamiento:
        raise APIError(404, "FILE_NOT_FOUND", "El archivo no existe.")
    path = service.storage.resolve_private_path(item.ruta_almacenamiento)
    if not path.is_file():
        raise APIError(503, "STORAGE_UNAVAILABLE", "El archivo no esta disponible.", retryable=True)
    return FileResponse(path, media_type=item.mime_type, filename=item.nombre_original)


@router.get("/terrenos/{terrain_id}/sesiones")
def terrain_sessions(
    terrain_id: int,
    request: Request,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    statement = select(MonitoringSession).where(
        MonitoringSession.terreno_id == terrain_id,
        MonitoringSession.estado == SessionStatus.COMPLETED,
    )
    if desde:
        statement = statement.where(MonitoringSession.inicio_en >= desde)
    if hasta:
        statement = statement.where(MonitoringSession.inicio_en < hasta)
    rows = db.scalars(
        statement.order_by(MonitoringSession.inicio_en.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return success(
        request,
        {"items": [_session_dict(item) for item in rows], "page": page, "page_size": page_size},
    )


@router.get("/terrenos/{terrain_id}/estadisticas")
def terrain_statistics(
    terrain_id: int,
    request: Request,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict:
    statement = (
        select(
            func.count(MonitoringSession.sesion_id).label("sesiones"),
            func.coalesce(func.sum(SessionStatistics.total_procesadas), 0).label(
                "total_procesadas"
            ),
            func.coalesce(func.sum(SessionStatistics.total_validas), 0).label("total_validas"),
            func.coalesce(func.sum(SessionStatistics.sin_mildiu), 0).label("sin_mildiu"),
            func.coalesce(func.sum(SessionStatistics.con_mildiu), 0).label("con_mildiu"),
            func.coalesce(func.sum(SessionStatistics.posible_mildiu), 0).label("posible_mildiu"),
        )
        .join(SessionStatistics, SessionStatistics.sesion_id == MonitoringSession.sesion_id)
        .where(
            MonitoringSession.terreno_id == terrain_id,
            MonitoringSession.estado == SessionStatus.COMPLETED,
        )
    )
    if desde:
        statement = statement.where(MonitoringSession.inicio_en >= desde)
    if hasta:
        statement = statement.where(MonitoringSession.inicio_en < hasta)
    row = db.execute(statement).mappings().one()
    data = dict(row)
    valid = int(data["total_validas"])
    data["porcentaje_mildiu"] = int(data["con_mildiu"]) * 100 / valid if valid else None
    data["porcentaje_sin_mildiu"] = int(data["sin_mildiu"]) * 100 / valid if valid else None
    data["porcentaje_posible_mildiu"] = int(data["posible_mildiu"]) * 100 / valid if valid else None
    return success(request, data)
