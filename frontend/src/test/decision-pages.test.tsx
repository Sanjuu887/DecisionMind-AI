import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { decisionsApi, type Decision } from "../api/decisions";
import { documentsApi } from "../api/documents";
import { DecisionEditorPage } from "../pages/decision-editor-page";
import { DecisionHistoryPage } from "../pages/decision-history-page";
import { OverviewPage } from "../pages/overview-page";

vi.mock("../api/decisions", () => ({
  decisionsApi: {
    list: vi.fn(),
    summary: vi.fn(),
    get: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    submit: vi.fn(),
    delete: vi.fn(),
  },
}));

vi.mock("../api/documents", () => ({
  documentsApi: {
    list: vi.fn(),
    upload: vi.fn(),
    processed: vi.fn(),
    retry: vi.fn(),
    delete: vi.fn(),
    download: vi.fn(),
    attachedToDecision: vi.fn(),
    attach: vi.fn(),
    detach: vi.fn(),
  },
}));

const draft: Decision = {
  id: "decision-1",
  title: "Choose a launch date",
  problem_statement: "When should the product launch?",
  desired_outcome: "A successful launch",
  context: "The team is ready.",
  alternatives: ["Next month", "Next quarter"],
  constraints: [],
  resources: [],
  assumptions: [],
  assumptions_acknowledged: false,
  known_evidence: [],
  domain_override: null,
  status: "DRAFT",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-02T00:00:00Z",
  submitted_at: null,
};

function renderWithRouter(
  initialEntry: string,
  pageElement: React.ReactNode,
  decisionElement: React.ReactNode = pageElement,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/decisions/new" element={pageElement} />
          <Route path="/decisions/history" element={pageElement} />
          <Route path="/decisions/:decisionId" element={decisionElement} />
          <Route
            path="/decisions/:decisionId/understanding"
            element={<p>Problem understanding loaded</p>}
          />
          <Route path="/overview" element={pageElement} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("decision pages", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(documentsApi.list).mockResolvedValue({ items: [] });
    vi.mocked(documentsApi.attachedToDecision).mockResolvedValue({ items: [] });
  });

  it("creates a natural-language decision and opens understanding", async () => {
    vi.mocked(decisionsApi.create).mockResolvedValue(draft);

    renderWithRouter(
      "/decisions/new",
      <DecisionEditorPage />,
      <p>Decision detail loaded</p>,
    );

    fireEvent.change(screen.getByLabelText("Describe your problem"), {
      target: { value: draft.problem_statement },
    });
    fireEvent.click(screen.getByRole("button", { name: "Understand this problem" }));

    await waitFor(() => {
      expect(decisionsApi.create).toHaveBeenCalledWith(
        expect.objectContaining({
          problem_statement: draft.problem_statement,
        }),
      );
    });
    await waitFor(() => {
      expect(screen.getByText("Problem understanding loaded")).toBeInTheDocument();
    });
  });

  it("renders submitted decisions as read-only", async () => {
    vi.mocked(decisionsApi.get).mockResolvedValue({
      ...draft,
      status: "SUBMITTED",
      submitted_at: "2026-01-03T00:00:00Z",
    });

    renderWithRouter(
      "/decisions/decision-1",
      <DecisionEditorPage />,
    );

    expect(await screen.findByText("Choose a launch date")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save draft" })).not.toBeInTheDocument();
    expect(screen.getByText("Submitted decision")).toBeInTheDocument();
  });

  it("resumes a draft from history and saves edits", async () => {
    vi.mocked(decisionsApi.list).mockResolvedValue({
      items: [draft],
      total: 1,
      page: 1,
      page_size: 10,
      pages: 1,
    });
    vi.mocked(decisionsApi.get).mockResolvedValue(draft);
    vi.mocked(decisionsApi.update).mockResolvedValue({
      ...draft,
      title: "Updated launch decision",
    });

    renderWithRouter(
      "/decisions/history",
      <DecisionHistoryPage />,
      <DecisionEditorPage />,
    );

    fireEvent.click(await screen.findByRole("link", { name: /Choose a launch date/ }));
    const title = await screen.findByLabelText("Decision title");
    fireEvent.change(title, { target: { value: "Updated launch decision" } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));

    await waitFor(() => {
      expect(decisionsApi.update).toHaveBeenCalledWith(
        draft.id,
        expect.objectContaining({ title: "Updated launch decision" }),
      );
    });
  });

  it("loads real summary and recent decision data on the dashboard", async () => {
    vi.mocked(decisionsApi.summary).mockResolvedValue({
      total: 3,
      drafts: 2,
      submitted: 1,
      recent_decisions: [draft],
    });

    renderWithRouter(
      "/overview",
      <OverviewPage />,
    );

    expect(await screen.findByText("Choose a launch date")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("1")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create a decision" })).toHaveAttribute(
      "href",
      "/decisions/new",
    );
  });

  it("shows filtered decision history records", async () => {
    vi.mocked(decisionsApi.list).mockResolvedValue({
      items: [draft],
      total: 1,
      page: 1,
      page_size: 10,
      pages: 1,
    });

    renderWithRouter(
      "/decisions/history",
      <DecisionHistoryPage />,
    );

    expect(await screen.findByRole("link", { name: /Choose a launch date/ })).toBeInTheDocument();
    expect(decisionsApi.list).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, page_size: 10 }),
    );
  });
});
