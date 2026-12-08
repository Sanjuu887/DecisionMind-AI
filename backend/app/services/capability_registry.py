from __future__ import annotations

from collections.abc import Iterable

from app.core.agent_exceptions import (
    CapabilityNotFoundError,
    CapabilityUnavailableError,
    UnknownCapabilityRequestError,
)
from app.schemas.agents import CapabilityDefinition, ContractField, DataContract

KNOWN_PERMISSION_IDS = frozenset(
    {
        "agent.configuration.validate",
        "decision.context.read",
        "knowledge.document.read",
        "knowledge.dataset.read",
        "research.external.read",
        "analysis.calculate",
        "analysis.verify",
    }
)
AUTHENTICATED_USER_PERMISSION_GRANTS = frozenset(
    {"agent.configuration.validate"}
)
WORKFLOW_USER_PERMISSION_GRANTS = AUTHENTICATED_USER_PERMISSION_GRANTS | frozenset(
    {
        "decision.context.read",
        "knowledge.document.read",
        "knowledge.dataset.read",
        "analysis.calculate",
        "analysis.verify",
    }
)


class DuplicateCapabilityRegistrationError(ValueError):
    pass


class CapabilityRegistry:
    def __init__(
        self,
        capabilities: Iterable[CapabilityDefinition] = (),
        known_permissions: frozenset[str] = KNOWN_PERMISSION_IDS,
    ) -> None:
        self._known_permissions = known_permissions
        self._capabilities: dict[str, CapabilityDefinition] = {}
        for capability in capabilities:
            self.register(capability)

    def register(self, capability: CapabilityDefinition) -> None:
        if capability.capability_id in self._capabilities:
            raise DuplicateCapabilityRegistrationError(
                "A capability with this identifier is already registered"
            )
        unknown_permissions = (
            set(capability.permission_requirements) - self._known_permissions
        )
        if unknown_permissions:
            raise ValueError("Capability requires an unrecognized permission")
        self._capabilities[capability.capability_id] = capability

    def get(self, capability_id: str) -> CapabilityDefinition:
        capability = self._capabilities.get(capability_id)
        if capability is None:
            raise CapabilityNotFoundError("Capability not found")
        return capability

    def list(
        self, category: str | None = None
    ) -> list[CapabilityDefinition]:
        capabilities = self._capabilities.values()
        if category is not None:
            capabilities = (
                capability
                for capability in capabilities
                if capability.category == category
            )
        return sorted(
            capabilities,
            key=lambda capability: (
                capability.category,
                capability.capability_id,
            ),
        )

    def list_available(
        self, category: str | None = None
    ) -> list[CapabilityDefinition]:
        return [
            capability
            for capability in self.list(category)
            if capability.availability_status == "available"
        ]

    def resolve_requested(
        self, capability_ids: list[str]
    ) -> list[CapabilityDefinition]:
        resolved: list[CapabilityDefinition] = []
        for capability_id in capability_ids:
            capability = self._capabilities.get(capability_id)
            if capability is None:
                raise UnknownCapabilityRequestError(
                    "The specification requests an unknown capability"
                )
            if capability.availability_status != "available":
                raise CapabilityUnavailableError(
                    "The specification requests an unavailable capability"
                )
            resolved.append(capability)
        return resolved

    @property
    def known_permissions(self) -> frozenset[str]:
        return self._known_permissions


def build_default_capability_registry() -> CapabilityRegistry:
    def capability(
        capability_id: str,
        name: str,
        description: str,
        category: str,
        output_field: str,
        permissions: list[str],
        execution_status: str,
        restrictions: list[str],
    ) -> CapabilityDefinition:
        return CapabilityDefinition(
            capability_id=capability_id,
            name=name,
            description=description,
            category=category,
            input_schema=DataContract(
                fields=[
                    ContractField(
                        name="decision_context",
                        type="string",
                        description="Serialized confirmed decision context.",
                    ),
                    ContractField(
                        name="dependency_results",
                        type="string",
                        description="Serialized prerequisite results.",
                    ),
                ]
            ),
            output_schema=DataContract(
                fields=[
                    ContractField(
                        name=output_field,
                        type="string",
                        description="A bounded structured JSON result serialized as text.",
                    )
                ]
            ),
            permission_requirements=permissions,
            execution_restrictions=restrictions,
            availability_status="available",
            execution_status=execution_status,
            version="1.0.0",
        )

    return CapabilityRegistry(
        capabilities=(
            CapabilityDefinition(
                capability_id="structured_output_contract",
                name="Structured output contract",
                description=(
                    "Allows a validated agent configuration to declare a "
                    "bounded structured output contract."
                ),
                category="configuration",
                input_schema=DataContract(
                    fields=[
                        ContractField(
                            name="contract_field_count",
                            type="integer",
                            description="Number of declared output fields.",
                        )
                    ]
                ),
                output_schema=DataContract(
                    fields=[
                        ContractField(
                            name="configuration_validated",
                            type="boolean",
                            description=(
                                "Whether the output contract passed configuration validation."
                            ),
                        )
                    ]
                ),
                permission_requirements=["agent.configuration.validate"],
                execution_restrictions=[
                    "Configuration validation only; no agent or model execution.",
                    "No external tools, network access, or filesystem access.",
                ],
                availability_status="available",
                execution_status="configuration_only",
                version="1.0.0",
            ),
            capability(
                "local_llm_reasoning",
                "Local LLM structured reasoning",
                "Requests bounded structured reasoning from the configured local Ollama model.",
                "inference",
                "reasoning",
                ["agent.configuration.validate", "decision.context.read"],
                "implemented",
                ["Shared local inference model; no paid provider fallback.", "Timeout and concurrency bounded."],
            ),
            capability(
                "evidence_retrieval",
                "Evidence retrieval",
                "Retrieves owner-scoped Knowledge Base evidence and eligible public research results.",
                "evidence",
                "evidence",
                ["decision.context.read", "knowledge.document.read"],
                "implemented",
                [
                    "Knowledge Base results are limited to the task attachments and the owner's indexed documents.",
                    "Public search is deterministic by task type and disabled unless configured.",
                    "No private document contents are sent to public search providers.",
                ],
            ),
            capability(
                "dataset_analysis",
                "Dataset analysis",
                "Performs deterministic CSV/XLSX descriptive analysis.",
                "analysis",
                "analysis",
                ["decision.context.read", "knowledge.dataset.read", "analysis.calculate"],
                "implemented",
                ["Calculations are deterministic.", "Original dataset bytes are not modified."],
            ),
            capability(
                "risk_identification",
                "Risk identification",
                "Identifies bounded risks from supplied decision and evidence context.",
                "critique",
                "risks",
                ["decision.context.read"],
                "implemented",
                ["No external execution.", "Unsupported claims remain unresolved."],
            ),
            capability(
                "alternative_comparison",
                "Alternative comparison",
                "Compares the supplied alternatives without selecting a final decision.",
                "analysis",
                "alternative_comparison",
                ["decision.context.read"],
                "implemented",
                ["No final recommendation or trust score."],
            ),
            capability(
                "contradiction_detection",
                "Contradiction detection",
                "Detects contradictions between supplied context and evidence.",
                "critique",
                "contradictions",
                ["decision.context.read", "knowledge.document.read"],
                "implemented",
                ["Evidence references must remain bounded."],
            ),
            capability(
                "verification",
                "Independent verification",
                "Checks result consistency, evidence references and unresolved uncertainties.",
                "verification",
                "verification",
                ["decision.context.read", "analysis.verify"],
                "implemented",
                ["Verification does not guarantee correctness.", "No approval-only behavior."],
            ),
            capability(
                "critic_review",
                "Critic review",
                "Reviews completed specialist findings and requests bounded, targeted re-analysis when resolvable.",
                "critique",
                "critic_review",
                ["decision.context.read", "analysis.verify"],
                "implemented",
                [
                    "Reviews only supplied task context and persisted specialist outputs.",
                    "Requests at most one bounded re-analysis wave.",
                    "Does not replace evidence verification or guarantee correctness.",
                ],
            ),
        )
    )
