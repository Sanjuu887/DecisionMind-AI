from __future__ import annotations

import logging
import re
from typing import Literal

from app.schemas.tasks import (
    TaskComplexity,
    TaskDomain,
    TaskInformationState,
    TaskIntent,
    TaskType,
)
from app.services.capability_registry import CapabilityRegistry
from app.services.intelligence import InferenceService

logger = logging.getLogger("decisionmind.task_intent")

_CAPABILITY_FALLBACKS: dict[TaskType, tuple[str, ...]] = {
    "DECISION": (
        "alternative_comparison",
        "evidence_retrieval",
        "dataset_analysis",
        "local_llm_reasoning",
        "risk_identification",
        "verification",
    ),
    "RESEARCH": (
        "evidence_retrieval",
        "local_llm_reasoning",
        "contradiction_detection",
        "verification",
    ),
    "COMPARISON": (
        "alternative_comparison",
        "evidence_retrieval",
        "dataset_analysis",
        "local_llm_reasoning",
        "verification",
    ),
    "DATA_ANALYSIS": ("dataset_analysis", "local_llm_reasoning", "verification"),
    "PLANNING": ("local_llm_reasoning", "risk_identification", "verification"),
    "PROBLEM_SOLVING": (
        "evidence_retrieval",
        "local_llm_reasoning",
        "risk_identification",
        "verification",
    ),
}

_SIMPLE_FACTUAL_QUESTION = re.compile(
    r"^(?:what\s+(?:is|are)|who\s+(?:is|was|are)|when\s+(?:was|did|is)|"
    r"where\s+(?:is|was|are)|why\s+(?:is|are|does)|how\s+(?:does|is|are)|"
    r"define|explain)\b",
    flags=re.IGNORECASE,
)
_COMPLEX_QUESTION_MARKERS = re.compile(
    r"\b(compare|versus|vs\.?|research|latest|current|today|analy[sz]e|"
    r"dataset|spreadsheet|report|document|source|url|business|market|"
    r"recommend|should i|which option|my situation|our company|career|job|"
    r"role|salary)\b",
    flags=re.IGNORECASE,
)
_COMPARISON_DIMENSIONS = re.compile(
    r"\b(costs?|prices?|risks?|operations?|features?|benefits?|advantages?|"
    r"disadvantages?|performance|quality|criteria|factors?|dimensions?|"
    r"trade[- ]offs?)\b",
    flags=re.IGNORECASE,
)
_ATTACHMENT_REFERENCE = re.compile(
    r"\b(?:file|document|pdf|report|paper|dataset|spreadsheet|attachment)\b",
    flags=re.IGNORECASE,
)
_ATTACHMENT_MISSING = re.compile(
    r"\b(?:not provided|not attached|not included|missing|unavailable|not available)\b",
    flags=re.IGNORECASE,
)
_ATTACHMENT_UPLOAD_REQUEST = re.compile(
    r"\b(?:upload|attach|send|share)\b",
    flags=re.IGNORECASE,
)
_ATTACHED_DOCUMENT_PAGE_LOOKUP = re.compile(
    r"\bpage(?:\s+number)?\b.*\b(?:where|starts?|begins?|appears?|located)\b",
    flags=re.IGNORECASE,
)
_INFORMATION_TOPIC_PATTERNS: dict[str, re.Pattern[str]] = {
    "budget": re.compile(r"\b(?:budget|startup capital|funding|financing)\b", re.I),
    "location": re.compile(
        r"\b(?:neighbou?rhood|city|location|region|local area|jurisdiction)\b",
        re.I,
    ),
    "timeline": re.compile(
        r"\b(?:timeline|deadline|opening date|start date|time frame)\b",
        re.I,
    ),
    "target market": re.compile(
        r"\b(?:target market|customer segment|target audience|demographic)\b",
        re.I,
    ),
}
_NOT_DECIDED_MARKERS = re.compile(
    r"\b(?:not|never)\b.{0,45}\b(?:decided|chosen|selected|picked|determined)\b"
    r"|\b(?:haven't|hasn't|have not|has not)\b.{0,45}"
    r"\b(?:decided|chosen|selected|picked|determined)\b"
    r"|\bno\b.{0,45}\b(?:decided|chosen|selected|picked)\b",
    re.I,
)
_COMPLEXITY_MARKERS = re.compile(
    r"\b(?:roadmap|rollout|multi[- ]step|end[- ]to[- ]end|comprehensive|"
    r"long[- ]term|strategy|optimi[sz]e|scalable|phased)\b",
    re.I,
)
_CANNOT_PROVIDE_MARKERS = re.compile(
    r"\b(?:not available|unavailable|cannot provide|can't provide|can not provide|"
    r"unable to provide|do not have|don't have|does not have|doesn't have)\b"
    r"|\bno\b.{0,25}\b(?:budget|capital|funding|financing)\b",
    re.I,
)
_UNKNOWN_MARKERS = re.compile(
    r"\b(?:unknown|not known|don't know|do not know|unsure|uncertain|"
    r"not specified|haven't determined|have not determined)\b",
    re.I,
)
_DOMAIN_KEYWORDS: dict[TaskDomain, tuple[str, ...]] = {
    "BUSINESS": (
        "business",
        "startup",
        "start-up",
        "company",
        "entrepreneur",
        "venture",
        "revenue",
        "customer",
        "market",
    ),
    "FINANCE": (
        "finance",
        "financial",
        "budget",
        "cost",
        "price",
        "pricing",
        "investment",
        "loan",
        "cash flow",
        "funding",
        "capital",
        "profit",
        "portfolio",
        "revenue",
    ),
    "EDUCATION": (
        "education",
        "student",
        "school",
        "teacher",
        "curriculum",
        "classroom",
        "college",
    ),
    "TECHNOLOGY": (
        "technology",
        "software",
        "platform",
        "system",
        "technical",
        "cloud",
        "api",
        "database",
        "artificial intelligence",
        "machine learning",
        "developer",
        "coding",
    ),
    "CAREER": (
        "career",
        "employment",
        "job",
        "hiring",
        "hire",
        "salary",
        "resume",
        "interview",
        "promotion",
        "profession",
    ),
    "MARKETING": (
        "marketing",
        "campaign",
        "brand",
        "seo",
        "social media",
        "advertising",
        "lead generation",
        "customer acquisition",
        "audience",
    ),
    "OPERATIONS": (
        "operations",
        "supply chain",
        "staffing",
        "workflow",
        "capacity",
        "logistics",
        "inventory",
        "manufacturing",
    ),
    "RESEARCH": (
        "research",
        "literature review",
        "peer reviewed",
        "scholarly",
        "study",
        "research gap",
    ),
    "HEALTHCARE": (
        "healthcare",
        "health care",
        "patient",
        "clinical",
        "treatment",
        "medical",
        "diagnosis",
    ),
    "AGRICULTURE": (
        "agriculture",
        "farm",
        "crop",
        "soil",
        "irrigation",
        "harvest",
    ),
}


class TaskIntentClassifier:
    def __init__(
        self,
        inference: InferenceService,
        capability_registry: CapabilityRegistry,
    ) -> None:
        self.inference = inference
        self.capability_registry = capability_registry

    async def classify(
        self,
        prompt: str,
        context: str | None = None,
        *,
        has_attached_documents: bool = False,
    ) -> TaskIntent:
        cleaned_prompt = prompt.strip()
        if not cleaned_prompt:
            raise ValueError("A task description is required")
        available = {
            capability.capability_id
            for capability in self.capability_registry.list()
            if capability.availability_status == "available"
            and capability.execution_status == "implemented"
        }
        if self.is_simple_factual_question(cleaned_prompt):
            return TaskIntent(
                task_type="PROBLEM_SOLVING",
                complexity="SIMPLE",
                domains=self.detect_domains(cleaned_prompt, "PROBLEM_SOLVING"),
                title=cleaned_prompt[:200].strip(),
                goal=cleaned_prompt,
                required_capabilities=(
                    ["local_llm_reasoning"]
                    if "local_llm_reasoning" in available
                    else []
                ),
                attachment_need="NONE",
                output_type="Direct answer",
            )
        policy_type = self._stable_task_type(cleaned_prompt)
        attachment_policy = self._attachment_policy(cleaned_prompt, policy_type)
        task_context = f"{cleaned_prompt}\n{context or ''}"
        extracted_alternatives = self.extract_alternatives(task_context)
        attachment_context = (
            "\nAttached file availability: One or more files are already attached "
            "to this task and available to the workflow. Do not ask the user to "
            "upload or attach an already attached file, and do not claim it is missing."
            if has_attached_documents
            else ""
        )
        try:
            result = await self.inference.generate_structured(
                (
                    "Classify the user's actual task and return a bounded TaskIntent. "
                    "Choose exactly one task_type from DECISION, RESEARCH, COMPARISON, "
                    "DATA_ANALYSIS, PLANNING, PROBLEM_SOLVING. Do not force a decision "
                    "when the user asks for research, analysis, planning, or general help. "
                    "Use only implemented capabilities from this allowlist: "
                    f"{sorted(available)}. Mark attachments REQUIRED only when the task "
                    "cannot be meaningfully completed without them; otherwise use OPTIONAL "
                    "or NONE. For missing_information, list at most three concrete gaps "
                    "that could materially change the answer. Exclude details already "
                    "provided, generic intake topics, and information that is merely nice "
                    "to have; return an empty list when the available context is sufficient. "
                    "Describe each gap so it can be turned into one clear, natural follow-up "
                    "question. Populate information_states only for information the user "
                    "explicitly describes as unknown, not yet decided, or impossible to "
                    "provide. Mark each as REQUIRED only when work cannot meaningfully "
                    "proceed without it; otherwise mark OPTIONAL. Do not infer values or "
                    "uncertainty absent from the user's words. Never invent missing facts "
                    "or alternatives. Identify task complexity and all materially "
                    "relevant domains; do not force a single domain when multiple apply.\n"
                    f"User task: {cleaned_prompt}\n"
                    f"Additional context: {context or ''}"
                    f"{attachment_context}"
                ),
                TaskIntent,
            )
            intent = (
                result
                if isinstance(result, TaskIntent)
                else TaskIntent.model_validate(result)
            )
            unknown = set(intent.required_capabilities) - available
            if unknown:
                raise ValueError("The classifier requested an unimplemented capability")
            policy_capabilities = [
                capability_id
                for capability_id in _CAPABILITY_FALLBACKS[policy_type]
                if capability_id in available
            ]
            grounded_alternatives = self.grounded_alternatives(
                extracted_alternatives or intent.alternatives,
                task_context,
            )
            explicit_information_states = self.extract_information_states(task_context)
            information_states = self._ground_model_information_states(
                intent.information_states,
                explicit_information_states,
            )
            normalized_capabilities = (
                intent.required_capabilities
                if intent.required_capabilities
                else policy_capabilities
            )
            detected_domains = self.detect_domains(task_context, policy_type)
            complexity = self._complexity(
                cleaned_prompt,
                policy_type,
                detected_domains,
                grounded_alternatives,
            )
            mandatory_capabilities: list[str] = []
            if policy_type == "RESEARCH":
                mandatory_capabilities.extend(["evidence_retrieval", "verification"])
            elif policy_type == "DATA_ANALYSIS":
                mandatory_capabilities.extend(["dataset_analysis", "verification"])
            if has_attached_documents:
                mandatory_capabilities.extend(["evidence_retrieval", "verification"])
            if len(grounded_alternatives) >= 2:
                mandatory_capabilities.extend(
                    ["alternative_comparison", "verification"]
                )
            if complexity == "COMPLEX":
                mandatory_capabilities.append("critic_review")
            normalized_capabilities = list(
                dict.fromkeys(
                    [
                        *normalized_capabilities,
                        *(
                            capability_id
                            for capability_id in mandatory_capabilities
                            if capability_id in available
                        ),
                    ]
                )
            )
            missing_information = [
                gap
                for gap in intent.missing_information
                if not (
                    has_attached_documents
                    and (
                        _is_missing_attached_source(gap)
                        or _is_attached_document_page_lookup(gap)
                    )
                )
                and not _is_closed_information_gap(gap, information_states)
            ]
            intent = TaskIntent(
                task_type=policy_type,
                complexity=complexity,
                domains=detected_domains,
                title=intent.title,
                goal=intent.goal,
                entities=intent.entities,
                required_capabilities=normalized_capabilities,
                constraints=intent.constraints,
                alternatives=grounded_alternatives,
                attachment_need=attachment_policy,
                missing_information=missing_information,
                information_states=information_states,
                output_type=intent.output_type,
            )
            return intent
        except Exception:
            logger.warning(
                "Semantic task classification was unavailable; using bounded fallback",
                exc_info=True,
            )
            return self._fallback(
                cleaned_prompt,
                context,
                available,
                has_attached_documents=has_attached_documents,
            )

    @staticmethod
    def is_simple_factual_question(prompt: str) -> bool:
        cleaned = prompt.strip()
        return bool(
            _SIMPLE_FACTUAL_QUESTION.search(cleaned)
            and not _COMPLEX_QUESTION_MARKERS.search(cleaned)
        )

    @staticmethod
    def detect_domains(text: str, task_type: TaskType) -> list[TaskDomain]:
        normalized = text.casefold()
        scores = {
            domain: sum(
                len(
                    re.findall(
                        rf"(?<!\w){re.escape(keyword)}(?!\w)",
                        normalized,
                    )
                )
                for keyword in keywords
            )
            for domain, keywords in _DOMAIN_KEYWORDS.items()
        }
        domains = [
            domain
            for domain, score in sorted(
                scores.items(),
                key=lambda item: (-item[1], item[0]),
            )
            if score > 0
        ][:6]
        if domains:
            return domains
        if task_type in {"DECISION", "COMPARISON", "PLANNING"}:
            return ["GENERAL_DECISION"]
        return ["GENERAL"]

    @staticmethod
    def _complexity(
        prompt: str,
        task_type: TaskType,
        domains: list[TaskDomain],
        alternatives: list[str],
    ) -> TaskComplexity:
        if TaskIntentClassifier.is_simple_factual_question(prompt):
            return "SIMPLE"
        if (
            task_type in {"DECISION", "RESEARCH", "COMPARISON", "DATA_ANALYSIS"}
            or len(domains) > 1
            or len(alternatives) > 1
            or (
                task_type == "PLANNING"
                and _COMPLEXITY_MARKERS.search(prompt)
            )
        ):
            return "COMPLEX"
        return "MODERATE"

    @staticmethod
    def extract_information_states(text: str) -> list[TaskInformationState]:
        states: dict[str, TaskInformationState] = {}
        for sentence in re.split(r"(?<=[.!?;])\s+|[\r\n]+", text):
            cleaned_sentence = sentence.strip()
            if not cleaned_sentence:
                continue
            clauses = re.split(
                r"\s+(?:and|but)\s+(?=(?:i\s+)?(?:no\b|not\b|none\b|can't\b|"
                r"cannot\b|don't\b|do not\b|haven't\b|have not\b|hasn't\b|"
                r"has not\b))",
                cleaned_sentence,
                flags=re.IGNORECASE,
            )
            for clause in clauses:
                for topic, topic_pattern in _INFORMATION_TOPIC_PATTERNS.items():
                    match = topic_pattern.search(clause)
                    if match is None:
                        continue
                    window = clause[
                        max(0, match.start() - 55) : min(
                            len(clause),
                            match.end() + 55,
                        )
                    ]
                    status = _explicit_information_status(window)
                    if status is None:
                        continue
                    existing = states.get(topic)
                    if existing is None or status == "CANNOT_PROVIDE":
                        states[topic] = TaskInformationState(
                            topic=topic,
                            status=status,
                            detail=window[:300],
                        )
        return list(states.values())

    @staticmethod
    def _ground_model_information_states(
        model_states: list[TaskInformationState],
        explicit_states: list[TaskInformationState],
    ) -> list[TaskInformationState]:
        grounded: list[TaskInformationState] = []
        for explicit in explicit_states:
            model_state = next(
                (
                    state
                    for state in model_states
                    if _same_information_topic(state.topic, explicit.topic)
                    and state.status == explicit.status
                ),
                None,
            )
            grounded.append(
                model_state.model_copy(update={"detail": explicit.detail})
                if model_state is not None
                else explicit
            )
        return grounded

    @staticmethod
    def _stable_task_type(prompt: str) -> TaskType:
        text = prompt.casefold()
        if re.search(r"\b(csv|xlsx|spreadsheet|dataset)\b", text):
            return "DATA_ANALYSIS"
        if re.search(
            r"\b(research|literature review|research gaps|identify.*gaps)\b", text
        ):
            return "RESEARCH"
        if re.search(r"\b(compare|comparison|versus|\bvs\.?\b)\b", text):
            return "COMPARISON"
        if re.search(
            r"\b(feasib(il)?ity|starting (a |an )|business|cost|revenue|budget)\b", text
        ):
            return "DECISION"
        if re.search(
            r"\b(should i|which option|decide|decision|choose between)\b", text
        ):
            return "DECISION"
        if re.search(r"\b(plan|roadmap|steps|schedule)\b", text):
            return "PLANNING"
        return "PROBLEM_SOLVING"

    @staticmethod
    def _attachment_policy(prompt: str, task_type: TaskType) -> str:
        text = prompt.casefold()
        if task_type == "DATA_ANALYSIS" and re.search(
            r"\b(csv|xlsx|spreadsheet|dataset|this file|upload(ed)? data)\b",
            text,
        ):
            return "REQUIRED"
        if task_type == "RESEARCH":
            return "OPTIONAL"
        if task_type in {"COMPARISON", "DECISION"}:
            return "NONE"
        if re.search(r"\b(document|paper|report|source|contract|attachment)\b", text):
            return "OPTIONAL"
        return "NONE"

    @staticmethod
    def extract_alternatives(prompt: str) -> list[str]:
        text = prompt.strip()

        match = re.search(
            r"\bwhether\s+(?:to\s+)?(?P<left>[^,.;?!]+?)\s+\bor\b\s+"
            r"(?P<right>[^,.;?!]+)",
            text,
            flags=re.IGNORECASE,
        )
        if match:
            left = _clean_alternative(match.group("left"))
            right = _clean_alternative(match.group("right"))
            if _valid_alternative_pair(left, right):
                return [left, right]

        match = re.search(
            r"\b(?:choose|decide|select)\s+between\s+"
            r"(?P<left>[^,.;?!]+?)\s+\band\b\s+(?P<right>[^,.;?!]+)",
            text,
            flags=re.IGNORECASE,
        )
        if match:
            left = _clean_alternative(match.group("left"))
            right = _clean_alternative(match.group("right"))
            if _valid_alternative_pair(left, right):
                return [left, right]

        match = re.search(
            r"\bshould\s+i\s+(?P<left>[^,.;?!]+?)\s+\bor\b\s+"
            r"(?P<right>[^,.;?!]+)",
            text,
            flags=re.IGNORECASE,
        )
        if match:
            left = _clean_alternative(match.group("left"))
            right = _clean_alternative(match.group("right"))
            if _valid_alternative_pair(left, right):
                return [left, right]

        match = re.search(
            r"\bcompare\s+(?P<left>[^,.;?!]+?)\s+"
            r"(?:and|with|versus|\bvs\.?\b)\s+(?P<right>[^,.;?!]+?)"
            r"(?=\s+(?:for|including|based on|when|while)\b|[,.?!;]|$)",
            text,
            flags=re.IGNORECASE,
        )
        if match:
            left = _clean_alternative(match.group("left"))
            right = _clean_alternative(match.group("right"))
            if _valid_alternative_pair(left, right):
                return [left, right]

        match = re.search(
            r"\b(?:compare|comparison of)\s+([A-Z][^,.]*?)\s+(?:and|versus|\bvs\.?\b)\s+([A-Z][^,.?!]*)",
            text,
        )
        if match:
            left = _clean_alternative(match.group(1))
            right = _clean_alternative(
                re.sub(r"\s+(for|with|to)\b.*$", "", match.group(2), flags=re.I)
            )
            if _valid_alternative_pair(left, right):
                return [left, right]
        return []

    @staticmethod
    def grounded_alternatives(
        alternatives: list[str],
        source_text: str,
    ) -> list[str]:
        normalized_source = _normalize_phrase(source_text)
        grounded: list[str] = []
        for value in alternatives:
            alternative = _clean_alternative(value)
            normalized_alternative = _normalize_phrase(alternative)
            if (
                not normalized_alternative
                or _COMPARISON_DIMENSIONS.search(alternative)
                or f" {normalized_alternative} " not in f" {normalized_source} "
                or alternative.casefold() in {item.casefold() for item in grounded}
            ):
                continue
            grounded.append(alternative)
        return grounded

    def _fallback(
        self,
        prompt: str,
        context: str | None,
        available: set[str],
        *,
        has_attached_documents: bool = False,
    ) -> TaskIntent:
        text = f"{prompt} {context or ''}".casefold()
        task_type = self._stable_task_type(text)

        candidates = [
            capability_id
            for capability_id in _CAPABILITY_FALLBACKS[task_type]
            if capability_id in available
        ]
        if has_attached_documents:
            candidates = list(
                dict.fromkeys(
                    [
                        *candidates,
                        "evidence_retrieval",
                        "verification",
                    ]
                )
            )
        if not candidates:
            candidates = (
                ["local_llm_reasoning"] if "local_llm_reasoning" in available else []
            )
        is_document_task = bool(
            re.search(r"\b(document|paper|report|source|contract|attachment)\b", text)
        )
        is_dataset_task = task_type == "DATA_ANALYSIS" or bool(
            re.search(r"\b(csv|xlsx|spreadsheet|dataset)\b", text)
        )
        attachment_need = self._attachment_policy(prompt, task_type)
        title = prompt[:200].strip()
        if len(title) < 2:
            title = "General task"
        missing = []
        if (is_document_task or is_dataset_task) and not has_attached_documents:
            missing.append(
                "Relevant source documents or datasets, if the user wants them considered."
            )
        alternatives = self.grounded_alternatives(
            self.extract_alternatives(f"{prompt}\n{context or ''}"),
            f"{prompt}\n{context or ''}",
        )
        domains = self.detect_domains(text, task_type)
        complexity = self._complexity(prompt, task_type, domains, alternatives)
        if complexity == "COMPLEX" and "critic_review" in available:
            candidates.append("critic_review")
        return TaskIntent(
            task_type=task_type,
            complexity=complexity,
            domains=domains,
            title=title,
            goal=prompt,
            required_capabilities=candidates,
            alternatives=alternatives,
            attachment_need=attachment_need,
            missing_information=missing,
            information_states=self.extract_information_states(
                f"{prompt}\n{context or ''}"
            ),
            output_type={
                "DECISION": "Evidence-grounded decision assessment",
                "RESEARCH": "Findings with source references and research gaps",
                "COMPARISON": "Criteria-based comparison",
                "DATA_ANALYSIS": "Deterministic findings with limitations",
                "PLANNING": "Prioritized plan with dependencies and risks",
                "PROBLEM_SOLVING": "Findings, options, and next steps",
            }[task_type],
        )


def _explicit_information_status(
    text: str,
) -> Literal["UNKNOWN", "NOT_DECIDED", "CANNOT_PROVIDE"] | None:
    if _NOT_DECIDED_MARKERS.search(text):
        return "NOT_DECIDED"
    if _CANNOT_PROVIDE_MARKERS.search(text):
        return "CANNOT_PROVIDE"
    if _UNKNOWN_MARKERS.search(text):
        return "UNKNOWN"
    return None


def _information_topics(text: str) -> set[str]:
    return {
        topic
        for topic, pattern in _INFORMATION_TOPIC_PATTERNS.items()
        if pattern.search(text)
    }


def _same_information_topic(left: str, right: str) -> bool:
    left_topics = _information_topics(left)
    right_topics = _information_topics(right)
    if left_topics.intersection(right_topics):
        return True
    return _normalize_phrase(left) == _normalize_phrase(right)


def _is_closed_information_gap(
    gap: str,
    states: list[TaskInformationState],
) -> bool:
    gap_topics = _information_topics(gap)
    return any(
        state.status in {"NOT_DECIDED", "CANNOT_PROVIDE"}
        and (state.topic in gap_topics or _same_information_topic(state.topic, gap))
        for state in states
    )


def _is_missing_attached_source(gap: str) -> bool:
    return bool(
        _ATTACHMENT_REFERENCE.search(gap)
        and (_ATTACHMENT_MISSING.search(gap) or _ATTACHMENT_UPLOAD_REQUEST.search(gap))
    )


def _is_attached_document_page_lookup(gap: str) -> bool:
    return bool(
        _ATTACHMENT_REFERENCE.search(gap) and _ATTACHED_DOCUMENT_PAGE_LOOKUP.search(gap)
    )


def _clean_alternative(value: str) -> str:
    cleaned = value.strip(" ,")
    cleaned = re.split(
        r"\s+(?:and|then)\s+(?:recommend|evaluate|assess|analy[sz]e|compare|"
        r"choose|decide|tell|explain|identify|estimate|suggest|advise)\b",
        cleaned,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    cleaned = re.sub(
        r"^(?:the\s+)?(?:(?:two|compared)\s+)?options?\s+(?:are|include)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"^(?:(?:to\s+)?(?:open(?:ing)?|start(?:ing)?|launch(?:ing)?|"
        r"purchase|buy|choose|select|use|build)\s+)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\s+in\s+(?:a\s+mid[- ]sized city|"
        r"[A-Z][A-Za-z'’-]*(?:\s+[A-Z][A-Za-z'’-]*)*"
        r"(?:\s+(?:city|area|region))?)$",
        "",
        cleaned,
    )
    cleaned = re.sub(r"^(?:a|an|the)\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"\s+(?:careers?|roles?|options?)$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.strip(" ,")


def _normalize_phrase(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _valid_alternative_pair(left: str, right: str) -> bool:
    return bool(
        left
        and right
        and left.casefold() != right.casefold()
        and not _COMPARISON_DIMENSIONS.search(left)
        and not _COMPARISON_DIMENSIONS.search(right)
    )
