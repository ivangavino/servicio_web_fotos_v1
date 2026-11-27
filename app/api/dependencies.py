from fastapi import Depends

from app.core.config import Settings, get_settings
from app.services.sessions import SessionService


def get_session_service(settings: Settings = Depends(get_settings)) -> SessionService:
    return SessionService(settings)
