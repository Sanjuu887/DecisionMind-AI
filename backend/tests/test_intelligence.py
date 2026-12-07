from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.api.v1.routes import intelligence as intelligence_route
from app.core.config import Settings
from app.services.analysis import analyze_uploaded_dataset
from app.services.intelligence import (
    InferenceService,
    InferenceUnavailableError,
    OllamaProvider,
)
from app.services.research import (
    JSONResearchProvider,
    OpenAlexResearchProvider,
    ResearchSource,
    SearchProviderError,
    TavilyResearchProvider,
    configured_research_provider,
    is_official_research_url,
    official_research_domains,
    retrieve_public_sources,
)
from app.services.web_sources import WebResponse


def test_csv_analysis_is_deterministic_and_reports_quality() -> None:
    result = analyze_uploaded_dataset(
        "budget.csv",
        b"category,amount,amount2\nstaff,10,100\ntravel,20,\nstaff,10,100\n",
    )
    assert result.format == "csv"
    assert result.row_count == 3
    assert result.column_count == 3
    assert result.duplicate_rows == 1
    assert result.missing_values >= 1
    assert any("duplicate" in warning for warning in result.warnings)


def test_csv_analysis_reports_numeric_values_by_category() -> None:
    result = analyze_uploaded_dataset(
        "offers.csv",
        b"alternative,monthly_income,review_months\nremote,8200,6\nhybrid,7900,0\n",
    )

    numeric = next(
        column for column in result.columns if column["name"] == "monthly_income"
    )
    grouped = numeric["grouped_statistics"]
    assert grouped == [
        {
            "group_by": "alternative",
            "groups": [
                {
                    "value": "remote",
                    "count": 1,
                    "sum": 8200.0,
                    "mean": 8200.0,
                    "min": 8200.0,
                    "max": 8200.0,
                    "source_row_count": 1,
                    "source_row_ranges": "2",
                },
                {
                    "value": "hybrid",
                    "count": 1,
                    "sum": 7900.0,
                    "mean": 7900.0,
                    "min": 7900.0,
                    "max": 7900.0,
                    "source_row_count": 1,
                    "source_row_ranges": "3",
                },
            ],
        }
    ]


def test_csv_analysis_reports_deterministic_totals_by_category() -> None:
    result = analyze_uploaded_dataset(
        "sales.csv",
        b"product,units,revenue\nA,2,20\nB,1,15\nA,3,30\nB,3,45\n",
    )

    for column_name, expected_sums in {
        "units": {"A": 5.0, "B": 4.0},
        "revenue": {"A": 50.0, "B": 60.0},
    }.items():
        column = next(item for item in result.columns if item["name"] == column_name)
        assert column["sum"] == sum(expected_sums.values())
        groups = column["grouped_statistics"][0]["groups"]
        assert {item["value"]: item["sum"] for item in groups} == expected_sums


def test_csv_correlations_preserve_row_alignment_when_values_are_missing() -> None:
    result = analyze_uploaded_dataset(
        "paired.csv",
        b"x,y\n1,10\n1000,\n2,20\n3,30\n",
    )

    x_column = next(column for column in result.columns if column["name"] == "x")
    assert x_column["correlations"] == [
        {
            "columns": ["x", "y"],
            "pearson": 1.0,
            "pair_count": 3,
            "source_row_ranges": "2,4-5",
        }
    ]


def test_indexing_with_no_chunks_is_not_reported_as_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = SimpleNamespace(id=uuid4())
    document = SimpleNamespace(
        id=uuid4(),
        owner_id=user.id,
        category="DOCUMENT",
        processing_status="READY",
        artifact_key="empty-artifact",
        original_filename="empty.pdf",
        sha256="test-hash",
        vector_index_status="NOT_CONFIGURED",
    )

    class Session:
        commits = 0

        def scalar(self, _statement):
            return document

        def commit(self):
            self.commits += 1

    class Inference:
        async def status(self):
            return {"embedding_model_available": True}

    class EmptyRetrieval:
        def __init__(self, *_args):
            pass

        async def index_document(self, *_args):
            return 0

    monkeypatch.setattr(intelligence_route, "get_qdrant_client", lambda: object())
    monkeypatch.setattr(
        intelligence_route,
        "read_processed_artifact",
        lambda _storage, _artifact_key: {"chunks": []},
    )
    monkeypatch.setattr(intelligence_route, "EvidenceRetrieval", EmptyRetrieval)

    result = asyncio.run(
        intelligence_route.index_document(
            document.id,
            Session(),
            user,
            object(),
            Inference(),
        )
    )

    assert result == {
        "status": "FAILED",
        "indexed_chunks": 0,
        "reason": "No indexable text chunks were produced.",
    }
    assert document.vector_index_status == "FAILED"


def test_xlsx_analysis_handles_multiple_sheets(tmp_path) -> None:
    content = __import__("openpyxl").Workbook()
    first = content.active
    first.title = "Budget"
    first.append(["category", "amount"])
    first.append(["staff", 10])
    second = content.create_sheet("People")
    second.append(["name", "score"])
    second.append(["Alex", 95])
    from io import BytesIO

    stream = BytesIO()
    content.save(stream)
    result = analyze_uploaded_dataset("plan.xlsx", stream.getvalue())
    assert result.format == "xlsx"
    assert result.row_count == 2
    assert result.column_count == 4
    assert isinstance(result.columns, list)


def test_ollama_status_handles_connection_failure(monkeypatch) -> None:
    settings = Settings(
        _env_file=None,
        ollama_url="http://127.0.0.1:11434",
    )
    provider = OllamaProvider(settings)

    class FailedClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "AsyncClient", FailedClient)
    with pytest.raises(InferenceUnavailableError):
        asyncio.run(provider.status())


def test_research_provider_rejects_invalid_url() -> None:
    with pytest.raises(SearchProviderError):
        JSONResearchProvider("not-a-url")


def test_research_provider_deduplicates_and_validates_sources(monkeypatch) -> None:
    provider = JSONResearchProvider("https://search.example.test/search")

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "results": [
                    {
                        "title": "Official result",
                        "url": "https://example.org/report",
                        "snippet": "Evidence.",
                    },
                    {
                        "title": "Duplicate",
                        "url": "https://example.org/report/",
                        "snippet": "Duplicate.",
                    },
                    {
                        "title": "Invalid",
                        "url": "javascript:alert(1)",
                        "snippet": "No.",
                    },
                ]
            }

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, *args, **kwargs):
            return Response()

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    sources = asyncio.run(provider.search("decision evidence", 5))
    assert len(sources) == 1
    assert sources[0].url == "https://example.org/report"


def test_openalex_provider_returns_searchable_abstracts() -> None:
    class Client:
        async def get(self, url, *, allowed_content_types):
            return WebResponse(
                url=url,
                content_type="application/json",
                body=json.dumps(
                    {
                        "results": [
                            {
                                "id": "https://openalex.org/W123",
                                "display_name": "Agents and organizational decisions",
                                "publication_year": 2025,
                                "primary_location": {
                                    "source": {"display_name": "Research Journal"}
                                },
                                "abstract_inverted_index": {
                                    "Multi-agent": [0],
                                    "systems": [1],
                                    "support": [2],
                                    "organizational": [3],
                                    "decisions": [4],
                                },
                            }
                        ]
                    }
                ).encode(),
            )

    sources = asyncio.run(
        OpenAlexResearchProvider(Client()).search(
            "multi-agent systems organizational decisions",
            limit=3,
        )
    )
    assert len(sources) == 1
    assert sources[0].title == "Agents and organizational decisions"
    assert sources[0].publisher == "Research Journal"
    assert sources[0].content == "Multi-agent systems support organizational decisions"
    assert sources[0].url == "https://openalex.org/W123"
    assert sources[0].peer_review_status == "NOT_INDEPENDENTLY_VERIFIED"
    assert sources[0].full_text_reviewed is False


def test_openalex_peer_reviewed_search_excludes_dissertations_and_issue_records() -> None:
    request_urls: list[str] = []

    def published_article(title: str, work_type: str = "article") -> dict[str, object]:
        return {
            "id": f"https://openalex.org/{title.replace(' ', '')}",
            "display_name": title,
            "publication_year": 2025,
            "type": work_type,
            "is_paratext": False,
            "primary_location": {
                "source": {
                    "display_name": "Journal of Applied Research",
                    "type": "journal",
                }
            },
            "abstract_inverted_index": {
                "Evidence-based": [0],
                "comparison": [1],
                "findings": [2],
            },
        }

    class Client:
        async def get(self, url, *, allowed_content_types):
            request_urls.append(url)
            return WebResponse(
                url=url,
                content_type="application/json",
                body=json.dumps(
                    {
                        "results": [
                            published_article("Relevant published study"),
                            published_article("Digital tipping dissertation", "dissertation"),
                            published_article("Full Issue Table of Contents"),
                        ]
                    }
                ).encode(),
            )

    provider = OpenAlexResearchProvider(Client(), peer_reviewed_only=True)
    sources = asyncio.run(
        provider.search("evidence-based comparison", limit=3)
    )

    assert [source.title for source in sources] == ["Relevant published study"]
    assert sources[0].publication_type == "article"
    assert sources[0].publication_source_type == "journal"
    assert sources[0].peer_review_status == "NOT_INDEPENDENTLY_VERIFIED"
    assert sources[0].full_text_reviewed is False
    assert "per-page=15" in request_urls[0]
    assert "type%2Cis_paratext" in request_urls[0]
    assert "is_published" not in request_urls[0]


def test_openalex_search_simplifies_query_and_enforces_requested_year() -> None:
    request_urls: list[str] = []

    def article(title: str, year: int) -> dict[str, object]:
        return {
            "id": f"https://openalex.org/{title.replace(' ', '')}",
            "display_name": title,
            "publication_year": year,
            "type": "article",
            "is_paratext": False,
            "primary_location": {
                "source": {"display_name": "Food Research Journal", "type": "journal"}
            },
            "abstract_inverted_index": {
                "Food": [0],
                "truck": [1],
                "customer": [2],
                "satisfaction": [3],
                "loyalty": [4],
            },
        }

    unrelated = article("Online food delivery customer satisfaction and loyalty", 2024)
    unrelated["abstract_inverted_index"] = {
        "Online": [0],
        "food": [1],
        "delivery": [2],
        "services": [3],
        "improve": [4],
        "satisfaction": [5],
        "and": [6],
        "loyalty": [7],
    }

    class Client:
        async def get(self, url, *, allowed_content_types):
            request_urls.append(url)
            return WebResponse(
                url=url,
                content_type="application/json",
                body=json.dumps(
                    {
                        "results": [
                            article("Eligible food truck article", 2020),
                            article("Out of range food truck article", 2019),
                            unrelated,
                        ]
                    }
                ).encode(),
            )

    sources = asyncio.run(
        OpenAlexResearchProvider(Client(), peer_reviewed_only=True).search(
            "Find academic studies on food-truck customer satisfaction and loyalty "
            "published since 2020",
            limit=5,
        )
    )

    assert [source.title for source in sources] == ["Eligible food truck article"]
    assert "search=food+truck+customer+satisfaction+loyalty" in request_urls[0]


def test_tavily_provider_uses_basic_one_credit_search(monkeypatch) -> None:
    request: dict[str, object] = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "results": [
                    {
                        "title": "Research report",
                        "url": "https://example.org/report",
                        "content": "Relevant research on organizational decisions.",
                        "published_date": "2026-01-03",
                    }
                ]
            }

    class Client:
        def __init__(self, *, timeout):
            request["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, *, json):
            request["url"] = url
            request["body"] = json
            return Response()

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    sources = asyncio.run(
        TavilyResearchProvider("test-secret").search(
            "research systems",
            limit=10,
        )
    )

    assert request["url"] == "https://api.tavily.com/search"
    assert request["body"] == {
        "api_key": "test-secret",
        "query": "research systems",
        "search_depth": "basic",
        "max_results": 3,
        "include_answer": False,
        "include_raw_content": False,
    }
    assert len(sources) == 1
    assert sources[0].title == "Research report"
    assert sources[0].url == "https://example.org/report"
    assert sources[0].snippet == "Relevant research on organizational decisions."
    assert sources[0].quality_indicator == "tavily_search"


def test_tavily_provider_can_restrict_search_to_allowed_domains(monkeypatch) -> None:
    request: dict[str, object] = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"results": []}

    class Client:
        def __init__(self, *, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, *, json):
            request["body"] = json
            return Response()

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    asyncio.run(
        TavilyResearchProvider("test-secret").search(
            "Portland Oregon mobile food cart permits",
            include_domains=("portland.gov", "multco.us", "oregon.gov"),
        )
    )

    body = request["body"]
    assert isinstance(body, dict)
    assert body["include_domains"] == ["portland.gov", "multco.us", "oregon.gov"]


def test_official_research_retrieval_excludes_secondary_domains() -> None:
    class Provider:
        async def search(self, query, limit=5):
            return [
                ResearchSource(
                    title="Third-party permit guide",
                    url="https://example.org/permit-guide",
                    snippet="Permit details.",
                    quality_indicator="tavily_search",
                    content="Official mobile food cart permit requirements in Portland.",
                ),
                ResearchSource(
                    title="County food cart licensing",
                    url="https://multco.us/health/food-carts",
                    snippet="County licensing information.",
                    quality_indicator="tavily_search",
                    content="Official mobile food cart permit requirements in Portland.",
                ),
            ]

    sources, limitations = asyncio.run(
        retrieve_public_sources(
            Provider(),
            "official Portland Oregon mobile food cart permit requirements",
            official_only=True,
            allowed_domains=official_research_domains(
                "official Portland, OR mobile food cart permit requirements"
            ),
        )
    )

    assert [source.url for source in sources] == [
        "https://multco.us/health/food-carts"
    ]
    assert not limitations


def test_tavily_retrieval_rejects_passages_with_only_one_query_term() -> None:
    class Provider:
        async def search(self, query, limit=5):
            return [
                ResearchSource(
                    title="Unrelated page",
                    url="https://example.org/unrelated",
                    snippet="A general article.",
                    quality_indicator="tavily_search",
                    content="Food is an important part of community life.",
                ),
                ResearchSource(
                    title="Relevant fee page",
                    url="https://example.org/fees",
                    snippet="Mobile food-cart license fees.",
                    quality_indicator="tavily_search",
                    content="The annual food cart license fee is listed here.",
                ),
            ]

    sources, _ = asyncio.run(
        retrieve_public_sources(
            Provider(),
            "annual food cart license fee",
            limit=3,
        )
    )

    assert [source.title for source in sources] == ["Relevant fee page"]


def test_official_source_check_requires_https_and_a_government_domain() -> None:
    assert is_official_research_url("https://www.portland.gov/business")
    assert not is_official_research_url("http://www.portland.gov/business")
    assert not is_official_research_url("https://portland.gov.example.org/")


def test_research_provider_selection_uses_openalex_without_optional_key() -> None:
    assert configured_research_provider(
        enabled=False,
        endpoint_url=None,
    ) is None
    assert isinstance(
        configured_research_provider(enabled=True, endpoint_url=None),
        OpenAlexResearchProvider,
    )
    assert isinstance(
        configured_research_provider(
            enabled=True,
            endpoint_url=None,
            tavily_api_key="test-key",
        ),
        TavilyResearchProvider,
    )
    assert isinstance(
        configured_research_provider(
            enabled=True,
            endpoint_url="https://custom-search.example/search",
            tavily_api_key="test-key",
            scholarly=True,
        ),
        OpenAlexResearchProvider,
    )
    peer_reviewed = configured_research_provider(
        enabled=True,
        endpoint_url=None,
        scholarly=True,
        peer_reviewed_only=True,
    )
    assert isinstance(peer_reviewed, OpenAlexResearchProvider)
    assert peer_reviewed.peer_reviewed_only is True


def test_research_retrieval_uses_relevant_openalex_abstract_passages() -> None:
    class Provider:
        async def search(self, query, limit=5):
            return [
                ResearchSource(
                    title="Multi-agent decision-making",
                    url="https://openalex.org/W123",
                    snippet="Abstract",
                    source_type="scholarly",
                    quality_indicator="openalex_abstract",
                    publisher="Research Journal",
                    content=(
                        "Multi-agent systems can support organizational decision-making. "
                        "This paper identifies coordination challenges."
                    ),
                )
            ]

    sources, limitations = asyncio.run(
        retrieve_public_sources(
            Provider(),
            "multi-agent systems organizational decision-making",
            limit=3,
        )
    )
    assert len(sources) == 1
    assert sources[0].url == "https://openalex.org/W123"
    assert sources[0].content
    assert not limitations


def test_intelligence_capability_registry_statuses() -> None:
    from app.services.capability_registry import build_default_capability_registry

    registry = build_default_capability_registry()
    evidence = registry.get("evidence_retrieval")
    dataset = registry.get("dataset_analysis")
    assert evidence.execution_status == "implemented"
    assert dataset.execution_status == "implemented"
    assert evidence.permission_requirements == [
        "decision.context.read",
        "knowledge.document.read",
    ]
    assert "analysis.calculate" in dataset.permission_requirements


def test_meta_agent_plan_converts_to_valid_dynamic_team() -> None:
    from app.services.meta_agent import MetaAgentPlan, PlannedAgent

    plan = MetaAgentPlan(
        team_name="Career decision team",
        agents=[
            PlannedAgent(
                agent_id="career-research",
                display_name="Career Researcher",
                role="Career and Job Market Analyst",
                responsibility="Compare realistic career options.",
                objective="Identify labor-market evidence and trade-offs.",
                task_scope=["Review the supplied career context."],
                required_capabilities=[
                    "evidence_retrieval",
                    "dataset_analysis",
                ],
            ),
            PlannedAgent(
                agent_id="risk-review",
                display_name="Risk Reviewer",
                role="Career Risk Analyst",
                responsibility="Identify assumptions and career risks.",
                objective="Challenge unsupported career claims.",
                task_scope=["Review prerequisite agent findings."],
                required_capabilities=["risk_identification"],
                dependencies=["career-research"],
            ),
            PlannedAgent(
                agent_id="option-comparison",
                display_name="Option Comparator",
                role="Career Option Comparison Analyst",
                responsibility="Compare the supplied career options.",
                objective="Return a bounded comparison without a recommendation.",
                task_scope=["Use only the supplied career alternatives."],
                required_capabilities=["alternative_comparison"],
            ),
        ],
    )
    from app.services.capability_registry import build_default_capability_registry

    team = plan.to_team_specification(build_default_capability_registry())
    assert team.team_name == "Career decision team"
    assert [agent.agent_id for agent in team.agents] == [
        "career-research",
        "risk-review",
        "option-comparison",
    ]
    assert team.agents[0].professional_role == "Career and Job Market Analyst"
    assert {
        field.name for field in team.agents[0].output_contract.fields
    } == {"evidence", "analysis"}
    assert team.agents[0].permission_boundaries.allowed_permissions == [
        "decision.context.read",
        "knowledge.document.read",
        "knowledge.dataset.read",
        "analysis.calculate",
    ]
    assert {
        field.name for field in team.agents[2].output_contract.fields
    } == {"alternative_comparison"}
    assert {
        field.name for field in team.agents[2].input_contract.fields
    } == {"decision_context", "dependency_results"}
    assert "knowledge.document.read" in (
        team.agents[0].permission_boundaries.allowed_permissions
    )


def test_meta_agent_plan_normalizes_generated_ids_and_keeps_dependencies() -> None:
    from app.services.meta_agent import MetaAgentPlan, PlannedAgent
    from app.services.capability_registry import build_default_capability_registry

    plan = MetaAgentPlan(
        team_name="Generated comparison team",
        agents=[
            PlannedAgent(
                agent_id="agent_0:001",
                display_name="Comparison Analyst",
                role="Career Analyst",
                responsibility="Compare the supplied options.",
                objective="Return a bounded comparison.",
                task_scope=["Use only the supplied context."],
                required_capabilities=["alternative_comparison"],
            ),
            PlannedAgent(
                agent_id="agent_1:002",
                display_name="Verifier",
                role="Verification Specialist",
                responsibility="Check the comparison.",
                objective="Identify unsupported findings.",
                task_scope=["Review the comparison output."],
                required_capabilities=["verification"],
                dependencies=["agent_0:001"],
            ),
        ],
    )

    team = plan.to_team_specification(build_default_capability_registry())

    assert [agent.agent_id for agent in team.agents] == [
        "agent_0-001",
        "agent_1-002",
    ]
    assert team.agents[1].dependencies == ["agent_0-001"]


def test_meta_agent_orders_risk_and_verification_after_analysis() -> None:
    from app.services.meta_agent import MetaAgentPlan, MetaAgentPlanner, PlannedAgent

    plan = MetaAgentPlan(
        team_name="Context-specific team",
        agents=[
            PlannedAgent(
                agent_id="primary-analysis",
                display_name="Primary Analyst",
                role="Career Analyst",
                responsibility="Analyze the supplied options.",
                objective="Compare options against the stated objective.",
                task_scope=["Use supplied evidence only."],
                required_capabilities=["evidence_retrieval", "dataset_analysis"],
                dependencies=["risk-review"],
            ),
            PlannedAgent(
                agent_id="risk-review",
                display_name="Risk Specialist",
                role="Career Risk Analyst",
                responsibility="Identify material risks.",
                objective="Use analysis outputs and context to identify risks.",
                task_scope=["Review available prerequisite results."],
                required_capabilities=["risk_identification"],
            ),
            PlannedAgent(
                agent_id="local-review",
                display_name="Reasoning Specialist",
                role="Local Reasoning Specialist",
                responsibility="Review unresolved assumptions.",
                objective="Provide bounded reasoning.",
                task_scope=["Use supplied findings only."],
                required_capabilities=["local_llm_reasoning"],
            ),
        ],
    )

    class PlannedInference:
        async def generate_structured(self, prompt, response_model):
            return plan

    planned = asyncio.run(
        MetaAgentPlanner(PlannedInference()).plan(
            {"alternatives": ["Option A", "Option B"]},
            [
                "evidence_retrieval",
                "dataset_analysis",
                "risk_identification",
                "local_llm_reasoning",
                "verification",
            ],
        )
    )
    agents = {agent.agent_id: agent for agent in planned.agents}

    assert set(agents["risk-review"].dependencies) == {
        "primary-analysis",
        "local-review",
    }
    assert agents["primary-analysis"].dependencies == []
    assert agents["local-review"].dependencies == []
    assert set(agents["independent-verifier"].dependencies) == set(agents) - {
        "independent-verifier",
    }
