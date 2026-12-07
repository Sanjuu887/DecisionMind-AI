from uuid import uuid4

from app.core.agent_exceptions import (
    AgentPermissionDeniedError,
    AgentSpecificationRejectedError,
)
from app.schemas.agents import (
    AgentSpecification,
    AgentTeamConfiguration,
    AgentTeamSpecification,
    ResolvedAgentConfiguration,
    ValidatedAgentTeam,
)
from app.services.capability_registry import CapabilityRegistry

ABSOLUTE_MAX_TEAM_SIZE = 50
ABSOLUTE_MAX_CAPABILITIES_PER_AGENT = 20
DEFAULT_MAX_TEAM_SIZE = 20
DEFAULT_MAX_CAPABILITIES_PER_AGENT = 8


class AgentFactory:
    def __init__(
        self,
        capability_registry: CapabilityRegistry,
        max_team_size: int = DEFAULT_MAX_TEAM_SIZE,
        max_capabilities_per_agent: int = DEFAULT_MAX_CAPABILITIES_PER_AGENT,
    ) -> None:
        if not 1 <= max_team_size <= ABSOLUTE_MAX_TEAM_SIZE:
            raise ValueError("max_team_size is outside the supported safety limits")
        if not 1 <= max_capabilities_per_agent <= ABSOLUTE_MAX_CAPABILITIES_PER_AGENT:
            raise ValueError(
                "max_capabilities_per_agent is outside the supported safety limits"
            )
        self._capability_registry = capability_registry
        self._max_team_size = max_team_size
        self._max_capabilities_per_agent = max_capabilities_per_agent

    def validate_specification(
        self,
        specification: AgentTeamSpecification,
        granted_permissions: frozenset[str],
    ) -> ValidatedAgentTeam:
        if len(specification.agents) > self._max_team_size:
            raise AgentSpecificationRejectedError(
                "The requested team exceeds the configured size limit"
            )

        agents_by_id: dict[str, AgentSpecification] = {}
        for agent in specification.agents:
            if agent.agent_id in agents_by_id:
                raise AgentSpecificationRejectedError(
                    "Agent identifiers must be unique within a team"
                )
            agents_by_id[agent.agent_id] = agent

        resolved_agents: list[ResolvedAgentConfiguration] = []
        for agent in specification.agents:
            self._validate_dependencies(agent, agents_by_id)
            resolved_agents.append(
                self._resolve_agent(agent, granted_permissions)
            )

        execution_order = self._execution_order(agents_by_id)
        return ValidatedAgentTeam(
            team_name=specification.team_name,
            agents=resolved_agents,
            execution_order=execution_order,
        )

    def create_configuration(
        self,
        specification: AgentTeamSpecification,
        granted_permissions: frozenset[str],
    ) -> AgentTeamConfiguration:
        validated = self.validate_specification(specification, granted_permissions)
        return AgentTeamConfiguration(
            configuration_id=uuid4(),
            **validated.model_dump(),
        )

    def _resolve_agent(
        self,
        agent: AgentSpecification,
        granted_permissions: frozenset[str],
    ) -> ResolvedAgentConfiguration:
        if len(agent.required_capabilities) > self._max_capabilities_per_agent:
            raise AgentSpecificationRejectedError(
                "An agent exceeds the configured capability limit"
            )

        requested_permissions = set(
            agent.permission_boundaries.allowed_permissions
        )
        unknown_permissions = (
            requested_permissions - self._capability_registry.known_permissions
        )
        if unknown_permissions:
            raise AgentSpecificationRejectedError(
                "The specification requests an unknown permission"
            )
        if requested_permissions - granted_permissions:
            raise AgentPermissionDeniedError(
                "The authenticated user is not authorized for a requested permission"
            )

        capabilities = self._capability_registry.resolve_requested(
            agent.required_capabilities
        )
        capability_permissions = {
            permission
            for capability in capabilities
            for permission in capability.permission_requirements
        }
        if capability_permissions - requested_permissions:
            raise AgentPermissionDeniedError(
                "The agent permission boundary does not include required capabilities"
            )
        if capability_permissions - granted_permissions:
            raise AgentPermissionDeniedError(
                "The authenticated user is not authorized for a required capability"
            )

        return ResolvedAgentConfiguration(
            specification=agent,
            resolved_capabilities=capabilities,
        )

    @staticmethod
    def _validate_dependencies(
        agent: AgentSpecification,
        agents_by_id: dict[str, AgentSpecification],
    ) -> None:
        for dependency in agent.dependencies:
            if dependency == agent.agent_id or dependency not in agents_by_id:
                raise AgentSpecificationRejectedError(
                    "Agent dependencies must reference a different agent in the same team"
                )

    @staticmethod
    def _execution_order(
        agents_by_id: dict[str, AgentSpecification],
    ) -> list[str]:
        remaining = set(agents_by_id)
        ordered: list[str] = []
        while remaining:
            ready = sorted(
                (
                    agent_id
                    for agent_id in remaining
                    if set(agents_by_id[agent_id].dependencies).isdisjoint(remaining)
                ),
                key=lambda agent_id: (
                    agents_by_id[agent_id].execution_priority,
                    agent_id,
                ),
            )
            if not ready:
                raise AgentSpecificationRejectedError(
                    "Agent dependencies must not contain a cycle"
                )
            ordered.extend(ready)
            remaining.difference_update(ready)
        return ordered
