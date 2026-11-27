"""Expira sesiones abandonadas y detecta archivos faltantes sin borrar datos."""

import argparse
import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.mildiu import FileStatus, ReceptionEvent, SessionFile, SessionStatus
from app.models.mildiu import Session as MonitoringSession
from app.services.storage import LocalStorage


def run(apply: bool = False) -> dict[str, object]:
    settings = get_settings()
    storage = LocalStorage(settings)
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.mildiu_incomplete_session_ttl)
    report: dict[str, object] = {
        "apply": apply,
        "cutoff": cutoff.isoformat(),
        "expired_sessions": [],
        "missing_files": [],
    }
    with SessionLocal() as db:
        expired = list(
            db.scalars(
                select(MonitoringSession).where(
                    MonitoringSession.estado.in_(
                        [SessionStatus.REGISTERED, SessionStatus.RECEIVING]
                    ),
                    MonitoringSession.actualizado_en < cutoff,
                )
            )
        )
        for session in expired:
            report["expired_sessions"].append(str(session.sesion_id))
            if apply:
                session.estado = SessionStatus.EXPIRED
                db.add(
                    ReceptionEvent(
                        request_id=uuid.uuid4(),
                        prototipo_id=session.prototipo_id,
                        sesion_id=session.sesion_id,
                        tipo_evento="SESSION_EXPIRED",
                        resultado="SUCCESS",
                        metadatos={"cutoff": cutoff.isoformat(), "source": "maintenance"},
                    )
                )

        validated_files = db.scalars(
            select(SessionFile).where(SessionFile.estado == FileStatus.VALIDATED)
        )
        for item in validated_files:
            missing = (
                not item.ruta_almacenamiento
                or not storage.resolve_private_path(item.ruta_almacenamiento).is_file()
            )
            if not missing:
                continue
            report["missing_files"].append(str(item.archivo_id))
            if apply:
                session = db.get(MonitoringSession, item.sesion_id)
                if session and session.estado != SessionStatus.COMPLETED:
                    item.estado = FileStatus.REJECTED
                    session.estado = SessionStatus.REJECTED
                db.add(
                    ReceptionEvent(
                        request_id=uuid.uuid4(),
                        prototipo_id=session.prototipo_id if session else None,
                        sesion_id=item.sesion_id,
                        archivo_id=item.archivo_id,
                        tipo_evento="STORAGE_RECONCILIATION",
                        resultado="ERROR",
                        codigo_error="STORAGE_UNAVAILABLE",
                        metadatos={"source": "maintenance"},
                    )
                )
        db.commit() if apply else db.rollback()
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Aplica cambios. Sin esta opcion solo informa.",
    )
    args = parser.parse_args()
    print(json.dumps(run(args.apply), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
