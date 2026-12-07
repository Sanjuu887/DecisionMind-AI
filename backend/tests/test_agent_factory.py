import pytest
from pydantic import ValidationError

from app.core.agent_exceptions import (
    AgentPermissionDeniedError,
    AgentSpecificationRejectedError,
    CapabilityUnavailableError,
    UnknownCapabilityRequestError,
)
from app.schemas.agents import (
    AgentSpecification,
    AgentTeamSpecification,
    CapabilityDefinition,
    ContractField,
    DataContract,
    PermissionBoundaries,
    ResourceConstraints,
)
from app.services.agent_factory import AgentFactory
from app.services.capability_registry import (
    CapabilityRegistry,
    DuplicateCapabilityRegistrationError,
    build_default_capability_registry,
)

GRANTED_PERMISSIONS = frozenset({"agent.configuration.validate"})


def contract(name: str = "value") -> DataContract:
    return DataContract(
        fields=[
            ContractField(
                name=name,
                type="string",
                description=f"Structured {name} field.",
            )
        ]
    )


def agent(
    agent_id: str,
    role: str = "Decision Analyst",
    capabilities: list[str] | None = None,
    dependencies: list[str] | None = None,
    permissions: list[str] | None = None,
    priority: int = 50,
) -> AgentSpecification:
    return AgentSpecification(
        agent_id=agent_id,
        display_name=f"{role} profile",
        professional_role=role,
        description=f"Provides a {role.lower()} perspective.",
        responsibility="Assess the decision from the assigned professional perspective.",
        objective="Return a bounded, evidence-aware analysis.",
        task_scope=["Review the supplied decision context."],
        required_capabilities=capabilities or [],
        input_contract=contract("decision_context"),
        output_contract=contract("findings"),
        dependencies=dependencies or [],
        execution_priority=priority,
        permission_boundaries=PermissionBoundaries(
            allowed_permissions=permissions or []
        ),
    )


def capability(
    capability_id: str,
    *,
    availability: str = "available",
    execution: str = "configuration_only",
    requirements: list[str] | None = None,
    category: str = "analysis",
) -> CapabilityDefinition:
    return CapabilityDefinition(
        capability_id=capability_id,
        name=f"{capability_id.replace('_', ' ').title()}",
        description="A bounded capability definition used for registry validation.",
        category=category,
        input_schema=contract("input"),
        output_schema=contract("output"),
        permission_requirements=requirements or [],
        execution_restrictions=["Configuration metadata only."],
        availability_status=availability,
        execution_status=execution,
        version="1.0.0",
    )


def team(*agents: AgentSpecification) -> AgentTeamSpecification:
    return AgentTeamSpecification(team_name="Dynamic team", agents=list(agents))


def test_factory_accepts_arbitrary_roles_and_returns_configuration_only() -> None:
    factory = AgentFactory(build_default_capability_registry())
    specification = team(
        agent(
            "market-view",
            role="Customer Demand Researcher",
            capabilities=["structured_output_contract"],
            permissions=["agent.configuration.validate"],
        ),
        agent("infrastructure-view", role="Campus Infrastructure Planner"),
    )

    configuration = factory.create_configuration(
        specification, GRANTED_PERMISSIONS
    )

    assert [item.specification.professional_role for item in configuration.agents] == [
        "Customer Demand Researcher",
        "Campus Infrastructure Planner",
    ]
    assert configuration.agents[0].resolved_capabilities[0].execution_status == (
        "configuration_only"
    )
    assert configuration.execution_status == "configuration_only"
    assert configuration.execution_order == ["infrastructure-view", "market-view"]


def test_factory_orders_dependencies_before_priority() -> None:
    factory = AgentFactory(build_default_capability_registry())
    specification = team(
        agent("dependent", dependencies=["prerequisite"], priority=1),
        agent("prerequisite", priority=90),
        agent("independent", priority=5),
    )

    validated = factory.validate_specification(specification, GRANTED_PERMISSIONS)

    assert validated.execution_order == [
        "independent",
        "prerequisite",
        "dependent",
    ]


def test_factory_rejects_duplicate_agent_ids() -> None:
    factory = AgentFactory(build_default_capability_registry())

    with pytest.raises(AgentSpecificationRejectedError, match="identifiers"):
        factory.validate_specification(
            team(agent("reviewer"), agent("reviewer", role="Risk Reviewer")),
            GRANTED_PERMISSIONS,
        )


@pytest.mark.parametrize(
    "specification",
    [
        {"agent_id": "missing-fields"},
        {
            **agent("unsafe").model_dump(),
            "python_code": "raise RuntimeError('must never execute')",
        },
        {
            **agent("bad-metadata").model_dump(),
            "configuration_metadata": {"nested": {"python": "not allowed"}},
        },
    ],
)
def test_agent_specification_rejects_missing_or_unsafe_fields(
    specification: dict,
) -> None:
    with pytest.raises(ValidationError):
        AgentSpecification.model_validate(specification)


def test_contract_schema_requires_unique_supported_fields() -> None:
    with pytest.raises(ValidationError, match="unique"):
        DataContract(fields=[ContractField(name="value", type="string", description="A value"), ContractField(name="value", type="integer", description="Duplicate.")])
    with pytest.raises(ValidationError, match="item_type"):
        ContractField(name="items", type="array", description="Array field.")
    with pytest.raises(ValidationError):
        ContractField(name="extra", type="string", description="Extra.", item_type="string")


def test_required_descriptive_fields_cannot_be_blank_after_trimming() -> None:
    for field_name in (
        "display_name",
        "professional_role",
        "description",
        "responsibility",
        "objective",
    ):
        payload = agent("blank-field").model_dump()
        payload[field_name] = "   "
        with pytest.raises(ValidationError):
            AgentSpecification.model_validate(payload)

    with pytest.raises(ValidationError):
        AgentTeamSpecification(team_name="  ", agents=[agent("valid")])
    with pytest.raises(ValidationError):
        ContractField(name="valid", type="string", description="   ")


def test_resource_constraints_enforce_schema_bounds() -> None:
    with pytest.raises(ValidationError):
        ResourceConstraints(max_input_tokens=0)
    with pytest.raises(ValidationError):
        ResourceConstraints(max_output_tokens=32_001)
    with pytest.raises(ValidationError):
        ResourceConstraints(timeout_seconds=901)


def test_agent_factory_rejects_unknown_and_disabled_capabilities() -> None:
    registry = build_default_capability_registry()
    factory = AgentFactory(registry)

    with pytest.raises(UnknownCapabilityRequestError):
        factory.validate_specification(
            team(agent("unknown", capabilities=["not_registered"])),
            GRANTED_PERMISSIONS,
        )

    registry.register(
        capability(
            "disabled_research",
            availability="disabled",
            execution="not_implemented",
        )
    )
    with pytest.raises(CapabilityUnavailableError):
        factory.validate_specification(
            team(agent("disabled", capabilities=["disabled_research"])),
            GRANTED_PERMISSIONS,
        )


def test_agent_factory_rejects_ungranted_and_missing_capability_permissions() -> None:
    factory = AgentFactory(build_default_capability_registry())

    with pytest.raises(AgentPermissionDeniedError):
        factory.validate_specification(
            team(
                agent(
                    "ungranted",
                    permissions=["decision.context.read"],
                )
            ),
            GRANTED_PERMISSIONS,
        )
    with pytest.raises(AgentPermissionDeniedError):
        factory.validate_specification(
            team(
                agent(
                    "missing-boundary",
                    capabilities=["structured_output_contract"],
                )
            ),
            GRANTED_PERMISSIONS,
        )
    with pytest.raises(ValidationError):
        PermissionBoundaries(allowed_permissions=["*"])


def test_factory_enforces_configured_team_and_capability_limits() -> None:
    registry = CapabilityRegistry(
        [
            capability("first_capability"),
            capability("second_capability"),
        ]
    )
    limited_team = AgentFactory(registry, max_team_size=1)
    with pytest.raises(AgentSpecificationRejectedError, match="team"):
        limited_team.validate_specification(
            team(agent("first"), agent("second")), GRANTED_PERMISSIONS
        )

    limited_capabilities = AgentFactory(
        registry, max_capabilities_per_agent=1
    )
    with pytest.raises(AgentSpecificationRejectedError, match="capability limit"):
        limited_capabilities.validate_specification(
            team(
                agent(
                    "too-many",
                    capabilities=["first_capability", "second_capability"],
                )
            ),
            GRANTED_PERMISSIONS,
        )


@pytest.mark.parametrize(
    "specification",
    [
        team(agent("missing", dependencies=["absent"])),
        team(agent("self", dependencies=["self"])),
        team(agent("first", dependencies=["second"]), agent("second", dependencies=["first"])),
    ],
)
def test_factory_rejects_invalid_dependencies_and_cycles(
    specification: AgentTeamSpecification,
) -> None:
    factory = AgentFactory(build_default_capability_registry())

    with pytest.raises(AgentSpecificationRejectedError, match="dependenc"):
        factory.validate_specification(specification, GRANTED_PERMISSIONS)


def test_registry_prevents_duplicates_and_filters_categories() -> None:
    capability_definition = capability("market_profile", category="analysis")
    registry = CapabilityRegistry([capability_definition])

    assert registry.get("market_profile") == capability_definition
    assert registry.list(category="analysis") == [capability_definition]
    assert registry.list(category="research") == []
    registry.register(capability("disabled_market_profile", availability="disabled"))
    assert registry.list_available(category="analysis") == [capability_definition]
    with pytest.raises(DuplicateCapabilityRegistrationError):
        registry.register(capability_definition)


def test_registry_rejects_unavailable_status_mismatch_and_unknown_permissions() -> None:
    with pytest.raises(ValidationError, match="cannot be marked available"):
        capability(
            "invalid_availability",
            availability="available",
            execution="not_implemented",
        )
    with pytest.raises(ValueError, match="unrecognized permission"):
        CapabilityRegistry(
            [
                capability(
                    "unknown_permission",
                    requirements=["unregistered.permission"],
                )
            ]
        )
