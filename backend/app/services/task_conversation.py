from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from uuid import UUID, uuid4, uuid5

from app.schemas.tasks import (
    GeneralTaskConversation,
    GeneralTaskQuestion,
    GeneralTaskResultSnapshot,
    TaskConversationMessage,
    TaskIntent,
)

_GENERIC_QUESTION_WORDS = frozenset(
    {
        "about",
        "and",
        "both",
        "for",
        "from",
        "into",
        "local",
        "model",
        "models",
        "option",
        "options",
        "that",
        "the",
        "this",
        "with",
        "your",
    }
)
_MAX_OPTIONAL_QUESTIONS = 3
_DOCUMENT_REFERENCE_PATTERN = re.compile(
    r"\b(?:pdf|document|report|spreadsheet|dataset|csv|xlsx|excel|file)\b",
    re.I,
)
_DOCUMENT_LOOKUP_PATTERN = re.compile(
    r"\b(?:quote|extract|find|identify|analy[sz]e|calculate|compute|"
    r"what\s+(?:is|are)|how\s+much|which\s+(?:page|column|header|section)|"
    r"file\s+name|path)\b",
    re.I,
)
_DOCUMENT_FACT_GAP_PATTERN = re.compile(
    r"\b(?:phrase|wording|sentence|passage|page|amount|fee|cost|price|"
    r"number|date|value|figure|fact|finding|text|sequence|methodology|"
    r"workflow|content|section|column|header|row|path|filename|name|"
    r"definition)\b",
    re.I,
)


def new_task_conversation(
    task_id: UUID,
    prompt: str,
    intent: TaskIntent,
    *,
    has_required_dataset: bool,
    has_attached_documents: bool = False,
) -> GeneralTaskConversation:
    now = datetime.now(timezone.utc)
    understanding = (
        "I will answer this question directly."
        if intent.output_type == "Direct answer"
        else intent.goal
    )
    if intent.information_states:
        known_limits = "\n".join(
            f"- {state.topic}: {state.status.replace('_', ' ').lower()}."
            for state in intent.information_states
        )
        understanding = (
            f"{understanding}\n\nKnown information limits recorded:\n{known_limits}"
            "\nI will not invent these values; conclusions that depend on them will "
            "remain qualified."
        )
    conversation = GeneralTaskConversation(
        messages=[
            TaskConversationMessage(
                id=uuid4(),
                role="USER",
                kind="PROMPT",
                content=prompt,
                created_at=now,
            ),
            TaskConversationMessage(
                id=uuid4(),
                role="ASSISTANT",
                kind="UNDERSTANDING",
                content=understanding,
                created_at=now,
            ),
        ]
    )
    add_questions(
        conversation,
        task_id,
        intent,
        has_required_dataset=has_required_dataset,
        has_attached_documents=has_attached_documents,
    )
    return conversation


def add_questions(
    conversation: GeneralTaskConversation,
    task_id: UUID,
    intent: TaskIntent,
    *,
    has_required_dataset: bool,
    has_attached_documents: bool = False,
    include_optional: bool = True,
) -> None:
    candidates = list(intent.missing_information)
    prompt = next(
        (
            message.content
            for message in conversation.messages
            if message.kind == "PROMPT"
        ),
        "",
    )
    document_fact_lookup = (
        has_attached_documents
        and _DOCUMENT_REFERENCE_PATTERN.search(prompt) is not None
        and _DOCUMENT_LOOKUP_PATTERN.search(prompt) is not None
    )
    if intent.task_type == "COMPARISON" and len(intent.alternatives) < 2:
        candidates.insert(0, "the two options you want compared")
    if intent.attachment_need == "REQUIRED" and not has_required_dataset:
        candidates.insert(
            0, "Upload the dataset or source file required for this task."
        )

    existing = [question.information_gap for question in conversation.questions]
    optional_question_count = sum(
        not question.required for question in conversation.questions
    )
    for gap in candidates[:4]:
        if len(conversation.questions) >= 40:
            break
        cleaned_gap = gap.strip()
        if not cleaned_gap or _is_duplicate(cleaned_gap, existing):
            continue
        if (
            document_fact_lookup
            and _DOCUMENT_FACT_GAP_PATTERN.search(cleaned_gap)
        ):
            continue
        is_dataset_requirement = (
            intent.attachment_need == "REQUIRED"
            and not has_required_dataset
            and cleaned_gap.casefold().startswith("upload the dataset")
        )
        is_comparison_requirement = (
            intent.task_type == "COMPARISON"
            and len(intent.alternatives) < 2
            and _normalize(cleaned_gap)
            == _normalize("the two options you want compared")
        )
        if not include_optional and not (
            is_dataset_requirement or is_comparison_requirement
        ):
            continue
        is_required = is_dataset_requirement or is_comparison_requirement
        matching_state = next(
            (
                state
                for state in intent.information_states
                if _state_matches_gap(state.topic, cleaned_gap)
            ),
            None,
        )
        if matching_state is not None and matching_state.status in {
            "NOT_DECIDED",
            "CANNOT_PROVIDE",
        }:
            continue
        if matching_state is not None and matching_state.necessity == "REQUIRED":
            is_required = True
        if not is_required and optional_question_count >= _MAX_OPTIONAL_QUESTIONS:
            continue
        normalized_gap = _normalize(cleaned_gap)
        context_key = hashlib.sha256(normalized_gap.encode("utf-8")).hexdigest()[:32]
        question_text = (
            "Please upload the dataset or source file you want analyzed."
            if is_dataset_requirement
            else (
                "Which two options would you like me to compare? Please name each one."
                if is_comparison_requirement
                else (
                    cleaned_gap
                    if cleaned_gap.endswith("?")
                    else f"Could you clarify {cleaned_gap.rstrip('.')}?"
                )
            )
        )
        question = GeneralTaskQuestion(
            id=uuid5(task_id, f"question:{context_key}"),
            context_key=context_key,
            information_gap=cleaned_gap,
            question_text=question_text,
            required=is_required,
            answer_kind="FILE" if is_dataset_requirement else "TEXT",
            status="PENDING",
        )
        conversation.questions.append(question)
        if not is_required:
            optional_question_count += 1
        add_message(
            conversation,
            "ASSISTANT",
            "CLARIFICATION",
            question.question_text,
            question_id=question.id,
        )
        existing.append(cleaned_gap)


def add_message(
    conversation: GeneralTaskConversation,
    role: str,
    kind: str,
    content: str,
    *,
    question_id: UUID | None = None,
) -> None:
    conversation.messages.append(
        TaskConversationMessage(
            id=uuid4(),
            question_id=question_id,
            role=role,
            kind=kind,
            content=content,
            created_at=datetime.now(timezone.utc),
        )
    )
    if len(conversation.messages) > 100:
        original_prompt = next(
            (message for message in conversation.messages if message.kind == "PROMPT"),
            None,
        )
        recent = [
            message
            for message in conversation.messages
            if message is not original_prompt
        ][-99:]
        conversation.messages = (
            [original_prompt, *recent] if original_prompt is not None else recent
        )


def preserve_task_result(
    conversation: GeneralTaskConversation,
    task_type: str,
    title: str,
    result: dict[str, object],
) -> None:
    if len(conversation.previous_results) >= 20:
        raise ValueError("This conversation has reached its saved result limit.")
    conversation.previous_results.append(
        GeneralTaskResultSnapshot(
            id=uuid4(),
            title=title,
            task_type=task_type,
            result=result,
            created_at=datetime.now(timezone.utc),
        )
    )


def mark_required_attachments_received(
    conversation: GeneralTaskConversation,
    filenames: list[str],
) -> bool:
    pending = [
        question
        for question in conversation.questions
        if question.status == "PENDING"
        and question.required
        and question.answer_kind == "FILE"
    ]
    if not pending or not filenames:
        return False
    uploaded = ", ".join(filenames)
    for question in pending:
        question.status = "ANSWERED"
        question.answer = f"Uploaded: {uploaded}"
    add_message(
        conversation,
        "USER",
        "CLARIFICATION",
        f"Uploaded required file(s): {uploaded}",
        question_id=pending[0].id,
    )
    return True


def _is_duplicate(candidate: str, previous: list[str]) -> bool:
    normalized = _normalize(candidate)
    if not normalized:
        return True
    candidate_tokens = set(normalized.split()) - _GENERIC_QUESTION_WORDS
    for item in previous:
        previous_normalized = _normalize(item)
        if (
            normalized == previous_normalized
            or SequenceMatcher(None, normalized, previous_normalized).ratio() >= 0.88
        ):
            return True
        previous_tokens = set(previous_normalized.split()) - _GENERIC_QUESTION_WORDS
        shared_tokens = candidate_tokens.intersection(previous_tokens)
        if (
            len(shared_tokens) >= 2
            and len(shared_tokens) / min(len(candidate_tokens), len(previous_tokens))
            >= 0.5
        ):
            return True
    return False


def _normalize(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _state_matches_gap(topic: str, gap: str) -> bool:
    normalized_topic = _normalize(topic)
    normalized_gap = _normalize(gap)
    return bool(
        normalized_topic
        and (
            normalized_topic in normalized_gap
            or (
                normalized_topic == "budget"
                and any(
                    word in normalized_gap.split()
                    for word in ("funding", "financing", "capital")
                )
            )
            or (
                normalized_topic == "location"
                and any(
                    word in normalized_gap.split()
                    for word in (
                        "neighborhood",
                        "neighbourhood",
                        "city",
                        "location",
                        "region",
                        "jurisdiction",
                    )
                )
            )
            or (
                normalized_topic == "timeline"
                and any(
                    word in normalized_gap.split()
                    for word in ("deadline", "timeline", "date")
                )
            )
            or (
                normalized_topic == "target market"
                and any(
                    word in normalized_gap.split()
                    for word in ("market", "audience", "customer", "demographic")
                )
            )
        )
    )
