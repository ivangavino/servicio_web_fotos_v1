import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_session_service
from app.core.security import DevicePrincipal, authenticate_device
from app.db.session import get_db
from app.models.mildiu import PrototypeTerrain, Terrain
from app.schemas.mildiu import ManifestIn
from app.services.sessions import SessionService

router = APIRouter(prefix="/api/v1/mildiu", tags=["Recepcion de dispositivos"])


def success(request: Request, data: object) -> dict:
    return {"success": True, "data": data, "request_id": str(request.state.request_id)}


@router.post("/sesiones", status_code=status.HTTP_201_CREATED)
def register_session(
    payload: ManifestIn,
    request: Request,
    principal: DevicePrincipal = Depends(authenticate_device),
    db: Session = Depends(get_db),
    service: SessionService = Depends(get_session_service),
) -> dict:
    session, created = service.register(db, principal, payload, request.state.request_id)
    data = {
        "sesion_id": str(session.sesion_id),
        "estado": session.estado.value,
        "created": created,
        "manifest_sha256": session.manifest_sha256,
    }
    return success(request, data)


@router.post("/sesiones/{session_id}/archivos")
async def upload_session_file(
    session_id: uuid.UUID,
    request: Request,
    archivo_id: uuid.UUID = Form(...),
    archivo: UploadFile = File(...),
    principal: DevicePrincipal = Depends(authenticate_device),
    db: Session = Depends(get_db),
    service: SessionService = Depends(get_session_service),
) -> dict:
    stored = await service.upload_file(
        db, principal, session_id, archivo_id, archivo, request.state.request_id
    )
    return success(
        request,
        {
            "archivo_id": str(stored.archivo_id),
            "estado": stored.estado.value,
            "sha256": stored.sha256,
            "tamano_bytes": stored.tamano_bytes,
        },
    )


@router.get("/sesiones/{session_id}/estado")
def get_session_state(
    session_id: uuid.UUID,
    request: Request,
    principal: DevicePrincipal = Depends(authenticate_device),
    db: Session = Depends(get_db),
    service: SessionService = Depends(get_session_service),
) -> dict:
    return success(request, service.state(db, principal, session_id).model_dump(mode="json"))


@router.post("/sesiones/{session_id}/finalizar")
def finalize_session(
    session_id: uuid.UUID,
    request: Request,
    principal: DevicePrincipal = Depends(authenticate_device),
    db: Session = Depends(get_db),
    service: SessionService = Depends(get_session_service),
) -> dict:
    session = service.finalize(db, principal, session_id, request.state.request_id)
    return success(
        request,
        {
            "sesion_id": str(session.sesion_id),
            "estado": session.estado.value,
            "completado_en": session.completado_en.isoformat() if session.completado_en else None,
        },
    )


@router.get("/sesiones/{session_id}/confirmacion")
def get_confirmation(
    session_id: uuid.UUID,
    request: Request,
    principal: DevicePrincipal = Depends(authenticate_device),
    db: Session = Depends(get_db),
    service: SessionService = Depends(get_session_service),
) -> dict:
    state = service.state(db, principal, session_id)
    return success(
        request,
        {
            "sesion_id": str(state.sesion_id),
            "estado": state.estado.value,
            "confirmacion_definitiva": state.estado.value == "COMPLETED",
            "completado_en": state.completado_en.isoformat() if state.completado_en else None,
        },
    )


@router.get("/prototipos/me/terrenos")
def authorized_terrains(
    request: Request,
    principal: DevicePrincipal = Depends(authenticate_device),
    db: Session = Depends(get_db),
) -> dict:
    now = datetime.now(UTC)
    rows = db.execute(
        select(Terrain.terreno_id, Terrain.descripcion, Terrain.direccion, Terrain.area)
        .join(PrototypeTerrain, PrototypeTerrain.terreno_id == Terrain.terreno_id)
        .where(
            PrototypeTerrain.prototipo_id == principal.prototype_id,
            PrototypeTerrain.activo.is_(True),
            Terrain.activo.is_(True),
            (PrototypeTerrain.expira_en.is_(None) | (PrototypeTerrain.expira_en > now)),
        )
        .order_by(Terrain.terreno_id)
    ).mappings()
    return success(request, [dict(row) for row in rows])
