import re
from hashlib import sha256
from datetime import date, datetime, timezone
from itertools import combinations
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.decision_exceptions import (
    DecisionNotFoundError,
    DecisionStateError,
    UnderstandingNotFoundError,
    UnderstandingStateError,
)
from app.models.auth import User
from app.models.decision import Decision
from app.models.understanding import (
    DecisionUnderstanding,
    FollowUpAnswer,
    FollowUpQuestion,
    InformationGap,
    UnderstandingRevision,
)
from app.schemas.understanding import (
    AttachmentGuidance,
    ContextUpdateRequest,
    GapResponse,
    QuestionResponse,
    ReadinessResponse,
    UnderstandingField,
    UnderstandingFields,
    UnderstandingResponse,
    Provenance,
)
from app.services.semantic_understanding import SemanticFollowUp

MAX_PENDING_QUESTIONS = 3
MATERIAL_CONSTRAINT_WORDS = (
    "budget",
    "deadline",
    "by ",
    "within ",
    "must ",
    "cannot ",
    "can't ",
    "regulation",
    "limit",
    "constraint",
)
RESOURCE_WORDS = ("staff", "capacity", "equipment", "resource", "funding", "time")
CHOICE_WORDS = ("choose", "select", "which", "whether", "decide between", "option")
VAGUE_TERMS = ("soon", "better", "appropriate", "reasonable", "good", "significant")

DOMAIN_KEYWORDS = {
    "EDUCATION": ("student", "school", "learning", "teacher", "education", "classroom"),
    "BUSINESS": ("startup", "business", "customer", "revenue", "market", "company"),
    "CAREER": ("career", "employment", "job", "promotion", "professional development"),
    "FINANCE": ("investment", "finance", "loan", "portfolio", "budget", "financial"),
    "TECHNOLOGY": ("software", "technology", "platform", "system", "technical", "cloud"),
    "HEALTHCARE": ("health", "patient", "clinical", "treatment", "medical", "care"),
    "AGRICULTURE": ("farm", "crop", "agriculture", "soil", "irrigation", "harvest"),
    "OPERATIONS": ("operations", "supply chain", "staffing", "workflow", "capacity", "process"),
}


def _field(
    value: str | list[str] | None,
    provenance: Provenance,
    source_detail: str | None = None,
) -> dict[str, Any]:
    return {
        "value": value,
        "provenance": provenance.value,
        "source_detail": source_detail,
    }


def _domain_for(text: str) -> str:
    lowered = text.casefold()
    scores = {
        domain: sum(
            len(re.findall(rf"(?<!\w){re.escape(keyword)}(?!\w)", lowered))
            for keyword in keywords
        )
        for domain, keywords in DOMAIN_KEYWORDS.items()
    }
    detected = max(scores, key=scores.get)
    return detected if scores[detected] else "OTHER"


def _actual_decision(decision: Decision, override: str | None) -> tuple[str | None, str | None]:
    if override:
        return override, "User correction provided during understanding review"
    choices = [item for item in decision.alternatives if item]
    if len(choices) >= 2:
        return (
            f"Choose between {', '.join(choices)}",
            "Derived only from the user's saved alternatives",
        )
    statement = decision.problem_statement.strip()
    if any(word in statement.casefold() for word in CHOICE_WORDS):
        return statement, "Derived directly from the user's problem statement"
    return None, None


def _contradiction(constraints: list[str]) -> tuple[str, str] | None:
    negative_markers = ("must not", "cannot", "can't", "do not", "never")
    ignored = {
        "must",
        "not",
        "cannot",
        "can",
        "t",
        "do",
        "never",
        "should",
        "need",
        "to",
        "the",
        "a",
        "an",
        "and",
        "or",
    }

    def normalized(value: str) -> set[str]:
        return {
            token
            for token in re.findall(r"[a-z0-9]+", value.casefold())
            if token not in ignored and len(token) > 1
        }

    for first, second in combinations(constraints, 2):
        first_negative = any(marker in first.casefold() for marker in negative_markers)
        second_negative = any(marker in second.casefold() for marker in negative_markers)
        if first_negative == second_negative:
            continue
        overlap = normalized(first) & normalized(second)
        if len(overlap) >= 2:
            return first, second
    return None


def _make_gap(
    key: str,
    category: str,
    severity: str,
    description: str,
    why: str,
    blocks: bool,
    recommendation: str,
) -> dict[str, Any]:
    return {
        "gap_key": key,
        "category": category,
        "severity": severity,
        "description": description,
        "why_it_matters": why,
        "blocks_readiness": blocks,
        "recommended_resolution": recommendation,
    }


def detect_information_gaps(decision: Decision, actual_decision: str | None, domain: str) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    title = decision.title.strip()
    problem = decision.problem_statement.strip()
    combined = " ".join(
        [problem, decision.context or "", title]
    ).casefold()

    if not (decision.desired_outcome or "").strip():
        gaps.append(
            _make_gap(
                "missing_objective",
                "OBJECTIVE",
                "HIGH",
                "The desired outcome has not been specified.",
                "Without a target outcome, options cannot be compared against what success means.",
                True,
                f"Describe what a successful outcome would look like for “{title}”.",
            )
        )
    if not actual_decision:
        gaps.append(
            _make_gap(
                "unclear_decision",
                "DECISION",
                "CRITICAL",
                "The description does not identify a specific choice or action to decide.",
                "The next analysis stage needs a decision question, not only a description of a situation.",
                True,
                f"State the specific choice or action that must be decided about “{title}”.",
            )
        )
    comparison_required = any(word in combined for word in CHOICE_WORDS)
    if comparison_required and len(decision.alternatives) < 2:
        gaps.append(
            _make_gap(
                "missing_alternatives",
                "ALTERNATIVES",
                "HIGH",
                "The problem implies a comparison, but fewer than two alternatives are available.",
                "A comparison cannot be made until at least two viable options are identified.",
                True,
                f"List the viable alternatives for “{title}”.",
            )
        )
    if not decision.constraints and any(word in combined for word in MATERIAL_CONSTRAINT_WORDS):
        gaps.append(
            _make_gap(
                "missing_constraints",
                "CONSTRAINTS",
                "HIGH",
                "The problem mentions limits or requirements, but none are recorded as constraints.",
                "Budget, deadline, policy, or other hard limits can rule out otherwise attractive options.",
                True,
                f"Record the applicable limits or requirements for “{title}”.",
            )
        )
    if not decision.resources and any(word in combined for word in RESOURCE_WORDS):
        gaps.append(
            _make_gap(
                "missing_resources",
                "RESOURCES",
                "MEDIUM",
                "The problem refers to resources or capacity, but available resources are not recorded.",
                "Available people, time, equipment, and funding affect feasibility.",
                False,
                f"List the resources available for “{title}”, if known.",
            )
        )
    if domain in {"HEALTHCARE", "FINANCE"} and not decision.known_evidence:
        gaps.append(
            _make_gap(
                "missing_evidence",
                "EVIDENCE",
                "MEDIUM",
                "No supporting evidence or data is recorded for this domain-sensitive decision.",
                "Evidence helps make important assumptions and trade-offs visible; it is not required to begin review.",
                False,
                f"Add any evidence or data supporting “{title}”, or skip if none is available.",
            )
        )
    if decision.assumptions and not decision.assumptions_acknowledged:
        gaps.append(
            _make_gap(
                "unacknowledged_assumptions",
                "ASSUMPTIONS",
                "MEDIUM",
                "Listed assumptions have not been explicitly acknowledged by the user.",
                "An assumption must not be treated as a confirmed fact without user acknowledgement.",
                False,
                "Confirm whether you acknowledge the listed assumptions as assumptions.",
            )
        )

    vague_match = next(
        (term for term in VAGUE_TERMS if re.search(rf"\b{re.escape(term)}\b", combined)),
        None,
    )
    if vague_match:
        gaps.append(
            _make_gap(
                f"ambiguous_{vague_match}",
                "AMBIGUITY",
                "MEDIUM",
                f"The term “{vague_match}” may mean different things to different readers.",
                "A concrete measure or timeframe can prevent inconsistent interpretations.",
                False,
                f"Clarify what “{vague_match}” means for “{title}”, or keep it as a documented uncertainty.",
            )
        )
    conflict = _contradiction(decision.constraints)
    if conflict:
        gaps.append(
            _make_gap(
                "contradictory_constraints",
                "CONTRADICTION",
                "CRITICAL",
                f"These constraints appear to conflict: “{conflict[0]}” and “{conflict[1]}”.",
                "Conflicting hard limits make feasibility checks unreliable.",
                True,
                "Replace the conflicting constraints with the requirement that should govern.",
            )
        )
    return gaps


def _question_for(gap: dict[str, Any], decision: Decision) -> dict[str, Any]:
    if isinstance(gap.get("question_text"), str):
        return {
            "question_key": gap["gap_key"],
            "question_text": gap["question_text"],
            "purpose": gap["question_purpose"],
            "target_field": gap["question_target_field"],
            "priority": gap["severity"],
            "expected_response_type": "LONG_TEXT",
            "required": False,
            "available_options": [],
        }
    key = gap["gap_key"]
    title = decision.title
    combined = " ".join(
        [decision.problem_statement, decision.context or ""]
    ).casefold()
    if key == "missing_constraints":
        if "budget" in combined and not any(
            word in combined for word in ("deadline", "due date", "by ")
        ):
            return {
                "question_key": key,
                "question_text": f"What is the maximum budget for “{title}”?",
                "purpose": "Quantify the budget limit so infeasible options can be ruled out.",
                "target_field": "constraints",
                "priority": gap["severity"],
                "expected_response_type": "NUMBER",
                "required": gap["blocks_readiness"],
                "available_options": [],
            }
        if any(word in combined for word in ("deadline", "due date")) and "budget" not in combined:
            return {
                "question_key": key,
                "question_text": f"What is the decision deadline for “{title}”?",
                "purpose": "Record the deadline as a machine-valid date.",
                "target_field": "constraints",
                "priority": gap["severity"],
                "expected_response_type": "DATE",
                "required": gap["blocks_readiness"],
                "available_options": [],
            }
    templates: dict[str, tuple[str, str, str, str]] = {
        "missing_objective": (
            f"What observable outcome would make “{title}” successful?",
            "Compare alternatives against the outcome you want.",
            "desired_outcome",
            "LONG_TEXT",
        ),
        "unclear_decision": (
            f"What specific choice or action do you need to decide about “{title}”?",
            "Separate the decision to make from the situation that prompted it.",
            "actual_decision",
            "LONG_TEXT",
        ),
        "missing_alternatives": (
            f"What viable alternatives should be compared for “{title}”?",
            "At least two options are needed for a meaningful comparison.",
            "alternatives",
            "LONG_TEXT",
        ),
        "missing_constraints": (
            f"What budget, deadline, policy, or other hard limits apply to “{title}”?",
            "Hard limits can rule out otherwise feasible options.",
            "constraints",
            "LONG_TEXT",
        ),
        "missing_resources": (
            f"What people, time, equipment, or funding are available for “{title}”?",
            "Resources determine whether an option can be carried out.",
            "resources",
            "LONG_TEXT",
        ),
        "missing_evidence": (
            f"What evidence or data supports “{title}”, if any is available?",
            "Evidence helps distinguish known facts from uncertainty.",
            "known_evidence",
            "LONG_TEXT",
        ),
        "unacknowledged_assumptions": (
            "Do you acknowledge the listed items as assumptions rather than confirmed facts?",
            "This prevents assumptions from being presented as verified information.",
            "assumptions_acknowledged",
            "BOOLEAN",
        ),
        "contradictory_constraints": (
            f"Which constraints should govern “{title}”? Replace the conflicting constraints.",
            "One consistent set of constraints is needed to assess feasibility.",
            "constraints",
            "LONG_TEXT",
        ),
    }
    template = templates.get(key)
    if template is None:
        term = gap["description"].split("“")[-1].split("”")[0]
        template = (
            f"What specific meaning should “{term}” have for “{title}”?",
            "Clarify the ambiguous phrase so it can be interpreted consistently.",
            "context",
            "LONG_TEXT",
        )
    text_value, purpose, target_field, response_type = template
    return {
        "question_key": key,
        "question_text": text_value,
        "purpose": purpose,
        "target_field": target_field,
        "priority": gap["severity"],
        "expected_response_type": response_type,
        "required": gap["blocks_readiness"],
        "available_options": [],
    }


def _semantic_gap_data(
    questions: list[SemanticFollowUp],
    deterministic_gaps: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    duplicate_gap_keys = {
        "OBJECTIVE": {"missing_objective"},
        "ALTERNATIVES": {"missing_alternatives"},
        "CONSTRAINTS": {"missing_constraints", "contradictory_constraints"},
        "RESOURCES": {"missing_resources"},
        "EVIDENCE": {"missing_evidence"},
    }
    detected_keys = {gap["gap_key"] for gap in deterministic_gaps}
    gaps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for question in questions:
        if detected_keys & duplicate_gap_keys.get(question.category, set()):
            continue
        normalized = " ".join(re.findall(r"[a-z0-9]+", question.question_text.casefold()))
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        question_key = sha256(normalized.encode("utf-8")).hexdigest()[:20]
        gaps.append(
            {
                "gap_key": f"semantic_{question_key}",
                "category": question.category,
                "severity": question.priority,
                "description": (
                    f"Potentially important information is unclear: "
                    f"{question.question_text}"
                ),
                "why_it_matters": question.why_it_matters,
                "blocks_readiness": False,
                "recommended_resolution": question.question_text,
                "question_text": question.question_text,
                "question_purpose": question.purpose,
                "question_target_field": question.target_field,
            }
        )
    return gaps


def _analyze(decision: Decision, overrides: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    description = " ".join(
        value
        for value in (
            decision.problem_statement,
            decision.context or "",
            decision.title,
            *decision.alternatives,
        )
        if value
    )
    detected_domain = _domain_for(description)
    actual_decision, actual_source = _actual_decision(
        decision, overrides.get("actual_decision")
    )
    gaps = detect_information_gaps(decision, actual_decision, detected_domain)
    missing = [
        gap["description"]
        for gap in gaps
        if gap["category"] not in {"AMBIGUITY", "CONTRADICTION"}
    ]
    ambiguous = [gap["description"] for gap in gaps if gap["category"] == "AMBIGUITY"]
    contradictory = [
        gap["description"] for gap in gaps if gap["category"] == "CONTRADICTION"
    ]
    assumption_provenance = (
        Provenance.USER_ACKNOWLEDGED_ASSUMPTION
        if decision.assumptions_acknowledged
        else Provenance.USER_PROVIDED
    )
    fields = UnderstandingFields(
        original_problem=UnderstandingField(
            value=decision.problem_statement,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Saved decision problem statement",
        ),
        actual_decision=UnderstandingField(
            value=actual_decision,
            provenance=(
                Provenance.USER_PROVIDED if overrides.get("actual_decision") else Provenance.DERIVED
            ),
            source_detail=(
                "Explicit user correction"
                if overrides.get("actual_decision")
                else actual_source or "No specific decision was inferred"
            ),
        ),
        objective=UnderstandingField(
            value=decision.desired_outcome,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Saved decision objective",
        ),
        detected_domain=UnderstandingField(
            value=detected_domain,
            provenance=Provenance.SYSTEM_DETECTED,
            source_detail="Deterministic keyword matching; no language model used",
        ),
        domain_override=UnderstandingField(
            value=decision.domain_override,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Optional user-selected domain",
        ),
        relevant_context=UnderstandingField(
            value=decision.context,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Saved decision context",
        ),
        constraints=UnderstandingField(
            value=decision.constraints,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Saved decision constraints",
        ),
        available_resources=UnderstandingField(
            value=decision.resources,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Saved available resources",
        ),
        available_alternatives=UnderstandingField(
            value=decision.alternatives,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Saved decision alternatives",
        ),
        assumptions=UnderstandingField(
            value=decision.assumptions,
            provenance=assumption_provenance,
            source_detail=(
                "User explicitly acknowledged these as assumptions"
                if decision.assumptions_acknowledged
                else "User-provided, not confirmed as facts"
            ),
        ),
        known_evidence=UnderstandingField(
            value=decision.known_evidence,
            provenance=Provenance.USER_PROVIDED,
            source_detail="Evidence supplied by the user",
        ),
        missing_information=UnderstandingField(
            value=missing,
            provenance=Provenance.SYSTEM_DETECTED,
            source_detail="Deterministic information-gap rules",
        ),
        ambiguous_information=UnderstandingField(
            value=ambiguous,
            provenance=Provenance.SYSTEM_DETECTED,
            source_detail="Limited phrase-based ambiguity checks",
        ),
        contradictory_information=UnderstandingField(
            value=contradictory,
            provenance=Provenance.SYSTEM_DETECTED,
            source_detail="Overlapping positive and negative constraint language",
        ),
    )
    return fields.model_dump(mode="json"), gaps


def _readiness(
    understanding: DecisionUnderstanding, gaps: list[InformationGap]
) -> ReadinessResponse:
    open_gaps = [gap for gap in gaps if gap.status == "OPEN"]
    critical = [gap for gap in open_gaps if gap.severity == "CRITICAL"]
    blocking = [gap for gap in open_gaps if gap.blocks_readiness]
    if critical:
        status_value = "BLOCKED"
        explanation = "Critical gaps remain unresolved; confirmation is not allowed."
    elif blocking:
        status_value = "NEEDS_INFORMATION"
        explanation = "Required high-impact information is still missing."
    elif understanding.confirmed_at:
        status_value = "CONFIRMED"
        explanation = (
            "The user explicitly confirmed the reviewed context. Remaining non-blocking "
            "uncertainties are documented."
        )
    else:
        status_value = "READY_FOR_REVIEW"
        explanation = (
            "No critical or blocking high-impact gaps remain. Review and explicitly confirm "
            "the context before any later workflow."
        )
    understanding.readiness_status = status_value
    return ReadinessResponse(
        status=status_value,
        explanation=explanation,
        unresolved_blocking_gaps=[gap.gap_key for gap in blocking],
    )


def _refresh_gaps_and_questions(
    session: Session,
    decision: Decision,
    understanding: DecisionUnderstanding,
    detected_gaps: list[dict[str, Any]],
) -> list[InformationGap]:
    existing_gaps = {
        gap.gap_key: gap
        for gap in session.scalars(
            select(InformationGap).where(
                InformationGap.understanding_id == understanding.id
            )
        ).all()
    }
    active_keys = {item["gap_key"] for item in detected_gaps}
    now = datetime.now(timezone.utc)
    for key, gap in existing_gaps.items():
        if key not in active_keys and gap.status != "RESOLVED":
            gap.status = "RESOLVED"
            gap.resolved_at = now

    for detected in detected_gaps:
        key = detected["gap_key"]
        gap_values = {
            name: value
            for name, value in detected.items()
            if not name.startswith("question_")
        }
        gap = existing_gaps.get(key)
        if gap is None:
            gap = InformationGap(
                understanding_id=understanding.id,
                **gap_values,
            )
            session.add(gap)
            session.flush()
        else:
            was_deferred = gap.status == "DEFERRED"
            for name, value in gap_values.items():
                setattr(gap, name, value)
            gap.status = "DEFERRED" if was_deferred else "OPEN"
            gap.resolved_at = None
            gap.updated_at = now

    session.flush()
    all_gaps = session.scalars(
        select(InformationGap).where(
            InformationGap.understanding_id == understanding.id
        )
    ).all()
    gap_by_key = {gap.gap_key: gap for gap in all_gaps}
    questions = {
        question.question_key: question
        for question in session.scalars(
            select(FollowUpQuestion).where(
                FollowUpQuestion.understanding_id == understanding.id
            )
        ).all()
    }
    pending_count = sum(
        1
        for question in questions.values()
        if question.status == "PENDING"
        and gap_by_key.get(question.question_key) is not None
        and gap_by_key[question.question_key].status == "OPEN"
    )
    severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    for detected in sorted(
        detected_gaps,
        key=lambda item: severity_order[item["severity"]],
    ):
        gap = gap_by_key[detected["gap_key"]]
        existing = questions.get(gap.gap_key)
        if existing is not None and existing.status == "SKIPPED":
            gap.status = "DEFERRED"
            continue
        if gap.status != "OPEN":
            continue
        if existing is not None:
            continue
        if pending_count >= MAX_PENDING_QUESTIONS and not gap.blocks_readiness:
            continue
        question_data = _question_for(detected, decision)
        session.add(
            FollowUpQuestion(
                understanding_id=understanding.id,
                gap_id=gap.id,
                **question_data,
            )
        )
        pending_count += 1
    session.flush()
    return all_gaps


def _revision_snapshot(
    session: Session,
    decision: Decision,
    understanding: DecisionUnderstanding,
    user: User,
) -> None:
    session.flush()
    gaps = session.scalars(
        select(InformationGap)
        .where(InformationGap.understanding_id == understanding.id)
        .order_by(InformationGap.gap_key)
    ).all()
    questions = session.scalars(
        select(FollowUpQuestion)
        .where(FollowUpQuestion.understanding_id == understanding.id)
        .order_by(FollowUpQuestion.created_at, FollowUpQuestion.id)
    ).all()
    answers = {
        str(answer.question_id): answer.answer_value
        for answer in session.scalars(
            select(FollowUpAnswer).where(
                FollowUpAnswer.question_id.in_(
                    [question.id for question in questions] or [UUID(int=0)]
                )
            )
        ).all()
    }
    snapshot = {
        "decision": {
            "problem_statement": decision.problem_statement,
            "desired_outcome": decision.desired_outcome,
            "context": decision.context,
            "alternatives": decision.alternatives,
            "constraints": decision.constraints,
            "resources": decision.resources,
            "assumptions": decision.assumptions,
            "assumptions_acknowledged": decision.assumptions_acknowledged,
            "known_evidence": decision.known_evidence,
            "domain_override": decision.domain_override,
        },
        "fields": understanding.structured_data,
        "gaps": [
            {
                "key": gap.gap_key,
                "status": gap.status,
                "description": gap.description,
                "severity": gap.severity,
            }
            for gap in gaps
        ],
        "questions": [
            {
                "key": question.question_key,
                "status": question.status,
                "answer": answers.get(str(question.id)),
            }
            for question in questions
        ],
        "readiness_status": understanding.readiness_status,
        "confirmed_at": (
            understanding.confirmed_at.isoformat()
            if understanding.confirmed_at
            else None
        ),
    }
    session.add(
        UnderstandingRevision(
            understanding_id=understanding.id,
            version=understanding.version,
            snapshot=snapshot,
            changed_by_user_id=user.id,
        )
    )


def _owned_draft(session: Session, user: User, decision_id: UUID) -> Decision:
    decision = session.scalar(
        select(Decision).where(
            Decision.id == decision_id,
            Decision.user_id == user.id,
        )
    )
    if decision is None:
        raise DecisionNotFoundError("Decision not found")
    if decision.status != "DRAFT":
        raise DecisionStateError("Understanding is available only for draft decisions")
    return decision


def _state(
    session: Session, user: User, decision_id: UUID, lock: bool = False
) -> tuple[Decision, DecisionUnderstanding]:
    decision = _owned_draft(session, user, decision_id)
    statement = select(DecisionUnderstanding).where(
        DecisionUnderstanding.decision_id == decision.id
    )
    if lock:
        statement = statement.with_for_update()
    understanding = session.scalar(statement)
    if understanding is None:
        raise UnderstandingNotFoundError("Understanding has not been started")
    return decision, understanding


def _ensure_current_version(
    understanding: DecisionUnderstanding, expected_version: int
) -> None:
    if understanding.version != expected_version:
        raise UnderstandingStateError(
            "Understanding changed. Reload it before applying this update."
        )


def _reassess(
    session: Session,
    decision: Decision,
    understanding: DecisionUnderstanding,
    user: User,
    *,
    reset_deferred: bool = False,
    semantic_questions: list[SemanticFollowUp] | None = None,
    semantic_review_available: bool | None = None,
    attachment_guidance: list[AttachmentGuidance] | None = None,
    suggested_fields: dict[str, str | list[str]] | None = None,
) -> None:
    understanding.version += 1
    understanding.confirmed_at = None
    fields, detected = _analyze(decision, understanding.user_overrides or {})
    stored_suggestions = understanding.structured_data.get("semantic_suggestions", {})
    effective_suggestions = (
        dict(suggested_fields)
        if suggested_fields is not None
        else dict(stored_suggestions)
    )
    suggestion_targets = {
        "actual_decision": "actual_decision",
        "desired_outcome": "objective",
        "context": "relevant_context",
        "alternatives": "available_alternatives",
        "constraints": "constraints",
        "resources": "available_resources",
        "known_evidence": "known_evidence",
    }
    for source, target in suggestion_targets.items():
        suggestion = effective_suggestions.get(source)
        if not suggestion or fields[target]["value"]:
            continue
        fields[target] = {
            "value": suggestion,
            "provenance": Provenance.SYSTEM_DETECTED.value,
            "source_detail": (
                "Local model suggestion; review and save explicitly before using."
            ),
        }
    fields["semantic_suggestions"] = effective_suggestions
    semantic_gaps = _semantic_gap_data(semantic_questions or [], detected)
    if semantic_gaps:
        missing_information = fields["missing_information"]
        missing_information["value"] = [
            *missing_information["value"],
            *(gap["description"] for gap in semantic_gaps),
        ]
    if semantic_review_available is not None:
        fields["missing_information"]["source_detail"] = (
            "Local semantic review and deterministic checks"
            if semantic_review_available
            else "Deterministic checks only; local semantic review is unavailable"
        )
        fields["attachment_guidance"] = [
            item.model_dump(mode="json")
            for item in (attachment_guidance or [])
        ]
    detected.extend(semantic_gaps)
    understanding.structured_data = fields
    gaps = _refresh_gaps_and_questions(
        session,
        decision,
        understanding,
        detected,
    )
    readiness = _readiness(understanding, gaps)
    if reset_deferred:
        skipped_gap_ids = set(
            session.scalars(
                select(FollowUpQuestion.gap_id).where(
                    FollowUpQuestion.understanding_id == understanding.id,
                    FollowUpQuestion.status == "SKIPPED",
                )
            ).all()
        )
        for gap in gaps:
            if gap.status == "DEFERRED" and gap.gap_key in {
                item["gap_key"] for item in detected
            } and gap.id not in skipped_gap_ids:
                gap.status = "OPEN"
        _readiness(understanding, gaps)
    understanding.updated_at = datetime.now(timezone.utc)
    session.flush()
    _revision_snapshot(session, decision, understanding, user)
    session.commit()


def _build_response(
    session: Session,
    decision: Decision,
    understanding: DecisionUnderstanding,
) -> UnderstandingResponse:
    gaps = session.scalars(
        select(InformationGap)
        .where(InformationGap.understanding_id == understanding.id)
        .order_by(InformationGap.created_at, InformationGap.id)
    ).all()
    questions = session.scalars(
        select(FollowUpQuestion)
        .where(FollowUpQuestion.understanding_id == understanding.id)
        .order_by(FollowUpQuestion.created_at, FollowUpQuestion.id)
    ).all()
    answers = {
        answer.question_id: answer.answer_value
        for answer in session.scalars(
            select(FollowUpAnswer).where(
                FollowUpAnswer.question_id.in_(
                    [question.id for question in questions] or [UUID(int=0)]
                )
            )
        ).all()
    }
    readiness = _readiness(understanding, gaps)
    return UnderstandingResponse(
        decision_id=decision.id,
        version=understanding.version,
        fields=UnderstandingFields.model_validate(understanding.structured_data),
        gaps=[GapResponse.model_validate(gap, from_attributes=True) for gap in gaps],
        questions=[
            QuestionResponse(
                id=question.id,
                gap_id=question.gap_id,
                question_key=question.question_key,
                question_text=question.question_text,
                purpose=question.purpose,
                priority=question.priority,
                expected_response_type=question.expected_response_type,
                required=question.required,
                available_options=question.available_options,
                status=question.status,
                answer=answers.get(question.id),
            )
            for question in questions
        ],
        attachment_guidance=[
            AttachmentGuidance.model_validate(item)
            for item in understanding.structured_data.get(
                "attachment_guidance",
                [],
            )
        ],
        readiness_status=readiness.status,
        readiness_explanation=readiness.explanation,
        confirmed_at=understanding.confirmed_at,
        created_at=understanding.created_at,
        updated_at=understanding.updated_at,
    )


def start_understanding(
    session: Session,
    user: User,
    decision_id: UUID,
    *,
    semantic_questions: list[SemanticFollowUp] | None = None,
    semantic_review_available: bool | None = None,
    attachment_guidance: list[AttachmentGuidance] | None = None,
    suggested_fields: dict[str, str | list[str]] | None = None,
) -> UnderstandingResponse:
    decision = _owned_draft(session, user, decision_id)
    understanding = session.scalar(
        select(DecisionUnderstanding).where(
            DecisionUnderstanding.decision_id == decision.id
        )
    )
    if understanding is None:
        understanding = DecisionUnderstanding(
            decision_id=decision.id,
            version=0,
            readiness_status="NEEDS_INFORMATION",
            structured_data={},
            user_overrides={},
        )
        session.add(understanding)
        session.flush()
        _reassess(
            session,
            decision,
            understanding,
            user,
            semantic_questions=semantic_questions,
            semantic_review_available=semantic_review_available,
            attachment_guidance=attachment_guidance,
            suggested_fields=suggested_fields,
        )
    return _build_response(session, decision, understanding)


def get_understanding(
    session: Session, user: User, decision_id: UUID
) -> UnderstandingResponse:
    decision, understanding = _state(session, user, decision_id)
    return _build_response(session, decision, understanding)


def get_readiness(
    session: Session, user: User, decision_id: UUID
) -> ReadinessResponse:
    decision, understanding = _state(session, user, decision_id)
    gaps = session.scalars(
        select(InformationGap).where(
            InformationGap.understanding_id == understanding.id
        )
    ).all()
    return _readiness(understanding, gaps)


def update_context(
    session: Session,
    user: User,
    decision_id: UUID,
    payload: ContextUpdateRequest,
    *,
    semantic_questions: list[SemanticFollowUp] | None = None,
    semantic_review_available: bool | None = None,
    attachment_guidance: list[AttachmentGuidance] | None = None,
    suggested_fields: dict[str, str | list[str]] | None = None,
) -> UnderstandingResponse:
    decision, understanding = _state(session, user, decision_id, lock=True)
    _ensure_current_version(understanding, payload.expected_version)
    values = payload.model_dump(exclude={"expected_version"}, exclude_unset=True)
    actual_decision = values.pop("actual_decision", None)
    if "actual_decision" in payload.model_fields_set:
        understanding.user_overrides = {
            **(understanding.user_overrides or {}),
            "actual_decision": actual_decision,
        }
    for name, value in values.items():
        setattr(decision, name, value)
    if "assumptions" in values and values["assumptions"] and not decision.assumptions_acknowledged:
        raise UnderstandingStateError(
            "Explicitly acknowledge assumptions before saving them."
        )
    decision.updated_at = datetime.now(timezone.utc)
    _reassess(
        session,
        decision,
        understanding,
        user,
        reset_deferred=True,
        semantic_questions=semantic_questions,
        semantic_review_available=semantic_review_available,
        attachment_guidance=attachment_guidance,
        suggested_fields=suggested_fields,
    )
    return _build_response(session, decision, understanding)


def reassess_understanding(
    session: Session,
    user: User,
    decision_id: UUID,
    expected_version: int,
    *,
    semantic_questions: list[SemanticFollowUp] | None = None,
    semantic_review_available: bool | None = None,
    attachment_guidance: list[AttachmentGuidance] | None = None,
    suggested_fields: dict[str, str | list[str]] | None = None,
) -> UnderstandingResponse:
    decision, understanding = _state(session, user, decision_id, lock=True)
    _ensure_current_version(understanding, expected_version)
    _reassess(
        session,
        decision,
        understanding,
        user,
        reset_deferred=True,
        semantic_questions=semantic_questions,
        semantic_review_available=semantic_review_available,
        attachment_guidance=attachment_guidance,
        suggested_fields=suggested_fields,
    )
    return _build_response(session, decision, understanding)


def _validated_answer(question: FollowUpQuestion, value: Any) -> Any:
    response_type = question.expected_response_type
    if response_type in {"SHORT_TEXT", "LONG_TEXT"}:
        if not isinstance(value, str) or not value.strip():
            raise UnderstandingStateError("A non-empty text answer is required.")
        limit = 500 if response_type == "SHORT_TEXT" else 5000
        if len(value.strip()) > limit:
            raise UnderstandingStateError("The text answer is too long.")
        return value.strip()
    if response_type == "NUMBER":
        if isinstance(value, bool):
            raise UnderstandingStateError("A numeric answer is required.")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise UnderstandingStateError("A numeric answer is required.") from exc
        if not number == number or number in (float("inf"), float("-inf")):
            raise UnderstandingStateError("The number must be finite.")
        return number
    if response_type == "DATE":
        if not isinstance(value, str):
            raise UnderstandingStateError("A date answer is required.")
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError as exc:
            raise UnderstandingStateError("Use a valid ISO date.") from exc
    if response_type == "BOOLEAN":
        if not isinstance(value, bool):
            raise UnderstandingStateError("A true or false answer is required.")
        return value
    if response_type == "SINGLE_CHOICE":
        if value not in question.available_options:
            raise UnderstandingStateError("Select one of the available options.")
        return value
    if response_type == "MULTIPLE_CHOICE":
        if not isinstance(value, list) or not value:
            raise UnderstandingStateError("Select at least one available option.")
        if any(option not in question.available_options for option in value):
            raise UnderstandingStateError("Select only available options.")
        return list(dict.fromkeys(value))
    raise UnderstandingStateError("This question has an unsupported response type.")


def _answer_items(value: Any) -> list[str]:
    if isinstance(value, list):
        values = [str(item).strip() for item in value]
    else:
        values = [item.strip() for item in str(value).splitlines()]
    return [item for item in values if item]


def _apply_answer(
    decision: Decision,
    understanding: DecisionUnderstanding,
    question: FollowUpQuestion,
    value: Any,
) -> None:
    target = question.target_field
    if target == "desired_outcome":
        decision.desired_outcome = str(value)
    elif target == "actual_decision":
        understanding.user_overrides = {
            **(understanding.user_overrides or {}),
            "actual_decision": str(value),
        }
    elif target == "assumptions_acknowledged":
        decision.assumptions_acknowledged = bool(value)
    elif target == "context":
        addition = str(value)
        current = (decision.context or "").strip()
        decision.context = f"{current}\n{addition}".strip()
    elif target in {"constraints", "resources", "alternatives", "known_evidence"}:
        if target == "constraints" and question.expected_response_type == "NUMBER":
            parsed = [f"Budget limit: {value:g}"]
        elif target == "constraints" and question.expected_response_type == "DATE":
            parsed = [f"Decision deadline: {value}"]
        else:
            parsed = _answer_items(value)
        if question.question_key == "contradictory_constraints":
            setattr(decision, target, parsed)
        else:
            current = list(getattr(decision, target) or [])
            setattr(decision, target, list(dict.fromkeys([*current, *parsed])))
    decision.updated_at = datetime.now(timezone.utc)


def answer_question(
    session: Session,
    user: User,
    decision_id: UUID,
    question_id: UUID,
    expected_version: int,
    value: Any,
    *,
    semantic_questions: list[SemanticFollowUp] | None = None,
    semantic_review_available: bool | None = None,
    attachment_guidance: list[AttachmentGuidance] | None = None,
) -> UnderstandingResponse:
    decision, understanding = _state(session, user, decision_id, lock=True)
    _ensure_current_version(understanding, expected_version)
    question = session.scalar(
        select(FollowUpQuestion).where(
            FollowUpQuestion.id == question_id,
            FollowUpQuestion.understanding_id == understanding.id,
        )
    )
    if question is None:
        raise UnderstandingNotFoundError("Question not found")
    normalized = _validated_answer(question, value)
    answer = session.scalar(
        select(FollowUpAnswer).where(FollowUpAnswer.question_id == question.id)
    )
    if question.status == "ANSWERED" and answer and answer.answer_value == normalized:
        return _build_response(session, decision, understanding)
    if question.status == "SKIPPED":
        raise UnderstandingStateError("A skipped question cannot be answered.")
    gap = session.get(InformationGap, question.gap_id)
    if gap is None or gap.status != "OPEN":
        raise UnderstandingStateError(
            "This question is no longer pending because its information gap changed."
        )
    question.status = "ANSWERED"
    question.updated_at = datetime.now(timezone.utc)
    if answer is None:
        answer = FollowUpAnswer(
            question_id=question.id,
            answered_by_user_id=user.id,
            answer_value=normalized,
        )
        session.add(answer)
    else:
        answer.answer_value = normalized
        answer.answered_by_user_id = user.id
        answer.updated_at = datetime.now(timezone.utc)
    _apply_answer(decision, understanding, question, normalized)
    _reassess(
        session,
        decision,
        understanding,
        user,
        reset_deferred=False,
        semantic_questions=semantic_questions,
        semantic_review_available=semantic_review_available,
        attachment_guidance=attachment_guidance,
    )
    return _build_response(session, decision, understanding)


def skip_question(
    session: Session,
    user: User,
    decision_id: UUID,
    question_id: UUID,
    expected_version: int,
    *,
    semantic_questions: list[SemanticFollowUp] | None = None,
    semantic_review_available: bool | None = None,
    attachment_guidance: list[AttachmentGuidance] | None = None,
) -> UnderstandingResponse:
    decision, understanding = _state(session, user, decision_id, lock=True)
    _ensure_current_version(understanding, expected_version)
    question = session.scalar(
        select(FollowUpQuestion).where(
            FollowUpQuestion.id == question_id,
            FollowUpQuestion.understanding_id == understanding.id,
        )
    )
    if question is None:
        raise UnderstandingNotFoundError("Question not found")
    if question.required:
        raise UnderstandingStateError("This question is required and cannot be skipped.")
    if question.status == "ANSWERED":
        raise UnderstandingStateError("An answered question cannot be skipped.")
    gap = session.get(InformationGap, question.gap_id)
    if gap is None or gap.status != "OPEN":
        raise UnderstandingStateError(
            "This question is no longer pending because its information gap changed."
        )
    question.status = "SKIPPED"
    question.updated_at = datetime.now(timezone.utc)
    gap.status = "DEFERRED"
    gap.updated_at = datetime.now(timezone.utc)
    _reassess(
        session,
        decision,
        understanding,
        user,
        reset_deferred=False,
        semantic_questions=semantic_questions,
        semantic_review_available=semantic_review_available,
        attachment_guidance=attachment_guidance,
    )
    return _build_response(session, decision, understanding)


def confirm_understanding(
    session: Session,
    user: User,
    decision_id: UUID,
    expected_version: int,
) -> UnderstandingResponse:
    decision, understanding = _state(session, user, decision_id, lock=True)
    _ensure_current_version(understanding, expected_version)
    gaps = session.scalars(
        select(InformationGap).where(
            InformationGap.understanding_id == understanding.id
        )
    ).all()
    readiness = _readiness(understanding, gaps)
    if readiness.status != "READY_FOR_REVIEW":
        raise UnderstandingStateError(
            "Resolve critical and high-impact gaps before confirming understanding."
        )
    understanding.confirmed_at = datetime.now(timezone.utc)
    understanding.version += 1
    _readiness(understanding, gaps)
    understanding.updated_at = datetime.now(timezone.utc)
    _revision_snapshot(session, decision, understanding, user)
    session.commit()
    return _build_response(session, decision, understanding)
