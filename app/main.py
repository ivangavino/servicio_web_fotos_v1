import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text

from app.api import admin, device, queries
from app.core.config import get_settings
from app.core.errors import APIError, api_error_handler, error_body, validation_error_handler
from app.db.session import SessionLocal

settings = get_settings()
logger = logging.getLogger("quinualert.mildiu")
logging.basicConfig(level=logging.INFO, format="%(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.mildiu_storage_path.mkdir(parents=True, exist_ok=True)
    settings.mildiu_temp_storage_path.mkdir(parents=True, exist_ok=True)
    app.state.redis = redis.from_url(settings.redis_url, decode_responses=True)
    yield
    await app.state.redis.aclose()


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Recepcion reanudable y consulta de resultados de mildiu. "
        "Los endpoints de dispositivo requieren HMAC QA-HMAC-SHA256-V1."
    ),
    lifespan=lifespan,
)
app.add_exception_handler(APIError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(ValidationError, validation_error_handler)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id_header = request.headers.get("X-Request-ID")
    try:
        request_id = uuid.UUID(request_id_header) if request_id_header else uuid.uuid4()
    except ValueError:
        request_id = uuid.uuid4()
    request.state.request_id = request_id
    content_length = request.headers.get("content-length")
    try:
        parsed_content_length = int(content_length) if content_length else 0
    except ValueError:
        parsed_content_length = -1
    if parsed_content_length < 0:
        return JSONResponse(
            status_code=400,
            content=error_body(
                request, APIError(400, "INVALID_CONTENT_LENGTH", "Content-Length invalido.")
            ),
        )
    if parsed_content_length > settings.mildiu_max_file_size_bytes + 2 * 1024 * 1024:
        return JSONResponse(
            status_code=413,
            content=error_body(
                request, APIError(413, "REQUEST_TOO_LARGE", "Solicitud demasiado grande.")
            ),
        )
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception:
        logger.exception(json.dumps({"event": "unhandled_error", "request_id": str(request_id)}))
        response = JSONResponse(
            status_code=500,
            content=error_body(
                request, APIError(500, "INTERNAL_ERROR", "Error interno del servidor.")
            ),
        )
    response.headers["X-Request-ID"] = str(request_id)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    logger.info(
        json.dumps(
            {
                "event": "http_request",
                "request_id": str(request_id),
                "method": request.method,
                "path": request.url.path,
                "status": status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "device_id": request.headers.get("X-Device-ID"),
            },
            separators=(",", ":"),
        )
    )
    return response


@app.get("/health/live", tags=["Salud"])
def liveness() -> dict:
    return {"status": "ok"}


@app.get("/health/ready", tags=["Salud"])
async def readiness(request: Request) -> dict:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        await request.app.state.redis.ping()
    except Exception as exc:
        raise APIError(
            503, "DEPENDENCY_UNAVAILABLE", "Una dependencia no esta disponible.", retryable=True
        ) from exc
    return {"status": "ready"}


app.include_router(device.router)
app.include_router(queries.router)
app.include_router(admin.router)
