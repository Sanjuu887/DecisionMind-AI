from __future__ import annotations

import json
import re
from typing import Iterable
from uuid import uuid4

from app.models.decision import Decision
from app.models.understanding import DecisionUnderstanding
from app.models.workflows import WorkflowRun, WorkflowTask
from app.schemas.results import (
    ActionItem,
    AlternativeComparison,
    DecisionResultPayload,
    SourceReference,
)


def _task_capabilities(task: WorkflowTask) -> set[str]:
    definition = task.agent_definition
    if not isinstance(definition, dict):
        return set()
    specification = definition.get("specification")
    if not isinstance(specification, dict):
        return set()
    capabilities = specification.get("required_capabilities")
    if not isinstance(capabilities, list):
        return set()
    return {item for item in capabilities if isinstance(item, str)}


def _verification_result(task: WorkflowTask | None) -> dict[str, object] | None:
    if task is None or task.status != "COMPLETED" or not task.output:
        return None
    verification = task.output.get("verification")
    if isinstance(verification, str):
        try:
            verification = json.loads(verification)
        except json.JSONDecodeError:
            return None
    return verification if isinstance(verification, dict) else None


def _decoded_object(value: object) -> dict[str, object] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    return value if isinstance(value, dict) else None


def _verification_is_sufficient(
    verification: dict[str, object] | None,
) -> bool:
    reference_count = (
        verification.get("evidence_references_checked")
        if verification is not None
        else None
    )
    return bool(
        verification
        and type(reference_count) is int
        and reference_count > 0
        and verification.get("unsupported_conclusions") == []
        and verification.get("inconsistencies") == []
        and verification.get("objective_addressed") is True
        and verification.get("constraint_addressed") is True
    )


_OBJECTIVE_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "how", "in", "into", "is", "it", "of", "on", "or", "should", "that",
    "the", "their", "to", "which", "with", "would", "choose", "select",
    "option", "alternative", "decision",
}
_POSITIVE_FINDING = re.compile(
    r"\b(lower|less|reduced|lowest|safer|safest|best|preferred|"
    r"recommend(?:ed)?|most suitable|better meets?|meets?|satisf(?:y|ies|ied))\b",
    re.IGNORECASE,
)
_NEGATIVE_FINDING = re.compile(
    r"\b(higher|more|greater|highest|riskier|worse|fails?|"
    r"does not meet|doesn't meet|exceeds|infeasible|not recommended)\b",
    re.IGNORECASE,
)


def _sentences(text: str) -> list[str]:
    return [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text)
        if sentence.strip()
    ]


def _objective_terms(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", text.casefold())
        if len(token) > 2 and token not in _OBJECTIVE_STOPWORDS
    }


def _alternative_mentioned(alternative: str, sentence: str) -> bool:
    if alternative.casefold() in sentence.casefold():
        return True
    alternative_terms = _objective_terms(alternative)
    if not alternative_terms:
        return False
    shared = alternative_terms.intersection(_objective_terms(sentence))
    return len(shared) >= min(2, len(alternative_terms))


def _alternative_findings(
    alternative: str,
    evidence_items: list[SourceReference],
    objective: str,
) -> tuple[list[str], list[str], list[str], list[SourceReference]]:
    objective_terms = _objective_terms(objective)
    favorable: list[str] = []
    unfavorable: list[str] = []
    costs_or_resources: list[str] = []
    supporting: list[SourceReference] = []

    for item in evidence_items:
        excerpt = item.excerpt or ""
        matched_item = False
        for sentence in _sentences(excerpt):
            if not _alternative_mentioned(alternative, sentence):
                continue
            sentence_terms = _objective_terms(sentence)
            aligned = bool(objective_terms.intersection(sentence_terms))
            if aligned:
                matched_item = True
            if aligned and _POSITIVE_FINDING.search(sentence):
                favorable.append(sentence)
            if aligned and _NEGATIVE_FINDING.search(sentence):
                unfavorable.append(sentence)
            if re.search(r"\b(cost|budget|resource|expense|funding)\b", sentence, re.I):
                costs_or_resources.append(sentence)
        if matched_item:
            supporting.append(item)

    return (
        list(dict.fromkeys(favorable)),
        list(dict.fromkeys(unfavorable)),
        list(dict.fromkeys(costs_or_resources)),
        supporting,
    )


def _trust_assessment(
    evidence_items: list[SourceReference],
    task_list: list[WorkflowTask],
    failed: list[WorkflowTask],
    uncertainties: list[str],
) -> dict[str, object]:
    evidence_level = "SUPPORTED" if evidence_items else "INSUFFICIENT"
    dataset_tasks = [
        task
        for task in task_list
        if "dataset_analysis" in _task_capabilities(task)
    ]
    dataset_available = any(
        task.status == "COMPLETED"
        and bool(
            (analysis := _decoded_object((task.output or {}).get("analysis")))
            and isinstance(analysis.get("datasets"), list)
            and analysis["datasets"]
        )
        for task in dataset_tasks
    )
    data_level = (
        "SUPPORTED"
        if dataset_available
        else "INSUFFICIENT"
        if dataset_tasks
        else "NOT_AVAILABLE"
    )
    verification = next(
        (
            task
            for task in task_list
            if "verification" in _task_capabilities(task)
        ),
        None,
    )
    verification_result = _verification_result(verification)
    verification_sufficient = _verification_is_sufficient(verification_result)
    reasoning_found = any(
        task.status == "COMPLETED"
        and "local_llm_reasoning" in _task_capabilities(task)
        for task in task_list
    )
    risk_found = any(
        task.status == "COMPLETED"
        and "risk_identification" in _task_capabilities(task)
        for task in task_list
    )
    return {
        "evidence_trust": evidence_level,
        "data_trust": data_level,
        "reasoning_trust": "SUPPORTED" if reasoning_found else "INSUFFICIENT",
        "prediction_trust": "NOT_AVAILABLE",
        "risk_trust": "SUPPORTED" if risk_found else "INSUFFICIENT",
        "consistency_trust": "SUPPORTED" if verification_sufficient and not failed else "INSUFFICIENT",
        "limitations": uncertainties[:10],
    }


def synthesize_decision(
    decision: Decision,
    understanding: DecisionUnderstanding,
    run: WorkflowRun,
    tasks: Iterable[WorkflowTask],
) -> tuple[DecisionResultPayload, list[ActionItem]]:
    task_list = list(tasks)
    failed = [
        task for task in task_list
        if task.status in {"FAILED", "BLOCKED", "INTERRUPTED", "NOT_CONFIGURED"}
    ]
    completed = [task for task in task_list if task.status == "COMPLETED"]

    run_status = run.status
    if (
        understanding.readiness_status != "CONFIRMED"
        or understanding.confirmed_at is None
    ):
        status = "BLOCKED"
    elif run_status in {"FAILED", "INTERRUPTED"} or failed:
        status = "PARTIAL" if completed else "FAILED"
    elif run_status in {"COMPLETED", "PARTIAL"}:
        status = "READY" if not failed else "PARTIAL"
    else:
        status = "BLOCKED"

    evidence_items: list[SourceReference] = []
    seen_evidence: set[tuple[str, str, str]] = set()
    dataset_findings: list[dict[str, object]] = []
    risks: list[dict[str, object]] = []
    uncertainties: list[str] = []
    allowed_document_ids = {
        document_id
        for document_id in run.decision_snapshot.get("document_ids", [])
        if isinstance(document_id, str)
    }

    for task in task_list:
        if task.output:
            references = set(task.evidence_references or [])
            if (
                task.status == "COMPLETED"
                and "dataset_analysis" in _task_capabilities(task)
            ):
                analysis = _decoded_object(task.output.get("analysis"))
                datasets = analysis.get("datasets") if analysis else None
                if isinstance(datasets, list):
                    for dataset in datasets:
                        if not isinstance(dataset, dict):
                            continue
                        document_id = dataset.get("document_id")
                        if (
                            isinstance(document_id, str)
                            and document_id in allowed_document_ids
                            and f"document:{document_id}" in references
                        ):
                            dataset_findings.append(dataset)
            if (
                task.status == "COMPLETED"
                and "evidence_retrieval" in _task_capabilities(task)
                and "evidence" in task.output
            ):
                retrieval = _decoded_object(task.output["evidence"])
                items = retrieval.get("items") if retrieval else None
                if isinstance(items, list):
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        document_id = item.get("document_id")
                        text = item.get("text")
                        reference = (
                            f"document:{document_id}"
                            if isinstance(document_id, str)
                            else None
                        )
                        if (
                            reference is None
                            or reference not in references
                            or document_id not in allowed_document_ids
                            or not isinstance(text, str)
                            or not text.strip()
                        ):
                            continue
                        source = item.get("source")
                        chunk_id = (
                            item.get("chunk_id")
                            if isinstance(item.get("chunk_id"), str)
                            else ""
                        )
                        evidence_key = (document_id, chunk_id, text)
                        if evidence_key not in seen_evidence:
                            seen_evidence.add(evidence_key)
                            evidence_items.append(
                                SourceReference(
                                    excerpt=text[:1500],
                                    source=source if isinstance(source, dict) else {},
                                    document_id=document_id,
                                    document_name=item.get("document_name")
                                    if isinstance(item.get("document_name"), str)
                                    else None,
                                    chunk_id=chunk_id or None,
                                )
                            )
        if task.status in {"FAILED", "BLOCKED", "INTERRUPTED", "NOT_CONFIGURED"}:
            uncertainties.append(
                f"{task.display_name if hasattr(task, 'display_name') else task.agent_id}: "
                f"{task.error_code or task.status}"
            )
        if (
            task.status == "COMPLETED"
            and "risk_identification" in _task_capabilities(task)
            and task.output
        ):
            risk_result = _decoded_object(task.output.get("risks"))
            reported_risks = risk_result.get("risks") if risk_result else None
            reported_limitations = (
                risk_result.get("weak_reasoning") if risk_result else None
            )
            if isinstance(reported_risks, list):
                for item in reported_risks:
                    if isinstance(item, str) and item.strip():
                        risks.append({"description": item})
                    elif isinstance(item, dict):
                        finding = {
                            key: value
                            for key, value in item.items()
                            if key
                            in {"title", "description", "limitation", "mitigation"}
                            and isinstance(value, str)
                            and value.strip()
                        }
                        if finding:
                            risks.append(finding)
            if isinstance(reported_limitations, list):
                risks.extend(
                    {"limitation": item}
                    for item in reported_limitations
                    if isinstance(item, str) and item.strip()
                )

    alternatives = decision.alternatives
    comparison: list[AlternativeComparison] = []
    verification_task = next(
        (
            task
            for task in task_list
            if "verification" in _task_capabilities(task)
        ),
        None,
    )
    verification_result = _verification_result(verification_task)
    verification_sufficient = _verification_is_sufficient(verification_result)
    if verification_result is None or verification_result.get("objective_addressed") is not True:
        message = "Available evidence did not establish coverage of the stated objective."
        uncertainties.append(message)
        risks.append({"title": "Unverified objective", "description": message})
    if decision.constraints and (
        verification_result is None
        or verification_result.get("constraint_addressed") is not True
    ):
        for constraint in decision.constraints:
            message = (
                f'Available evidence did not establish whether the constraint '
                f'"{constraint}" is satisfied.'
            )
            uncertainties.append(message)
            risks.append({"title": "Unverified constraint", "description": message})
    objective = decision.desired_outcome or ""
    recommended = None
    comparison_findings = {
        alternative: _alternative_findings(alternative, evidence_items, objective)
        for alternative in alternatives
    }
    if evidence_items and verification_sufficient and not failed:
        preferred = [
            alternative
            for alternative, findings in comparison_findings.items()
            if findings[0] and not findings[1]
        ]
        contradicted_preferences = any(
            findings[0] and findings[1]
            for findings in comparison_findings.values()
        )
        if len(preferred) == 1 and not contradicted_preferences:
            recommended = preferred[0]

    for alternative in alternatives:
        advantages, disadvantages, costs, supporting = comparison_findings.get(
            alternative, ([], [], [], [])
        )
        comparison.append(
            AlternativeComparison(
                alternative=alternative,
                advantages=advantages,
                disadvantages=disadvantages,
                costs_or_resources=costs,
                risks=[
                    finding
                    for finding in disadvantages
                    if re.search(r"\b(risk|safety|security|hazard)\b", finding, re.I)
                ],
                supporting_evidence=supporting,
                uncertainties=[]
                if recommended is not None
                else [
                    "No unique evidence-supported preference aligned with the stated objective was established."
                ],
            )
        )

    if not evidence_items:
        rationale = (
            "No recommendation is made because no retrieved document text "
            "with an authorized source reference supports the alternatives."
        )
        executive_summary = (
            "The workflow completed, but no retrieved document text with an authorized source reference was "
            "available to support an alternative. No recommendation is made."
        )
        main_reasons = [
            "Add relevant attached evidence and complete independent verification before considering a recommendation."
        ]
    elif recommended is None:
        rationale = (
            "No unique alternative can be recommended because the available "
            "workflow outputs do not establish a deterministic preference."
        )
        executive_summary = (
            "The completed workflow provides evidence, but the available results "
            "do not uniquely select one alternative."
        )
        main_reasons: list[str] = [
            "The comparison remains unresolved because evidence did not establish a unique verified preference."
        ]
    else:
        supporting_statement = comparison_findings[recommended][0][0]
        rationale = f'The attached evidence states: "{supporting_statement}"'
        executive_summary = (
            f"The verified, objective-aligned evidence favors {recommended}. "
            "This is a supported option for review, not a guarantee."
        )
        main_reasons = [
            f"Evidence for {recommended}: {supporting_statement}",
        ]

    if not evidence_items:
        uncertainties.append("No workflow task returned approved source references.")
        if status == "READY":
            status = "PARTIAL"
    if not evidence_items:
        uncertainties.append(
            "No retrieved document text supports an alternative comparison."
        )
        if status == "READY":
            status = "PARTIAL"
    if not verification_sufficient:
        uncertainties.append(
            "Independent verification did not confirm evidence, objective, constraints, and consistency."
        )
        if status == "READY":
            status = "PARTIAL"
    if recommended is None and status == "READY":
        uncertainties.append(
            "Available evidence did not establish one verified preference aligned with the stated objective."
        )
        status = "PARTIAL"
    if failed:
        uncertainties.extend(
            f"Task {task.agent_id} did not complete successfully: {task.status}"
            for task in failed
        )

    assumptions = [
        {
            "assumption": item,
            "why_needed": "The workflow did not return a verified resolution.",
            "missing_information": "Additional evidence or a completed analysis.",
        }
        for item in (decision.assumptions or [])
    ]

    payload = DecisionResultPayload(
        decision_question=decision.problem_statement,
        recommended_alternative=recommended,
        executive_summary=executive_summary,
        main_supporting_reasons=main_reasons,
        limitations=[
            "This result is based on persisted workflow outputs and is not a guarantee.",
            "No paid or external recommendation provider was used.",
        ],
        alternative_comparison=comparison,
        evidence_and_sources=evidence_items,
        dataset_findings=dataset_findings,
        risks_and_limitations=list(
            {
                json.dumps(item, ensure_ascii=False, sort_keys=True): item
                for item in risks
            }.values()
        ),
        assumptions=assumptions,
        uncertainties=list(dict.fromkeys(uncertainties)),
        final_rationale=rationale,
        status=status,
        trust_assessment=_trust_assessment(
            evidence_items,
            task_list,
            failed,
            uncertainties,
        ),
    )

    action_plan = [
        ActionItem(
            action_id=str(uuid4()),
            title="Review and validate the available evidence",
            description="Review the listed source references and confirm whether the evidence supports the stated alternative.",
            reason="Establish a traceable basis before implementation.",
            priority="HIGH",
            suggested_owner=None,
            dependencies=[],
            required_resources=["Evidence and dataset access"],
            suggested_timeframe="Estimated: before implementation",
            expected_deliverable="Documented evidence review",
            related_risk_or_evidence="Evidence and source references",
        ),
        ActionItem(
            action_id=str(uuid4()),
            title="Resolve missing or contradictory findings",
            description="Investigate unresolved uncertainties and contradictions identified by the workflow.",
            reason="Prevent an unsupported recommendation from being acted on.",
            priority="MEDIUM",
            suggested_owner=None,
            dependencies=["Review and validate the available evidence"],
            required_resources=["Relevant subject-matter review"],
            suggested_timeframe="Estimated: before final approval",
            expected_deliverable="Recorded resolution or documented unresolved issue",
            related_risk_or_evidence="Assumptions and uncertainties",
        ),
    ]
    if recommended:
        action_plan.insert(
            0,
            ActionItem(
                action_id=str(uuid4()),
                title=f"Prepare a bounded evaluation for {recommended}",
                description=f"Define measurable next steps to validate {recommended} before implementation.",
                reason="The persisted evidence uniquely mentioned this alternative.",
                priority="HIGH",
                suggested_owner=None,
                dependencies=[],
                required_resources=["Decision owner approval"],
                suggested_timeframe="Estimated: before implementation",
                expected_deliverable=f"Evaluation record for {recommended}",
                related_risk_or_evidence="Persisted workflow findings",
            ),
        )
    return payload, action_plan
