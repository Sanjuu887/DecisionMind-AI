import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { decisionsApi, type Decision } from "../api/decisions";
import {
  setAccessToken,
} from "../api/client";
import {
  workflowsApi,
  type Workflow,
  type WorkflowEvent,
  type WorkflowTask,
} from "../api/workflows";
import { understandingApi, type Understanding } from "../api/understanding";
import { intelligenceApi } from "../api/intelligence";
import { resultsApi, type DecisionResult } from "../api/results";
import { DecisionWorkspacePage } from "../pages/decision-workspace-page";

vi.mock("@xyflow/react", () => ({
  ReactFlow: (props: {
    nodes: Array<{ id: string; data: { label: string } }>;
    edges: Array<{ source: string; target: string }>;
    onNodeClick: (event: unknown, node: { id: string }) => void;
  }) => (
    <div data-testid="mock-flow">
      {props.nodes.map((node) => (
        <button
          key={node.id}
          type="button"
          onClick={() => props.onNodeClick({}, node)}
        >
          {node.data.label}
        </button>
      ))}
      <span data-testid="edge-count">{props.edges.length}</span>
    </div>
  ),
  Background: () => null,
  Controls: () => null,
  Handle: () => null,
  Position: { Left: "left", Right: "right" },
}));

vi.mock("../api/decisions", () => ({
  decisionsApi: {
    list: vi.fn(),
    get: vi.fn(),
  },
}));

vi.mock("../api/understanding", () => ({
  understandingApi: {
    get: vi.fn(),
  },
}));

vi.mock("../api/intelligence", async () => {
  const actual = await vi.importActual<typeof import("../api/intelligence")>(
    "../api/intelligence",
  );
  return {
    ...actual,
    intelligenceApi: {
      ...actual.intelligenceApi,
      plan: vi.fn(),
    },
  };
});

vi.mock("../api/results", async () => {
  const actual = await vi.importActual<typeof import("../api/results")>(
    "../api/results",
  );
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      latest: vi.fn(),
      generate: vi.fn(),
      approve: vi.fn(),
    },
  };
});

vi.mock("../api/workflows", async () => {
  const actual = await vi.importActual<typeof import("../api/workflows")>(
    "../api/workflows",
  );
  return {
    ...actual,
    workflowsApi: {
      listForDecision: vi.fn(),
      get: vi.fn(),
      events: vi.fn(),
      validateTeam: vi.fn(),
      capabilities: vi.fn(),
      start: vi.fn(),
    },
  };
});

const decision: Decision = {
  id: "decision-1",
  title: "Choose an expansion plan",
  problem_statement: "Select an accessible and affordable expansion plan.",
  desired_outcome: "Improve access within the approved budget.",
  context: "Three options are being reviewed.",
  alternatives: ["North", "South"],
  constraints: [],
  resources: [],
  assumptions: [],
  assumptions_acknowledged: false,
  known_evidence: [],
  domain_override: null,
  status: "DRAFT",
  created_at: "2026-02-01T10:00:00Z",
  updated_at: "2026-02-01T10:00:00Z",
  submitted_at: null,
};

const emptyField: Understanding["fields"]["original_problem"] = {
  value: null,
  provenance: "USER_PROVIDED",
  source_detail: null,
};

const understanding: Understanding = {
  decision_id: decision.id,
  version: 2,
  fields: {
    original_problem: emptyField,
    actual_decision: emptyField,
    objective: emptyField,
    detected_domain: emptyField,
    domain_override: emptyField,
    relevant_context: emptyField,
    constraints: emptyField,
    available_resources: emptyField,
    available_alternatives: emptyField,
    assumptions: emptyField,
    known_evidence: emptyField,
    missing_information: emptyField,
    ambiguous_information: emptyField,
    contradictory_information: emptyField,
  },
  gaps: [],
  questions: [],
  attachment_guidance: [],
  readiness_status: "CONFIRMED",
  readiness_explanation: "Confirmed.",
  confirmed_at: "2026-02-01T10:01:00Z",
  created_at: "2026-02-01T10:00:00Z",
  updated_at: "2026-02-01T10:01:00Z",
};

function task(
  agentId: string,
  dependencies: string[] = [],
  status: WorkflowTask["status"] = "PENDING",
): WorkflowTask {
  return {
    id: `task-${agentId}`,
    agent_id: agentId,
    display_name: `${agentId} display`,
    professional_role: `${agentId} professional`,
    description: `Description for ${agentId}.`,
    responsibility: `Responsibility for ${agentId}.`,
    objective: `Objective for ${agentId}.`,
    task_scope: [`Assess ${agentId} from the confirmed decision context.`],
    required_capabilities: ["structured_output_contract"],
    status,
    attempt_count: status === "RUNNING" ? 1 : 0,
    retry_count: 0,
    retryable: false,
    dependencies,
    output:
      status === "COMPLETED" ? { finding: `Result for ${agentId}.` } : null,
    evidence_references: [],
    error_code: null,
    error_message: null,
    started_at: status === "PENDING" ? null : "2026-02-01T10:02:00Z",
    completed_at: status === "COMPLETED" ? "2026-02-01T10:03:00Z" : null,
  };
}

const workflow: Workflow = {
  id: "run-1",
  decision_id: decision.id,
  status: "RUNNING",
  created_at: "2026-02-01T10:02:00Z",
  started_at: "2026-02-01T10:02:01Z",
  completed_at: null,
  max_retries: 1,
  max_concurrency: 2,
  tasks: [
    task("budget-review", [], "COMPLETED"),
    task("demand-review", [], "COMPLETED"),
    task("risk-review", ["budget-review", "demand-review"], "COMPLETED"),
  ],
};

function workflowEvent(
  id: string,
  type: string,
  payload: Record<string, unknown> = {},
): WorkflowEvent {
  return {
    id,
    workflow_task_id: null,
    event_type: type,
    payload,
    created_at: "2026-02-01T10:02:00Z",
  };
}

let socketSnapshot = {
  type: "snapshot",
  workflow,
  events: [
    workflowEvent("event-created", "run.created", { task_count: 3 }),
    workflowEvent("event-started", "run.started"),
    workflowEvent("event-budget", "task.completed", {
      agent_id: "budget-review",
    }),
    workflowEvent("event-demand", "task.completed", {
      agent_id: "demand-review",
    }),
    workflowEvent("event-risk", "task.started", {
      agent_id: "risk-review",
      attempt: 1,
    }),
  ],
};
let socketUrls: string[] = [];
let socketMessages: string[] = [];

class MockWebSocket {
  static OPEN = 1;
  readyState = 0;
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  constructor(url: string) {
    socketUrls.push(url);
    queueMicrotask(() => {
      this.readyState = MockWebSocket.OPEN;
      this.onopen?.(new Event("open"));
    });
  }

  send(message: string) {
    socketMessages.push(message);
    queueMicrotask(() => {
      this.onmessage?.({
        data: JSON.stringify(socketSnapshot),
      } as MessageEvent);
    });
  }

  close(code = 1000) {
    this.readyState = 3;
    this.onclose?.({ code } as CloseEvent);
  }
}

function renderWorkspace(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route
            path="/decisions/:decisionId/workspace/*"
            element={<DecisionWorkspacePage />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("DecisionWorkspacePage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    socketUrls = [];
    socketMessages = [];
    socketSnapshot = {
      type: "snapshot",
      workflow,
      events: [
        workflowEvent("event-created", "run.created", { task_count: 3 }),
        workflowEvent("event-started", "run.started"),
        workflowEvent("event-budget", "task.completed", {
          agent_id: "budget-review",
        }),
        workflowEvent("event-demand", "task.completed", {
          agent_id: "demand-review",
        }),
        workflowEvent("event-risk", "task.started", {
          agent_id: "risk-review",
          attempt: 1,
        }),
      ],
    };
    vi.stubGlobal("WebSocket", MockWebSocket);
    setAccessToken("test-access-token");
    vi.mocked(decisionsApi.get).mockResolvedValue(decision);
    vi.mocked(understandingApi.get).mockResolvedValue(understanding);
    vi.mocked(resultsApi.latest).mockRejectedValue(
      new Error("No saved result"),
    );
    vi.mocked(workflowsApi.listForDecision).mockResolvedValue({
      items: [
        {
          id: workflow.id,
          decision_id: decision.id,
          status: workflow.status,
          created_at: workflow.created_at,
          started_at: workflow.started_at,
          completed_at: workflow.completed_at,
        },
      ],
    });
    vi.mocked(workflowsApi.get).mockResolvedValue(workflow);
    vi.mocked(workflowsApi.events).mockResolvedValue(socketSnapshot.events);
    vi.mocked(workflowsApi.capabilities).mockResolvedValue([
      {
        capability_id: "structured_output_contract",
        name: "Structured output contract",
        description: "Configuration only.",
        category: "configuration",
        availability_status: "available",
        execution_status: "configuration_only",
        version: "1.0.0",
      },
    ]);
    vi.mocked(intelligenceApi.plan).mockResolvedValue({
      team_name: "Problem-specific team",
      agents: [],
      team: { team_name: "Problem-specific team", agents: [] },
    });
  });

  afterEach(() => {
    setAccessToken(null);
    vi.unstubAllGlobals();
  });

  it("keeps normal progress simple and hides orchestration until developer details are opened", async () => {
    renderWorkspace(`/decisions/${decision.id}/workspace/workflow`);

    expect(await screen.findByText("Understanding your request.")).toBeInTheDocument();
    expect(
      screen.getByText("Optional developer details").closest("details"),
    ).not.toHaveAttribute("open");

    fireEvent.click(await screen.findByText("Optional developer details"));
    expect(await screen.findByTestId("mock-flow")).toBeInTheDocument();
    expect(screen.getByText("budget-review display")).toBeInTheDocument();
    expect(screen.getByText("demand-review display")).toBeInTheDocument();
    expect(screen.getByText("risk-review display")).toBeInTheDocument();
    expect(screen.getByTestId("edge-count")).toHaveTextContent("4");
    expect(screen.getByText("Workflow created")).toBeInTheDocument();
    await waitFor(() => expect(socketMessages).toHaveLength(1));
    expect(JSON.parse(socketMessages[0])).toEqual({
      type: "authenticate",
      access_token: "test-access-token",
    });
    expect(new URL(socketUrls[0]).search).toBe("");
  });

  it("routes the legacy agents URL to the simple progress experience", async () => {
    renderWorkspace(`/decisions/${decision.id}/workspace/agents`);
    expect(await screen.findByText("Understanding your request.")).toBeInTheDocument();
    expect(
      screen.getByText("Optional developer details").closest("details"),
    ).not.toHaveAttribute("open");
  });

  it("shows grouped dataset findings and verification caveats in the saved result", async () => {
    const result: DecisionResult = {
      id: "result-1",
      decision_id: decision.id,
      workflow_run_id: workflow.id,
      version: 1,
      status: "PARTIAL",
      result: {
        decision_question: decision.problem_statement,
        recommended_alternative: null,
        executive_summary: "The evidence is not sufficient to recommend an option.",
        main_supporting_reasons: [],
        limitations: [],
        alternative_comparison: [],
        evidence_and_sources: [],
        dataset_findings: [
          {
            document_id: "dataset-1",
            document_name: "offers.csv",
            format: "csv",
            row_count: 2,
            column_count: 2,
            warnings: [],
            columns: [
              {
                name: "monthly_income",
                detected_type: "number",
                grouped_statistics: [
                  {
                    group_by: "alternative",
                    groups: [
                      {
                        value: "remote",
                        count: 1,
                        mean: 8200,
                        min: 8200,
                        max: 8200,
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
        risks_and_limitations: [],
        assumptions: [],
        uncertainties: [
          "Available evidence did not establish whether the recorded income constraint is satisfied.",
        ],
        final_rationale: "No recommendation is made.",
        status: "PARTIAL",
        trust_assessment: {},
      },
      action_plan: [],
      created_at: "2026-02-01T10:03:00Z",
      updated_at: "2026-02-01T10:03:00Z",
      approved: false,
      approved_at: null,
      outcome_status: "NOT_REPORTED",
      outcome_notes: null,
      memory_snapshot: {},
    };
    vi.mocked(workflowsApi.listForDecision).mockResolvedValue({
      items: [
        {
          id: workflow.id,
          decision_id: decision.id,
          status: "COMPLETED",
          created_at: workflow.created_at,
          started_at: workflow.started_at,
          completed_at: "2026-02-01T10:03:00Z",
        },
      ],
    });
    vi.mocked(resultsApi.latest).mockResolvedValue(result);

    renderWorkspace(`/decisions/${decision.id}/workspace/decision`);

    expect(await screen.findByText("monthly_income, grouped by alternative")).toBeInTheDocument();
    expect(
      screen.getByText("remote: mean 8200, range 8200 to 8200 (1 rows)"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Available evidence did not establish whether the recorded income constraint is satisfied.",
      ),
    ).toBeInTheDocument();
  });

  it("shows a real empty workflow state and gates starting on current confirmation", async () => {
    vi.mocked(workflowsApi.listForDecision).mockResolvedValue({ items: [] });
    vi.mocked(understandingApi.get).mockResolvedValue({
      ...understanding,
      readiness_status: "READY_FOR_REVIEW",
      confirmed_at: null,
    });
    renderWorkspace(`/decisions/${decision.id}/workspace/workflow`);

    expect(
      await screen.findByText("Prepare the analysis"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Start analysis" }),
    ).toBeDisabled();
    expect(
      screen.getByText(/current, explicitly confirmed understanding/i),
    ).toBeInTheDocument();
  });

  it("automatically plans, validates, and starts a team through the authenticated APIs", async () => {
    vi.mocked(workflowsApi.listForDecision).mockResolvedValue({ items: [] });
    vi.mocked(workflowsApi.validateTeam).mockResolvedValue({ agents: [] });
    vi.mocked(workflowsApi.start).mockResolvedValue({
      ...workflow,
      status: "PENDING",
    });
    renderWorkspace(`/decisions/${decision.id}/workspace/workflow`);

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Start analysis",
      }),
    );

    await waitFor(() => {
      expect(intelligenceApi.plan).toHaveBeenCalledWith(decision.id);
      expect(workflowsApi.validateTeam).toHaveBeenCalledWith({
        team_name: "Problem-specific team",
        agents: [],
      });
      expect(workflowsApi.start).toHaveBeenCalledWith(decision.id, {
        team_name: "Problem-specific team",
        agents: [],
      });
    });
  });

  it("validates and starts a manually configured team through the authenticated APIs", async () => {
    vi.mocked(workflowsApi.listForDecision).mockResolvedValue({ items: [] });
    vi.mocked(workflowsApi.validateTeam).mockResolvedValue({ agents: [] });
    vi.mocked(workflowsApi.start).mockResolvedValue({
      ...workflow,
      status: "PENDING",
    });
    renderWorkspace(`/decisions/${decision.id}/workspace/workflow`);

    const team = {
      team_name: "Decision-specific team",
      agents: [
        {
          agent_id: "housing-demand",
          display_name: "Regional housing review",
          professional_role: "Regional Housing Demand Specialist",
          description: "Reviews the decision context from a housing perspective.",
          responsibility: "Assess only the confirmed decision context.",
          objective: "Return bounded observations.",
          task_scope: ["Review local demand considerations."],
          required_capabilities: ["structured_output_contract"],
          input_contract: {
            fields: [
              {
                name: "decision_context",
                type: "string",
                description: "Confirmed decision snapshot.",
              },
              {
                name: "dependency_results",
                type: "string",
                description: "Completed prerequisite outputs.",
              },
            ],
          },
          output_contract: {
            fields: [
              {
                name: "observations",
                type: "string",
                description: "Bounded structured observations.",
              },
            ],
          },
          dependencies: [],
          execution_priority: 50,
          permission_boundaries: {
            allowed_permissions: ["agent.configuration.validate"],
          },
        },
      ],
    };
    fireEvent.click(
      await screen.findByText("Developer options (optional)"),
    );
    fireEvent.change(
      await screen.findByLabelText("Team specification (JSON)"),
      { target: { value: JSON.stringify(team) } },
    );
    const startButton = screen.getByRole("button", { name: "Start configured team" });
    await waitFor(() => expect(startButton).toBeEnabled());
    fireEvent.click(startButton);

    await waitFor(() => {
      expect(workflowsApi.validateTeam).toHaveBeenCalledWith(team);
      expect(workflowsApi.start).toHaveBeenCalledWith(decision.id, team);
    });
  });

  it("shows the exact Agent Factory validation error and does not start", async () => {
    vi.mocked(workflowsApi.listForDecision).mockResolvedValue({ items: [] });
    vi.mocked(workflowsApi.validateTeam).mockRejectedValue(
      new Error("The agent permission boundary does not include required capabilities"),
    );
    vi.mocked(workflowsApi.start).mockResolvedValue(workflow);
    renderWorkspace(`/decisions/${decision.id}/workspace/workflow`);

    fireEvent.click(
      await screen.findByText("Developer options (optional)"),
    );
    fireEvent.change(
      await screen.findByLabelText("Team specification (JSON)"),
      {
        target: {
          value: JSON.stringify({
            team_name: "Invalid permission team",
            agents: [],
          }),
        },
      },
    );
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Start configured team" }),
      ).not.toBeDisabled();
    });
    fireEvent.click(screen.getByRole("button", { name: "Start configured team" }));

    expect(
      await screen.findByText(
        "The agent permission boundary does not include required capabilities",
      ),
    ).toBeInTheDocument();
    expect(workflowsApi.start).not.toHaveBeenCalled();
  });

  it("shows an explicit decision loading error instead of a blank workspace", async () => {
    vi.mocked(decisionsApi.get).mockRejectedValue(
      new Error("Decision not found"),
    );
    renderWorkspace(`/decisions/${decision.id}/workspace/workflow`);
    expect(await screen.findByText("Workspace unavailable")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Decision not found");
  });
});
