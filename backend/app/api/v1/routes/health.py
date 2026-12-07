from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.db.session import DatabaseError, check_database_connection
from app.services.qdrant import QdrantError, check_qdrant_connection

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    return HealthResponse(status="healthy", service="DecisionMind AI API")


class InfrastructureHealthResponse(BaseModel):
    status: str
    services: dict[str, str]


@router.get("/health/infrastructure", response_model=InfrastructureHealthResponse)
def infrastructure_health_check() -> JSONResponse:
    services = {
        "backend": "healthy",
        "postgres": "healthy",
        "qdrant": "healthy",
    }
    try:
        check_database_connection()
    except DatabaseError:
        services["postgres"] = "unavailable"
    try:
        check_qdrant_connection()
    except QdrantError:
        services["qdrant"] = "unavailable"

    status = "healthy" if all(value == "healthy" for value in services.values()) else "unhealthy"
    response = InfrastructureHealthResponse(status=status, services=services)
    return JSONResponse(
        status_code=200 if status == "healthy" else 503,
        content=response.model_dump(),
    )
