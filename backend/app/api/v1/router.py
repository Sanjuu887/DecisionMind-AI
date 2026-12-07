from fastapi import APIRouter

from app.api.v1.routes.agent_factory import router as agent_factory_router
from app.api.v1.routes.auth import router as auth_router
from app.api.v1.routes.decisions import router as decisions_router
from app.api.v1.routes.documents import router as documents_router
from app.api.v1.routes.health import router as health_router
from app.api.v1.routes.understanding import router as understanding_router
from app.api.v1.routes.workflows import router as workflows_router
from app.api.v1.routes.intelligence import router as intelligence_router
from app.api.v1.routes.results import router as results_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(decisions_router)
api_router.include_router(understanding_router)
api_router.include_router(documents_router)
api_router.include_router(agent_factory_router)
api_router.include_router(workflows_router)
api_router.include_router(intelligence_router)
api_router.include_router(results_router)
