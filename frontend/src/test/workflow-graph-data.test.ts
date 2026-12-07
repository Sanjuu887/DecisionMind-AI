import { describe, expect, it } from "vitest";
import {
  parseWorkflowSocketMessage,
  type Workflow,
  type WorkflowEvent,
  type WorkflowTask,
} from "../api/workflows";
import {
  createWorkflowGraph,
  getAgentVisualStatus,
} from "../features/workflows/workflow-graph-data";

function task(
  agentId: string,
  dependencies: string[] = [],
  status: WorkflowTask["status"] = "PENDING",
): WorkflowTask {
  return {
    id: `task-${agentId}`,
    agent_id: agentId,
    display_name: `Display ${agentId}`,
    professional_role: `Role ${agentId}`,
    description: `Description for ${agentId}`,
    responsibility: "Review supplied decision context.",
    objective: "Return bounded observations.",
    task_scope: [`Review ${agentId}.`],
    required_capabilities: ["structured_output_contract"],
    status,
    attempt_count: status === "RUNNING" ? 1 : 0,
    retry_count: 0,
    retryable: false,
    dependencies,
    output: null,
    evidence_references: [],
    error_code: null,
    error_message: null,
    started_at: null,
    completed_at: null,
  };
}

function workflow(tasks: WorkflowTask[]): Workflow {
  return {
    id: "run-1",
    decision_id: "decision-1",
    status: "RUNNING",
    created_at: "2026-02-01T10:00:00Z",
    started_at: "2026-02-01T10:00:01Z",
    completed_at: null,
    max_retries: 1,
    max_concurrency: 2,
    tasks,
  };
}

function event(
  id: string,
  eventType: string,
  agentId: string,
): WorkflowEvent {
  return {
    id,
    workflow_task_id: `task-${agentId}`,
    event_type: eventType,
    payload: { agent_id: agentId },
    created_at: "2026-02-01T10:00:02Z",
  };
}

describe("workflow graph data", () => {
  it("lays out an arbitrary team with parallel branches and dependency edges", () => {
    const graph = createWorkflowGraph(
      workflow([
        task("finance-review"),
        task("demand-review"),
        task("risk-review", ["finance-review", "demand-review"]),
        task("summary-review", ["risk-review"]),
      ]),
      [],
    );

    expect(graph.nodes.filter((node) => node.type === "agent")).toHaveLength(4);
    expect(graph.edges.map(({ source, target }) => [source, target])).toEqual(
      expect.arrayContaining([
        ["workflow-start", "finance-review"],
        ["workflow-start", "demand-review"],
        ["finance-review", "risk-review"],
        ["demand-review", "risk-review"],
        ["risk-review", "summary-review"],
      ]),
    );
    const roots = graph.nodes.filter(
      (node) => node.id === "finance-review" || node.id === "demand-review",
    );
    expect(roots[0].position.x).toBe(roots[1].position.x);
    expect(roots[0].position.y).not.toBe(roots[1].position.y);
    expect(graph.nodes.find((node) => node.id === "finance-review")?.data.status)
      .toBe("READY");
    expect(graph.nodes.find((node) => node.id === "risk-review")?.data.status)
      .toBe("PENDING");
  });

  it("maps retrying only while the persisted retry event is the latest task transition", () => {
    const runningTask = task("retrying-agent", [], "RUNNING");
    const tasks = [runningTask];
    expect(
      getAgentVisualStatus(runningTask, tasks, [
        event("event-1", "task.retrying", runningTask.agent_id),
      ]),
    ).toBe("RETRYING");
    expect(
      getAgentVisualStatus(runningTask, tasks, [
        event("event-1", "task.retrying", runningTask.agent_id),
        event("event-2", "task.started", runningTask.agent_id),
      ]),
    ).toBe("RUNNING");
  });
});

describe("workflow socket payload validation", () => {
  it("accepts a valid event envelope and rejects malformed external payloads", () => {
    const validEvent = event("event-1", "task.started", "reviewer");
    expect(
      parseWorkflowSocketMessage({
        type: "event",
        event: validEvent,
      }),
    ).toEqual({ type: "event", event: validEvent });
    expect(
      parseWorkflowSocketMessage({
        type: "event",
        event: { ...validEvent, payload: "not-an-object" },
      }),
    ).toBeNull();
    expect(parseWorkflowSocketMessage({ type: "snapshot", events: [] })).toBeNull();
  });
});
