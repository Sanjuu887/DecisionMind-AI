import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { documentsApi, type KnowledgeDocument } from "../api/documents";
import { intelligenceApi, type GeneralTask } from "../api/intelligence";
import { workflowsApi, type Workflow } from "../api/workflows";
import { TaskWorkspacePage } from "../pages/task-workspace-page";

vi.mock("../api/intelligence", () => ({
  intelligenceApi: {
    createTask: vi.fn(),
    getTask: vi.fn(),
    listTasks: vi.fn(),
    indexDocument: vi.fn(),
    planTask: vi.fn(),
    attachTaskDocuments: vi.fn(),
    answerTaskQuestion: vi.fn(),
    skipTaskQuestion: vi.fn(),
    skipOptionalTaskQuestions: vi.fn(),
    reassessTask: vi.fn(),
    continueTask: vi.fn(),
  },
}));

vi.mock("../api/documents", () => ({
  documentsApi: {
    upload: vi.fn(),
    importUrl: vi.fn(),
  },
}));

vi.mock("../api/workflows", () => ({
  workflowsApi: {
    listAll: vi.fn().mockResolvedValue({ items: [] }),
    get: vi.fn(),
    events: vi.fn(),
    startGeneralTask: vi.fn(),
  },
}));

vi.mock("../features/workflows/use-workflow-events", () => ({
  useWorkflowEvents: vi.fn(() => ({
    connectionState: "connected",
    connectionError: null,
  })),
}));

const task: GeneralTask = {
  id: "task-1",
  prompt: "Prepare a career development plan.",
  status: "READY",
  created_at: "2026-12-01T00:00:00Z",
  document_ids: [],
  result: null,
  intent: {
    task_type: "PLANNING",
    complexity: "MODERATE",
    domains: ["CAREER"],
    title: "Prepare a career plan",
    goal: "Prepare a practical plan from the information provided.",
    entities: [],
    required_capabilities: ["local_llm_reasoning"],
    constraints: [],
    alternatives: [],
    attachment_need: "NONE",
    missing_information: ["your target role"],
    output_type: "Plan",
  },
  conversation: {
    revision: 1,
    messages: [
      {
        id: "message-1",
        role: "USER",
        kind: "PROMPT",
        content: "Prepare a career development plan.",
        created_at: "2026-12-01T00:00:00Z",
      },
    ],
    questions: [
      {
        id: "question-1",
        context_key: "target-role",
        information_gap: "your target role",
        question_text: "Could you clarify your target role?",
        required: false,
        answer_kind: "TEXT",
        status: "PENDING",
        answer: null,
      },
    ],
    previous_results: [],
  },
};

const supportingDocument: KnowledgeDocument = {
  id: "document-2",
  original_filename: "supporting-notes.txt",
  file_extension: ".txt",
  mime_type: "text/plain",
  file_size_bytes: 10,
  sha256: "b".repeat(64),
  category: "DOCUMENT",
  processing_status: "READY",
  processing_error: null,
  processing_metadata: {},
  vector_index_status: "NOT_CONFIGURED",
  processing_attempts: 1,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  processed_at: "2026-12-01T00:00:00Z",
};

function renderWorkspace(initialEntry = "/tasks/task-1") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/tasks/new" element={<TaskWorkspacePage />} />
          <Route
            path="/tasks/:taskId/workflow/:runId"
            element={<TaskWorkspacePage />}
          />
          <Route path="/tasks/:taskId" element={<TaskWorkspacePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("TaskWorkspacePage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    vi.mocked(intelligenceApi.getTask).mockResolvedValue(task);
    vi.mocked(intelligenceApi.answerTaskQuestion).mockResolvedValue(task);
  });

  it("consumes a landing-page example draft in the new conversation composer", () => {
    const example = "Explain a machine-learning concept.";
    window.sessionStorage.setItem("decisionmind-task-draft", example);
    renderWorkspace("/tasks/new");

    expect(screen.getByRole("textbox", { name: "Describe your task" })).toHaveValue(
      example,
    );
    expect(window.sessionStorage.getItem("decisionmind-task-draft")).toBeNull();
  });

  it("shows a task load error without requesting its workflow", async () => {
    vi.mocked(intelligenceApi.getTask).mockRejectedValue(
      new Error("Task not found"),
    );
    renderWorkspace("/tasks/task-1/workflow/run-1");

    expect(await screen.findByRole("alert")).toHaveTextContent("Task not found");
    expect(workflowsApi.get).not.toHaveBeenCalled();
    expect(workflowsApi.events).not.toHaveBeenCalled();
  });

  it("reloads saved conversation data and submits a clarification", async () => {
    const taskWithExistingDataset: GeneralTask = {
      ...task,
      document_ids: ["dataset-1"],
      intent: { ...task.intent, attachment_need: "REQUIRED" },
    };
    vi.mocked(intelligenceApi.getTask).mockResolvedValue(taskWithExistingDataset);
    vi.mocked(documentsApi.upload).mockResolvedValue(supportingDocument);
    vi.mocked(intelligenceApi.attachTaskDocuments).mockResolvedValue({
      ...taskWithExistingDataset,
      document_ids: ["dataset-1", "document-2"],
    });
    renderWorkspace();

    expect(await screen.findByText("Prepare a career development plan.")).toBeInTheDocument();
    expect(screen.getByText("Could you clarify your target role?")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Choose attachments"), {
      target: {
        files: [
          new File(["notes"], "supporting-notes.txt", { type: "text/plain" }),
        ],
      },
    });
    fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), {
      target: { value: "AI engineer" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send answer" }));

    await waitFor(() => {
      expect(intelligenceApi.attachTaskDocuments).toHaveBeenCalledWith(
        "task-1",
        ["dataset-1", "document-2"],
      );
      expect(intelligenceApi.answerTaskQuestion).toHaveBeenCalledWith(
        "task-1",
        "question-1",
        1,
        "AI engineer",
      );
    });
  });

  it("shows one pending clarification at a time and advances after an answer", async () => {
    const secondQuestion = {
      id: "question-2",
      context_key: "study-time",
      information_gap: "available weekly study time",
      question_text: "How many hours per week can you study?",
      required: false,
      answer_kind: "TEXT" as const,
      status: "PENDING" as const,
      answer: null,
    };
    const taskWithTwoQuestions: GeneralTask = {
      ...task,
      conversation: {
        ...task.conversation,
        messages: [
          ...task.conversation.messages,
          {
            id: "question-message-1",
            role: "ASSISTANT",
            kind: "CLARIFICATION",
            content: task.conversation.questions[0].question_text,
            question_id: "question-1",
            created_at: "2026-12-01T00:01:00Z",
          },
          {
            id: "question-message-2",
            role: "ASSISTANT",
            kind: "CLARIFICATION",
            content: secondQuestion.question_text,
            question_id: secondQuestion.id,
            created_at: "2026-12-01T00:02:00Z",
          },
        ],
        questions: [...task.conversation.questions, secondQuestion],
      },
    };
    const taskAfterFirstAnswer: GeneralTask = {
      ...taskWithTwoQuestions,
      status: "READY",
      conversation: {
        ...taskWithTwoQuestions.conversation,
        revision: 2,
        questions: [
          {
            ...taskWithTwoQuestions.conversation.questions[0],
            status: "ANSWERED",
            answer: "Python",
          },
          secondQuestion,
        ],
      },
    };
    vi.mocked(intelligenceApi.getTask)
      .mockResolvedValueOnce(taskWithTwoQuestions)
      .mockResolvedValue(taskAfterFirstAnswer);
    vi.mocked(intelligenceApi.answerTaskQuestion).mockResolvedValue(
      taskAfterFirstAnswer,
    );
    renderWorkspace();

    expect(await screen.findByText("Could you clarify your target role?")).toBeInTheDocument();
    expect(screen.queryByText(secondQuestion.question_text)).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), {
      target: { value: "Python" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send answer" }));

    expect(
      await screen.findByText(secondQuestion.question_text),
    ).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Your answer" })).toBeInTheDocument();
  });

  it("navigates previous questions while preserving saved answers and skipped state", async () => {
    const user = userEvent.setup();
    const savedQuestion = {
      id: "question-saved",
      context_key: "target-role",
      information_gap: "your target role",
      question_text: "What role are you targeting?",
      required: false,
      answer_kind: "TEXT" as const,
      status: "ANSWERED" as const,
      answer: "AI engineer",
    };
    const skippedQuestion = {
      id: "question-skipped",
      context_key: "study-location",
      information_gap: "your study location",
      question_text: "Where will you study?",
      required: false,
      answer_kind: "TEXT" as const,
      status: "SKIPPED" as const,
      answer: null,
    };
    const pendingQuestion = {
      id: "question-pending",
      context_key: "study-time",
      information_gap: "available weekly study time",
      question_text: "How many hours per week can you study?",
      required: false,
      answer_kind: "TEXT" as const,
      status: "PENDING" as const,
      answer: null,
    };
    const questions = [savedQuestion, skippedQuestion, pendingQuestion];
    const taskWithQuestions: GeneralTask = {
      ...task,
      conversation: {
        ...task.conversation,
        revision: 4,
        messages: [
          ...task.conversation.messages,
          ...questions.map((question) => ({
            id: `message-${question.id}`,
            role: "ASSISTANT" as const,
            kind: "CLARIFICATION" as const,
            content: question.question_text,
            question_id: question.id,
            created_at: "2026-12-01T00:01:00Z",
          })),
          {
            id: "answer-saved",
            role: "USER" as const,
            kind: "CLARIFICATION" as const,
            content: "AI engineer",
            question_id: savedQuestion.id,
            created_at: "2026-12-01T00:02:00Z",
          },
        ],
        questions,
      },
    };
    const updatedTask: GeneralTask = {
      ...taskWithQuestions,
      conversation: {
        ...taskWithQuestions.conversation,
        revision: 5,
        questions: [
          { ...savedQuestion, answer: "Software engineer" },
          skippedQuestion,
          pendingQuestion,
        ],
      },
    };
    vi.mocked(intelligenceApi.getTask)
      .mockResolvedValueOnce(taskWithQuestions)
      .mockResolvedValue(updatedTask);
    vi.mocked(intelligenceApi.answerTaskQuestion).mockResolvedValue(updatedTask);
    renderWorkspace();

    expect(await screen.findByText(pendingQuestion.question_text)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), {
      target: { value: "12 hours per week" },
    });
    const previousQuestion = screen.getByRole("button", {
      name: "Previous question",
    });
    previousQuestion.focus();
    await user.keyboard("{Enter}");

    expect(await screen.findByText(skippedQuestion.question_text)).toBeInTheDocument();
    expect(
      screen.getByText(/This question was skipped/),
    ).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveValue("");
    fireEvent.click(screen.getByRole("button", { name: "Next question" }));
    expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveValue(
      "12 hours per week",
    );
    fireEvent.click(screen.getByRole("button", { name: "Previous question" }));
    fireEvent.click(screen.getByRole("button", { name: "Previous question" }));

    expect(await screen.findByText(savedQuestion.question_text)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveValue(
      "AI engineer",
    );
    fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), {
      target: { value: "Software engineer" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(intelligenceApi.answerTaskQuestion).toHaveBeenCalledWith(
        "task-1",
        savedQuestion.id,
        4,
        "Software engineer",
      );
    });
    expect(await screen.findByText(pendingQuestion.question_text)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Previous question" }));
    expect(await screen.findByText(skippedQuestion.question_text)).toBeInTheDocument();
    expect(screen.getByText(/This question was skipped/)).toBeInTheDocument();
  });

  it("prevents duplicate clarification submissions while a request is pending", async () => {
    let resolveAnswer: ((value: GeneralTask) => void) | undefined;
    vi.mocked(intelligenceApi.answerTaskQuestion).mockReturnValue(
      new Promise<GeneralTask>((resolve) => {
        resolveAnswer = resolve;
      }),
    );
    renderWorkspace();

    await screen.findByText("Could you clarify your target role?");
    fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), {
      target: { value: "AI engineer" },
    });
    const sendButton = screen.getByRole("button", { name: "Send answer" });
    fireEvent.click(sendButton);
    await waitFor(() => expect(sendButton).toBeDisabled());
    fireEvent.click(sendButton);

    expect(intelligenceApi.answerTaskQuestion).toHaveBeenCalledTimes(1);
    resolveAnswer?.(task);
  });

  it("shows explicit missing-information limits before starting analysis", async () => {
    vi.mocked(intelligenceApi.getTask).mockResolvedValue({
      ...task,
      intent: {
        ...task.intent,
        information_states: [
          {
            topic: "budget",
            status: "CANNOT_PROVIDE",
            necessity: "OPTIONAL",
            detail: "No budget is available.",
          },
        ],
      },
      conversation: { ...task.conversation, questions: [] },
    });
    renderWorkspace();

    expect(await screen.findByRole("region", { name: "Known information limits" }))
      .toHaveTextContent("budget");
    expect(screen.getByText(/conclusions that depend on them will be qualified/))
      .toBeInTheDocument();
  });

  it("continues a task without discarding its previous result", async () => {
    const completedTask: GeneralTask = {
      ...task,
      status: "COMPLETED",
      result: {
        answer: "A practical career preparation plan is ready.",
        sections: [
          { title: "Preparation focus", content: "Build relevant project experience." },
        ],
        findings: [
          { role: "Career planner", output: { next_step: "Build a portfolio" } },
        ],
        citations: [
          {
            claim: "Build relevant project experience.",
            reference: "url:https://example.org/career",
          },
          {
            claim: "Look for a mentor.",
            reference: "url:https://example.org/career",
          },
        ],
        claim_evidence: [
          {
            claim: "Build relevant project experience.",
            verification_status: "SINGLE_SOURCE",
          },
          {
            claim: "Look for a mentor.",
            verification_status: "SINGLE_SOURCE",
          },
        ],
        sources: [
          {
            reference: "url:https://example.org/career",
            title: "Career guidance",
            publisher: "Example",
            url: "https://example.org/career",
            excerpt: "Build relevant project experience.",
            location: { page: 1 },
          },
          {
            reference: "url:https://example.org/career",
            title: "Mentorship guide",
            publisher: "Example",
            url: "https://example.org/career",
            excerpt: "Look for a mentor.",
            location: { page: 2 },
          },
        ],
      },
      conversation: {
        ...task.conversation,
        questions: [
          {
            ...task.conversation.questions[0],
            status: "ANSWERED",
            answer: "AI engineer",
          },
        ],
      },
    };
    const continuedTask: GeneralTask = {
      ...completedTask,
      status: "READY",
      result: null,
      conversation: {
        ...completedTask.conversation,
        revision: 2,
        messages: [
          ...completedTask.conversation.messages,
          {
            id: "message-2",
            role: "USER",
            kind: "FOLLOW_UP",
            content: "Also add a weekly schedule.",
            created_at: "2026-12-01T00:01:00Z",
          },
        ],
        previous_results: [
          {
            id: "result-1",
            title: "Prepare a career plan",
            task_type: "PLANNING",
            result: completedTask.result!,
            created_at: "2026-12-01T00:00:00Z",
          },
        ],
      },
    };
    vi.mocked(intelligenceApi.getTask)
      .mockResolvedValueOnce(completedTask)
      .mockResolvedValue(continuedTask);
    vi.mocked(intelligenceApi.continueTask).mockResolvedValue(continuedTask);
    renderWorkspace();

    expect(await screen.findByText("Prepare a practical plan from the information provided.")).toBeInTheDocument();
    expect(
      screen.getByText("A practical career preparation plan is ready."),
    ).toBeInTheDocument();
    expect(screen.getByText("Executive Summary")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Key Findings" })).toBeInTheDocument();
    expect(
      screen.getAllByText("Build relevant project experience."),
    ).toHaveLength(3);
    expect(
      screen.getByRole("heading", { name: "Claims with source references" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Career guidance" }),
    ).toHaveAttribute("href", "https://example.org/career");
    expect(
      screen.getByRole("link", { name: "Mentorship guide" }),
    ).toHaveAttribute("href", "https://example.org/career");
    expect(screen.getAllByText("Claim assessment: SINGLE SOURCE")).toHaveLength(2);
    expect(screen.getByText("Page: 2")).toBeInTheDocument();
    expect(screen.getByText(/citation alone does not establish support/i)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Follow-up message" }), {
      target: { value: "Also add a weekly schedule." },
    });

    fireEvent.click(screen.getByRole("button", { name: "Send follow-up" }));

    await waitFor(() => {
      expect(intelligenceApi.continueTask).toHaveBeenCalledWith(
        "task-1",
        1,
        "Also add a weekly schedule.",
      );
    });
    expect(
      await screen.findByRole("heading", {
        name: "Earlier result · Prepare a career plan",
      }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByText("Agent Intelligence"));
    expect(screen.getByText(/How DecisionMind reached this answer/)).toBeInTheDocument();
    expect(screen.getByText("Build a portfolio")).toBeInTheDocument();
  });

  it("still requires a dataset for a pending required-file question", async () => {
    const datasetTask: GeneralTask = {
      ...task,
      intent: { ...task.intent, attachment_need: "REQUIRED" },
      conversation: {
        ...task.conversation,
        questions: [
          {
            ...task.conversation.questions[0],
            required: true,
            answer_kind: "FILE",
          },
        ],
      },
    };
    vi.mocked(intelligenceApi.getTask).mockResolvedValue(datasetTask);
    vi.mocked(documentsApi.upload).mockResolvedValue(supportingDocument);
    renderWorkspace();

    fireEvent.change(
      await screen.findByLabelText("Choose attachments"),
      {
        target: {
          files: [
            new File(["notes"], "supporting-notes.txt", {
              type: "text/plain",
            }),
          ],
        },
      },
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Upload required file" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This task needs a CSV or XLSX dataset to proceed.",
    );
    expect(intelligenceApi.attachTaskDocuments).not.toHaveBeenCalled();
  });

  it("shows persisted agent work and evidence verification in the result view", async () => {
    const reference = "url:https://multco.us/health/food-carts";
    const pdfReference = "document:coffee-cart-evidence";
    const completedTask: GeneralTask = {
      ...task,
      status: "COMPLETED",
      result: {
        answer: "The county page confirms a food-cart licensing process.",
        sections: [
          {
            title: "Permit evidence",
            content: "The county identifies licensing steps for food carts.",
          },
        ],
        next_steps: ["Confirm current fees with the county before budgeting."],
        citations: [
          {
            claim: "The county has a food-cart licensing process.",
            reference,
          },
          {
            claim: "Coffee cart annual license fee: $750.",
            reference: pdfReference,
          },
        ],
        claim_evidence: [
          {
            claim: "Coffee cart annual license fee: $750.",
            claim_type: "FACTUAL",
            verification_status: "SINGLE_SOURCE",
            supporting_sources: [
              {
                source_id: pdfReference,
                title: "coffee-cart-evidence.pdf",
                source_type: "pdf_page",
                location: { source: "pdf_page", page: 2 },
                passage:
                  "Coffee cart annual license fee: $750. This fee applies to the mobile cart permit only.",
              },
            ],
          },
        ],
        sources: [
          {
            reference,
            title: "County food cart licensing",
            publisher: "Multnomah County",
            url: "https://multco.us/health/food-carts",
            excerpt: "Food cart licensing steps and fees.",
          },
          {
            reference: pdfReference,
            title: "coffee-cart-evidence.pdf",
            source_type: "pdf_page",
            location: { source: "pdf_page", page: 2 },
            excerpt:
              "Coffee cart annual license fee: $750. This fee applies to the mobile cart permit only.",
          },
          {
            reference: pdfReference,
            title: "coffee-cart-evidence.pdf",
            source_type: "pdf_page",
            location: { source: "pdf_page", page: 1 },
            excerpt: "An unrelated page-one detail.",
          },
        ],
      },
    };
    const makeAgent = (
      agentId: string,
      role: string,
      capability: string,
      output: Record<string, unknown> | null,
      evidenceReferences: string[] = [],
    ): Workflow["tasks"][number] => ({
      id: `${agentId}-task`,
      agent_id: agentId,
      display_name: role,
      professional_role: role,
      description: `${role} description.`,
      responsibility: `Assess ${role.toLowerCase()} evidence.`,
      objective: `Provide a bounded ${role.toLowerCase()} finding.`,
      task_scope: ["Use the current Portland food-cart task only."],
      required_capabilities: [capability],
      status: "COMPLETED",
      attempt_count: 1,
      retry_count: 0,
      retryable: false,
      dependencies: [],
      output,
      evidence_references: evidenceReferences,
      error_code: null,
      error_message: null,
      started_at: "2026-12-01T00:01:00Z",
      completed_at: "2026-12-01T00:02:00Z",
    });
    const workflow: Workflow = {
      id: "run-result",
      decision_id: null,
      general_task_id: "task-1",
      status: "COMPLETED",
      created_at: "2026-12-01T00:00:00Z",
      started_at: "2026-12-01T00:00:01Z",
      completed_at: "2026-12-01T00:02:00Z",
      max_retries: 1,
      max_concurrency: 2,
      tasks: [
        makeAgent("county-researcher", "County Research Specialist", "evidence_retrieval", {
          findings: "Retrieved the county's food-cart licensing page.",
        }, [reference]),
        makeAgent("independent-verifier", "Evidence Verifier", "verification", {
          verification: JSON.stringify({
            evidence_status: "SUPPORTED",
            evidence_references_checked: 1,
            evidence_references: [reference],
            claim_assessment: [
              {
                claim: "Objective coverage",
                status: "SUPPORTED",
                source_references: [reference],
              },
            ],
          }),
        }, [reference]),
        makeAgent("result-synthesizer", "Result Synthesizer", "local_llm_reasoning", null),
      ],
    };
    vi.mocked(intelligenceApi.getTask).mockResolvedValue(completedTask);
    vi.mocked(workflowsApi.get).mockResolvedValue(workflow);
    vi.mocked(workflowsApi.events).mockResolvedValue([]);

    renderWorkspace("/tasks/task-1/workflow/run-result");

    expect(await screen.findByText("Executive Summary")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Key Findings" })).toBeInTheDocument();
    expect(screen.getByText("Recommended Next Steps")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Evidence Explorer" })).toBeInTheDocument();
    expect(screen.getByText(/Page: 2/)).toBeInTheDocument();
    expect(
      screen.getByText(/Coffee cart annual license fee: \$750\. This fee applies/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Source type: Pdf Page"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "County food cart licensing" })).toHaveAttribute(
      "href",
      "https://multco.us/health/food-carts",
    );
    expect(screen.getByText(/Status:/).parentElement).toHaveTextContent("SUPPORTED");
    expect(screen.getByText("1 evidence reference checked")).toBeInTheDocument();
    expect(screen.getByText("Assessment: SUPPORTED")).toBeInTheDocument();
    expect(screen.getByText("Verifier source check: included in evidence checks")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Agent Intelligence"));
    expect(screen.getByText("Assess county research specialist evidence.")).toBeInTheDocument();
    expect(screen.getAllByText("Use the current Portland food-cart task only.")).toHaveLength(2);
    expect(screen.getByText("Retrieved the county's food-cart licensing page.")).toBeInTheDocument();
    expect(screen.getByText("Assess evidence verifier evidence.")).toBeInTheDocument();
    expect(screen.queryByText("Result Synthesizer")).not.toBeInTheDocument();
  });

  it("imports a public URL and attaches its document to a new task", async () => {
    vi.mocked(documentsApi.importUrl).mockResolvedValue(supportingDocument);
    vi.mocked(intelligenceApi.indexDocument).mockResolvedValue({
      status: "INDEXED",
      indexed_chunks: 2,
    });
    vi.mocked(intelligenceApi.createTask).mockResolvedValue(task);
    renderWorkspace("/tasks/new");

    fireEvent.change(screen.getByLabelText("Describe your task"), {
      target: { value: "Summarize this public career guidance." },
    });
    fireEvent.change(screen.getByLabelText("Public source URL"), {
      target: { value: "https://example.org/career" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add URL" }));
    fireEvent.click(screen.getByRole("button", { name: "Start conversation" }));

    await waitFor(() => {
      expect(documentsApi.importUrl).toHaveBeenCalledWith(
        "https://example.org/career",
      );
      expect(intelligenceApi.indexDocument).toHaveBeenCalledWith("document-2");
      expect(intelligenceApi.createTask).toHaveBeenCalledWith(
        "Summarize this public career guidance.",
        undefined,
        ["document-2"],
      );
    });
  });

  it("shows assigned specialists and actual running events in the processing centre", async () => {
    const makeAgent = (
      agentId: string,
      role: string,
      status: "PENDING" | "RUNNING",
      capabilities: string[],
      dependencies: string[] = [],
    ) => ({
      id: `${agentId}-task`,
      agent_id: agentId,
      display_name: role,
      professional_role: role,
      description: role,
      responsibility: `Handle ${role.toLowerCase()}.`,
      objective: `Provide a bounded ${role.toLowerCase()} finding.`,
      task_scope: ["Use only supplied task inputs."],
      required_capabilities: capabilities,
      status,
      attempt_count: status === "RUNNING" ? 1 : 0,
      retry_count: 0,
      retryable: false,
      dependencies,
      output: null,
      evidence_references: [],
      error_code: null,
      error_message: null,
      started_at: status === "RUNNING" ? "2026-12-01T00:01:00Z" : null,
      completed_at: null,
    });
    const workflow: Workflow = {
      id: "run-1",
      decision_id: null,
      general_task_id: "task-1",
      status: "RUNNING",
      created_at: "2026-12-01T00:00:00Z",
      started_at: "2026-12-01T00:00:01Z",
      completed_at: null,
      max_retries: 1,
      max_concurrency: 2,
      tasks: [
        makeAgent("researcher", "Research Specialist", "RUNNING", [
          "evidence_retrieval",
        ]),
        makeAgent("analyst", "Market Analyst", "RUNNING", [
          "alternative_comparison",
        ]),
        makeAgent(
          "result-synthesizer",
          "Result Synthesizer",
          "PENDING",
          ["local_llm_reasoning"],
          ["researcher", "analyst"],
        ),
      ],
    };
    const events = [
      {
        id: "event-run-started",
        workflow_task_id: null,
        event_type: "run.started",
        payload: {},
        created_at: "2026-12-01T00:00:01Z",
      },
      {
        id: "event-research-started",
        workflow_task_id: "researcher-task",
        event_type: "task.started",
        payload: { agent_id: "researcher", attempt: 1 },
        created_at: "2026-12-01T00:01:00Z",
      },
      {
        id: "event-analysis-started",
        workflow_task_id: "analyst-task",
        event_type: "task.started",
        payload: { agent_id: "analyst", attempt: 1 },
        created_at: "2026-12-01T00:01:01Z",
      },
    ];
    vi.mocked(intelligenceApi.getTask).mockResolvedValue({
      ...task,
      status: "RUNNING",
    });
    vi.mocked(workflowsApi.get).mockResolvedValue(workflow);
    vi.mocked(workflowsApi.events).mockResolvedValue(events);
    renderWorkspace("/tasks/task-1/workflow/run-1");

    expect(await screen.findByRole("region", { name: "Task processing" })).toBeInTheDocument();
    expect(
      await screen.findAllByText("Research Specialist", { selector: "p" }),
    ).toHaveLength(2);
    expect(screen.getByText("Provide a bounded research specialist finding.")).toBeInTheDocument();
    expect(screen.getByText("2 are executing in parallel")).toBeInTheDocument();
    expect(screen.getAllByText("Research").length).toBeGreaterThan(1);
    expect(screen.getByText("Final synthesis")).toBeInTheDocument();
    expect(
      screen.getAllByText(/A specialist began its assigned work/),
    ).toHaveLength(3);
    expect(screen.queryByText("Result Synthesizer", { selector: "p" })).not.toBeInTheDocument();
  });

  it("labels the single direct-answer event without presenting it as specialist work", async () => {
    const directAnswerWorkflow: Workflow = {
      id: "run-direct-answer",
      decision_id: null,
      general_task_id: "task-1",
      status: "RUNNING",
      created_at: "2026-12-01T00:00:00Z",
      started_at: "2026-12-01T00:00:01Z",
      completed_at: null,
      max_retries: 1,
      max_concurrency: 1,
      tasks: [
        {
          id: "direct-answer-task",
          agent_id: "result-synthesizer",
          display_name: "Direct Answer",
          professional_role: "Knowledge Assistant",
          description: "A direct answer.",
          responsibility: "Answer the factual question.",
          objective: "Provide a concise factual answer.",
          task_scope: ["Use general knowledge for stable facts."],
          required_capabilities: ["local_llm_reasoning"],
          status: "RUNNING",
          attempt_count: 1,
          retry_count: 0,
          retryable: false,
          dependencies: [],
          output: null,
          evidence_references: [],
          error_code: null,
          error_message: null,
          started_at: "2026-12-01T00:01:00Z",
          completed_at: null,
        },
      ],
    };
    vi.mocked(intelligenceApi.getTask).mockResolvedValue({
      ...task,
      status: "RUNNING",
    });
    vi.mocked(workflowsApi.get).mockResolvedValue(directAnswerWorkflow);
    vi.mocked(workflowsApi.events).mockResolvedValue([
      {
        id: "direct-answer-started",
        workflow_task_id: "direct-answer-task",
        event_type: "task.started",
        payload: { agent_id: "result-synthesizer", attempt: 1 },
        created_at: "2026-12-01T00:01:00Z",
      },
    ]);

    renderWorkspace("/tasks/task-1/workflow/run-direct-answer");

    expect(
      await screen.findAllByText(/Direct answer started · Knowledge Assistant/),
    ).toHaveLength(2);
    expect(screen.getByText("1 workflow assignment was saved by the backend.")).toBeInTheDocument();
    expect(
      screen.queryByText(/A specialist began its assigned work/),
    ).not.toBeInTheDocument();
    expect(screen.getByText("This is a single-step response. No specialist agents were assigned.")).toBeInTheDocument();
  });

  it("waits for confirmation before planning after a clarification is resolved", async () => {
    const answeredQuestionTask: GeneralTask = {
      ...task,
      conversation: {
        ...task.conversation,
        questions: [
          {
            ...task.conversation.questions[0],
            status: "ANSWERED",
            answer: "AI engineer",
          },
        ],
      },
    };
    vi.mocked(intelligenceApi.getTask).mockResolvedValue(answeredQuestionTask);
    vi.mocked(intelligenceApi.planTask).mockRejectedValue(
      new Error("Planning is unavailable."),
    );
    renderWorkspace();

    expect(await screen.findByRole("region", { name: "Task confirmation" })).toBeInTheDocument();
    expect(intelligenceApi.planTask).not.toHaveBeenCalled();

    fireEvent.click(
      screen.getByRole("button", { name: "Confirm and start analysis" }),
    );

    await waitFor(() => {
      expect(intelligenceApi.planTask).toHaveBeenCalledWith("task-1");
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Planning is unavailable.",
    );
  });
});
