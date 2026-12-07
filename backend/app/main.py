from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import DecisionMindError
from app.core.logging import configure_logging
from app.core.request_context import get_request_id
from app.db.session import dispose_database
from app.middleware.request_id import RequestIdMiddleware
from app.middleware.upload_limit import UploadBodyLimitMiddleware
from app.schemas.errors import ErrorDetail, ErrorResponse
from app.services.qdrant import close_qdrant_client

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("decisionmind.application")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    dispose_database()
    close_qdrant_client()


app = FastAPI(
    title=settings.service_name,
    description=settings.app_description,
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(
    UploadBodyLimitMiddleware,
    max_body_size_bytes=settings.max_upload_file_size_bytes + 1024 * 1024,
    upload_path=f"{settings.api_prefix}/knowledge-documents",
)
app.include_router(api_router, prefix=settings.api_prefix)
app.add_middleware(RequestIdMiddleware)


def build_error_response(
    code: str,
    message: str,
    details: dict | None = None,
    request_id: str | None = None,
) -> ErrorResponse:
    return ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=message,
            details=details,
            request_id=request_id or get_request_id(),
        )
    )


@app.exception_handler(DecisionMindError)
async def application_error_handler(request, exc: DecisionMindError) -> JSONResponse:
    request_id = request.state.request_id
    response = build_error_response(exc.code, exc.message, request_id=request_id)
    return JSONResponse(
        status_code=exc.status_code,
        content=response.model_dump(),
        headers={"X-Request-ID": request_id},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc: RequestValidationError) -> JSONResponse:
    details = [
        {
            "location": ".".join(str(part) for part in item["loc"]),
            "message": item["msg"],
            "type": item["type"],
        }
        for item in exc.errors()
    ]
    response = build_error_response(
        "validation_error",
        "The request contains invalid fields",
        {"errors": details},
        request.state.request_id,
    )
    return JSONResponse(
        status_code=422,
        content=response.model_dump(),
        headers={"X-Request-ID": request.state.request_id},
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request, exc: StarletteHTTPException) -> JSONResponse:
    code = "http_error"
    message = "Request rejected"
    if exc.status_code == 404:
        code = "not_found"
        message = "Resource not found"
    elif exc.status_code == 405:
        code = "method_not_allowed"
        message = "Method not allowed"
    response = build_error_response(code, message, request_id=request.state.request_id)
    return JSONResponse(
        status_code=exc.status_code,
        content=response.model_dump(),
        headers={"X-Request-ID": request.state.request_id},
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    logger.exception(
        "Unexpected internal error",
        extra={"exception_type": type(exc).__name__, "request_id": request_id},
    )
    response = build_error_response(
        "internal_error",
        "An unexpected internal error occurred",
        request_id=request_id,
    )
    headers = {}
    if request_id:
        headers["X-Request-ID"] = request_id
    return JSONResponse(status_code=500, content=response.model_dump(), headers=headers)
