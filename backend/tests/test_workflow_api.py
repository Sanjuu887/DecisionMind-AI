import asyncio
import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.api.v1.routes import workflows
from app.api.v1.routes.agent_factory import get_capability_registry
from app.api.v1.routes.workflows import (
    _deterministic_dataset_totals_answer,
    _is_scholarly_research,
    _requests_official_sources,
    _requests_peer_reviewed_sources,
    _research_search_query,
    _serialize_bounded_evidence,
    _unassessable_feasibility_answer,
    _unresolved_feasibility_cost_gaps,
    get_capability_handler_registry,
)
from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db_session
from app.dependencies.request import get_app_settings
from app.main import app
from app.models.decision import Decision
from app.models.understanding import DecisionUnderstanding
from app.models.workflows import WorkflowEvent, WorkflowRun, WorkflowTask
from app.schemas.agents import (
    AgentSpecification,
    CapabilityDefinition,
    ContractField,
    DataContract,
    ResolvedAgentConfiguration,
)
from app.schemas.tasks import GeneralTaskAnswer
from app.services.analysis import analyze_uploaded_dataset
from app.services.capability_executor import (
    CapabilityExecutionContext,
    CapabilityHandlerRegistry,
    CapabilityHandlerResult,
    validate_contract,
)
from app.services.capability_registry import (
    CapabilityRegistry,
    build_default_capability_registry,
)


def contract(name: str, field_type: str = "string") -> dict:
    return {
        "fields": [
            {
                "name": name,
                "type": field_type,
                "description": f"Structured {name} field.",
            }
        ]
    }


def test_scholarly_provider_requires_explicit_academic_scope() -> None:
    assert not _is_scholarly_research(
        "Research current public sources about FastAPI lifespan guidance."
    )
    assert _requests_official_sources(
        "Find official government guidance for Portland food carts."
    )
    assert _requests_peer_reviewed_sources(
        "Find peer-reviewed studies about mobile food carts."
    )


def test_research_query_uses_concise_goal_and_keeps_clarification_context() -> None:
    assert (
        _research_search_query(
            "A long prompt containing search instructions and output requirements.",
            {
                "title": "Find food-truck customer satisfaction studies since 2020",
                "goal": "Return eligible articles with title and year",
            },
            "Focus on Malaysia",
        )
        == "Find food-truck customer satisfaction studies since 2020 Focus on Malaysia"
    )


def test_evidence_output_is_bounded_to_agent_contract_and_retains_references() -> None:
    evidence_items = [
        {
            "document_id": f"document-{index}",
            "document_name": "DecisionMindAI.pdf",
            "chunk_id": f"chunk-{index}",
            "reference": f"document:document-{index}",
            "text": ("Supporting evidence. " * 100),
            "source": {"source": "pdf_page", "page": index + 1},
            "score": 0.9 - index / 100,
            "origin": "direct_evidence",
        }
        for index in range(8)
    ]

    serialized = _serialize_bounded_evidence(evidence_items, [])
    output = {"evidence": serialized}
    validate_contract(
        build_default_capability_registry().get("evidence_retrieval").output_schema,
        output,
        2048,
        "capability output",
    )
    decoded = json.loads(serialized)

    assert decoded["items"]
    assert all(item["reference"].startswith("document:") for item in decoded["items"])
    assert any("shortened" in item for item in decoded["limitations"])
    assert (
        len(
            json.dumps(output, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        )
        <= 8192
    )


def test_local_reasoning_prompt_includes_only_current_task_and_agent_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts: list[str] = []

    class Inference:
        async def status(self) -> dict[str, bool]:
            return {"available": True, "model_available": True}

        async def generate_structured(self, prompt, response_model):
            assert response_model is GeneralTaskAnswer
            prompts.append(prompt)
            return GeneralTaskAnswer(
                answer="Compare startup costs using only the supplied evidence.",
                limitations=["Actual startup costs were not provided."],
            )

    def create_inference(*args):
        assert len(args) == 2
        return Inference()

    monkeypatch.setattr(workflows, "InferenceService", create_inference)
    get_capability_handler_registry.cache_clear()
    try:
        handler = get_capability_handler_registry().get("local_llm_reasoning")
        assert handler is not None
        context = CapabilityExecutionContext(
            workflow_run_id=uuid4(),
            workflow_task_id=uuid4(),
            owner_id=uuid4(),
            decision_id=None,
            general_task_id=uuid4(),
            agent_id="cost-analysis",
            capability_id="local_llm_reasoning",
            attempt=1,
            idempotency_key=uuid4(),
            allowed_evidence_references=frozenset(),
        )
        result = asyncio.run(
            handler(
                {
                    "decision_context": json.dumps(
                        {
                            "problem_statement": "Compare a neighborhood coffee shop and a mobile coffee cart.",
                            "additional_context": "The budget and location are not yet known.",
                            "task_intent": {
                                "information_states": [
                                    {
                                        "topic": "budget",
                                        "status": "CANNOT_PROVIDE",
                                        "necessity": "OPTIONAL",
                                    },
                                    {
                                        "topic": "location",
                                        "status": "NOT_DECIDED",
                                        "necessity": "OPTIONAL",
                                    },
                                ]
                            },
                            "agent_specification": {
                                "role": "Cost analyst",
                                "objective": "Identify cost categories without inventing amounts.",
                                "task_scope": [
                                    "Use only this task's context and evidence."
                                ],
                            },
                        }
                    ),
                    "dependency_results": "[]",
                },
                context,
            )
        )
    finally:
        get_capability_handler_registry.cache_clear()

    assert "Compare a neighborhood coffee shop and a mobile coffee cart." in prompts[0]
    assert "The budget and location are not yet known." in prompts[0]
    assert "Identify cost categories without inventing amounts." in prompts[0]
    assert "Never request NOT_DECIDED or CANNOT_PROVIDE information again" in prompts[0]
    assert "not a reason to refuse the entire task" in prompts[0]
    assert "labeled as assumptions" in prompts[0]
    assert "No prior task context" not in prompts[0]
    assert result.output["reasoning"]


def test_feasibility_result_is_withheld_when_cost_gaps_have_no_evidence() -> None:
    context = {
        "problem_statement": "Assess feasibility of a small business pilot with a fixed budget.",
        "task_intent": {
            "missing_information": [
                "Kitchen rental cost",
                "Ingredient prices",
                "Pilot duration",
            ]
        },
    }

    assert _unresolved_feasibility_cost_gaps(context, []) == [
        "Kitchen rental cost",
        "Ingredient prices",
    ]
    assert _unresolved_feasibility_cost_gaps(
        context,
        [
            {
                "output": {
                    "evidence": json.dumps(
                        {
                            "items": [
                                {"text": "Retrieved rental rates and ingredient costs."}
                            ]
                        }
                    )
                }
            }
        ],
    ) == ["Kitchen rental cost", "Ingredient prices"]
    evidenced_context = {
        **context,
        "additional_context": (
            "Kitchen rental cost: INR 30,000 monthly. Ingredient cost per meal: INR 60."
        ),
    }
    assert _unresolved_feasibility_cost_gaps(evidenced_context, []) == []
    assert _is_scholarly_research(
        "Compare peer-reviewed academic literature about multi-agent systems."
    )
    assert _is_scholarly_research(
        "Research multi-agent systems and identify research gaps."
    )


def test_budget_adequacy_requires_cost_evidence_even_without_classifier_gaps() -> None:
    context = {
        "problem_statement": (
            "Can I start a neighborhood coffee shop or mobile coffee cart with $25,000?"
        ),
        "task_intent": {"task_type": "COMPARISON", "missing_information": []},
    }

    assert _unresolved_feasibility_cost_gaps(context, []) == [
        "Total startup costs for each alternative",
        "Recurring operating costs for each alternative",
        "Expected revenue or cash flow for each alternative",
    ]
    supported_context = {
        **context,
        "additional_context": (
            "Estimated startup costs: $20,000. "
            "Recurring operating costs: $3,000 monthly. "
            "Expected revenue: $5,000 monthly."
        ),
    }
    assert _unresolved_feasibility_cost_gaps(supported_context, []) == []


def test_closed_budget_does_not_block_broader_feasibility_comparison() -> None:
    context = {
        "problem_statement": (
            "Compare feasibility of opening a coffee shop and a mobile coffee cart. "
            "I cannot provide a budget."
        ),
        "task_intent": {
            "missing_information": [
                "What is the estimated cost of capital for the business?"
            ],
            "information_states": [
                {
                    "topic": "budget",
                    "status": "CANNOT_PROVIDE",
                    "necessity": "OPTIONAL",
                },
                {
                    "topic": "location",
                    "status": "NOT_DECIDED",
                    "necessity": "OPTIONAL",
                },
            ],
        },
    }

    assert _unresolved_feasibility_cost_gaps(context, []) == []


def test_unassessable_feasibility_result_does_not_invent_a_budget_cap() -> None:
    answer = _unassessable_feasibility_answer(["Startup budget", "Expected revenue"])

    assert "cannot be assessed" in answer.answer
    assert "budget cap" not in answer.answer.casefold()
    assert answer.sections[1].content == "Startup budget; Expected revenue"
    assert answer.limitations == [
        "Not supplied or retrieved: Startup budget",
        "Not supplied or retrieved: Expected revenue",
    ]


def test_dataset_totals_answer_uses_deterministic_group_sums() -> None:
    dataset = analyze_uploaded_dataset(
        "sales.csv",
        b"product,units,revenue\nA,2,20\nB,1,15\nA,3,30\nB,3,45\n",
    )
    dataset_payload = dataset.model_payload()
    dataset_payload["document_id"] = "11111111-1111-4111-8111-111111111111"
    dataset_payload["source_sha256"] = "a" * 64
    context = {
        "problem_statement": (
            "Calculate total units and revenue for each product and overall."
        ),
        "task_intent": {"task_type": "DATA_ANALYSIS"},
    }
    dependencies = [
        {"output": {"analysis": json.dumps({"datasets": [dataset_payload]})}}
    ]

    answer = _deterministic_dataset_totals_answer(context, dependencies)

    assert answer is not None
    assert "product A — units: 5, revenue: 50" in answer.answer
    assert "product B — units: 4, revenue: 60" in answer.answer
    assert "Overall — units: 9, revenue: 110" in answer.answer
    assert any(
        citation.claim == "Overall — units: 9, revenue: 110."
        and citation.reference == "document:11111111-1111-4111-8111-111111111111"
        for citation in answer.citations
    )
    assert answer.limitations == [
        "sales.csv does not specify a currency unit for its financial values."
    ]


def capability_definition(
    capability_id: str = "bounded_analysis",
    *,
    availability: str = "available",
    execution: str = "implemented",
    permission_requirements: list[str] | None = None,
) -> CapabilityDefinition:
    return CapabilityDefinition(
        capability_id=capability_id,
        name="Bounded analysis",
        description="A test-only, deterministic capability.",
        category="analysis",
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
                    name="findings",
                    type="string",
                    description="Bounded finding.",
                )
            ]
        ),
        permission_requirements=permission_requirements or [],
        execution_restrictions=["Receives only the bounded task payload."],
        availability_status=availability,
        execution_status=execution,
        version="1.0.0",
    )


@pytest.fixture
def workflow_api(
    tmp_path,
) -> Iterator[
    tuple[TestClient, sessionmaker, CapabilityRegistry, CapabilityHandlerRegistry]
]:
    engine = create_engine(f"sqlite:///{tmp_path / 'workflow-api.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        environment="test",
        postgres_url="postgresql+psycopg://test:test@127.0.0.1/test",
        jwt_secret="workflow-test-secret-at-least-32-characters",
    )
    registry = CapabilityRegistry(
        [
            *build_default_capability_registry().list(),
            capability_definition(),
        ]
    )
    handlers = CapabilityHandlerRegistry()
    previous_overrides = app.dependency_overrides.copy()

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_capability_registry] = lambda: registry
    app.dependency_overrides[get_capability_handler_registry] = lambda: handlers
    try:
        with TestClient(app) as client:
            yield client, factory, registry, handlers
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        engine.dispose()


def register_user(client: TestClient, label: str) -> tuple[str, UUID]:
    password = f"{uuid4().hex}Aa!"
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": f"Workflow {label}",
            "email": f"workflow-{uuid4().hex}@example.invalid",
            "password": password,
            "confirm_password": password,
        },
    )
    assert registered.status_code == 201
    return registered.json()["access_token"], UUID(registered.json()["user"]["id"])


def test_career_comparison_handler_receives_and_returns_explicit_alternatives() -> None:
    registry = get_capability_handler_registry()
    handler = registry.get("alternative_comparison")
    assert handler is not None
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=None,
        general_task_id=uuid4(),
        agent_id="career-comparison",
        capability_id="alternative_comparison",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset(),
    )
    result = asyncio.run(
        handler(
            {
                "decision_context": json.dumps(
                    {
                        "subject_type": "GENERAL_TASK",
                        "task_type": "COMPARISON",
                        "problem_statement": (
                            "Compare AI Engineer and Software Development Engineer careers "
                            "for a final-year student with six months to prepare."
                        ),
                        "alternatives": [
                            "AI Engineer",
                            "Software Development Engineer",
                        ],
                    }
                ),
                "dependency_results": "[]",
            },
            context,
        )
    )
    comparison = json.loads(result.output["alternative_comparison"])
    assert comparison["alternatives"] == [
        "AI Engineer",
        "Software Development Engineer",
    ]
    assert comparison["recommendation"] is None
    assert comparison["skill_gaps"]
    assert comparison["next_steps"]
    assert comparison["limitations"] == [
        "No uploaded evidence or dataset was supplied."
    ]


def test_business_comparison_does_not_inherit_career_analysis_from_previous_task() -> (
    None
):
    registry = get_capability_handler_registry()
    handler = registry.get("alternative_comparison")
    assert handler is not None
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=None,
        general_task_id=uuid4(),
        agent_id="comparison-analyst",
        capability_id="alternative_comparison",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset(),
    )

    async def run_comparison(decision_context: dict[str, object]) -> dict[str, object]:
        result = await handler(
            {
                "decision_context": json.dumps(decision_context),
                "dependency_results": "[]",
            },
            context,
        )
        return json.loads(result.output["alternative_comparison"])

    asyncio.run(
        run_comparison(
            {
                "task_type": "COMPARISON",
                "problem_statement": "Compare AI Engineer and Software Development Engineer careers.",
                "alternatives": ["AI Engineer", "Software Development Engineer"],
            }
        )
    )
    business_comparison = asyncio.run(
        run_comparison(
            {
                "task_type": "COMPARISON",
                "problem_statement": (
                    "Compare a neighborhood coffee shop and mobile coffee cart "
                    "for startup costs, operations, and risks."
                ),
                "alternatives": [
                    "neighborhood coffee shop",
                    "mobile coffee cart",
                ],
            }
        )
    )
    malformed_comparison = asyncio.run(
        run_comparison(
            {
                "task_type": "COMPARISON",
                "problem_statement": (
                    "I'm deciding whether to open a neighborhood coffee shop or a "
                    "mobile coffee cart. Compare startup costs and risks."
                ),
                "alternatives": [
                    "startup costs",
                    "risks",
                ],
            }
        )
    )

    assert business_comparison["alternatives"] == [
        "neighborhood coffee shop",
        "mobile coffee cart",
    ]
    assert business_comparison["skill_gaps"] == []
    assert business_comparison["next_steps"] == []
    assert not any(
        "career" in str(item).casefold() or "six-month" in str(item).casefold()
        for item in business_comparison.values()
    )
    assert malformed_comparison["alternatives"] == [
        "neighborhood coffee shop",
        "mobile coffee cart",
    ]
    assert malformed_comparison["missing_information"] == []


def test_business_comparison_with_student_context_does_not_emit_career_guidance() -> (
    None
):
    handler = get_capability_handler_registry().get("alternative_comparison")
    assert handler is not None
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=None,
        general_task_id=uuid4(),
        agent_id="comparison-analyst",
        capability_id="alternative_comparison",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset(),
    )
    prompt = (
        "I am deciding whether to open a neighborhood coffee shop or a mobile "
        "coffee cart in Austin. I am a final-year student with $25,000. "
        "Compare startup costs, staffing, permits, and risks. Do not invent "
        "figures or provide career guidance."
    )
    result = asyncio.run(
        handler(
            {
                "decision_context": json.dumps(
                    {
                        "task_type": "COMPARISON",
                        "problem_statement": prompt,
                        "task_intent": {
                            "alternatives": [
                                "startup costs",
                                "neighborhood coffee shop",
                                "mobile coffee cart in Austin",
                            ]
                        },
                        "alternatives": [
                            "startup costs",
                            "neighborhood coffee shop",
                            "mobile coffee cart in Austin",
                        ],
                    }
                ),
                "dependency_results": "[]",
            },
            context,
        )
    )

    comparison = json.loads(result.output["alternative_comparison"])
    assert comparison["alternatives"] == [
        "neighborhood coffee shop",
        "mobile coffee cart",
    ]
    assert comparison["skill_gaps"] == []
    assert comparison["next_steps"] == []


def test_verification_checks_retrieved_evidence_objective_and_conflicts() -> None:
    registry = get_capability_handler_registry()
    handler = registry.get("verification")
    assert handler is not None
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=uuid4(),
        general_task_id=None,
        agent_id="independent-verifier",
        capability_id="verification",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset({"document:doc-1"}),
    )
    dependencies = [
        {
            "agent_id": "evidence-analyst",
            "output": {
                "evidence": json.dumps(
                    {
                        "items": [
                            {
                                "document_id": "doc-1",
                                "text": "North corridor has lower risk and remains within the approved budget.",
                            },
                            {
                                "document_id": "doc-other",
                                "text": "North corridor meets every objective.",
                            },
                        ]
                    }
                )
            },
        }
    ]
    payload = {
        "decision_context": json.dumps(
            {
                "desired_outcome": "Choose the lower-risk corridor.",
                "constraints": ["Remain within the approved budget."],
                "alternatives": ["North corridor", "South corridor"],
            }
        ),
        "dependency_results": json.dumps(dependencies),
    }

    result = asyncio.run(handler(payload, context))
    verification = json.loads(result.output["verification"])
    assert verification["evidence_references_checked"] == 1
    assert verification["objective_addressed"] is True
    assert verification["constraint_addressed"] is True

    dependencies[0]["output"]["evidence"] = json.dumps(
        {
            "items": [
                {
                    "document_id": "doc-1",
                    "text": (
                        "North corridor has lower risk. North corridor has higher risk."
                    ),
                }
            ]
        }
    )
    payload["dependency_results"] = json.dumps(dependencies)
    conflicting_result = asyncio.run(handler(payload, context))
    conflicting = json.loads(conflicting_result.output["verification"])
    assert conflicting["inconsistencies"]
    assert conflicting["evidence_status"] in {"CONTRADICTED", "INSUFFICIENT"}


def test_verification_recognizes_exact_attached_pdf_section_and_page() -> None:
    registry = get_capability_handler_registry()
    handler = registry.get("verification")
    assert handler is not None
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=None,
        general_task_id=uuid4(),
        agent_id="independent-verifier",
        capability_id="verification",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset({"document:doc-1"}),
    )
    prompt = (
        "From the attached DecisionMindAI.pdf, quote verbatim only the text "
        "after '4. Existing Methodology' through 'Final Recommendation'. "
        "Give the PDF page number. Do not summarize or add any other facts."
    )
    passage = (
        "DecisionMind AI | 3\n"
        "4. Existing Methodology\n"
        "Problem → Task Decomposition → Specialized Agents → RAG / Evidence "
        "→ Analysis → Tool\n"
        "Execution → Verification → Final Recommendation\n"
        "5. Advantages of Existing Approaches"
    )
    result = asyncio.run(
        handler(
            {
                "decision_context": json.dumps(
                    {
                        "problem_statement": prompt,
                        "desired_outcome": (
                            "Quote verbatim the Existing Methodology section "
                            "and provide its PDF page."
                        ),
                        "constraints": [],
                        "alternatives": [],
                    }
                ),
                "dependency_results": json.dumps(
                    [
                        {
                            "agent_id": "evidence-analyst",
                            "output": {
                                "evidence": json.dumps(
                                    {
                                        "items": [
                                            {
                                                "document_id": "doc-1",
                                                "source": {
                                                    "source": "pdf_page",
                                                    "page": 3,
                                                },
                                                "text": passage,
                                            }
                                        ]
                                    }
                                )
                            },
                        }
                    ]
                ),
            },
            context,
        )
    )

    verification = json.loads(result.output["verification"])
    assert verification["evidence_references_checked"] == 1
    assert verification["objective_addressed"] is True
    assert verification["evidence_status"] == "SUPPORTED"
    assert verification["claim_assessment"][0]["status"] == "SUPPORTED"


def test_verification_does_not_infer_constraint_coverage_from_a_single_shared_term() -> (
    None
):
    registry = get_capability_handler_registry()
    handler = registry.get("verification")
    assert handler is not None
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=uuid4(),
        general_task_id=None,
        agent_id="independent-verifier",
        capability_id="verification",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset({"document:doc-1"}),
    )
    evidence = (
        "Synthetic test evidence only. The remote product analyst role better meets "
        "the long-term career growth objective because it includes structured "
        "promotion reviews every six months. This fixture makes no claim about "
        "actual compensation, which still needs confirmation."
    )
    result = asyncio.run(
        handler(
            {
                "decision_context": json.dumps(
                    {
                        "desired_outcome": (
                            "long-term career growth while preserving monthly family "
                            "income needed for my budget"
                        ),
                        "constraints": [
                            "preserve monthly family income needed for my budget"
                        ],
                        "alternatives": [
                            "accept the remote product analyst role",
                            "stay in my current hybrid role",
                        ],
                    }
                ),
                "dependency_results": json.dumps(
                    [
                        {
                            "agent_id": "evidence-analyst",
                            "output": {
                                "evidence": json.dumps(
                                    {
                                        "items": [
                                            {
                                                "document_id": "doc-1",
                                                "text": evidence,
                                            }
                                        ]
                                    }
                                )
                            },
                        }
                    ]
                ),
            },
            context,
        )
    )
    verification = json.loads(result.output["verification"])

    assert verification["evidence_references_checked"] == 1
    assert verification["objective_addressed"] is False
    assert verification["constraint_addressed"] is False


def test_verification_does_not_treat_generated_analysis_as_source_evidence() -> None:
    registry = get_capability_handler_registry()
    handler = registry.get("verification")
    assert handler is not None
    reference = "document:doc-1"
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=uuid4(),
        general_task_id=None,
        agent_id="independent-verifier",
        capability_id="verification",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset({reference}),
    )
    result = asyncio.run(
        handler(
            {
                "decision_context": json.dumps(
                    {
                        "desired_outcome": "The plan is financially viable.",
                        "constraints": [],
                        "alternatives": [],
                    }
                ),
                "dependency_results": json.dumps(
                    [
                        {
                            "agent_id": "evidence-analyst",
                            "output": {
                                "evidence": json.dumps(
                                    {
                                        "items": [
                                            {
                                                "document_id": "doc-1",
                                                "text": "The document is a one-page cover sheet.",
                                            }
                                        ]
                                    }
                                ),
                                "analysis": json.dumps(
                                    {"finding": ("The plan is financially viable.")}
                                ),
                            },
                        }
                    ]
                ),
            },
            context,
        )
    )
    verification = json.loads(result.output["verification"])

    assert verification["evidence_status"] == "INSUFFICIENT"
    assert verification["objective_addressed"] is False
    assert verification["evidence_passages_checked"] == 1


def test_verification_counts_only_matching_allowed_public_url_evidence() -> None:
    registry = get_capability_handler_registry()
    handler = registry.get("verification")
    assert handler is not None
    valid_reference = "url:https://multco.us/health/food-carts"
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=uuid4(),
        general_task_id=None,
        agent_id="independent-verifier",
        capability_id="verification",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset({valid_reference}),
    )
    dependencies = [
        {
            "agent_id": "evidence-analyst",
            "output": {
                "evidence": json.dumps(
                    {
                        "items": [
                            {
                                "reference": valid_reference,
                                "url": "https://multco.us/health/food-carts",
                                "text": (
                                    "Multnomah County official government food cart "
                                    "permit requirements."
                                ),
                            },
                            {
                                "reference": valid_reference,
                                "url": "https://example.org/unrelated",
                                "text": "Forged source says all permits are approved.",
                            },
                        ]
                    }
                )
            },
        }
    ]

    result = asyncio.run(
        handler(
            {
                "decision_context": json.dumps(
                    {
                        "desired_outcome": (
                            "Verify official government food cart permit requirements."
                        ),
                        "constraints": [],
                        "alternatives": [],
                    }
                ),
                "dependency_results": json.dumps(dependencies),
            },
            context,
        )
    )
    verification = json.loads(result.output["verification"])

    assert verification["evidence_references_checked"] == 1
    assert verification["evidence_references"] == [valid_reference]
    assert verification["evidence_status"] == "SUPPORTED"


def test_risk_handler_reports_supplied_findings_without_waiting_for_verification() -> (
    None
):
    registry = get_capability_handler_registry()
    handler = registry.get("risk_identification")
    assert handler is not None
    context = CapabilityExecutionContext(
        workflow_run_id=uuid4(),
        workflow_task_id=uuid4(),
        owner_id=uuid4(),
        decision_id=uuid4(),
        general_task_id=None,
        agent_id="risk-review",
        capability_id="risk_identification",
        attempt=1,
        idempotency_key=uuid4(),
        allowed_evidence_references=frozenset({"document:doc-1"}),
    )

    result = asyncio.run(
        handler(
            {
                "decision_context": json.dumps(
                    {"alternatives": ["Option A", "Option B"]}
                ),
                "dependency_results": json.dumps(
                    [
                        {
                            "agent_id": "evidence-analyst",
                            "output": {
                                "evidence": json.dumps(
                                    {
                                        "items": [
                                            {
                                                "document_id": "doc-1",
                                                "text": "No claim is made about compensation.",
                                            }
                                        ]
                                    }
                                )
                            },
                        }
                    ]
                ),
            },
            context,
        )
    )
    risks = json.loads(result.output["risks"])

    assert not any(
        "verification is not available" in item.lower()
        for item in risks["weak_reasoning"]
    )


def create_confirmed_decision(
    client: TestClient,
    factory: sessionmaker,
    token: str,
) -> UUID:
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/decisions",
        headers=headers,
        json={
            "title": "Choose a public transit expansion plan",
            "problem_statement": "Select an accessible expansion option.",
            "desired_outcome": "Improve access within the approved budget.",
            "context": "Two corridor options have been assessed.",
            "alternatives": ["North corridor", "South corridor"],
        },
    )
    assert created.status_code == 201
    decision_id = UUID(created.json()["id"])
    now = datetime.now(timezone.utc)
    with factory() as session:
        decision = session.get(Decision, decision_id)
        assert decision is not None
        session.add(
            DecisionUnderstanding(
                decision_id=decision_id,
                version=1,
                readiness_status="CONFIRMED",
                structured_data={"domain": "transport"},
                user_overrides={},
                confirmed_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    return decision_id


def agent(
    agent_id: str,
    role: str,
    *,
    dependency: str | None = None,
    capabilities: list[str] | None = None,
    permissions: list[str] | None = None,
) -> dict:
    return {
        "agent_id": agent_id,
        "display_name": f"{role} profile",
        "professional_role": role,
        "description": "Applies a distinct professional perspective to the decision.",
        "responsibility": "Review the supplied decision context.",
        "objective": "Produce bounded, structured findings.",
        "task_scope": ["Assess the supplied decision and prerequisite results."],
        "required_capabilities": capabilities or ["bounded_analysis"],
        "input_contract": {
            "fields": [
                {
                    "name": "decision_context",
                    "type": "string",
                    "description": "Serialized confirmed decision context.",
                },
                {
                    "name": "dependency_results",
                    "type": "string",
                    "description": "Serialized prerequisite results.",
                },
            ]
        },
        "output_contract": contract("findings"),
        "dependencies": [dependency] if dependency else [],
        "permission_boundaries": {"allowed_permissions": permissions or []},
    }


def start_payload(idempotency_key: UUID, agents: list[dict]) -> dict:
    return {
        "idempotency_key": str(idempotency_key),
        "team": {"team_name": "Decision-specific team", "agents": agents},
        "max_concurrency": 2,
        "max_retries": 1,
    }


def test_workflow_persists_results_events_and_owner_scoped_routes(
    workflow_api,
) -> None:
    client, factory, _, handlers = workflow_api
    execution_order: list[str] = []

    async def deterministic_handler(payload, context):
        execution_order.append(context.agent_id)
        if context.agent_id == "accessibility-reviewer":
            dependencies = json.loads(payload["dependency_results"])
            assert dependencies == [
                {
                    "agent_id": "budget-reviewer",
                    "output": {"findings": "Budget findings."},
                }
            ]
        finding = (
            "Budget findings."
            if context.agent_id == "budget-reviewer"
            else "Accessibility findings."
        )
        return CapabilityHandlerResult({"findings": finding})

    handlers.register("bounded_analysis", deterministic_handler)
    token_a, user_a_id = register_user(client, "Owner")
    token_b, _ = register_user(client, "Other")
    decision_id = create_confirmed_decision(client, factory, token_a)
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}
    payload = start_payload(
        uuid4(),
        [
            agent("budget-reviewer", "Public Finance Planner"),
            agent(
                "accessibility-reviewer",
                "Transit Accessibility Specialist",
                dependency="budget-reviewer",
            ),
        ],
    )

    assert client.get("/api/v1/workflows/runs").status_code == 401
    created = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers=headers_a,
        json=payload,
    )
    assert created.status_code == 201, created.text
    response = created.json()
    run_id = UUID(response["id"])
    response = client.get(
        f"/api/v1/workflows/runs/{run_id}",
        headers=headers_a,
    ).json()
    assert response["status"] == "COMPLETED"
    assert [task["status"] for task in response["tasks"]] == [
        "COMPLETED",
        "COMPLETED",
    ]
    assert execution_order == ["budget-reviewer", "accessibility-reviewer"]
    response_tasks = {task["agent_id"]: task for task in response["tasks"]}
    assert response_tasks["accessibility-reviewer"]["output"] == {
        "findings": "Accessibility findings."
    }

    replay = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers=headers_a,
        json=payload,
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == str(run_id)
    assert len(execution_order) == 2

    with factory() as session:
        stored_run = session.get(WorkflowRun, run_id)
        assert stored_run is not None
        assert stored_run.owner_id == user_a_id
        assert stored_run.status == "COMPLETED"
        stored_tasks = session.scalars(
            select(WorkflowTask)
            .where(WorkflowTask.workflow_run_id == run_id)
            .order_by(WorkflowTask.execution_priority, WorkflowTask.agent_id)
        ).all()
        stored_by_agent = {task.agent_id: task for task in stored_tasks}
        assert stored_by_agent["budget-reviewer"].output == {
            "findings": "Budget findings."
        }
        assert stored_by_agent["accessibility-reviewer"].dependencies == [
            "budget-reviewer"
        ]
        event_count = session.scalar(
            select(func.count())
            .select_from(WorkflowEvent)
            .where(WorkflowEvent.workflow_run_id == run_id)
        )
        assert event_count >= 7

    assert (
        client.get(
            f"/api/v1/workflows/runs/{run_id}",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/workflows/runs/{run_id}/tasks",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/workflows/runs/{run_id}/events",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert client.get("/api/v1/workflows/runs", headers=headers_b).json()["items"] == []


def test_workflow_websocket_authenticates_syncs_and_streams_persisted_events(
    workflow_api,
) -> None:
    client, factory, _, _ = workflow_api
    token_a, user_a_id = register_user(client, "SocketOwner")
    token_b, _ = register_user(client, "SocketOther")
    decision_id = create_confirmed_decision(client, factory, token_a)
    now = datetime.now(timezone.utc)
    run = WorkflowRun(
        decision_id=decision_id,
        owner_id=user_a_id,
        idempotency_key=uuid4(),
        status="RUNNING",
        decision_snapshot={"decision_id": str(decision_id), "document_ids": []},
        agent_team_specification={},
        execution_metadata={"max_retries": 1, "max_concurrency": 2},
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    with factory() as session:
        session.add(run)
        session.flush()
        session.add(
            WorkflowEvent(
                workflow_run_id=run.id,
                event_type="run.created",
                payload={"task_count": 1},
                created_at=now,
            )
        )
        session.commit()
        run_id = run.id

    path = f"/api/v1/workflows/runs/{run_id}/events/ws"
    with client.websocket_connect(path) as websocket:
        websocket.send_json({"type": "authenticate", "access_token": token_a})
        snapshot = websocket.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["workflow"]["id"] == str(run_id)
        assert [event["event_type"] for event in snapshot["events"]] == ["run.created"]

        with factory() as session:
            session.add(
                WorkflowEvent(
                    workflow_run_id=run_id,
                    event_type="task.started",
                    payload={"agent_id": "live-reviewer"},
                    created_at=now + timedelta(seconds=1),
                )
            )
            session.commit()

        update = websocket.receive_json()
        assert update["type"] == "event"
        assert update["event"]["event_type"] == "task.started"
        assert update["event"]["payload"]["agent_id"] == "live-reviewer"

    with pytest.raises(WebSocketDisconnect) as unauthorized:
        with client.websocket_connect(path) as websocket:
            websocket.send_json({"type": "authenticate", "access_token": token_b})
            websocket.receive_json()
    assert unauthorized.value.code == 4404

    with pytest.raises(WebSocketDisconnect) as unauthenticated:
        with client.websocket_connect(path) as websocket:
            websocket.send_json({"type": "authenticate", "access_token": "invalid"})
            websocket.receive_json()
    assert unauthenticated.value.code == 4401


def test_general_task_is_classified_planned_executed_and_owner_scoped(
    workflow_api,
) -> None:
    client, factory, _, handlers = workflow_api
    token, owner_id = register_user(client, "GeneralTaskOwner")
    other_token, _ = register_user(client, "GeneralTaskOther")

    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import CriticReview, GeneralTaskAnswer, TaskIntent
    from app.services.meta_agent import MetaAgentPlan, PlannedAgent

    class PlannedInference:
        async def generate_structured(self, prompt, response_model):
            if response_model is TaskIntent:
                return TaskIntent(
                    task_type="RESEARCH",
                    title="Research supplied material",
                    goal="Summarize findings from supplied material.",
                    required_capabilities=["bounded_analysis"],
                    missing_information=["the scope of the research"],
                    attachment_need="OPTIONAL",
                    output_type="Research findings",
                )
            return MetaAgentPlan(
                team_name="Document research team",
                agents=[
                    PlannedAgent(
                        agent_id="source-reviewer",
                        display_name="Source Reviewer",
                        role="Document Research Analyst",
                        responsibility="Review the supplied research task.",
                        objective="Return a bounded finding without inventing sources.",
                        task_scope=["Use only the persisted task context."],
                        required_capabilities=["bounded_analysis"],
                    )
                ],
            )

    async def bounded_handler(payload, context):
        task_context = json.loads(payload["decision_context"])
        assert task_context["task_type"] == "RESEARCH"
        assert task_context["additional_context"] == (
            "Clarification for target: municipal reports"
        )
        assert task_context["agent_specification"] == {
            "agent_id": "source-reviewer",
            "professional_role": "Document Research Analyst",
            "responsibility": "Review the supplied research task.",
            "objective": "Return a bounded finding without inventing sources.",
            "task_scope": ["Use only the persisted task context."],
        }
        return CapabilityHandlerResult(
            {"findings": "Persisted research finding from bounded test handler."}
        )

    async def result_handler(payload, context):
        task_context = json.loads(payload["decision_context"])
        assert task_context["agent_specification"]["agent_id"] == ("result-synthesizer")
        assert task_context["additional_context"] == (
            "Clarification for target: municipal reports"
        )
        dependency_results = json.loads(payload["dependency_results"])
        assert any(
            dependency["output"].get("findings", "").startswith("Persisted research")
            for dependency in dependency_results
        )
        assert any(
            "verification" in dependency["output"] for dependency in dependency_results
        )
        assert any(
            "critic_review" in dependency["output"]
            for dependency in dependency_results
        )
        return CapabilityHandlerResult(
            {
                "reasoning": GeneralTaskAnswer(
                    answer="The supplied report findings were reviewed.",
                    sections=[
                        {
                            "title": "Finding",
                            "content": "The test handler returned a persisted finding.",
                        }
                    ],
                    limitations=["Only the supplied test finding was considered."],
                ).model_dump_json()
            }
        )

    async def verification_handler(payload, context):
        task_context = json.loads(payload["decision_context"])
        assert task_context["agent_specification"]["agent_id"] == (
            "independent-verifier"
        )
        dependency_results = json.loads(payload["dependency_results"])
        assert any(
            dependency["output"].get("findings", "").startswith("Persisted research")
            for dependency in dependency_results
        )
        return CapabilityHandlerResult(
            {
                "verification": json.dumps(
                    {
                        "verified": True,
                        "unsupported_claims": [],
                        "limitations": ["Only supplied findings were verified."],
                    }
                )
            }
        )

    async def critic_handler(payload, context):
        dependency_results = json.loads(payload["dependency_results"])
        assert any(
            "verification" in dependency["output"] for dependency in dependency_results
        )
        return CapabilityHandlerResult(
            {
                "critic_review": CriticReview(
                    quality_status="ACCEPTED",
                    summary="The supplied findings address the task within their limits.",
                ).model_dump_json()
            }
        )

    handlers.register("bounded_analysis", bounded_handler)
    handlers.register("verification", verification_handler)
    handlers.register("critic_review", critic_handler)
    handlers.register("local_llm_reasoning", result_handler)
    app.dependency_overrides[get_inference_service] = lambda: PlannedInference()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={
            "prompt": "Research the supplied reports.",
            "additional_context": "Clarification for target: municipal reports",
        },
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["intent"]["task_type"] == "RESEARCH"
    task_id = task["id"]

    planned = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/plan",
        headers=headers,
    )
    assert planned.status_code == 200, planned.text
    assert planned.json()["team"]["agents"][0]["agent_id"] == "source-reviewer"
    [optional_question] = planned.json()["task"]["conversation"]["questions"]
    assert optional_question["status"] == "SKIPPED"

    started = client.post(
        f"/api/v1/workflows/general-tasks/{task_id}/runs",
        headers=headers,
        json={"idempotency_key": str(uuid4())},
    )
    assert started.status_code == 201, started.text
    workflow = started.json()
    assert workflow["general_task_id"] == task_id
    assert workflow["decision_id"] is None

    persisted = client.get(
        f"/api/v1/intelligence/tasks/{task_id}",
        headers=headers,
    )
    assert persisted.status_code == 200
    assert persisted.json()["status"] == "COMPLETED"
    assert persisted.json()["result"]["answer"] == (
        "No relevant source passages were available for this task, so I cannot "
        "present factual conclusions as verified."
    )
    assert persisted.json()["result"]["sections"] == []
    assert persisted.json()["result"]["citations"] == []
    assert persisted.json()["result"]["findings"][0]["output"] == {
        "findings": "Persisted research finding from bounded test handler."
    }

    other_headers = {"Authorization": f"Bearer {other_token}"}
    assert (
        client.get(
            f"/api/v1/intelligence/tasks/{task_id}",
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/workflows/runs/{workflow['id']}",
            headers=other_headers,
        ).status_code
        == 404
    )

    with factory() as session:
        stored_run = session.get(WorkflowRun, UUID(workflow["id"]))
        assert stored_run is not None
        assert stored_run.owner_id == owner_id
        assert stored_run.general_task_id == UUID(task_id)


def test_dataset_planning_separates_analysis_from_dependent_synthesis(
    workflow_api,
) -> None:
    client, factory, _, _ = workflow_api
    token, owner_id = register_user(client, "DatasetPlan")

    from app.api.v1.routes.intelligence import get_inference_service
    from app.models.documents import KnowledgeDocument
    from app.schemas.tasks import TaskIntent
    from app.services.meta_agent import MetaAgentPlan, PlannedAgent

    document = KnowledgeDocument(
        owner_id=owner_id,
        original_filename="regional-revenue.csv",
        storage_key=f"{uuid4()}.csv",
        file_extension=".csv",
        mime_type="text/csv",
        file_size_bytes=1,
        sha256="d" * 64,
        category="DATASET",
        processing_status="READY",
    )
    with factory() as session:
        session.add(document)
        session.commit()
        document_id = document.id

    class PlannedInference:
        async def generate_structured(self, prompt, response_model):
            if response_model is TaskIntent:
                return TaskIntent(
                    task_type="DATA_ANALYSIS",
                    complexity="COMPLEX",
                    domains=["FINANCE"],
                    title="Calculate dataset totals",
                    goal="Calculate totals from the attached CSV.",
                    required_capabilities=[
                        "dataset_analysis",
                        "local_llm_reasoning",
                    ],
                    attachment_need="REQUIRED",
                    output_type="Structured analysis",
                )
            return MetaAgentPlan(
                team_name="Dataset team",
                agents=[
                    PlannedAgent(
                        agent_id="csv-analyst",
                        display_name="CSV Analyst",
                        role="Dataset Analysis Specialist",
                        responsibility="Calculate requested dataset totals.",
                        objective="Analyze the attached CSV.",
                        task_scope=["Use only the attached dataset."],
                        required_capabilities=[
                            "dataset_analysis",
                            "local_llm_reasoning",
                        ],
                    )
                ],
            )

    app.dependency_overrides[get_inference_service] = lambda: PlannedInference()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={
            "prompt": "Calculate the sum of Revenue by Region from the attached CSV.",
            "document_ids": [str(document_id)],
        },
    )
    assert created.status_code == 201, created.text

    planned = client.post(
        f"/api/v1/intelligence/tasks/{created.json()['id']}/plan",
        headers=headers,
    )
    assert planned.status_code == 200, planned.text
    agents = planned.json()["team"]["agents"]
    analyst = next(agent for agent in agents if agent["agent_id"] == "csv-analyst")
    synthesizer = next(
        agent
        for agent in agents
        if agent["professional_role"] == "DecisionMind Result Analyst"
    )

    assert analyst["required_capabilities"] == ["dataset_analysis"]
    assert "local_llm_reasoning" in synthesizer["required_capabilities"]
    assert analyst["agent_id"] in synthesizer["dependencies"]


def test_invalid_meta_agent_dependency_returns_planning_error(
    workflow_api,
) -> None:
    client, factory, _, _ = workflow_api
    token, _ = register_user(client, "InvalidMetaAgentDependency")

    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import TaskIntent
    from app.services.meta_agent import MetaAgentPlan, PlannedAgent

    class InvalidPlanInference:
        async def generate_structured(self, prompt, response_model):
            if response_model is TaskIntent:
                return TaskIntent(
                    task_type="RESEARCH",
                    title="Review supplied material",
                    goal="Review the supplied material.",
                    required_capabilities=["bounded_analysis"],
                    missing_information=[],
                    attachment_need="OPTIONAL",
                    output_type="Research findings",
                )
            return MetaAgentPlan(
                team_name="Invalid dependency team",
                agents=[
                    PlannedAgent(
                        agent_id="source-reviewer",
                        display_name="Source Reviewer",
                        role="Research Analyst",
                        responsibility="Review the supplied material.",
                        objective="Return a bounded finding.",
                        task_scope=["Use only the supplied context."],
                        required_capabilities=["bounded_analysis"],
                        dependencies=["missing-agent"],
                    )
                ],
            )

    app.dependency_overrides[get_inference_service] = lambda: InvalidPlanInference()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "Review the supplied material."},
    )
    assert created.status_code == 201, created.text

    planned = client.post(
        f"/api/v1/intelligence/tasks/{created.json()['id']}/plan",
        headers=headers,
    )

    assert planned.status_code == 503
    assert planned.json()["error"]["code"] == "meta_agent_unavailable"


def test_task_classification_respects_attached_documents(workflow_api) -> None:
    client, factory, _, _ = workflow_api
    token, owner_id = register_user(client, "AttachedDocumentIntent")

    from app.api.v1.routes.intelligence import get_inference_service
    from app.models.documents import KnowledgeDocument
    from app.schemas.tasks import TaskIntent

    document_id = uuid4()
    with factory() as session:
        session.add(
            KnowledgeDocument(
                id=document_id,
                owner_id=owner_id,
                original_filename="DecisionMindAI.pdf",
                storage_key=f"{document_id}.pdf",
                file_extension=".pdf",
                mime_type="application/pdf",
                file_size_bytes=100,
                sha256="b" * 64,
                category="DOCUMENT",
                processing_status="READY",
            )
        )
        session.commit()

    prompts: list[str] = []

    class AttachedDocumentInference:
        async def generate_structured(self, prompt, response_model):
            prompts.append(prompt)
            return TaskIntent(
                task_type="PROBLEM_SOLVING",
                title="Quote the supplied PDF",
                goal="Quote the requested passage from the supplied PDF.",
                required_capabilities=["local_llm_reasoning"],
                missing_information=[
                    "The attached DecisionMindAI.pdf file is not provided in the user's message. "
                    "Without this file, the task cannot be completed.",
                    "Which audience should the explanation target?",
                ],
                attachment_need="OPTIONAL",
                output_type="Document-grounded answer",
            )

    app.dependency_overrides[get_inference_service] = lambda: (
        AttachedDocumentInference()
    )
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={
            "prompt": "Quote the Existing Methodology sequence from the attached PDF.",
            "document_ids": [str(document_id)],
        },
    )

    assert created.status_code == 201, created.text
    task = created.json()
    assert task["document_ids"] == [str(document_id)]
    assert "already attached" in prompts[0].casefold()
    assert "verification" in task["intent"]["required_capabilities"]
    assert [
        question["information_gap"] for question in task["conversation"]["questions"]
    ] == ["Which audience should the explanation target?"]


def test_simple_factual_question_persists_a_direct_answer(workflow_api) -> None:
    client, _, _, handlers = workflow_api
    token, _ = register_user(client, "DirectAnswer")

    async def direct_answer_handler(payload, context):
        task_context = json.loads(payload["decision_context"])
        assert task_context["problem_statement"] == "What is machine learning?"
        return CapabilityHandlerResult(
            {
                "reasoning": GeneralTaskAnswer(
                    answer=(
                        "Machine learning is a branch of artificial intelligence "
                        "that learns patterns from data to make predictions or decisions."
                    ),
                    sections=[
                        {
                            "title": "Example",
                            "content": (
                                "An email filter can learn from labeled examples to "
                                "recognize likely spam."
                            ),
                        }
                    ],
                    limitations=[
                        "This explanation uses general model knowledge, not retrieved sources."
                    ],
                ).model_dump_json()
            }
        )

    handlers.register("local_llm_reasoning", direct_answer_handler)
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "What is machine learning?"},
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["intent"]["output_type"] == "Direct answer"
    assert task["conversation"]["questions"] == []
    assert task["conversation"]["messages"][1]["content"] == (
        "I will answer this question directly."
    )

    planned = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/plan",
        headers=headers,
    )
    assert planned.status_code == 200, planned.text
    agents = planned.json()["team"]["agents"]
    assert len(agents) == 1
    assert agents[0]["agent_id"] == "result-synthesizer"

    started = client.post(
        f"/api/v1/workflows/general-tasks/{task['id']}/runs",
        headers=headers,
        json={"idempotency_key": str(uuid4())},
    )
    assert started.status_code == 201, started.text
    persisted = client.get(
        f"/api/v1/intelligence/tasks/{task['id']}",
        headers=headers,
    )
    assert persisted.status_code == 200
    assert persisted.json()["status"] == "COMPLETED"
    assert persisted.json()["result"]["answer"].startswith(
        "Machine learning is a branch"
    )
    assert persisted.json()["result"]["sections"][0]["title"] == "Example"


def test_general_task_questions_answer_skip_reassess_and_remain_owner_scoped(
    workflow_api,
) -> None:
    client, _, _, _ = workflow_api
    token, _ = register_user(client, "ConversationOwner")
    other_token, _ = register_user(client, "ConversationOther")
    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import TaskIntent

    gaps = [
        "your target role",
        "your current experience",
        "your preferred location",
        "your decision timeline",
    ]

    class IntentInference:
        calls = 0

        async def generate_structured(self, prompt, response_model):
            assert response_model is TaskIntent
            self.calls += 1
            return TaskIntent(
                task_type="PLANNING",
                title="Prepare career plan",
                goal="Prepare a plan using the information supplied.",
                required_capabilities=["bounded_analysis"],
                missing_information=gaps,
                attachment_need="OPTIONAL",
                output_type="Practical plan",
            )

    inference = IntentInference()
    app.dependency_overrides[get_inference_service] = lambda: inference
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "Prepare a career development plan."},
    )
    assert created.status_code == 201, created.text
    task = created.json()
    task_id = task["id"]
    questions = task["conversation"]["questions"]
    assert len(questions) == 3
    assert all(question["status"] == "PENDING" for question in questions)
    assert len({question["id"] for question in questions}) == 3
    assert [message["kind"] for message in task["conversation"]["messages"]] == [
        "PROMPT",
        "UNDERSTANDING",
        "CLARIFICATION",
        "CLARIFICATION",
        "CLARIFICATION",
    ]
    assert [
        message["question_id"] for message in task["conversation"]["messages"][2:]
    ] == [question["id"] for question in questions]

    other_headers = {"Authorization": f"Bearer {other_token}"}
    hidden = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/questions/{questions[0]['id']}/answer",
        headers=other_headers,
        json={"expected_revision": 1, "answer": "Software engineering"},
    )
    assert hidden.status_code == 404

    invalid_answer = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/questions/{questions[0]['id']}/answer",
        headers=headers,
        json={"expected_revision": 1, "answer": "   "},
    )
    assert invalid_answer.status_code == 422

    answered = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/questions/{questions[0]['id']}/answer",
        headers=headers,
        json={"expected_revision": 1, "answer": "  Software engineering  "},
    )
    assert answered.status_code == 200, answered.text
    state = answered.json()["conversation"]
    assert state["revision"] == 2
    assert state["questions"][0]["status"] == "ANSWERED"
    assert state["questions"][0]["answer"] == "Software engineering"
    assert any(
        message["content"] == "Software engineering"
        and message["question_id"] == questions[0]["id"]
        for message in state["messages"]
    )

    skipped = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/questions/{questions[1]['id']}/skip",
        headers=headers,
        json={"expected_revision": 2},
    )
    assert skipped.status_code == 200, skipped.text
    state = skipped.json()["conversation"]
    assert state["revision"] == 3
    assert state["questions"][1]["status"] == "SKIPPED"

    skipped_all = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/questions/skip-optional",
        headers=headers,
        json={"expected_revision": 3},
    )
    assert skipped_all.status_code == 200, skipped_all.text
    state = skipped_all.json()["conversation"]
    assert state["revision"] == 4
    assert [item["status"] for item in state["questions"]] == [
        "ANSWERED",
        "SKIPPED",
        "SKIPPED",
    ]

    reassessed = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/reassess",
        headers=headers,
        json={"expected_revision": 4},
    )
    assert reassessed.status_code == 200, reassessed.text
    state = reassessed.json()["conversation"]
    assert state["revision"] == 5
    assert len(state["questions"]) == 3
    assert [item["status"] for item in state["questions"]] == [
        "ANSWERED",
        "SKIPPED",
        "SKIPPED",
    ]
    assert inference.calls == 5


def test_clarification_edits_replace_context_and_record_explicit_unknowns(
    workflow_api,
) -> None:
    client, factory, _, _ = workflow_api
    token, _ = register_user(client, "EditableClarifications")
    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import TaskIntent

    class CoffeeIntentInference:
        async def generate_structured(self, prompt, response_model):
            return TaskIntent(
                task_type="COMPARISON",
                title="Coffee business comparison",
                goal="Compare the two coffee business options using available evidence.",
                alternatives=["neighborhood coffee shop", "mobile coffee cart"],
                missing_information=[
                    "the available startup budget",
                    "the target neighborhood",
                ],
                output_type="Criteria-based comparison",
            )

    app.dependency_overrides[get_inference_service] = lambda: CoffeeIntentInference()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={
            "prompt": (
                "Compare opening a neighborhood coffee shop and a mobile coffee cart."
            )
        },
    )
    assert created.status_code == 201, created.text
    task = created.json()
    budget_question, location_question = task["conversation"]["questions"]

    budget_answered = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{budget_question['id']}/answer",
        headers=headers,
        json={"expected_revision": 1, "answer": "No budget is available."},
    )
    assert budget_answered.status_code == 200, budget_answered.text
    assert budget_answered.json()["intent"]["information_states"][0]["status"] == (
        "CANNOT_PROVIDE"
    )

    location_skipped = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{location_question['id']}/skip",
        headers=headers,
        json={"expected_revision": 2},
    )
    assert location_skipped.status_code == 200, location_skipped.text
    assert (
        location_skipped.json()["conversation"]["questions"][1]["status"] == "SKIPPED"
    )

    location_answered = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{location_question['id']}/answer",
        headers=headers,
        json={
            "expected_revision": 3,
            "answer": "No neighborhood has been selected.",
        },
    )
    assert location_answered.status_code == 200, location_answered.text
    assert (
        location_answered.json()["conversation"]["questions"][1]["status"] == "ANSWERED"
    )
    assert {
        state["topic"]: state["status"]
        for state in location_answered.json()["intent"]["information_states"]
    } == {
        "budget": "CANNOT_PROVIDE",
        "location": "NOT_DECIDED",
    }

    budget_updated = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{budget_question['id']}/answer",
        headers=headers,
        json={"expected_revision": 4, "answer": "No funding is available."},
    )
    assert budget_updated.status_code == 200, budget_updated.text
    updated = budget_updated.json()
    assert updated["conversation"]["revision"] == 5
    assert [
        question["status"] for question in updated["conversation"]["questions"]
    ] == ["ANSWERED", "ANSWERED"]
    from app.models.tasks import GeneralTask

    with factory() as session:
        stored_task = session.get(GeneralTask, UUID(task["id"]))
        assert stored_task is not None
        assert stored_task.additional_context.count("Clarification for") == 2
        assert "No budget is available." not in stored_task.additional_context
    budget_messages = [
        message
        for message in updated["conversation"]["messages"]
        if message["question_id"] == budget_question["id"] and message["role"] == "USER"
    ]
    assert len(budget_messages) == 1
    assert budget_messages[0]["content"] == "No funding is available."

    duplicate = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{budget_question['id']}/answer",
        headers=headers,
        json={"expected_revision": 4, "answer": "No funding is available."},
    )
    assert duplicate.status_code == 409


def test_skip_all_optional_does_not_add_new_optional_questions(
    workflow_api,
) -> None:
    client, _, _, _ = workflow_api
    token, _ = register_user(client, "SkipOptionalQuestions")
    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import TaskIntent

    class ChangingIntentInference:
        calls = 0

        async def generate_structured(self, prompt, response_model):
            assert response_model is TaskIntent
            self.calls += 1
            missing_information = (
                ["your preferred work schedule"]
                if self.calls == 1
                else ["another optional planning detail"]
            )
            return TaskIntent(
                task_type="PLANNING",
                title="Prepare career plan",
                goal="Prepare a plan using the information supplied.",
                required_capabilities=["bounded_analysis"],
                missing_information=missing_information,
                attachment_need="OPTIONAL",
                output_type="Practical plan",
            )

    inference = ChangingIntentInference()
    app.dependency_overrides[get_inference_service] = lambda: inference
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "Prepare a career development plan."},
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert len(task["conversation"]["questions"]) == 1

    skipped = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/skip-optional",
        headers=headers,
        json={"expected_revision": 1},
    )

    assert skipped.status_code == 200, skipped.text
    questions = skipped.json()["conversation"]["questions"]
    assert len(questions) == 1
    assert questions[0]["status"] == "SKIPPED"
    assert inference.calls == 2


def test_skipping_one_optional_question_does_not_create_new_optional_questions(
    workflow_api,
) -> None:
    client, _, _, _ = workflow_api
    token, _ = register_user(client, "SkipOneQuestion")
    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import TaskIntent

    class ChangingIntentInference:
        calls = 0

        async def generate_structured(self, prompt, response_model):
            assert response_model is TaskIntent
            self.calls += 1
            missing_information = (
                ["your preferred work schedule"]
                if self.calls == 1
                else ["a rephrased optional planning detail"]
            )
            return TaskIntent(
                task_type="PLANNING",
                title="Prepare career plan",
                goal="Prepare a plan using the information supplied.",
                required_capabilities=["bounded_analysis"],
                missing_information=missing_information,
                attachment_need="OPTIONAL",
                output_type="Practical plan",
            )

    inference = ChangingIntentInference()
    app.dependency_overrides[get_inference_service] = lambda: inference
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "Prepare a career development plan."},
    )
    assert created.status_code == 201, created.text
    [question] = created.json()["conversation"]["questions"]

    skipped = client.post(
        f"/api/v1/intelligence/tasks/{created.json()['id']}/questions/{question['id']}/skip",
        headers=headers,
        json={"expected_revision": 1},
    )

    assert skipped.status_code == 200, skipped.text
    questions = skipped.json()["conversation"]["questions"]
    assert len(questions) == 1
    assert questions[0]["status"] == "SKIPPED"
    assert inference.calls == 2


def test_comparison_without_options_requires_an_answer_and_uses_it_on_reassessment(
    workflow_api,
) -> None:
    client, _, _, _ = workflow_api
    token, _ = register_user(client, "ComparisonQuestion")
    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import TaskIntent

    class ComparisonInference:
        async def generate_structured(self, prompt, response_model):
            return TaskIntent(
                task_type="COMPARISON",
                title="Compare career paths",
                goal="Compare the options the user provides.",
                required_capabilities=["bounded_analysis"],
                output_type="Criteria-based comparison",
            )

    app.dependency_overrides[get_inference_service] = lambda: ComparisonInference()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "Compare two career paths for me."},
    )
    assert created.status_code == 201, created.text
    task = created.json()
    question = task["conversation"]["questions"][0]
    assert question["required"] is True
    assert question["answer_kind"] == "TEXT"
    assert question["question_text"] == (
        "Which two options would you like me to compare? Please name each one."
    )

    skipped = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{question['id']}/skip",
        headers=headers,
        json={"expected_revision": task["conversation"]["revision"]},
    )
    assert skipped.status_code == 409

    answered = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{question['id']}/answer",
        headers=headers,
        json={
            "expected_revision": task["conversation"]["revision"],
            "answer": "AI Engineer and Software Development Engineer",
        },
    )
    assert answered.status_code == 200, answered.text
    updated = answered.json()
    assert updated["intent"]["alternatives"] == [
        "AI Engineer",
        "Software Development Engineer",
    ]
    assert updated["conversation"]["questions"][0]["status"] == "ANSWERED"
    assert len(updated["conversation"]["questions"]) == 1


def test_general_task_required_dataset_question_cannot_be_skipped(
    workflow_api,
) -> None:
    client, factory, _, _ = workflow_api
    token, owner_id = register_user(client, "DatasetQuestion")
    from app.api.v1.routes.intelligence import get_inference_service
    from app.schemas.tasks import TaskIntent

    class DatasetInference:
        async def generate_structured(self, prompt, response_model):
            assert response_model is TaskIntent
            return TaskIntent(
                task_type="DATA_ANALYSIS",
                title="Calculate dataset average",
                goal="Calculate the requested average from the supplied data.",
                required_capabilities=["bounded_analysis"],
                attachment_need="REQUIRED",
                output_type="Numerical summary",
            )

    app.dependency_overrides[get_inference_service] = lambda: DatasetInference()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "Calculate the average revenue from this CSV."},
    )
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["status"] == "NEEDS_INPUT"
    [question] = task["conversation"]["questions"]
    assert question["required"] is True
    assert question["status"] == "PENDING"

    skipped = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{question['id']}/skip",
        headers=headers,
        json={"expected_revision": 1},
    )
    assert skipped.status_code == 409
    cannot_answer = client.post(
        f"/api/v1/intelligence/tasks/{task['id']}/questions/{question['id']}/answer",
        headers=headers,
        json={"expected_revision": 1, "answer": "The dataset will be uploaded."},
    )
    assert cannot_answer.status_code == 409

    from app.models.documents import KnowledgeDocument

    document_id = uuid4()
    with factory() as session:
        session.add(
            KnowledgeDocument(
                id=document_id,
                owner_id=owner_id,
                original_filename="revenue.csv",
                storage_key=f"{document_id}.csv",
                file_extension=".csv",
                mime_type="text/csv",
                file_size_bytes=12,
                sha256="a" * 64,
                category="DATASET",
                processing_status="READY",
            )
        )
        session.commit()

    attached = client.put(
        f"/api/v1/intelligence/tasks/{task['id']}/documents",
        headers=headers,
        json={"document_ids": [str(document_id)]},
    )
    assert attached.status_code == 200, attached.text
    updated = attached.json()
    assert updated["status"] == "READY"
    [resolved_question] = updated["conversation"]["questions"]
    assert resolved_question["status"] == "ANSWERED"
    assert "revenue.csv" in resolved_question["answer"]


def test_general_task_continuation_preserves_previous_result_and_checks_owner(
    workflow_api,
) -> None:
    client, factory, _, _ = workflow_api
    token, _ = register_user(client, "ConversationContinuation")
    other_token, _ = register_user(client, "ConversationContinuationOther")
    from app.api.v1.routes.intelligence import get_inference_service
    from app.models.tasks import GeneralTask
    from app.schemas.tasks import TaskIntent

    class IntentInference:
        async def generate_structured(self, prompt, response_model):
            assert response_model is TaskIntent
            return TaskIntent(
                task_type="PLANNING",
                title="Prepare a career plan",
                goal="Prepare a career plan with the available details.",
                required_capabilities=["bounded_analysis"],
                attachment_need="NONE",
                output_type="Practical plan",
            )

    app.dependency_overrides[get_inference_service] = lambda: IntentInference()
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/v1/intelligence/tasks",
        headers=headers,
        json={"prompt": "Prepare a career development plan."},
    )
    assert created.status_code == 201, created.text
    task_id = UUID(created.json()["id"])
    previous_result = {
        "findings": [{"role": "Planner", "output": {"step": "Research roles"}}]
    }
    with factory() as session:
        task = session.get(GeneralTask, task_id)
        assert task is not None
        task.status = "COMPLETED"
        task.result = previous_result
        session.commit()

    hidden = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/messages",
        headers={"Authorization": f"Bearer {other_token}"},
        json={"expected_revision": 1, "content": "Also include a weekly schedule."},
    )
    assert hidden.status_code == 404

    continued = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/messages",
        headers=headers,
        json={"expected_revision": 1, "content": "Also include a weekly schedule."},
    )
    assert continued.status_code == 200, continued.text
    response = continued.json()
    assert response["status"] == "READY"
    assert response["result"] is None
    [snapshot] = response["conversation"]["previous_results"]
    assert snapshot["result"] == previous_result
    assert response["conversation"]["revision"] == 2
    assert response["conversation"]["messages"][-2]["content"] == (
        "Also include a weekly schedule."
    )

    stale = client.post(
        f"/api/v1/intelligence/tasks/{task_id}/messages",
        headers=headers,
        json={"expected_revision": 1, "content": "Add a risk summary."},
    )
    assert stale.status_code == 409


def test_factory_rejects_unknown_disabled_ungranted_and_client_granted_capabilities(
    workflow_api,
) -> None:
    client, factory, registry, _ = workflow_api
    token, _ = register_user(client, "Capabilities")
    decision_id = create_confirmed_decision(client, factory, token)
    headers = {"Authorization": f"Bearer {token}"}

    def submit(capability_id: str, permissions: list[str] | None = None):
        return client.post(
            f"/api/v1/workflows/decisions/{decision_id}/runs",
            headers=headers,
            json=start_payload(
                uuid4(),
                [
                    agent(
                        "security-reviewer",
                        "Independent Security Reviewer",
                        capabilities=[capability_id],
                        permissions=permissions,
                    )
                ],
            ),
        )

    unknown = submit("unregistered_capability")
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "unknown_capability"

    registry.register(
        capability_definition(
            "disabled_capability",
            availability="disabled",
            execution="not_implemented",
        )
    )
    disabled = submit("disabled_capability")
    assert disabled.status_code == 422
    assert disabled.json()["error"]["code"] == "capability_unavailable"

    registry_with_private_permission = CapabilityRegistry(
        [
            capability_definition(
                "private_capability",
                permission_requirements=["sensitive.analysis"],
            )
        ],
        known_permissions=frozenset(
            {"agent.configuration.validate", "sensitive.analysis"}
        ),
    )
    app.dependency_overrides[get_capability_registry] = lambda: (
        registry_with_private_permission
    )
    unauthorized = submit("private_capability", ["sensitive.analysis"])
    assert unauthorized.status_code == 403
    assert unauthorized.json()["error"]["code"] == "agent_permission_denied"


def test_team_limits_cycles_and_malformed_contracts_are_rejected(workflow_api) -> None:
    client, factory, _, _ = workflow_api
    token, _ = register_user(client, "Validation")
    decision_id = create_confirmed_decision(client, factory, token)
    headers = {"Authorization": f"Bearer {token}"}
    path = f"/api/v1/workflows/decisions/{decision_id}/runs"

    cycle = client.post(
        path,
        headers=headers,
        json=start_payload(
            uuid4(),
            [
                {**agent("agent-alpha", "Alpha Analyst", dependency="agent-beta")},
                {**agent("agent-beta", "Beta Analyst", dependency="agent-alpha")},
            ],
        ),
    )
    assert cycle.status_code == 422
    assert cycle.json()["error"]["code"] == "invalid_agent_specification"

    oversized_team = [
        agent(f"agent-{index:02}", f"Domain Specialist {index}") for index in range(21)
    ]
    too_many_agents = client.post(
        path,
        headers=headers,
        json=start_payload(uuid4(), oversized_team),
    )
    assert too_many_agents.status_code == 422
    assert too_many_agents.json()["error"]["code"] == "invalid_agent_specification"

    too_many_capabilities = client.post(
        path,
        headers=headers,
        json=start_payload(
            uuid4(),
            [
                agent(
                    "too-many-tools",
                    "Capability Boundary Reviewer",
                    capabilities=[f"capability-{index:02}" for index in range(9)],
                )
            ],
        ),
    )
    assert too_many_capabilities.status_code == 422
    assert too_many_capabilities.json()["error"]["code"] == (
        "invalid_agent_specification"
    )

    malformed = start_payload(
        uuid4(),
        [agent("malformed-agent", "Contract Reviewer")],
    )
    malformed["team"]["agents"][0]["input_contract"] = {
        "fields": [{"name": "bad field", "type": "string"}]
    }
    bad_contract = client.post(path, headers=headers, json=malformed)
    assert bad_contract.status_code == 422
    assert bad_contract.json()["error"]["code"] == "validation_error"


def test_configuration_only_capability_is_not_reported_as_executed(
    workflow_api,
) -> None:
    client, factory, _, _ = workflow_api
    app.dependency_overrides[get_capability_registry] = (
        build_default_capability_registry
    )
    token, _ = register_user(client, "ConfigurationOnly")
    decision_id = create_confirmed_decision(client, factory, token)
    headers = {"Authorization": f"Bearer {token}"}
    payload = start_payload(
        uuid4(),
        [
            agent(
                "configuration-checker",
                "Decision Context Contract Reviewer",
                capabilities=["structured_output_contract"],
                permissions=["agent.configuration.validate"],
            )
        ],
    )
    created = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers=headers,
        json=payload,
    )

    assert created.status_code == 201, created.text
    result = client.get(
        f"/api/v1/workflows/runs/{created.json()['id']}",
        headers=headers,
    ).json()
    assert result["status"] == "NOT_CONFIGURED"
    assert result["tasks"][0]["status"] == "NOT_CONFIGURED"
    assert result["tasks"][0]["output"] is None


def test_stale_confirmation_is_rejected(workflow_api) -> None:
    client, factory, _, _ = workflow_api
    token, _ = register_user(client, "StaleConfirmation")
    decision_id = create_confirmed_decision(client, factory, token)
    headers = {"Authorization": f"Bearer {token}"}
    updated = client.patch(
        f"/api/v1/decisions/{decision_id}",
        headers=headers,
        json={"context": "The original confirmed context is no longer current."},
    )
    assert updated.status_code == 200
    response = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers=headers,
        json=start_payload(uuid4(), [agent("stale-context", "Risk Specialist")]),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "workflow_not_eligible"


def test_only_one_active_workflow_is_allowed_per_decision(workflow_api) -> None:
    client, factory, _, _ = workflow_api
    token, user_id = register_user(client, "ActiveRun")
    decision_id = create_confirmed_decision(client, factory, token)
    with factory() as session:
        active = WorkflowRun(
            decision_id=decision_id,
            owner_id=user_id,
            idempotency_key=uuid4(),
            status="PENDING",
            decision_snapshot={"decision_id": str(decision_id), "document_ids": []},
            agent_team_specification={},
            execution_metadata={},
        )
        session.add(active)
        session.commit()

    response = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers={"Authorization": f"Bearer {token}"},
        json=start_payload(
            uuid4(), [agent("second-run", "Alternative Strategy Analyst")]
        ),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "workflow_already_running"


def test_transient_handler_failure_retries_with_persisted_attempt_counts(
    workflow_api,
) -> None:
    client, factory, _, handlers = workflow_api
    attempts: dict[str, int] = {}
    idempotency_keys: list[UUID] = []

    async def flaky_handler(_payload, context):
        assert "decision_context" in _payload
        idempotency_keys.append(context.idempotency_key)
        attempts[context.agent_id] = attempts.get(context.agent_id, 0) + 1
        if attempts[context.agent_id] == 1:
            from app.core.workflow_exceptions import TransientCapabilityHandlerError

            raise TransientCapabilityHandlerError("temporary test failure")
        return CapabilityHandlerResult({"findings": "Recovered after retry."})

    handlers.register("bounded_analysis", flaky_handler)
    token, _ = register_user(client, "Retry")
    decision_id = create_confirmed_decision(client, factory, token)
    response = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers={"Authorization": f"Bearer {token}"},
        json=start_payload(uuid4(), [agent("retrying-agent", "Continuity Planner")]),
    )

    assert response.status_code == 201, response.text
    result = client.get(
        f"/api/v1/workflows/runs/{response.json()['id']}",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    task = result["tasks"][0]
    assert result["status"] == "COMPLETED"
    assert task["attempt_count"] == 2
    assert task["retry_count"] == 1
    assert task["output"] == {"findings": "Recovered after retry."}
    assert len(set(idempotency_keys)) == 1


def test_exhausted_transient_failure_is_safe_and_terminal(workflow_api) -> None:
    client, factory, _, handlers = workflow_api

    async def failing_handler(payload, context):
        assert "decision_context" in payload
        assert context.agent_id == "temporary-failure"
        from app.core.workflow_exceptions import TransientCapabilityHandlerError

        raise TransientCapabilityHandlerError("private handler detail must not leak")

    handlers.register("bounded_analysis", failing_handler)
    token, _ = register_user(client, "ExhaustedRetry")
    decision_id = create_confirmed_decision(client, factory, token)
    payload = start_payload(
        uuid4(),
        [agent("temporary-failure", "Continuity Risk Analyst")],
    )
    payload["max_retries"] = 0
    response = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
    )

    assert response.status_code == 201
    result = client.get(
        f"/api/v1/workflows/runs/{response.json()['id']}",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert result["status"] == "FAILED"
    task = result["tasks"][0]
    assert task["status"] == "FAILED"
    assert task["retryable"] is False
    assert "private handler detail" not in task["error_message"]


def test_langgraph_fanout_respects_configured_concurrency(workflow_api) -> None:
    client, factory, _, handlers = workflow_api
    active = 0
    max_active = 0

    async def concurrent_handler(_payload, _context):
        nonlocal active, max_active
        assert "decision_context" in _payload
        assert _context.capability_id == "bounded_analysis"
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.05)
        active -= 1
        return CapabilityHandlerResult({"findings": "Completed in bounded fan-out."})

    handlers.register("bounded_analysis", concurrent_handler)
    token, _ = register_user(client, "Parallel")
    decision_id = create_confirmed_decision(client, factory, token)
    payload = start_payload(
        uuid4(),
        [
            agent(f"parallel-{index}", f"Domain Specialist {index}")
            for index in range(4)
        ],
    )
    payload["max_concurrency"] = 2
    response = client.post(
        f"/api/v1/workflows/decisions/{decision_id}/runs",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
    )

    assert response.status_code == 201, response.text
    result = client.get(
        f"/api/v1/workflows/runs/{response.json()['id']}",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert result["status"] == "COMPLETED"
    assert max_active == 2


def test_stale_run_can_be_resumed_from_persisted_tasks(workflow_api) -> None:
    client, factory, _, handlers = workflow_api
    handlers.register(
        "bounded_analysis",
        lambda_handler(
            CapabilityHandlerResult({"findings": "Recovered from persisted state."})
        ),
    )
    token, user_id = register_user(client, "Recovery")
    decision_id = create_confirmed_decision(client, factory, token)
    spec = AgentSpecification.model_validate(
        agent("recoverable-agent", "Infrastructure Recovery Planner")
    )
    resolved = ResolvedAgentConfiguration(
        specification=spec,
        resolved_capabilities=[capability_definition()],
    )
    stale_time = datetime.now(timezone.utc) - timedelta(minutes=20)
    run = WorkflowRun(
        decision_id=decision_id,
        owner_id=user_id,
        idempotency_key=uuid4(),
        status="RUNNING",
        decision_snapshot={
            "decision_id": str(decision_id),
            "title": "Recovery test",
            "document_ids": [],
        },
        agent_team_specification={"execution_status": "configuration_only"},
        execution_metadata={
            "max_retries": 1,
            "max_concurrency": 1,
            "request_fingerprint": "persisted-test-run",
        },
        started_at=stale_time,
        created_at=stale_time,
        updated_at=stale_time,
    )
    with factory() as session:
        session.add(run)
        session.flush()
        task = WorkflowTask(
            workflow_run_id=run.id,
            agent_id=spec.agent_id,
            professional_role=spec.professional_role,
            execution_priority=spec.execution_priority,
            dependencies=[],
            agent_definition=resolved.model_dump(mode="json"),
            status="RUNNING",
            attempt_count=1,
            retry_count=0,
            started_at=stale_time,
            created_at=stale_time,
            updated_at=stale_time,
        )
        session.add(task)
        session.commit()
        run_id = run.id

    response = client.post(
        f"/api/v1/workflows/runs/{run_id}/resume",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "COMPLETED"
    task_response = response.json()["tasks"][0]
    assert task_response["status"] == "COMPLETED"
    assert task_response["retry_count"] == 1
    assert task_response["output"] == {"findings": "Recovered from persisted state."}


def lambda_handler(result: CapabilityHandlerResult):
    async def handler(payload, context):
        assert "decision_context" in payload
        assert context.capability_id == "bounded_analysis"
        return result

    return handler
