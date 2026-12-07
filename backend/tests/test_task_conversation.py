from uuid import uuid4

from app.schemas.tasks import TaskInformationState, TaskIntent
from app.services.task_conversation import add_questions, new_task_conversation


def test_reassessment_deduplicates_reworded_questions_but_keeps_new_gaps() -> None:
    task_id = uuid4()
    initial_intent = TaskIntent(
        task_type="COMPARISON",
        title="Compare coffee shop options",
        goal="Compare a neighborhood coffee shop and a mobile coffee cart.",
        alternatives=["neighborhood coffee shop", "mobile coffee cart"],
        missing_information=[
            "City-specific regulations and zoning requirements for mobile coffee carts",
            "Current market data for coffee shop competition in the target city",
        ],
        output_type="Criteria-based comparison",
    )
    conversation = new_task_conversation(
        task_id,
        initial_intent.goal,
        initial_intent,
        has_required_dataset=False,
    )

    reassessed_intent = initial_intent.model_copy(
        update={
            "missing_information": [
                "City-specific regulatory requirements for mobile coffee carts in Toronto (e.g., permits, zoning laws)",
                "Current market data for coffee shop density and customer spending in Toronto neighborhoods",
                "Exact startup cost breakdown for both models from local vendors",
            ]
        }
    )
    add_questions(
        conversation,
        task_id,
        reassessed_intent,
        has_required_dataset=False,
    )

    assert len(conversation.questions) == 3
    assert conversation.questions[-1].information_gap == (
        "Exact startup cost breakdown for both models from local vendors"
    )


def test_no_gap_sentinel_does_not_create_a_clarification() -> None:
    intent = TaskIntent(
        task_type="PROBLEM_SOLVING",
        title="Explain revenue and profit",
        goal="Explain the difference between revenue and profit.",
        missing_information=["None"],
        output_type="Direct answer",
    )

    conversation = new_task_conversation(
        uuid4(),
        intent.goal,
        intent,
        has_required_dataset=False,
    )

    assert conversation.questions == []


def test_document_fact_lookup_does_not_ask_for_content_from_attached_source() -> None:
    prompt = (
        "From the attached coffee-cart-evidence.pdf, what is the annual coffee "
        "cart license fee? Quote the exact sentence and identify the PDF page."
    )
    intent = TaskIntent(
        task_type="PROBLEM_SOLVING",
        title="Find the annual license fee",
        goal="Find the exact sentence and page in the attached PDF.",
        missing_information=[
            "The exact phrase used in the PDF to describe the license fee"
        ],
        output_type="Source-based answer",
    )

    conversation = new_task_conversation(
        uuid4(),
        prompt,
        intent,
        has_required_dataset=False,
        has_attached_documents=True,
    )

    assert conversation.questions == []


def test_attached_csv_facts_are_not_requested_again_as_clarifications() -> None:
    prompt = (
        "Analyze the attached CSV. Compute totals for x, y, and revenue; "
        "revenue totals grouped by product."
    )
    intent = TaskIntent(
        task_type="DATA_ANALYSIS",
        title="Analyze attached CSV",
        goal=prompt,
        missing_information=[
            "The CSV file's column names",
            "The specific definition of revenue",
            "The CSV file's path or name",
        ],
        output_type="Data analysis",
    )

    conversation = new_task_conversation(
        uuid4(),
        prompt,
        intent,
        has_required_dataset=False,
        has_attached_documents=True,
    )

    assert conversation.questions == []


def test_attached_source_does_not_suppress_user_preference_clarification() -> None:
    prompt = "Using the attached business plan, should I launch this business?"
    intent = TaskIntent(
        task_type="DECISION",
        title="Assess a business launch",
        goal=prompt,
        missing_information=["the user's risk tolerance"],
        output_type="Decision brief",
    )

    conversation = new_task_conversation(
        uuid4(),
        prompt,
        intent,
        has_required_dataset=False,
        has_attached_documents=True,
    )

    assert len(conversation.questions) == 1
    assert conversation.questions[0].information_gap == "the user's risk tolerance"


def test_explicitly_unavailable_information_is_recorded_without_a_question() -> None:
    intent = TaskIntent(
        task_type="COMPARISON",
        title="Compare coffee business options",
        goal="Compare a coffee shop and a mobile cart.",
        alternatives=["coffee shop", "mobile cart"],
        missing_information=["the available budget", "the target neighborhood"],
        information_states=[
            TaskInformationState(
                topic="budget",
                status="CANNOT_PROVIDE",
                detail="No budget is available.",
            ),
            TaskInformationState(
                topic="location",
                status="NOT_DECIDED",
                detail="No neighborhood has been selected.",
            ),
        ],
        output_type="Criteria-based comparison",
    )

    conversation = new_task_conversation(
        uuid4(),
        intent.goal,
        intent,
        has_required_dataset=False,
    )

    assert conversation.questions == []
    understanding = conversation.messages[1].content
    assert "Known information limits recorded" in understanding
    assert "budget: cannot provide" in understanding
    assert "location: not decided" in understanding
    assert "will remain qualified" in understanding


def test_unknown_required_information_stays_required() -> None:
    intent = TaskIntent(
        task_type="PLANNING",
        title="Prepare a plan",
        goal="Prepare the requested plan.",
        missing_information=["the target market"],
        information_states=[
            TaskInformationState(
                topic="target market",
                status="UNKNOWN",
                necessity="REQUIRED",
            )
        ],
        output_type="Plan",
    )

    conversation = new_task_conversation(
        uuid4(),
        intent.goal,
        intent,
        has_required_dataset=False,
    )

    assert len(conversation.questions) == 1
    assert conversation.questions[0].required is True


def test_reassessment_deduplicates_closely_related_financial_gaps() -> None:
    task_id = uuid4()
    initial_intent = TaskIntent(
        task_type="COMPARISON",
        title="Compare coffee shop options",
        goal="Compare a neighborhood coffee shop and a mobile coffee cart.",
        alternatives=["neighborhood coffee shop", "mobile coffee cart"],
        missing_information=[
            "Exact startup cost breakdown for both models from local vendors",
        ],
        output_type="Criteria-based comparison",
    )
    conversation = new_task_conversation(
        task_id,
        initial_intent.goal,
        initial_intent,
        has_required_dataset=False,
    )

    add_questions(
        conversation,
        task_id,
        initial_intent.model_copy(
            update={
                "missing_information": [
                    "Startup cost estimates for both options from local suppliers",
                ]
            }
        ),
        has_required_dataset=False,
    )

    assert len(conversation.questions) == 1


def test_reassessment_caps_optional_questions_but_preserves_required_upload() -> None:
    task_id = uuid4()
    initial_intent = TaskIntent(
        task_type="PLANNING",
        title="Analyze a business plan",
        goal="Assess the supplied business plan.",
        attachment_need="NONE",
        missing_information=[
            "The target market",
            "The desired opening date",
            "The preferred operating hours",
        ],
        output_type="Assessment",
    )
    conversation = new_task_conversation(
        task_id,
        initial_intent.goal,
        initial_intent,
        has_required_dataset=False,
    )

    add_questions(
        conversation,
        task_id,
        initial_intent.model_copy(
            update={
                "attachment_need": "REQUIRED",
                "missing_information": [
                    "The exact permit date",
                    "The complete funding plan",
                    "The customer segment",
                    "The preferred staffing schedule",
                ],
            }
        ),
        has_required_dataset=False,
    )

    optional_questions = [
        question for question in conversation.questions if not question.required
    ]
    required_questions = [
        question for question in conversation.questions if question.required
    ]
    assert len(optional_questions) == 3
    assert len(required_questions) == 1
    assert required_questions[0].answer_kind == "FILE"
