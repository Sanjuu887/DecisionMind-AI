import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  understandingApi,
  type Provenance,
  type Understanding,
} from "../api/understanding";
import { UnderstandingPage } from "../pages/understanding-page";

vi.mock("../api/understanding", () => ({
  understandingApi: {
    start: vi.fn(),
    get: vi.fn(),
    gaps: vi.fn(),
    questions: vi.fn(),
    readiness: vi.fn(),
    updateContext: vi.fn(),
    reassess: vi.fn(),
    answer: vi.fn(),
    skip: vi.fn(),
    confirm: vi.fn(),
  },
}));

function field(
  value: string | string[] | null,
  provenance: Provenance = "USER_PROVIDED",
) {
  return { value, provenance, source_detail: "Test source" };
}

const understanding: Understanding = {
  decision_id: "decision-1",
  version: 2,
  fields: {
    original_problem: field("Students are struggling in mathematics."),
    actual_decision: field("Choose an intervention.", "DERIVED"),
    objective: field("Improve learning outcomes."),
    detected_domain: field("EDUCATION", "SYSTEM_DETECTED"),
    domain_override: field(null),
    relevant_context: field("Two classes need support."),
    constraints: field([]),
    available_resources: field([]),
    available_alternatives: field(["Tutoring", "Practice"]),
    assumptions: field([]),
    known_evidence: field([]),
    missing_information: field([]),
    ambiguous_information: field([]),
    contradictory_information: field([]),
  },
  gaps: [
    {
      id: "gap-1",
      gap_key: "missing_resources",
      category: "RESOURCES",
      severity: "MEDIUM",
      description: "No resources recorded.",
      why_it_matters: "Resources affect feasibility.",
      blocks_readiness: false,
      recommended_resolution: "Add resources.",
      status: "OPEN",
    },
  ],
  questions: [
    {
      id: "question-1",
      gap_id: "gap-1",
      question_key: "missing_resources",
      question_text: "What resources are available?",
      purpose: "Check feasibility.",
      priority: "MEDIUM",
      expected_response_type: "LONG_TEXT",
      required: false,
      available_options: [],
      status: "PENDING",
      answer: null,
    },
  ],
  attachment_guidance: [],
  readiness_status: "READY_FOR_REVIEW",
  readiness_explanation: "Review and confirm the context.",
  confirmed_at: null,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
};

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/decisions/decision-1/understanding"]}>
        <Routes>
          <Route
            path="/decisions/:decisionId/understanding"
            element={<UnderstandingPage />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("understanding page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(understandingApi.start).mockResolvedValue(understanding);
  });

  it("displays provenance and submits a typed follow-up answer", async () => {
    vi.mocked(understandingApi.answer).mockResolvedValue({
      ...understanding,
      version: 3,
      questions: [
        { ...understanding.questions[0], status: "ANSWERED", answer: "Two tutors" },
      ],
    });

    renderPage();

    expect(await screen.findByText("Students are struggling in mathematics.")).toBeInTheDocument();
    expect(screen.getByText(/system detected/)).toBeInTheDocument();
    const problem = screen.getByLabelText("Original problem");
    fireEvent.change(problem, { target: { value: "An unsaved correction." } });
    fireEvent.change(
      screen.getByRole("textbox", { name: /Answer: What resources are available/ }),
      { target: { value: "Two tutors" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Save answer" }));

    await waitFor(() => {
      expect(understandingApi.answer).toHaveBeenCalledWith(
        "decision-1",
        "question-1",
        2,
        "Two tutors",
      );
    });
    expect(problem).toHaveValue("An unsaved correction.");
  });

  it("explains essential and optional file requests without blocking continuation", async () => {
    vi.mocked(understandingApi.start).mockResolvedValue({
      ...understanding,
      attachment_guidance: [
        {
          kind: "DOCUMENT",
          necessity: "ESSENTIAL",
          reason: "The requested review depends on the contract's actual terms.",
        },
        {
          kind: "DATASET",
          necessity: "OPTIONAL",
          reason: "Historical prices could improve the comparison.",
        },
      ],
    });

    renderPage();

    expect(await screen.findByText("Files that may help")).toBeInTheDocument();
    expect(screen.getByText("Document · Needed")).toBeInTheDocument();
    expect(screen.getByText("Dataset · Optional")).toBeInTheDocument();
    expect(
      screen.getByText(/you can continue, but the result may be partial/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Manage files for this decision" }),
    ).toHaveAttribute("href", "/decisions/decision-1");
  });

  it("offers a direct workflow path after understanding is confirmed", async () => {
    vi.mocked(understandingApi.start).mockResolvedValue({
      ...understanding,
      readiness_status: "CONFIRMED",
      confirmed_at: "2026-12-03T00:00:00Z",
    });

    renderPage();

    expect(
      await screen.findByRole("link", { name: "Continue to analysis" }),
    ).toHaveAttribute("href", "/decisions/decision-1/workspace/workflow");
  });

  it("hydrates unaccepted semantic suggestions into the review form", async () => {
    vi.mocked(understandingApi.reassess).mockResolvedValue({
      ...understanding,
      version: 3,
      fields: {
        ...understanding.fields,
        objective: {
          ...field("Grow professionally while maintaining family income.", "SYSTEM_DETECTED"),
          source_detail: "Local model suggestion; review and save explicitly before using.",
        },
      },
    });

    renderPage();
    await screen.findByLabelText("Desired objective");
    fireEvent.click(screen.getByRole("button", { name: "Reassess" }));

    expect(
      await screen.findByText(/suggested values are not saved decision facts/i),
    ).toBeInTheDocument();
    expect(await screen.findByLabelText("Desired objective")).toHaveValue(
      "Grow professionally while maintaining family income.",
    );
  });

  it("saves corrected context with optimistic version and permits explicit confirmation", async () => {
    vi.mocked(understandingApi.updateContext).mockResolvedValue({
      ...understanding,
      version: 3,
    });
    vi.mocked(understandingApi.confirm).mockResolvedValue({
      ...understanding,
      version: 4,
      readiness_status: "CONFIRMED",
      confirmed_at: "2026-12-03T00:00:00Z",
    });

    renderPage();
    const problem = await screen.findByLabelText("Original problem");
    fireEvent.change(problem, { target: { value: "Students need targeted math support." } });
    fireEvent.click(screen.getByRole("button", { name: "Save corrections" }));

    await waitFor(() => {
      expect(understandingApi.updateContext).toHaveBeenCalledWith(
        "decision-1",
        expect.objectContaining({
          expected_version: 2,
          problem_statement: "Students need targeted math support.",
        }),
      );
    });
    fireEvent.click(await screen.findByRole("button", { name: "Confirm understanding" }));
    await waitFor(() => {
      expect(understandingApi.confirm).toHaveBeenCalledWith("decision-1", 3);
    });
  });

  it("does not allow confirmation while readiness is blocked", async () => {
    vi.mocked(understandingApi.start).mockResolvedValue({
      ...understanding,
      readiness_status: "BLOCKED",
      readiness_explanation: "A critical gap remains.",
    });

    renderPage();

    expect(
      await screen.findByRole("button", { name: "Confirm understanding" }),
    ).toBeDisabled();
    expect(understandingApi.confirm).not.toHaveBeenCalled();
  });
});
