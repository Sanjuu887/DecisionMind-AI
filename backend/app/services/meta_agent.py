from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.schemas.agents import (
    AgentSpecification,
    AgentTeamSpecification,
    DataContract,
    PermissionBoundaries,
)

from app.services.capability_registry import CapabilityRegistry
from app.services.intelligence import InferenceService


class PlannedAgent(BaseModel):
    agent_id: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=2, max_length=120)
    role: str = Field(min_length=2, max_length=120)
    responsibility: str = Field(min_length=1, max_length=2000)
    objective: str = Field(min_length=1, max_length=2000)
    task_scope: list[str] = Field(min_length=1, max_length=16)
    required_capabilities: list[str] = Field(min_length=1, max_length=8)
    dependencies: list[str] = Field(default_factory=list, max_length=50)
    execution_priority: int = Field(default=50, ge=1, le=100)


class MetaAgentPlan(BaseModel):
    team_name: str = Field(min_length=2, max_length=120)
    agents: list[PlannedAgent] = Field(min_length=1, max_length=20)

    def to_team_specification(
        self,
        capability_registry: CapabilityRegistry,
    ) -> AgentTeamSpecification:
        original_ids = [planned.agent_id for planned in self.agents]
        if len(original_ids) != len(set(original_ids)):
            raise ValueError("The Meta-Agent plan contains duplicate agent identifiers")
        normalized_ids: dict[str, str] = {}
        used_ids: set[str] = set()
        for original_id in original_ids:
            normalized = re.sub(r"[^a-z0-9_-]+", "-", original_id.casefold()).strip("-")
            if not normalized or not ("a" <= normalized[0] <= "z"):
                normalized = f"agent-{normalized}"
            if len(normalized) < 2:
                normalized = f"agent-{normalized}"
            normalized = normalized[:64]
            base = normalized
            suffix_number = 2
            while normalized in used_ids:
                suffix = f"-{suffix_number}"
                normalized = f"{base[: 64 - len(suffix)].rstrip('_-')}{suffix}"
                suffix_number += 1
            normalized_ids[original_id] = normalized
            used_ids.add(normalized)

        planned_by_id = {agent.agent_id: agent for agent in self.agents}
        visited: set[str] = set()
        visiting: set[str] = set()

        def visit(agent_id: str) -> None:
            if agent_id in visiting:
                raise ValueError("The Meta-Agent plan contains cyclic dependencies")
            if agent_id in visited:
                return
            visiting.add(agent_id)
            for dependency in planned_by_id[agent_id].dependencies:
                if dependency not in planned_by_id:
                    raise ValueError(
                        "The Meta-Agent plan references an unknown dependency"
                    )
                visit(dependency)
            visiting.remove(agent_id)
            visited.add(agent_id)

        for original_id in original_ids:
            visit(original_id)

        agents: list[AgentSpecification] = []
        for planned in self.agents:
            dependencies = [
                normalized_ids[dependency]
                for dependency in planned.dependencies
            ]
            capabilities = [
                capability_registry.get(capability_id)
                for capability_id in planned.required_capabilities
            ]
            input_fields = {
                field.name: field
                for capability in capabilities
                for field in capability.input_schema.fields
            }
            output_fields = {
                field.name: field
                for capability in capabilities
                for field in capability.output_schema.fields
            }
            permissions = list(
                dict.fromkeys(
                    permission
                    for capability in capabilities
                    for permission in capability.permission_requirements
                )
            )
            agents.append(
                AgentSpecification(
                    agent_id=normalized_ids[planned.agent_id],
                    display_name=planned.display_name,
                    professional_role=planned.role,
                    description=f"Reviews the supplied task from a {planned.role} perspective.",
                    responsibility=planned.responsibility,
                    objective=planned.objective,
                    task_scope=planned.task_scope,
                    required_capabilities=planned.required_capabilities,
                    input_contract=DataContract(fields=list(input_fields.values())),
                    output_contract=DataContract(fields=list(output_fields.values())),
                    dependencies=dependencies,
                    execution_priority=planned.execution_priority,
                    permission_boundaries=PermissionBoundaries(
                        allowed_permissions=permissions
                    ),
                )
            )
        return AgentTeamSpecification(team_name=self.team_name, agents=agents)


class MetaAgentPlanner:
    def __init__(self, inference: InferenceService) -> None:
        self.inference = inference

    async def plan(
        self,
        decision_context: dict[str, object],
        available_capabilities: list[str],
    ) -> MetaAgentPlan:
        prompt = (
            "Create a bounded dynamic specialist team for the supplied task. "
            "Do not use fixed role names. "
            "Use the declared task complexity and every relevant domain to select "
            "the specialists; multi-domain tasks need complementary perspectives, "
            "not duplicate generic analysts. "
            "Only use capabilities from this allowlist: "
            f"{available_capabilities}. "
            "Every agent must have a role, responsibility, objective, and required_capabilities. "
            "Select only the specialists needed for the task intent. Research, data analysis, "
            "or multi-alternative decision tasks require an independent verification specialist "
            "when the verification capability is available. The verifier must depend on the "
            "other specialists and check evidence references, objective/constraint coverage, "
            "contradictions, and calculations where applicable. "
            "Return JSON only.\n"
            f"Task context: {decision_context}"
        )
        try:
            result = await self.inference.generate_structured(prompt, MetaAgentPlan)
        except Exception as exc:
            raise RuntimeError("The Meta-Agent could not plan the specialist team") from exc
        if isinstance(result, MetaAgentPlan):
            for agent in result.agents:
                unknown = set(agent.required_capabilities) - set(available_capabilities)
                if unknown:
                    raise RuntimeError(
                        "The Meta-Agent requested capabilities outside the allowlist"
                    )
                role_description = f"{agent.display_name} {agent.role}"
                if (
                    "critic_review" in available_capabilities
                    and re.search(
                        r"\b(?:critic|quality control)\b",
                        role_description,
                        flags=re.IGNORECASE,
                    )
                    and "critic_review" not in agent.required_capabilities
                ):
                    agent.required_capabilities = ["critic_review"]
                if (
                    "verification" in available_capabilities
                    and "critic_review" not in agent.required_capabilities
                    and re.search(
                        r"\b(?:verification|verifier|validator)\b",
                        role_description,
                        flags=re.IGNORECASE,
                    )
                    and "verification" not in agent.required_capabilities
                ):
                    agent.required_capabilities = ["verification"]
            alternatives = decision_context.get("alternatives")
            task_type = decision_context.get("task_type")
            task_intent = decision_context.get("task_intent")
            intent_complexity = (
                task_intent.get("complexity")
                if isinstance(task_intent, dict)
                else None
            )
            complexity = decision_context.get("complexity", intent_complexity)
            domains = decision_context.get("domains")
            if not isinstance(domains, list) and isinstance(task_intent, dict):
                domains = task_intent.get("domains")
            needs_independent_verification = (
                any(
                    "evidence_retrieval" in agent.required_capabilities
                    for agent in result.agents
                )
                or (
                    (
                        isinstance(alternatives, list)
                        and len(alternatives) > 1
                    )
                    or task_type in {"RESEARCH", "DATA_ANALYSIS"}
                )
            ) and "verification" in available_capabilities
            needs_critic = (
                complexity == "COMPLEX"
                or isinstance(domains, list) and len(domains) > 1
                or isinstance(alternatives, list) and len(alternatives) > 1
            ) and "critic_review" in available_capabilities
            if needs_independent_verification and not any(
                "verification" in agent.required_capabilities
                for agent in result.agents
            ):
                if len(result.agents) >= 20:
                    raise RuntimeError(
                        "The Meta-Agent plan has no room for required independent verification"
                    )
                result.agents.append(
                    PlannedAgent(
                        agent_id="independent-verifier",
                        display_name="Independent Verifier",
                        role="Independent Verification Specialist",
                        responsibility=(
                            "Inspect all prerequisite findings, evidence references, "
                            "objective and constraint coverage, contradictions, and calculations."
                        ),
                        objective=(
                            "Report unsupported conclusions and unresolved inconsistencies "
                            "without producing a recommendation."
                        ),
                        task_scope=[
                            "Independently check only persisted prerequisite outputs and authorized evidence."
                        ],
                        required_capabilities=["verification"],
                        dependencies=[agent.agent_id for agent in result.agents],
                        execution_priority=100,
                    )
                )
            if needs_critic and not any(
                "critic_review" in agent.required_capabilities
                for agent in result.agents
            ):
                if len(result.agents) >= 20:
                    raise RuntimeError(
                        "The specialist plan has no room for the required Critic."
                    )
                result.agents.append(
                    PlannedAgent(
                        agent_id="quality-critic",
                        display_name="Quality Critic",
                        role="Critic Specialist",
                        responsibility=(
                            "Assess objective coverage, evidence support, numerical "
                            "consistency, disagreements, missing information, assumptions, "
                            "recommendations, and uncertainty."
                        ),
                        objective=(
                            "Report material issues and request targeted re-analysis only "
                            "when one bounded rerun can resolve the issue."
                        ),
                        task_scope=[
                            "Use only the original task and persisted specialist outputs.",
                            "Never request a second critique or an unbounded workflow loop.",
                        ],
                        required_capabilities=["critic_review"],
                        execution_priority=95,
                    )
                )
            verification_ids = {
                agent.agent_id
                for agent in result.agents
                if "verification" in agent.required_capabilities
            }
            risk_ids = {
                agent.agent_id
                for agent in result.agents
                if "risk_identification" in agent.required_capabilities
            }
            critic_ids = {
                agent.agent_id
                for agent in result.agents
                if "critic_review" in agent.required_capabilities
            }
            analysis_ids = [
                agent.agent_id
                for agent in result.agents
                if agent.agent_id
                not in verification_ids | risk_ids | critic_ids
            ]
            for agent in result.agents:
                if agent.agent_id in verification_ids:
                    agent.dependencies = [
                        candidate.agent_id
                        for candidate in result.agents
                        if candidate.agent_id
                        not in verification_ids | critic_ids
                    ]
                elif agent.agent_id in critic_ids:
                    agent.dependencies = [
                        candidate.agent_id
                        for candidate in result.agents
                        if candidate.agent_id not in critic_ids
                    ]
                elif agent.agent_id in risk_ids:
                    agent.dependencies = analysis_ids
                else:
                    agent.dependencies = [
                        dependency
                        for dependency in agent.dependencies
                        if dependency
                        not in verification_ids | risk_ids | critic_ids
                    ]
            return result
        raise RuntimeError("The Meta-Agent returned an invalid plan")
