from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError


class APIError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details
        super().__init__(message)


def error_body(request: Request, exc: APIError) -> dict[str, Any]:
    detail: dict[str, Any] = {
        "code": exc.code,
        "message": exc.message,
        "retryable": exc.retryable,
    }
    if exc.details:
        detail["details"] = exc.details
    return {
        "success": False,
        "error": detail,
        "request_id": str(getattr(request.state, "request_id", "unknown")),
    }


async def api_error_handler(request: Request, exc: APIError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=error_body(request, exc))


async def validation_error_handler(request: Request, exc: ValidationError) -> JSONResponse:
    safe_errors = [
        {"location": list(item["loc"]), "message": item["msg"], "type": item["type"]}
        for item in exc.errors()
    ]
    api_error = APIError(
        422,
        "INVALID_REQUEST",
        "La solicitud contiene datos invalidos.",
        details={"errors": safe_errors},
    )
    return JSONResponse(status_code=422, content=error_body(request, api_error))
