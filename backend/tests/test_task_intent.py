import asyncio
from uuid import uuid4

import pytest

from app.schemas.tasks import TaskIntent
from app.services.capability_registry import build_default_capability_registry
from app.services.task_conversation import new_task_conversation
from app.services.task_intent import TaskIntentClassifier


class UnavailableInference:
    async def generate_structured(self, prompt, response_model):
        raise RuntimeError("local inference unavailable")


@pytest.mark.parametrize(
    ("prompt", "expected_type", "expected_capability"),
    [
        (
            "Research the findings in this report and summarize the sources.",
            "RESEARCH",
            "evidence_retrieval",
        ),
        (
            "Analyze the uploaded CSV dataset for trends.",
            "DATA_ANALYSIS",
            "dataset_analysis",
        ),
        (
            "Compare these two vendors.",
            "COMPARISON",
            "alternative_comparison",
        ),
        (
            "Plan a six-month rollout roadmap.",
            "PLANNING",
            "local_llm_reasoning",
        ),
    ],
)
def test_fallback_classifies_task_types_and_capabilities(
    prompt: str,
    expected_type: str,
    expected_capability: str,
) -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    intent = asyncio.run(classifier.classify(prompt))

    assert intent.task_type == expected_type
    assert expected_capability in intent.required_capabilities


def test_complex_multidomain_task_selects_critic_capability() -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    intent = asyncio.run(
        classifier.classify(
            "Compare a software startup's marketing campaign budget and hiring plan."
        )
    )

    assert intent.complexity == "COMPLEX"
    assert {
        "BUSINESS",
        "CAREER",
        "FINANCE",
        "MARKETING",
        "TECHNOLOGY",
    }.issubset(intent.domains)
    assert "critic_review" in intent.required_capabilities


def test_semantic_intent_is_used_when_valid() -> None:
    class Inference:
        async def generate_structured(self, prompt, response_model):
            assert "Research the uploaded reports" in prompt
            return response_model(
                task_type="RESEARCH",
                title="Research uploaded reports",
                goal="Synthesize findings across the supplied reports.",
                required_capabilities=["evidence_retrieval", "verification"],
                attachment_need="OPTIONAL",
                output_type="Findings with citations",
            )

    intent = asyncio.run(
        TaskIntentClassifier(
            Inference(),  # type: ignore[arg-type]
            build_default_capability_registry(),
        ).classify("Research the uploaded reports")
    )

    assert isinstance(intent, TaskIntent)
    assert intent.task_type == "RESEARCH"
    assert "evidence_retrieval" in intent.required_capabilities
    assert "verification" in intent.required_capabilities


def test_classifier_does_not_request_an_already_attached_file() -> None:
    prompts: list[str] = []

    class Inference:
        async def generate_structured(self, prompt, response_model):
            prompts.append(prompt)
            return response_model(
                task_type="PROBLEM_SOLVING",
                title="Review the supplied PDF",
                goal="Quote the requested passage from the supplied PDF.",
                required_capabilities=["local_llm_reasoning"],
                missing_information=[
                    "The attached DecisionMindAI.pdf file is not provided in the user's message. "
                    "Without this file, the task cannot be completed.",
                    "What is the exact page number where the methodology sequence starts in the PDF?",
                    "Which audience should the explanation target?",
                ],
                attachment_need="OPTIONAL",
                output_type="Document-grounded answer",
            )

    intent = asyncio.run(
        TaskIntentClassifier(
            Inference(),  # type: ignore[arg-type]
            build_default_capability_registry(),
        ).classify(
            "Quote the Existing Methodology sequence from the attached PDF.",
            has_attached_documents=True,
        )
    )

    assert len(prompts) == 1
    assert "already attached" in prompts[0].casefold()
    assert intent.missing_information == [
        "Which audience should the explanation target?"
    ]
    assert "evidence_retrieval" in intent.required_capabilities
    assert "verification" in intent.required_capabilities


def test_classifier_fallback_does_not_request_a_missing_attached_source() -> None:
    intent = asyncio.run(
        TaskIntentClassifier(
            UnavailableInference(),  # type: ignore[arg-type]
            build_default_capability_registry(),
        ).classify(
            "Summarize the attached report.",
            has_attached_documents=True,
        )
    )

    assert intent.missing_information == []
    assert "verification" in intent.required_capabilities


def test_career_comparison_extracts_both_explicit_alternatives() -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )
    intent = asyncio.run(
        classifier.classify(
            "Compare AI Engineer and Software Development Engineer careers "
            "for a final-year student with six months to prepare."
        )
    )

    assert intent.task_type == "COMPARISON"
    assert intent.alternatives == [
        "AI Engineer",
        "Software Development Engineer",
    ]
    assert intent.attachment_need == "NONE"
    assert "alternative_comparison" in intent.required_capabilities


def test_coffee_business_comparison_extracts_options_not_comparison_criteria() -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )
    prompt = (
        "I'm deciding whether to open a neighborhood coffee shop or a mobile "
        "coffee cart in a mid-sized city. Compare startup costs, day-to-day "
        "operations, risks, and tell me what financial information I need "
        "before choosing. I don't yet know my city or budget."
    )

    intent = asyncio.run(classifier.classify(prompt))

    assert intent.task_type == "COMPARISON"
    assert intent.alternatives == [
        "neighborhood coffee shop",
        "mobile coffee cart",
    ]


def test_should_i_coffee_shop_or_cart_extracts_options_and_requires_verification() -> (
    None
):
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )
    prompt = (
        "Should I open a neighborhood coffee shop or a mobile coffee cart? "
        "Compare startup costs, staffing, permits, and risks. I do not have a budget yet."
    )

    intent = asyncio.run(classifier.classify(prompt))

    assert intent.task_type == "COMPARISON"
    assert intent.alternatives == [
        "neighborhood coffee shop",
        "mobile coffee cart",
    ]
    assert "verification" in intent.required_capabilities


def test_choose_between_coffee_options_does_not_repeat_the_options_question() -> None:
    prompt = (
        "I want to choose between opening a coffee shop and a mobile coffee cart. "
        "I cannot provide a budget, and no neighborhood has been selected. Compare "
        "feasibility using broader available evidence, label assumptions, and explain "
        "how these unknowns limit the recommendation."
    )
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    intent = asyncio.run(classifier.classify(prompt))

    assert intent.task_type == "COMPARISON"
    assert intent.alternatives == ["coffee shop", "mobile coffee cart"]
    conversation = new_task_conversation(
        uuid4(),
        prompt,
        intent,
        has_required_dataset=False,
    )
    assert not any(
        question.information_gap == "the two options you want compared"
        for question in conversation.questions
    )


def test_extraction_removes_option_preamble_from_answered_comparison() -> None:
    alternatives = TaskIntentClassifier.extract_alternatives(
        "Compare The compared options are a coffee shop and a mobile coffee cart."
    )

    assert alternatives == ["coffee shop", "mobile coffee cart"]


def test_explicit_unavailable_budget_and_undecided_location_are_not_reasked() -> None:
    prompt = (
        "Compare a neighborhood coffee shop and a mobile coffee cart. "
        "No budget is available and no neighborhood has been selected."
    )

    class ExplicitUnknownsInference:
        async def generate_structured(self, prompt_text, response_model):
            return TaskIntent(
                task_type="COMPARISON",
                title="Compare coffee business options",
                goal="Compare the two named options using available evidence.",
                alternatives=["neighborhood coffee shop", "mobile coffee cart"],
                missing_information=[
                    "the available startup budget",
                    "the target neighborhood",
                ],
                output_type="Criteria-based comparison",
            )

    intent = asyncio.run(
        TaskIntentClassifier(
            ExplicitUnknownsInference(),  # type: ignore[arg-type]
            build_default_capability_registry(),
        ).classify(prompt)
    )

    assert intent.missing_information == []
    assert {state.topic: state.status for state in intent.information_states} == {
        "budget": "CANNOT_PROVIDE",
        "location": "NOT_DECIDED",
    }


def test_unknown_required_information_remains_a_required_question() -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )
    intent = asyncio.run(
        classifier.classify("Compare two local options; my target market is unknown.")
    )

    assert intent.information_states[0].status == "UNKNOWN"


def test_coffee_cart_alternative_excludes_a_trailing_city() -> None:
    prompt = (
        "I am deciding whether to open a neighborhood coffee shop or a mobile "
        "coffee cart in Austin. Compare startup costs and operating risks."
    )

    assert TaskIntentClassifier.extract_alternatives(prompt) == [
        "neighborhood coffee shop",
        "mobile coffee cart",
    ]


def test_comparison_alternatives_exclude_recommendation_clause() -> None:
    prompt = (
        "Compare starting a small coffee shop versus a mobile coffee cart in "
        "Portland and recommend which is more feasible for me."
    )

    assert TaskIntentClassifier.extract_alternatives(prompt) == [
        "small coffee shop",
        "mobile coffee cart",
    ]


def test_comparison_dimensions_are_not_inferred_as_alternatives() -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    intent = asyncio.run(
        classifier.classify(
            "Compare startup costs, day-to-day operations, and risks for a small business."
        )
    )

    assert intent.alternatives == []


def test_model_capability_selection_keeps_required_comparison_verification() -> None:
    prompt = (
        "Compare a neighborhood coffee shop and a mobile coffee cart for "
        "startup costs and operating risks."
    )

    class Inference:
        async def generate_structured(self, prompt_text, response_model):
            return TaskIntent(
                task_type="COMPARISON",
                title="Coffee business comparison",
                goal="Compare the two coffee business options.",
                alternatives=["neighborhood coffee shop", "mobile coffee cart"],
                required_capabilities=["local_llm_reasoning"],
                output_type="Criteria-based comparison",
            )

    intent = asyncio.run(
        TaskIntentClassifier(
            Inference(),  # type: ignore[arg-type]
            build_default_capability_registry(),
        ).classify(prompt)
    )

    assert "alternative_comparison" in intent.required_capabilities
    assert "verification" in intent.required_capabilities


def test_simple_factual_question_uses_direct_answer_without_clarification() -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    intent = asyncio.run(classifier.classify("What is machine learning?"))

    assert intent.task_type == "PROBLEM_SOLVING"
    assert intent.output_type == "Direct answer"
    assert intent.complexity == "SIMPLE"
    assert intent.domains == ["TECHNOLOGY"]
    assert "critic_review" not in intent.required_capabilities
    assert intent.required_capabilities == ["local_llm_reasoning"]
    assert intent.missing_information == []
    assert intent.attachment_need == "NONE"


def test_basic_concept_difference_uses_direct_answer_without_clarification() -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    intent = asyncio.run(
        classifier.classify("What is the difference between revenue and profit?")
    )

    assert intent.output_type == "Direct answer"
    assert intent.missing_information == []
    assert intent.attachment_need == "NONE"


@pytest.mark.parametrize(
    "prompt",
    [
        "What is the latest machine learning research?",
        "Explain the difference between these career paths.",
        "What is the best business model for my company?",
    ],
)
def test_complex_questions_do_not_use_the_direct_answer_shortcut(prompt: str) -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    intent = asyncio.run(classifier.classify(prompt))

    assert intent.output_type != "Direct answer"


@pytest.mark.parametrize(
    ("prompt", "expected_type", "expected_attachment"),
    [
        (
            "Evaluate the feasibility of starting a small food delivery business "
            "with limited capital.",
            "DECISION",
            "NONE",
        ),
        (
            "Research how multi-agent AI systems improve organizational "
            "decision-making and identify research gaps.",
            "RESEARCH",
            "OPTIONAL",
        ),
        (
            "Calculate the average revenue from this CSV.",
            "DATA_ANALYSIS",
            "REQUIRED",
        ),
    ],
)
def test_attachment_policy_is_task_specific_and_stable(
    prompt: str,
    expected_type: str,
    expected_attachment: str,
) -> None:
    classifier = TaskIntentClassifier(
        UnavailableInference(),  # type: ignore[arg-type]
        build_default_capability_registry(),
    )

    first = asyncio.run(classifier.classify(prompt))
    second = asyncio.run(classifier.classify(prompt))

    assert first.task_type == expected_type
    assert second.task_type == expected_type
    assert first.attachment_need == expected_attachment
    assert second.attachment_need == expected_attachment
