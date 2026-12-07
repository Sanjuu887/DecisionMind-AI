from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.dependencies.request import get_current_user
from app.models.auth import User
from app.schemas.agents import (
    AgentTeamConfiguration,
    AgentTeamSpecification,
    CapabilityDefinition,
    ValidatedAgentTeam,
)
from app.services.agent_factory import AgentFactory
from app.services.capability_registry import (
    CapabilityRegistry,
    WORKFLOW_USER_PERMISSION_GRANTS,
    build_default_capability_registry,
)

router = APIRouter(prefix="/agent-factory", tags=["agent-factory"])
CurrentUserDependency = Annotated[User, Depends(get_current_user)]


@lru_cache(maxsize=1)
def get_capability_registry() -> CapabilityRegistry:
    return build_default_capability_registry()


def get_agent_factory(
    registry: Annotated[CapabilityRegistry, Depends(get_capability_registry)],
) -> AgentFactory:
    return AgentFactory(registry)


def get_agent_permission_grants(
    _: CurrentUserDependency,
) -> frozenset[str]:
    return WORKFLOW_USER_PERMISSION_GRANTS


CapabilityRegistryDependency = Annotated[
    CapabilityRegistry, Depends(get_capability_registry)
]
AgentFactoryDependency = Annotated[AgentFactory, Depends(get_agent_factory)]
AgentPermissionsDependency = Annotated[
    frozenset[str], Depends(get_agent_permission_grants)
]


@router.get(
    "/capabilities",
    response_model=list[CapabilityDefinition],
    dependencies=[Depends(get_agent_permission_grants)],
)
def list_capabilities(
    registry: CapabilityRegistryDependency,
    category: Annotated[str | None, Query(max_length=64)] = None,
) -> list[CapabilityDefinition]:
    return registry.list_available(category)


@router.get(
    "/capabilities/{capability_id}",
    response_model=CapabilityDefinition,
    dependencies=[Depends(get_agent_permission_grants)],
)
def get_capability(
    capability_id: str,
    registry: CapabilityRegistryDependency,
) -> CapabilityDefinition:
    return registry.get(capability_id)


@router.post("/validate", response_model=ValidatedAgentTeam)
def validate_agent_team(
    specification: AgentTeamSpecification,
    factory: AgentFactoryDependency,
    permissions: AgentPermissionsDependency,
) -> ValidatedAgentTeam:
    return factory.validate_specification(specification, permissions)


@router.post("/configurations", response_model=AgentTeamConfiguration)
def create_agent_configuration(
    specification: AgentTeamSpecification,
    factory: AgentFactoryDependency,
    permissions: AgentPermissionsDependency,
) -> AgentTeamConfiguration:
    return factory.create_configuration(specification, permissions)
