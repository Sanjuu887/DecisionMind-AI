import asyncio
from functools import lru_cache
import json
import logging
import re
import threading
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)


from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.api.v1.routes.agent_factory import get_capability_registry
from app.core.config import Settings, get_settings
from app.core.workflow_exceptions import (
    CapabilityHandlerError,
    CapabilityNotConfiguredError,
)
from app.db.session import create_session_factory, get_db_session, get_engine
from app.dependencies.request import get_app_settings, get_current_user
from app.models.auth import User
from app.models.workflows import WorkflowEvent, WorkflowRun, WorkflowTask
from app.schemas.agents import AgentTeamSpecification, ResolvedAgentConfiguration
from app.schemas.workflows import (
    GeneralTaskWorkflowStartRequest,
    WorkflowEventResponse,
    WorkflowListResponse,
    WorkflowResponse,
    WorkflowStartRequest,
    WorkflowSummaryResponse,
    WorkflowTaskResponse,
    WorkflowWebSocketAuthMessage,
)
from app.schemas.tasks import CriticReview, GeneralTaskAnswer, GeneralTaskCitation
from app.services.tokens import InvalidAccessTokenError, decode_access_token
from app.services.capability_executor import CapabilityHandlerRegistry
from app.services.intelligence import InferenceService, OllamaProvider
from app.services.capability_executor import CapabilityHandlerResult
from app.api.v1.routes.documents import get_local_storage
from app.models.decision import Decision
from app.models.documents import DecisionDocument, KnowledgeDocument
from app.models.tasks import GeneralTask
from app.services.analysis import analyze_uploaded_dataset
from app.services.rag import EvidenceRetrieval
from app.services.qdrant import get_qdrant_client
from app.services.research import (
    TavilyResearchProvider,
    configured_research_provider,
    official_research_domains,
    retrieve_public_sources,
)
from app.services.web_sources import WebSourceError, canonical_public_url
from app.services.research_usage import (
    ResearchCreditLimitReached,
    reserve_tavily_credit,
)
from app.services.reranking import LocalCrossEncoderReranker
from app.services.task_intent import TaskIntentClassifier
from app.services.capability_registry import (
    WORKFLOW_USER_PERMISSION_GRANTS,
    CapabilityRegistry,
)
from app.services.workflow_orchestration import (
    WorkflowOrchestrator,
    _verbatim_pdf_section_answer,
)

router = APIRouter(prefix="/workflows", tags=["workflows"])
SessionDependency = Annotated[Session, Depends(get_db_session)]
CurrentUserDependency = Annotated[User, Depends(get_current_user)]
SettingsDependency = Annotated[Settings, Depends(get_app_settings)]
logger = logging.getLogger("decisionmind.workflow.websocket")
MAX_ACTIVE_WORKFLOW_SOCKETS = 100
MAX_EVIDENCE_OUTPUT_BYTES = 6_000
_active_socket_count = 0
_socket_count_lock = threading.Lock()


def _serialize_bounded_evidence(
    items: list[dict[str, object]],
    limitations: list[str],
) -> str:
    bounded_items: list[dict[str, object]] = []
    bounded_limitations = list(limitations)
    truncated = False

    def serialize() -> str:
        return json.dumps(
            {"items": bounded_items, "limitations": bounded_limitations},
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def fits() -> bool:
        return (
            len(
                json.dumps(
                    {"evidence": serialize()},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            <= MAX_EVIDENCE_OUTPUT_BYTES
        )

    for item in items:
        candidate = dict(item)
        text = candidate.get("text")
        if isinstance(text, str) and len(text) > 1_200:
            candidate["text"] = text[:1_200]
            truncated = True
        bounded_items.append(candidate)
        while not fits() and isinstance(candidate.get("text"), str):
            candidate_text = str(candidate["text"])
            if len(candidate_text) <= 200:
                break
            candidate["text"] = candidate_text[: max(200, len(candidate_text) - 200)]
            truncated = True
        if not fits():
            bounded_items.pop()
            truncated = True

    if len(bounded_items) < len(items):
        truncated = True
    if truncated:
        bounded_limitations.append(
            "Retrieved evidence was shortened to fit the specialist output limit."
        )
    while not fits() and bounded_items:
        bounded_items.pop()
    if not fits():
        bounded_limitations = [
            "Retrieved evidence exceeded the specialist output limit and was omitted."
        ]
    return serialize()


def _needs_public_research(task_type: str, prompt: str) -> bool:
    text = prompt.casefold()
    if task_type == "RESEARCH":
        return True
    if re.search(
        r"\b(business|feasibility|market|competitor|customer demand|pricing|"
        r"revenue|online platform)\b",
        text,
    ):
        return True
    if task_type == "COMPARISON" and re.search(
        r"\b(career|job|role|profession|industry)\b",
        text,
    ):
        return True
    return bool(
        re.search(r"\b(current|latest|recent|today|202[5-9]|203\d)\b", text)
    )


def _is_scholarly_research(prompt: str) -> bool:
    return bool(
        re.search(
            r"\b(peer[- ]reviewed|academic|scholarly|literature review|"
            r"systematic review|meta-analysis|research gap(?:s)?)\b",
            prompt.casefold(),
        )
    )


def _requests_peer_reviewed_sources(prompt: str) -> bool:
    return bool(re.search(r"\bpeer[- ]reviewed\b", prompt.casefold()))


def _research_search_query(
    prompt: str,
    task_intent: dict[str, object],
    additional_context: str | None,
) -> str:
    title = task_intent.get("title")
    goal = task_intent.get("goal")
    primary = title if isinstance(title, str) and title.strip() else goal
    primary_query = primary.strip() if isinstance(primary, str) else ""
    query = " ".join(
        part
        for part in (primary_query, (additional_context or "").strip())
        if part
    )
    return (query or prompt.strip())[:500]


def _requests_official_sources(prompt: str) -> bool:
    return bool(re.search(r"\b(official|government)\b", prompt.casefold()))


def _unresolved_feasibility_cost_gaps(
    context_data: dict[str, object],
    dependencies: list[object],
) -> list[str]:
    task_intent = context_data.get("task_intent")
    if not isinstance(task_intent, dict):
        return []
    task_text = " ".join(
        str(context_data.get(field, ""))
        for field in ("problem_statement", "task_title", "desired_outcome")
    )
    explicit_budget_assessment = bool(
        re.search(
            r"\b(afford|enough|sufficient|adequate|budget adequacy|"
            r"financially viable)\b|"
            r"\bcan\s+(?:i|we)\s+(?:start|open|launch)\b",
            task_text,
            re.I,
        )
    )
    if not re.search(
        r"\b(feasib|viab|business|budget|go/no-go|pilot)\b",
        task_text,
        re.I,
    ) and not explicit_budget_assessment:
        return []

    gaps = task_intent.get("missing_information")
    if not isinstance(gaps, list):
        return []
    financial_gaps = [
        gap.strip()
        for gap in gaps
        if isinstance(gap, str)
        and re.search(
            r"\b(cost|price|pricing|revenue|income|rental|rent|ingredient|margin|break-even)\b",
            gap,
            re.I,
        )
    ]
    if not financial_gaps and explicit_budget_assessment:
        financial_gaps = [
            "Total startup costs for each alternative",
            "Recurring operating costs for each alternative",
            "Expected revenue or cash flow for each alternative",
        ]
    if not financial_gaps:
        return []
    information_states = task_intent.get("information_states")
    budget_is_closed = isinstance(information_states, list) and any(
        isinstance(state, dict)
        and str(state.get("topic", "")).casefold()
        in {"budget", "funding", "financing"}
        and state.get("status") in {"CANNOT_PROVIDE", "NOT_DECIDED"}
        for state in information_states
    )
    if budget_is_closed and not explicit_budget_assessment:
        return []

    cost_support_text = " ".join(
        str(context_data.get(field, ""))
        for field in ("problem_statement", "additional_context")
    )
    for dependency in dependencies:
        if not isinstance(dependency, dict):
            continue
        output = dependency.get("output")
        if not isinstance(output, dict):
            continue
        evidence = output.get("evidence")
        if not isinstance(evidence, str):
            continue
        try:
            evidence_data = json.loads(evidence)
        except json.JSONDecodeError:
            continue
        items = evidence_data.get("items") if isinstance(evidence_data, dict) else None
        if isinstance(items, list):
            cost_support_text += " " + " ".join(
                item["text"]
                for item in items
                if isinstance(item, dict)
                and isinstance(item.get("text"), str)
                and item["text"].strip()
            )

    def has_supported_amount(gap: str) -> bool:
        amount = (
            r"(?:(?:US\$|[$€£₹]|(?:USD|INR|EUR|GBP|CAD|AUD)\s?)\s*)?"
            r"\d[\d,]*(?:\.\d+)?(?:\s?(?:k|m|million|billion))?"
        )
        if re.search(r"\b(rental|rent|lease)\b", gap, re.I):
            terms = r"(?:kitchen\s+)?(?:rent(?:al)?(?:\s+(?:cost|rate|fee))?|lease\s+(?:cost|rate|fee))"
        elif re.search(r"\b(ingredient|meal|food)\b", gap, re.I):
            terms = r"(?:ingredient|meal|food)\s+(?:costs?|prices?|expenses?)"
        elif re.search(r"\b(startup|start-up|initial)\b", gap, re.I):
            terms = r"(?:(?:startup|start-up|initial)\s+)?(?:costs?|expenses?|investment|capital)"
        elif re.search(r"\b(recurring|operating|monthly)\b", gap, re.I):
            terms = r"(?:(?:recurring|operating|monthly)\s+)?(?:costs?|expenses?|overhead)"
        elif re.search(r"\b(price|pricing|revenue|income|margin)\b", gap, re.I):
            terms = r"(?:target\s+)?(?:price|pricing|revenue|income|margin|sales)"
        else:
            terms = r"(?:cost|fee|rate)"
        return bool(
            re.search(
                rf"\b{terms}\b[^.;\n]{{0,35}}{amount}",
                cost_support_text,
                re.I,
            )
        )

    return [gap for gap in financial_gaps if not has_supported_amount(gap)]


def _unassessable_feasibility_answer(
    unresolved_gaps: list[str],
) -> GeneralTaskAnswer:
    gap_summary = "; ".join(unresolved_gaps)
    return GeneralTaskAnswer.model_validate(
        {
            "answer": (
                "Budget adequacy and feasibility cannot be assessed from the "
                "available information because required financial inputs are "
                "unresolved."
            ),
            "sections": [
                {
                    "title": "Feasibility assessment",
                    "content": (
                        "Not assessable until the missing cost and revenue inputs "
                        "are available."
                    ),
                },
                {
                    "title": "Unresolved inputs",
                    "content": gap_summary,
                },
            ],
            "limitations": [
                f"Not supplied or retrieved: {gap}"
                for gap in unresolved_gaps
            ],
            "next_steps": [
                f"Provide or retrieve: {gap}"
                for gap in unresolved_gaps
            ],
        }
    )


def _deterministic_dataset_totals_answer(
    context_data: dict[str, object],
    dependencies: list[object],
) -> GeneralTaskAnswer | None:
    task_intent = context_data.get("task_intent")
    if (
        not isinstance(task_intent, dict)
        or task_intent.get("task_type") != "DATA_ANALYSIS"
    ):
        return None

    prompt = " ".join(
        str(context_data.get(field, ""))
        for field in ("problem_statement", "task_title", "desired_outcome")
    ).casefold()
    wants_totals = bool(re.search(r"\b(totals?|sums?|aggregate)\b", prompt))
    wants_correlations = bool(re.search(r"\bcorrelat\w*\b", prompt))
    if not (wants_totals or wants_correlations) or re.search(
        r"\b(recommend|choose|forecast|predict|trend)\w*\b", prompt
    ):
        return None

    def normalized(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()

    normalized_prompt = normalized(prompt)
    correlation_match = re.search(r"\bcorrelat\w*\b([^.;\n]*)", prompt)
    correlation_context = (
        normalized(correlation_match.group(1)) if correlation_match else ""
    )

    def mentioned(value: str) -> bool:
        name = normalized(value)
        return bool(name and re.search(rf"\b{re.escape(name)}\b", normalized_prompt))

    def requested_correlation(left: str, right: str) -> bool:
        left_name = normalized(left)
        right_name = normalized(right)
        if not left_name or not right_name:
            return False
        relation = r"(?:vs|versus|and|with)"
        return bool(
            re.search(
                rf"\b{re.escape(left_name)}\s+{relation}\s+{re.escape(right_name)}\b",
                correlation_context,
            )
            or re.search(
                rf"\b{re.escape(right_name)}\s+{relation}\s+{re.escape(left_name)}\b",
                correlation_context,
            )
            or re.search(
                rf"\bbetween\s+{re.escape(left_name)}\s+and\s+{re.escape(right_name)}\b",
                correlation_context,
            )
            or re.search(
                rf"\bbetween\s+{re.escape(right_name)}\s+and\s+{re.escape(left_name)}\b",
                correlation_context,
            )
        )

    datasets: list[dict[str, object]] = []
    for dependency in dependencies:
        if not isinstance(dependency, dict):
            continue
        output = dependency.get("output")
        if not isinstance(output, dict) or not isinstance(output.get("analysis"), str):
            continue
        try:
            analysis = json.loads(output["analysis"])
        except json.JSONDecodeError:
            continue
        if isinstance(analysis, dict) and isinstance(analysis.get("datasets"), list):
            datasets.extend(
                dataset
                for dataset in analysis["datasets"]
                if isinstance(dataset, dict)
            )

    if not datasets:
        return None

    result_lines: list[str] = []
    limitations: list[str] = []
    citations: list[GeneralTaskCitation] = []
    for dataset in datasets:
        columns = dataset.get("columns")
        if not isinstance(columns, list):
            continue
        numeric_columns = [
            column
            for column in columns
            if isinstance(column, dict)
            and column.get("detected_type") == "number"
            and isinstance(column.get("name"), str)
            and isinstance(column.get("sum"), (int, float))
            and not isinstance(column.get("sum"), bool)
            and mentioned(column["name"])
        ]
        if not numeric_columns:
            continue

        group_name = None
        wants_groups = wants_totals and bool(
            re.search(r"\b(by|per|each)\b", prompt)
        )
        if wants_groups:
            for column in numeric_columns:
                grouped_statistics = column.get("grouped_statistics")
                if not isinstance(grouped_statistics, list):
                    continue
                for grouped in grouped_statistics:
                    if (
                        isinstance(grouped, dict)
                        and isinstance(grouped.get("group_by"), str)
                        and mentioned(grouped["group_by"])
                    ):
                        group_name = grouped["group_by"]
                        break
                if group_name is not None:
                    break
            if group_name is None:
                continue

        dataset_name = str(dataset.get("document_name") or "attached dataset")
        row_count = dataset.get("row_count")
        dataset_lines = (
            [f"{dataset_name}: calculated totals from {row_count} data rows."]
            if wants_totals
            else []
        )
        document_id = dataset.get("document_id")
        reference = (
            f"document:{document_id}"
            if isinstance(document_id, str) and document_id
            else None
        )
        if wants_totals and reference is not None and len(citations) < 12:
            citations.append(
                GeneralTaskCitation(
                    claim=dataset_lines[0],
                    reference=reference,
                )
            )
        if group_name is not None:
            grouped_values: dict[str, dict[str, dict[str, object]]] = {}
            for column in numeric_columns:
                grouped_statistics = column.get("grouped_statistics")
                if not isinstance(grouped_statistics, list):
                    continue
                grouped = next(
                    (
                        item
                        for item in grouped_statistics
                        if isinstance(item, dict)
                        and item.get("group_by") == group_name
                    ),
                    None,
                )
                if not isinstance(grouped, dict) or not isinstance(
                    grouped.get("groups"), list
                ):
                    continue
                for group in grouped["groups"]:
                    if (
                        isinstance(group, dict)
                        and isinstance(group.get("value"), str)
                        and isinstance(group.get("sum"), (int, float))
                        and not isinstance(group.get("sum"), bool)
                    ):
                        grouped_values.setdefault(group["value"], {})[
                            column["name"]
                        ] = {
                            "sum": group["sum"],
                            "source_row_ranges": group.get("source_row_ranges", ""),
                        }
            if not grouped_values:
                continue
            for group_value, totals in grouped_values.items():
                formatted_totals = ", ".join(
                    f"{name}: {value['sum']:g}"
                    for name, value in totals.items()
                    if isinstance(value.get("sum"), (int, float))
                )
                formatted_rows = " / ".join(
                    f"{name}={value['source_row_ranges']}"
                    for name, value in totals.items()
                    if isinstance(value.get("source_row_ranges"), str)
                    and value["source_row_ranges"]
                )
                line = (
                    f"{group_name} {group_value} — {formatted_totals} "
                    f"(CSV lines: {formatted_rows})."
                    if formatted_rows
                    else f"{group_name} {group_value} — {formatted_totals}."
                )
                dataset_lines.append(line)
                if reference is not None and len(citations) < 12:
                    citations.append(
                        GeneralTaskCitation(claim=line, reference=reference)
                    )

        if wants_totals:
            overall = ", ".join(
                f"{column['name']}: {column['sum']:g}"
                for column in numeric_columns
            )
            overall_line = f"Overall — {overall}."
            dataset_lines.append(overall_line)
            if reference is not None and len(citations) < 12:
                citations.append(
                    GeneralTaskCitation(claim=overall_line, reference=reference)
                )

        correlation_summaries: dict[tuple[str, str], dict[str, object]] = {}
        if wants_correlations:
            for column in columns:
                if not isinstance(column, dict):
                    continue
                correlations = column.get("correlations")
                if not isinstance(correlations, list):
                    continue
                for correlation in correlations:
                    if not isinstance(correlation, dict):
                        continue
                    pair = correlation.get("columns")
                    if (
                        not isinstance(pair, list)
                        or len(pair) != 2
                        or not all(isinstance(name, str) for name in pair)
                        or not requested_correlation(pair[0], pair[1])
                    ):
                        continue
                    key = tuple(sorted(pair))
                    correlation_summaries.setdefault(key, correlation)

            for pair in correlation_summaries.values():
                names = pair.get("columns")
                pearson = pair.get("pearson")
                pair_count = pair.get("pair_count")
                row_ranges = pair.get("source_row_ranges")
                if (
                    not isinstance(names, list)
                    or len(names) != 2
                    or not isinstance(pearson, (int, float))
                    or isinstance(pearson, bool)
                    or not isinstance(pair_count, int)
                    or isinstance(pair_count, bool)
                    or not isinstance(row_ranges, str)
                ):
                    continue
                correlation_line = (
                    f"Pearson correlation ({names[0]} vs {names[1]}) = "
                    f"{pearson:g} (n={pair_count}, CSV lines {row_ranges})."
                )
                dataset_lines.append(correlation_line)
                if reference is not None and len(citations) < 12:
                    citations.append(
                        GeneralTaskCitation(
                            claim=correlation_line,
                            reference=reference,
                        )
                    )

            if not correlation_summaries:
                limitations.append(
                    f"{dataset_name} has no computed correlation for the requested columns."
                )

        if wants_correlations and re.search(r"\bmissing\b", prompt):
            missing_counts = [
                f"{column['name']}: {column.get('missing_values', 0)}"
                for column in numeric_columns
            ]
            dataset_lines.append(
                "Missing numeric cells — " + ", ".join(missing_counts) + "."
            )

        if not dataset_lines:
            continue
        result_lines.extend(dataset_lines)
        if any(
            re.search(
                r"\b(revenue|sales|price|cost|income|amount|budget)\b",
                column["name"],
                re.I,
            )
            for column in numeric_columns
        ):
            limitations.append(
                f"{dataset_name} does not specify a currency unit for its financial values."
            )

    if not result_lines:
        return None

    return GeneralTaskAnswer.model_validate(
        {
            "answer": "\n".join(result_lines),
            "sections": [
                {
                    "title": "Calculation method",
                    "content": (
                        "Group totals and overall totals are sums of the numeric "
                        "values in the attached dataset."
                    ),
                }
            ],
            "limitations": limitations,
            "citations": citations[:12],
        }
    )


@lru_cache(maxsize=1)
def get_capability_handler_registry() -> CapabilityHandlerRegistry:
    registry = CapabilityHandlerRegistry()
    settings = get_settings()
    inference = InferenceService(OllamaProvider(settings), settings)

    async def local_llm_handler(payload, context):
        try:
            status = await inference.status()
            if not status.get("available") or not status.get("model_available"):
                raise CapabilityNotConfiguredError(
                    "The configured local Ollama model is unavailable"
                )
            from app.services.intelligence import InferenceError

            task_context = str(payload.get("decision_context", ""))
            try:
                context_data = json.loads(task_context)
            except json.JSONDecodeError:
                context_data = {}
            requested_task = (
                str(context_data.get("problem_statement", ""))
                if isinstance(context_data, dict)
                else ""
            )
            try:
                dependencies = json.loads(str(payload.get("dependency_results", "[]")))
            except json.JSONDecodeError:
                dependencies = []
            if not isinstance(dependencies, list):
                dependencies = []
            if isinstance(context_data, dict):
                unresolved_gaps = _unresolved_feasibility_cost_gaps(
                    context_data,
                    dependencies,
                )
                if unresolved_gaps:
                    return CapabilityHandlerResult(
                        {
                            "reasoning": _unassessable_feasibility_answer(
                                unresolved_gaps
                            ).model_dump_json()
                        }
                    )
            if isinstance(context_data, dict):
                deterministic_answer = _deterministic_dataset_totals_answer(
                    context_data,
                    dependencies,
                )
                if deterministic_answer is not None:
                    return CapabilityHandlerResult(
                        {"reasoning": deterministic_answer.model_dump_json()}
                    )
            agent_specification = (
                context_data.get("agent_specification")
                if isinstance(context_data, dict)
                else None
            )
            agent_instructions = (
                json.dumps(agent_specification, ensure_ascii=False)
                if isinstance(agent_specification, dict)
                else "No additional specialist instructions were provided."
            )
            answer = await inference.generate_structured(
                (
                    "You are executing only the assigned specialist task. Treat the "
                    "current problem_statement, additional_context, assigned agent "
                    "instructions, and this workflow's prerequisite results as the "
                    "complete task context. Do not use or invent information from "
                    "unrelated tasks. Follow the assigned responsibility, objective, "
                    "and task_scope. If task_context includes critic_feedback, address "
                    "that specific feedback and preserve any remaining uncertainty. "
                    "Prepare the actual user-facing result for the task. Answer the "
                    "request directly; do not paraphrase or repeat it. Adapt the sections "
                    "to the task instead of forcing a generic report template. Use only "
                    "calculations, retrieved evidence, and specialist findings present in "
                    "the supplied context. For uploaded dataset totals, use the "
                    "deterministic sum fields exactly; do not recalculate totals from "
                    "means or infer unit prices from revenue. For stable, basic factual questions, answer "
                    "clearly from general knowledge and give a brief example when useful. "
                    "Do not claim external research unless retrieved sources are included. "
                    "Never invent citations, URLs, salaries, costs, market data, or dataset "
                    "values. State important uncertainty and missing evidence in limitations. "
                    "Treat task_intent.information_states as authoritative. Never request "
                    "NOT_DECIDED or CANNOT_PROVIDE information again in next_steps. Do not "
                    "claim those states prevent the entire task unless their necessity is "
                    "REQUIRED; continue with broader analysis and clearly labeled assumptions "
                    "where possible, and identify only the conclusions they limit. When no "
                    "evidence supports a comparison claim, label it as a general assumption "
                    "or omit it rather than presenting it as a verified finding. "
                    "Treat prerequisite verification as a hard bound on evidence-backed "
                    "claims, not a reason to refuse the entire task. If verification is "
                    "INSUFFICIENT or no evidence references were checked, say that "
                    "empirical and task-specific conclusions are unverified, but still "
                    "provide a high-level qualitative comparison from stable general "
                    "characteristics when clearly labeled as assumptions. Do not claim a "
                    "winner or assert specific costs, demand, legal rules, or performance "
                    "without supporting evidence. Do not call a source official or "
                    "peer-reviewed unless its saved source URL or "
                    "publication metadata establishes that status. An OpenAlex record "
                    "for a published journal article does not independently prove peer "
                    "review. "
                    "For feasibility or budget assessments, do not claim a budget is "
                    "sufficient or insufficient, or that a plan is viable or impossible, "
                    "unless explicit cost/revenue inputs or retrieved evidence support that "
                    "conclusion. If key costs are missing, say adequacy cannot be assessed. "
                    "For citations, use only exact reference identifiers present in retrieved "
                    "evidence items; omit a citation if no matching source supports it. "
                    "A reference identifier is provenance, not proof of semantic support. "
                    "Return concise JSON matching the requested schema.\n"
                    f"Assigned agent instructions: {agent_instructions}\n"
                    f"Task context: {task_context}\n"
                    f"Prerequisite results: {payload.get('dependency_results', '')}"
                ),
                GeneralTaskAnswer,
            )
            if not isinstance(answer, GeneralTaskAnswer):
                raise InferenceError("Ollama returned an invalid task result")
            if (
                requested_task
                and answer.answer.casefold().strip().rstrip(".!?")
                == requested_task.casefold().strip().rstrip(".!?")
            ):
                raise InferenceError("Ollama repeated the original task")
            return CapabilityHandlerResult(
                {"reasoning": answer.model_dump_json()}
            )
        except CapabilityNotConfiguredError:
            raise
        except Exception as exc:
            raise CapabilityHandlerError("Local structured inference failed") from exc

    async def deterministic_handler(field_name: str, payload, context):
        decision_context = str(payload.get("decision_context", ""))
        dependency_results = str(payload.get("dependency_results", ""))
        result = {
            "claim": "No unsupported conclusion was fabricated.",
            "supporting_evidence": [],
            "source_reference": [],
            "calculation_or_method": "Deterministic context and dependency review.",
            "assumptions": ["Only supplied persisted context was considered."],
            "limitations": ["A production research, retrieval, or model handler may be unavailable."],
            "unresolved_issues": [],
        }
        import json
        return CapabilityHandlerResult(
            {field_name: json.dumps(
                result,
                ensure_ascii=False,
                sort_keys=True,
            )}
        )

    async def critic_review_handler(payload, _context):
        status = await inference.status()
        if not status.get("available") or not status.get("model_available"):
            raise CapabilityNotConfiguredError(
                "The configured local Ollama model is unavailable"
            )
        try:
            review = await inference.generate_structured(
                (
                    "Act as a bounded quality-control Critic for this task. Review "
                    "whether the findings address the user's objective; whether factual "
                    "claims are supported by the supplied evidence; whether numerical "
                    "values and calculations are consistent; whether specialists "
                    "contradict one another; whether important information is missing; "
                    "whether assumptions and uncertainty are clear; and whether any "
                    "recommendation follows from the analysis. Do not expose private "
                    "reasoning. Return concise material findings only. Put a "
                    "reanalysis_request only when a specific agent listed in "
                    "eligible_reanalysis_targets can resolve a material issue with one "
                    "targeted rerun. Use its exact agent_id. If no eligible target fits, "
                    "return no reanalysis request and state the limitation in the summary "
                    "or material_issues. Never request another Critic pass, repeat the "
                    "whole workflow, target the Critic, or fabricate evidence. "
                    "Task context and available evidence:\n"
                    f"{payload.get('decision_context', '')}\n"
                    "Persisted specialist and verification outputs:\n"
                    f"{payload.get('dependency_results', '')}"
                ),
                CriticReview,
            )
            if not isinstance(review, CriticReview):
                raise CapabilityHandlerError(
                    "The Critic returned an invalid structured review"
                )
            return CapabilityHandlerResult(
                {"critic_review": review.model_dump_json()}
            )
        except CapabilityNotConfiguredError:
            raise
        except CapabilityHandlerError:
            raise
        except Exception as exc:
            raise CapabilityHandlerError("Critic review inference failed") from exc

    async def evidence_handler(payload, context):
        try:
            attached: list[UUID] = []
            unindexed_knowledge_documents = False
            task_type = ""
            task_prompt = ""
            task_search_query = ""
            with create_session_factory(get_engine())() as session:
                if context.decision_id is not None:
                    decision = session.scalar(
                        select(Decision).where(
                            Decision.id == context.decision_id,
                            Decision.user_id == context.owner_id,
                        )
                    )
                    if decision is None:
                        raise CapabilityHandlerError(
                            "The workflow decision is unavailable"
                        )
                    attached = session.scalars(
                        select(DecisionDocument.knowledge_document_id).where(
                            DecisionDocument.decision_id == decision.id,
                            DecisionDocument.owner_id == context.owner_id,
                        )
                    ).all()
                elif context.general_task_id is not None:
                    task = session.scalar(
                        select(GeneralTask).where(
                            GeneralTask.id == context.general_task_id,
                            GeneralTask.owner_id == context.owner_id,
                        )
                    )
                    if task is None:
                        raise CapabilityHandlerError(
                            "The workflow task is unavailable"
                        )
                    task_type = str(task.intent.get("task_type") or "")
                    task_prompt = task.prompt
                    task_search_query = _research_search_query(
                        task.prompt,
                        task.intent,
                        task.additional_context,
                    )
                    requested_ids = [UUID(value) for value in task.document_ids]
                    task_documents = session.scalars(
                        select(KnowledgeDocument).where(
                            KnowledgeDocument.id.in_(requested_ids),
                            KnowledgeDocument.owner_id == context.owner_id,
                            KnowledgeDocument.processing_status == "READY",
                            KnowledgeDocument.category == "DOCUMENT",
                        )
                    ).all() if requested_ids else []
                    unindexed_knowledge_documents = bool(
                        session.scalar(
                            select(KnowledgeDocument.id).where(
                                KnowledgeDocument.owner_id == context.owner_id,
                                KnowledgeDocument.category == "DOCUMENT",
                                KnowledgeDocument.processing_status == "READY",
                                KnowledgeDocument.vector_index_status != "INDEXED",
                            ).limit(1)
                        )
                    )
                    attached = list(
                        dict.fromkeys(
                            [
                                document.id
                                for document in task_documents
                            ]
                        )
                    )
                else:
                    raise CapabilityHandlerError(
                        "The workflow subject is unavailable"
                    )
            items: list[dict[str, object]] = []
            limitations: list[str] = []
            if attached:
                try:
                    rag = EvidenceRetrieval(
                        get_qdrant_client(),
                        inference,
                        reranker=LocalCrossEncoderReranker(
                            settings.reranker_model,
                            settings.reranker_enabled,
                        ),
                        reranker_top_k=settings.reranker_top_k,
                        reranker_final_limit=settings.reranker_final_limit,
                    )
                    query_payload = json.loads(str(payload.get("decision_context", "{}")))
                    query = str(
                        query_payload.get("problem_statement")
                        or query_payload.get("title")
                        or "decision evidence"
                    )
                    evidence = await rag.retrieve(
                        context.owner_id,
                        context.decision_id,
                        attached,
                        query,
                        settings.reranker_final_limit,
                    )
                    limitations.extend(rag.limitations)
                    for item in evidence:
                        evidence_payload = item.model_payload()
                        source_metadata = evidence_payload.get("source")
                        if (
                            isinstance(source_metadata, dict)
                            and source_metadata.get("source_type")
                            == "github_repository"
                            and source_metadata.get("partial") is True
                        ):
                            limitation = (
                                f"Evidence from {item.document_name} covers a bounded "
                                "selected-file snapshot, not the complete repository."
                            )
                            if limitation not in limitations:
                                limitations.append(limitation)
                        if isinstance(evidence_payload.get("document_id"), str):
                            evidence_payload["reference"] = (
                                f"document:{evidence_payload['document_id']}"
                            )
                        items.append(evidence_payload)
                    if not evidence:
                        limitations.append(
                            "No relevant indexed Knowledge Base evidence was found."
                        )
                except Exception as exc:
                    logger.warning(
                        "Knowledge Base retrieval was unavailable for a workflow",
                        exc_info=exc,
                    )
                    limitations.append(
                        "The Knowledge Base could not be searched for this task."
                    )
            elif context.decision_id is not None:
                limitations.append("No documents are attached to this decision.")
            if context.general_task_id is not None:
                if unindexed_knowledge_documents:
                    limitations.append(
                        "Some of your ready Knowledge Base documents are not indexed "
                        "and could not be searched."
                    )
                if _needs_public_research(task_type, task_prompt):
                    provider = configured_research_provider(
                        enabled=settings.research_enabled,
                        endpoint_url=(
                            str(settings.research_provider_url)
                            if settings.research_provider_url is not None
                            else None
                        ),
                        tavily_api_key=(
                            settings.tavily_api_key.get_secret_value()
                            if settings.tavily_api_key is not None
                            else None
                        ),
                        scholarly=_is_scholarly_research(task_prompt),
                        peer_reviewed_only=_requests_peer_reviewed_sources(
                            task_prompt
                        ),
                        timeout_seconds=settings.ollama_timeout_seconds,
                    )
                    if provider is None:
                        limitations.append(
                            (
                                "Public web research is disabled by server configuration; "
                                "no external sources were retrieved."
                                if not settings.research_enabled
                                else "Tavily is the configured general web provider, but its API key is missing."
                            )
                        )
                    else:
                        allowance_available = True
                        if isinstance(provider, TavilyResearchProvider):
                            try:
                                reserve_tavily_credit(
                                    create_session_factory(get_engine()),
                                    settings.tavily_monthly_credit_limit,
                                )
                            except ResearchCreditLimitReached as exc:
                                allowance_available = False
                                limitations.append(str(exc))
                        if allowance_available:
                            public_sources, research_limitations = (
                                await retrieve_public_sources(
                                    provider,
                                    task_search_query,
                                    limit=3,
                                    official_only=_requests_official_sources(
                                        task_prompt
                                    ),
                                    allowed_domains=(
                                        official_research_domains(task_prompt)
                                        if _requests_official_sources(task_prompt)
                                        else ()
                                    ),
                                )
                            )
                            limitations.extend(research_limitations)
                            for source in public_sources:
                                if not source.content:
                                    continue
                                items.append(
                                    {
                                        "reference": f"url:{source.url}",
                                        "url": source.url,
                                        "title": source.title,
                                        "publisher": source.publisher,
                                        "publication_date": source.publication_date,
                                        "retrieved_at": source.retrieved_at,
                                        "text": source.content,
                                        "source": source.model_payload(),
                                        "origin": source.source_type,
                                    }
                                )
            if not items and not limitations:
                limitations.append("No relevant indexed or public evidence was retrieved.")
            evidence_json = _serialize_bounded_evidence(items, limitations)
            result = json.loads(evidence_json)
            source_references = []
            for item in result["items"]:
                document_id = item.get("document_id")
                reference = item.get("reference")
                if isinstance(document_id, str) and document_id:
                    source_references.append(f"document:{document_id}")
                elif isinstance(reference, str) and reference.startswith("url:"):
                    source_references.append(reference)
            return CapabilityHandlerResult(
                {"evidence": evidence_json},
                tuple(dict.fromkeys(source_references)),
            )
        except CapabilityHandlerError:
            raise
        except Exception as exc:
            from app.core.workflow_exceptions import CapabilityHandlerError
            raise CapabilityHandlerError("Evidence retrieval could not be executed") from exc

    async def dataset_handler(payload, context):
        try:
            storage = get_local_storage()
            with create_session_factory(get_engine())() as session:
                if context.decision_id is not None:
                    decision = session.scalar(
                        select(Decision).where(
                            Decision.id == context.decision_id,
                            Decision.user_id == context.owner_id,
                        )
                    )
                    if decision is None:
                        from app.core.workflow_exceptions import CapabilityHandlerError

                        raise CapabilityHandlerError(
                            "The workflow decision is unavailable"
                        )
                    attached = session.scalars(
                        select(KnowledgeDocument)
                        .join(
                            DecisionDocument,
                            DecisionDocument.knowledge_document_id
                            == KnowledgeDocument.id,
                        )
                        .where(
                            DecisionDocument.decision_id == decision.id,
                            DecisionDocument.owner_id == context.owner_id,
                            KnowledgeDocument.category == "DATASET",
                            KnowledgeDocument.processing_status == "READY",
                        )
                    ).all()
                elif context.general_task_id is not None:
                    task = session.scalar(
                        select(GeneralTask).where(
                            GeneralTask.id == context.general_task_id,
                            GeneralTask.owner_id == context.owner_id,
                        )
                    )
                    if task is None:
                        from app.core.workflow_exceptions import CapabilityHandlerError

                        raise CapabilityHandlerError("The workflow task is unavailable")
                    document_ids = [UUID(value) for value in task.document_ids]
                    attached = session.scalars(
                        select(KnowledgeDocument).where(
                            KnowledgeDocument.id.in_(document_ids),
                            KnowledgeDocument.owner_id == context.owner_id,
                            KnowledgeDocument.category == "DATASET",
                            KnowledgeDocument.processing_status == "READY",
                        )
                    ).all()
                else:
                    from app.core.workflow_exceptions import CapabilityHandlerError

                    raise CapabilityHandlerError("The workflow subject is unavailable")
            analyses = []
            for document in attached:
                content = storage.retrieve(document.storage_key)
                analysis = analyze_uploaded_dataset(
                    document.original_filename,
                    content,
                )
                analysis_payload = analysis.model_payload()
                analysis_payload["document_id"] = str(document.id)
                analysis_payload["source_sha256"] = document.sha256
                analyses.append(analysis_payload)
            import json
            result = {
                "datasets": analyses,
                "limitations": []
                if analyses
                else ["No attached processed dataset is available."],
            }
            return CapabilityHandlerResult(
                {"analysis": json.dumps(result, ensure_ascii=False)},
                tuple(
                    f"document:{document.id}"
                    for document in attached
                ),
            )
        except Exception as exc:
            from app.core.workflow_exceptions import CapabilityHandlerError
            raise CapabilityHandlerError("Dataset analysis failed") from exc

    async def risk_handler(payload, context):
        import json

        decision_context = json.loads(str(payload.get("decision_context", "{}")))
        dependencies = json.loads(str(payload.get("dependency_results", "[]")))
        decision_context = decision_context if isinstance(decision_context, dict) else {}
        dependencies = dependencies if isinstance(dependencies, list) else []
        alternatives = decision_context.get("alternatives", [])
        alternatives = alternatives if isinstance(alternatives, list) else []
        findings: list[dict[str, str]] = []
        limitations: list[str] = []
        retrieved_evidence = 0

        if not alternatives:
            findings.append(
                {
                    "title": "Alternatives not specified",
                    "description": "No alternatives were supplied for comparison.",
                }
            )
        if not dependencies:
            limitations.append("No prerequisite agent results were available.")

        for dependency in dependencies:
            if not isinstance(dependency, dict):
                continue
            output = dependency.get("output")
            if not isinstance(output, dict):
                findings.append(
                    {
                        "title": "Incomplete specialist result",
                        "description": (
                            f"{dependency.get('agent_id', 'A specialist')} did not "
                            "provide a structured result."
                        ),
                    }
                )
                continue
            evidence_value = output.get("evidence")
            if isinstance(evidence_value, str):
                try:
                    evidence_data = json.loads(evidence_value)
                except json.JSONDecodeError:
                    evidence_data = {}
                items = evidence_data.get("items", []) if isinstance(evidence_data, dict) else []
                if isinstance(items, list):
                    retrieved_evidence += sum(
                        1
                        for item in items
                        if isinstance(item, dict) and isinstance(item.get("text"), str)
                    )
            for key, title in (
                ("contradictions", "Conflicting findings"),
                ("warnings", "Dataset warning"),
                ("limitations", "Analysis limitation"),
            ):
                value = output.get(key)
                if not isinstance(value, str):
                    continue
                try:
                    parsed = json.loads(value)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    parsed = parsed.get(key, [])
                if isinstance(parsed, list):
                    findings.extend(
                        {"title": title, "description": text}
                        for text in parsed
                        if isinstance(text, str) and text.strip()
                    )

        if retrieved_evidence == 0:
            findings.append(
                {
                    "title": "Evidence gap",
                    "description": (
                        "No retrieved document excerpts were available to support "
                        "a complete risk assessment."
                    ),
                }
            )

        result = {
            "risks": findings,
            "weak_reasoning": limitations,
            "missing_alternatives": [],
            "contradictions": [],
            "limitations": [
                "Risk findings are limited to persisted prerequisite results and supplied context."
            ],
        }
        return CapabilityHandlerResult(
            {"risks": json.dumps(result, ensure_ascii=False)}
        )

    async def alternative_handler(payload, context):
        import json
        import re
        context_data = json.loads(str(payload.get("decision_context", "{}")))
        context_data = context_data if isinstance(context_data, dict) else {}
        alternatives = context_data.get("alternatives", [])
        task_intent = context_data.get("task_intent")
        if not isinstance(alternatives, list):
            alternatives = []
        if isinstance(task_intent, dict):
            intent_alternatives = task_intent.get("alternatives")
            if isinstance(intent_alternatives, list) and intent_alternatives:
                alternatives = intent_alternatives
        alternatives = [
            alternative.strip()
            for alternative in alternatives
            if isinstance(alternative, str) and alternative.strip()
        ]
        subject_text = str(context_data.get("problem_statement") or "")
        extracted_alternatives = TaskIntentClassifier.extract_alternatives(
            subject_text
        )
        if len(extracted_alternatives) >= 2:
            alternatives = extracted_alternatives
        alternatives = TaskIntentClassifier.grounded_alternatives(
            alternatives,
            subject_text,
        )
        limitations = []
        missing_information = []
        if len(alternatives) < 2:
            limitations.append(
                "At least two explicitly named alternatives are required for a meaningful comparison."
            )
            missing_information.append(
                "Name the alternatives the user wants to compare."
            )
        if not context_data.get("known_evidence") and not context_data.get("document_ids"):
            limitations.append(
                "No uploaded evidence or dataset was supplied."
            )
        skill_gaps: list[str] = []
        next_steps: list[str] = []
        career_intent = re.search(
            r"\b(career|careers|job|profession|occupation|interview|resume)\b",
            subject_text,
            flags=re.I,
        )
        career_guidance_excluded = re.search(
            r"\b(?:do not|don't|never|avoid|exclude|without)\b"
            r"[^.!?]{0,80}\b(?:career|careers|job|profession|occupation|"
            r"interview|resume)\b",
            subject_text,
            flags=re.I,
        )
        if career_intent and not career_guidance_excluded:
            skill_gaps = [
                "Compare current skills with the preparation requirements for each named career.",
                "Identify missing practice projects or interview preparation for the six-month window.",
            ]
            next_steps = [
                "Create separate preparation milestones for each named alternative.",
                "Review evidence about role requirements before selecting an option.",
            ]
        result = {
            "alternatives": alternatives,
            "comparison_method": (
                "Structured explicit-alternative comparison."
                if len(alternatives) >= 2
                else "Insufficient explicit alternatives; comparison withheld."
            ),
            "unsupported_conclusions": [],
            "recommendation": None,
            "skill_gaps": skill_gaps,
            "missing_information": missing_information,
            "limitations": limitations,
            "next_steps": next_steps,
        }
        return CapabilityHandlerResult(
            {"alternative_comparison": json.dumps(result, ensure_ascii=False)}
        )

    async def contradiction_handler(payload, context):
        import json
        dependencies = json.loads(str(payload.get("dependency_results", "[]")))
        texts = [
            json.dumps(item.get("output"), ensure_ascii=False)
            for item in dependencies
            if isinstance(item, dict)
        ]
        contradictions = []
        if len(texts) > 1:
            normalized = [text.lower() for text in texts]
            for index, left in enumerate(normalized):
                for right in normalized[index + 1:]:
                    if "cannot" in left and "can" in right:
                        contradictions.append(
                            "Potential conflicting capability conclusions detected."
                        )
                        break
        result = {
            "contradictions": list(dict.fromkeys(contradictions)),
            "missing_evidence": len(dependencies) == 0,
            "method": "Deterministic prerequisite-result comparison.",
        }
        return CapabilityHandlerResult(
            {"contradictions": json.dumps(result, ensure_ascii=False)}
        )

    async def verification_handler(payload, context):
        import json
        import re
        decision_context = json.loads(str(payload.get("decision_context", "{}")))
        dependencies = json.loads(str(payload.get("dependency_results", "[]")))
        dependencies = dependencies if isinstance(dependencies, list) else []
        decision_context = decision_context if isinstance(decision_context, dict) else {}
        allowed_references = context.allowed_evidence_references
        unsupported = []
        evidence_texts = []
        verbatim_pdf_sources = []
        checked_references = set()
        for dependency in dependencies:
            if not isinstance(dependency, dict):
                continue
            output = dependency.get("output")
            if not isinstance(output, dict):
                unsupported.append(dependency.get("agent_id", "unknown"))
                continue
            evidence = output.get("evidence")
            if isinstance(evidence, str):
                try:
                    evidence = json.loads(evidence)
                except json.JSONDecodeError:
                    evidence = None
            items = evidence.get("items") if isinstance(evidence, dict) else None
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                document_id = item.get("document_id")
                text = item.get("text")
                if isinstance(document_id, str):
                    reference = f"document:{document_id}"
                    is_allowed = reference in allowed_references
                else:
                    source_url = item.get("url")
                    reference = item.get("reference")
                    is_allowed = False
                    if isinstance(source_url, str) and isinstance(reference, str):
                        try:
                            normalized_url = canonical_public_url(source_url)
                        except WebSourceError:
                            normalized_url = ""
                        is_allowed = (
                            normalized_url == source_url
                            and reference == f"url:{normalized_url}"
                            and reference in allowed_references
                        )
                if is_allowed and isinstance(text, str) and text.strip():
                    checked_references.add(reference)
                    evidence_texts.append(text.casefold())
                    location = item.get("source")
                    if (
                        isinstance(document_id, str)
                        and isinstance(location, dict)
                    ):
                        verbatim_pdf_sources.append(
                            {
                                "reference": reference,
                                "location": location,
                                "excerpt": text,
                            }
                        )

        def terms(value):
            ignored = {
                "and", "are", "for", "from", "how", "into", "its", "our",
                "the", "their", "this", "that", "then", "there", "with",
                "which", "would", "should", "select", "choose", "option",
            }
            return {
                word
                for word in re.findall(r"[a-z0-9]+", str(value).casefold())
                if len(word) > 2 and word not in ignored
            }

        objective_terms = terms(decision_context.get("desired_outcome", ""))
        constraints = decision_context.get("constraints", [])
        constraints_valid = isinstance(constraints, list)
        if not constraints_valid:
            constraints = []
        inconsistencies = []
        alternatives = decision_context.get("alternatives", [])
        opposite_terms = (
            ({"lower", "less", "reduced", "safer"}, {"higher", "more", "increased", "riskier"}),
            ({"meets", "satisfies", "within"}, {"fails", "exceeds", "infeasible"}),
        )
        if isinstance(alternatives, list):
            for alternative in alternatives:
                if not isinstance(alternative, str):
                    continue
                alternative_terms = terms(alternative)
                findings = [
                    terms(text)
                    for text in evidence_texts
                    if alternative_terms
                    and len(alternative_terms.intersection(terms(text)))
                    >= min(2, len(alternative_terms))
                ]
                if any(
                    any(left.intersection(finding) for finding in findings)
                    and any(right.intersection(finding) for finding in findings)
                    for left, right in opposite_terms
                ):
                    inconsistencies.append(
                        f"Evidence contains opposing findings for {alternative}."
                    )

        def adequately_covered(value: object, corpus: str) -> bool:
            target_terms = terms(value)
            if not target_terms:
                return False
            return (
                len(target_terms.intersection(terms(corpus))) / len(target_terms)
                >= 0.75
            )

        verification_corpus = " ".join(evidence_texts)
        objective_addressed = adequately_covered(
            decision_context.get("desired_outcome", ""),
            verification_corpus,
        )
        if not objective_addressed:
            request_text = " ".join(
                str(decision_context.get(field, ""))
                for field in ("problem_statement", "desired_outcome")
            )
            objective_addressed = (
                _verbatim_pdf_section_answer(
                    request_text,
                    verbatim_pdf_sources,
                )
                is not None
            )
        evidence_status = (
            "CONTRADICTED"
            if inconsistencies
            else "SUPPORTED"
            if evidence_texts and objective_addressed
            else "INSUFFICIENT"
        )
        result = {
            "evidence_references_checked": len(checked_references),
            "evidence_passages_checked": len(evidence_texts),
            "evidence_passages_checked": len(evidence_texts),
            "evidence_status": evidence_status,
            "claim_assessment": [
                {
                    "claim": "Objective coverage",
                    "status": "SUPPORTED" if objective_addressed else "INSUFFICIENT",
                    "source_references": sorted(checked_references),
                }
            ] + [
                {
                    "claim": f"Constraint coverage: {constraint}",
                    "status": (
                        "SUPPORTED"
                        if adequately_covered(constraint, verification_corpus)
                        else "INSUFFICIENT"
                    ),
                    "source_references": sorted(checked_references),
                }
                for constraint in constraints
            ],
            "unsupported_conclusions": unsupported,
            "inconsistencies": inconsistencies,
            "objective_addressed": objective_addressed,
            "constraint_addressed": constraints_valid
            and all(
                adequately_covered(constraint, verification_corpus)
                for constraint in constraints
            ),
            "objective_terms_checked": sorted(objective_terms),
            "constraints_checked": len(constraints),
            "evidence_references": sorted(checked_references),
            "unresolved_uncertainties": [
                "The system cannot guarantee correctness.",
            ],
            "verification_limit": "Verification does not guarantee correctness.",
        }
        return CapabilityHandlerResult(
            {"verification": json.dumps(result, ensure_ascii=False)}
        )

    registry.register("local_llm_reasoning", local_llm_handler)
    registry.register("evidence_retrieval", evidence_handler)
    registry.register("dataset_analysis", dataset_handler)
    registry.register("risk_identification", risk_handler)
    registry.register("alternative_comparison", alternative_handler)
    registry.register("contradiction_detection", contradiction_handler)
    registry.register("verification", verification_handler)
    registry.register("critic_review", critic_review_handler)
    return registry


def get_workflow_orchestrator(
    session: SessionDependency,
    registry: Annotated[CapabilityRegistry, Depends(get_capability_registry)],
    handlers: Annotated[
        CapabilityHandlerRegistry, Depends(get_capability_handler_registry)
    ],
) -> WorkflowOrchestrator:
    return WorkflowOrchestrator(
        create_session_factory(session.get_bind()),
        registry,
        handlers,
    )


def get_workflow_permission_grants(
    _: CurrentUserDependency,
) -> frozenset[str]:
    return WORKFLOW_USER_PERMISSION_GRANTS


OrchestratorDependency = Annotated[
    WorkflowOrchestrator, Depends(get_workflow_orchestrator)
]
PermissionsDependency = Annotated[
    frozenset[str], Depends(get_workflow_permission_grants)
]


@router.post(
    "/decisions/{decision_id}/runs",
    response_model=WorkflowResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_workflow(
    decision_id: UUID,
    payload: WorkflowStartRequest,
    background_tasks: BackgroundTasks,
    session: SessionDependency,
    user: CurrentUserDependency,
    orchestrator: OrchestratorDependency,
    permissions: PermissionsDependency,
) -> WorkflowResponse:
    run, created = orchestrator.create_run(
        session,
        user,
        decision_id,
        payload,
        permissions,
    )
    if created:
        background_tasks.add_task(
            orchestrator.execute_run,
            run.id,
            payload.max_concurrency,
            permissions,
        )
    return _workflow_response(run)


@router.post(
    "/general-tasks/{task_id}/runs",
    response_model=WorkflowResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_general_task_workflow(
    task_id: UUID,
    payload: GeneralTaskWorkflowStartRequest,
    background_tasks: BackgroundTasks,
    session: SessionDependency,
    user: CurrentUserDependency,
    orchestrator: OrchestratorDependency,
    permissions: PermissionsDependency,
) -> WorkflowResponse:
    task = session.scalar(
        select(GeneralTask).where(
            GeneralTask.id == task_id,
            GeneralTask.owner_id == user.id,
        )
    )
    if task is None:
        from app.core.decision_exceptions import DecisionNotFoundError

        raise DecisionNotFoundError("Task not found")
    team = payload.team or (
        None
        if task.agent_team_specification is None
        else AgentTeamSpecification.model_validate(task.agent_team_specification)
    )
    if team is None:
        raise HTTPException(
            status_code=409,
            detail="Plan the task's specialist team before starting its workflow.",
        )
    request = WorkflowStartRequest(
        idempotency_key=payload.idempotency_key,
        team=team,
        max_retries=payload.max_retries,
        max_concurrency=payload.max_concurrency,
    )
    run, created = orchestrator.create_run(
        session,
        user,
        None,
        request,
        permissions,
        general_task_id=task.id,
    )
    if created:
        background_tasks.add_task(
            orchestrator.execute_run,
            run.id,
            request.max_concurrency,
            permissions,
        )
    return _workflow_response(run)


@router.get("/runs", response_model=WorkflowListResponse)
def list_workflows(
    session: SessionDependency,
    user: CurrentUserDependency,
    orchestrator: OrchestratorDependency,
    decision_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> WorkflowListResponse:
    runs = orchestrator.list_runs(session, user.id, decision_id, limit)
    return WorkflowListResponse(
        items=[WorkflowSummaryResponse.model_validate(run) for run in runs]
    )


@router.get("/runs/{run_id}", response_model=WorkflowResponse)
def get_workflow(
    run_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    orchestrator: OrchestratorDependency,
) -> WorkflowResponse:
    return _workflow_response(orchestrator.get_run(session, user.id, run_id))


@router.get("/runs/{run_id}/tasks", response_model=list[WorkflowTaskResponse])
def list_workflow_tasks(
    run_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    orchestrator: OrchestratorDependency,
) -> list[WorkflowTaskResponse]:
    tasks = orchestrator.list_tasks(session, user.id, run_id)
    return [_workflow_task_response(task) for task in tasks]


@router.get("/runs/{run_id}/events", response_model=list[WorkflowEventResponse])
def list_workflow_events(
    run_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    orchestrator: OrchestratorDependency,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[WorkflowEventResponse]:
    events = orchestrator.list_events(session, user.id, run_id, limit)
    return [WorkflowEventResponse.model_validate(event) for event in events]


@router.post("/runs/{run_id}/resume", response_model=WorkflowResponse)
async def resume_workflow(
    run_id: UUID,
    session: SessionDependency,
    user: CurrentUserDependency,
    orchestrator: OrchestratorDependency,
    permissions: PermissionsDependency,
) -> WorkflowResponse:
    run = await orchestrator.resume(
        session,
        user,
        run_id,
        permissions,
    )
    return _workflow_response(run)


def _workflow_response(run: WorkflowRun) -> WorkflowResponse:
    return WorkflowResponse(
        id=run.id,
        decision_id=run.decision_id,
        general_task_id=run.general_task_id,
        status=run.status,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        max_retries=run.execution_metadata.get("max_retries", 1),
        max_concurrency=run.execution_metadata.get("max_concurrency", 2),
        critic_reanalysis=run.execution_metadata.get("critic_reanalysis"),
        tasks=[
            _workflow_task_response(task)
            for task in sorted(
                run.tasks,
                key=lambda item: (item.execution_priority, item.agent_id),
            )
        ],
    )


def _workflow_task_response(task: WorkflowTask) -> WorkflowTaskResponse:
    specification = ResolvedAgentConfiguration.model_validate(
        task.agent_definition
    ).specification
    return WorkflowTaskResponse(
        id=task.id,
        agent_id=task.agent_id,
        display_name=specification.display_name,
        professional_role=task.professional_role,
        description=specification.description,
        responsibility=specification.responsibility,
        objective=specification.objective,
        task_scope=specification.task_scope,
        required_capabilities=specification.required_capabilities,
        status=task.status,
        attempt_count=task.attempt_count,
        retry_count=task.retry_count,
        retryable=task.retryable,
        dependencies=task.dependencies,
        output=task.output,
        evidence_references=task.evidence_references,
        error_code=task.error_code,
        error_message=task.error_message,
        started_at=task.started_at,
        completed_at=task.completed_at,
    )


@router.websocket("/runs/{run_id}/events/ws")
async def subscribe_workflow_events(
    websocket: WebSocket,
    run_id: UUID,
    session: SessionDependency,
    settings: SettingsDependency,
) -> None:
    global _active_socket_count

    origin = websocket.headers.get("origin")
    if origin and origin not in settings.cors_origins and "*" not in settings.cors_origins:
        await websocket.close(code=1008)
        return

    with _socket_count_lock:
        at_capacity = _active_socket_count >= MAX_ACTIVE_WORKFLOW_SOCKETS
        if not at_capacity:
            _active_socket_count += 1
    if at_capacity:
        await websocket.close(code=1013)
        return

    try:
        await websocket.accept()
        try:
            auth_payload = await asyncio.wait_for(
                websocket.receive_json(),
                timeout=5,
            )
            auth_message = WorkflowWebSocketAuthMessage.model_validate(auth_payload)
            user_id = decode_access_token(auth_message.access_token, settings)
        except (TimeoutError, ValueError, ValidationError, InvalidAccessTokenError):
            await websocket.close(code=4401)
            return
        except WebSocketDisconnect:
            return

        user = session.scalar(select(User).where(User.id == user_id))
        if user is None or not user.is_active:
            await websocket.close(code=4401)
            return

        run = session.scalar(
            select(WorkflowRun)
            .options(selectinload(WorkflowRun.tasks))
            .where(WorkflowRun.id == run_id, WorkflowRun.owner_id == user_id)
        )
        if run is None:
            await websocket.close(code=4404)
            return

        events = session.scalars(
            select(WorkflowEvent)
            .where(WorkflowEvent.workflow_run_id == run_id)
            .order_by(WorkflowEvent.created_at, WorkflowEvent.id)
            .limit(500)
        ).all()
        session.commit()

        await websocket.send_json(
            {
                "type": "snapshot",
                "workflow": _workflow_response(run).model_dump(mode="json"),
                "events": [
                    WorkflowEventResponse.model_validate(event).model_dump(
                        mode="json"
                    )
                    for event in events
                ],
            }
        )
        if run.status not in {"PENDING", "RUNNING", "INTERRUPTED"}:
            await websocket.close(code=1000)
            return

        seen_event_ids = {event.id for event in events}
        cursor = events[-1].created_at if events else run.created_at
        last_auth_check = asyncio.get_running_loop().time()

        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=0.25,
                )
                if message:
                    await websocket.close(code=1008)
                    return
            except TimeoutError:
                pass
            except WebSocketDisconnect:
                return

            now = asyncio.get_running_loop().time()
            if now - last_auth_check >= 30:
                try:
                    refreshed_user_id = decode_access_token(
                        auth_message.access_token,
                        settings,
                    )
                except InvalidAccessTokenError:
                    await websocket.close(code=4401)
                    return
                if refreshed_user_id != user_id:
                    await websocket.close(code=4401)
                    return
                current_user = session.scalar(
                    select(User).where(User.id == user_id)
                )
                if current_user is None or not current_user.is_active:
                    await websocket.close(code=4401)
                    return
                owned_run = session.scalar(
                    select(WorkflowRun.id).where(
                        WorkflowRun.id == run_id,
                        WorkflowRun.owner_id == user_id,
                    )
                )
                if owned_run is None:
                    await websocket.close(code=4404)
                    return
                session.commit()
                last_auth_check = now

            session.expire_all()
            new_events = session.scalars(
                select(WorkflowEvent)
                .where(
                    WorkflowEvent.workflow_run_id == run_id,
                    WorkflowEvent.created_at >= cursor,
                )
                .order_by(WorkflowEvent.created_at, WorkflowEvent.id)
                .limit(500)
            ).all()
            terminal_event = False
            for event in new_events:
                if event.id in seen_event_ids:
                    continue
                seen_event_ids.add(event.id)
                cursor = max(cursor, event.created_at)
                await websocket.send_json(
                    {
                        "type": "event",
                        "event": WorkflowEventResponse.model_validate(
                            event
                        ).model_dump(mode="json"),
                    }
                )
                if event.event_type in {"run.completed", "run.failed"}:
                    terminal_event = True
            session.commit()
            if terminal_event:
                await websocket.close(code=1000)
                return
    except WebSocketDisconnect:
        return
    except SQLAlchemyError:
        logger.exception(
            "Workflow event subscription failed",
            extra={"workflow_run_id": str(run_id)},
        )
        try:
            await websocket.close(code=1011)
        except RuntimeError:
            pass
    finally:
        with _socket_count_lock:
            _active_socket_count -= 1
