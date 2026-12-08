import { apiRequest } from "./client";

export type WorkflowRunStatus =
  | "PENDING"
  | "RUNNING"
  | "COMPLETED"
  | "PARTIAL"
  | "FAILED"
  | "NOT_CONFIGURED"
  | "INTERRUPTED";

export type WorkflowTaskStatus =
  | "PENDING"
  | "RUNNING"
  | "COMPLETED"
  | "FAILED"
  | "NOT_CONFIGURED"
  | "BLOCKED"
  | "INTERRUPTED";

export interface WorkflowTask {
  id: string;
  agent_id: string;
  display_name: string;
  professional_role: string;
  description: string;
  responsibility: string;
  objective: string;
  task_scope: string[];
  required_capabilities: string[];
  status: WorkflowTaskStatus;
  attempt_count: number;
  retry_count: number;
  retryable: boolean;
  dependencies: string[];
  output: Record<string, unknown> | null;
  evidence_references: string[];
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface Workflow {
  id: string;
  decision_id: string | null;
  general_task_id?: string | null;
  status: WorkflowRunStatus;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  max_retries: number;
  max_concurrency: number;
  critic_reanalysis?: Record<string, unknown> | null;
  tasks: WorkflowTask[];
}

export interface WorkflowSummary {
  id: string;
  decision_id: string | null;
  general_task_id?: string | null;
  status: WorkflowRunStatus;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface WorkflowEvent {
  id: string;
  workflow_task_id: string | null;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface WorkflowList {
  items: WorkflowSummary[];
}

export interface CapabilitySummary {
  capability_id: string;
  name: string;
  description: string;
  category: string;
  availability_status: "available" | "disabled";
  execution_status: "implemented" | "configuration_only" | "not_implemented";
  version: string;
}

export type WorkflowSocketMessage =
  | { type: "snapshot"; workflow: Workflow; events: WorkflowEvent[] }
  | { type: "event"; event: WorkflowEvent };

function isWorkflowRunStatus(value: unknown): value is WorkflowRunStatus {
  return (
    value === "PENDING" ||
    value === "RUNNING" ||
    value === "COMPLETED" ||
    value === "PARTIAL" ||
    value === "FAILED" ||
    value === "NOT_CONFIGURED" ||
    value === "INTERRUPTED"
  );
}

function isWorkflowTaskStatus(value: unknown): value is WorkflowTaskStatus {
  return (
    value === "PENDING" ||
    value === "RUNNING" ||
    value === "COMPLETED" ||
    value === "FAILED" ||
    value === "NOT_CONFIGURED" ||
    value === "BLOCKED" ||
    value === "INTERRUPTED"
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function isWorkflowTask(value: unknown): value is WorkflowTask {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === "string" &&
    typeof value.agent_id === "string" &&
    typeof value.display_name === "string" &&
    typeof value.professional_role === "string" &&
    typeof value.description === "string" &&
    typeof value.responsibility === "string" &&
    typeof value.objective === "string" &&
    isStringArray(value.task_scope) &&
    isStringArray(value.required_capabilities) &&
    isWorkflowTaskStatus(value.status) &&
    typeof value.attempt_count === "number" &&
    typeof value.retry_count === "number" &&
    typeof value.retryable === "boolean" &&
    isStringArray(value.dependencies) &&
    (value.output === null || isRecord(value.output)) &&
    isStringArray(value.evidence_references) &&
    (value.error_code === null || typeof value.error_code === "string") &&
    (value.error_message === null || typeof value.error_message === "string") &&
    (value.started_at === null || typeof value.started_at === "string") &&
    (value.completed_at === null || typeof value.completed_at === "string")
  );
}

function isWorkflow(value: unknown): value is Workflow {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === "string" &&
    (value.decision_id === null || typeof value.decision_id === "string") &&
    (value.general_task_id === undefined ||
      value.general_task_id === null ||
      typeof value.general_task_id === "string") &&
    ((typeof value.decision_id === "string") !==
      (typeof value.general_task_id === "string")) &&
    isWorkflowRunStatus(value.status) &&
    typeof value.created_at === "string" &&
    (value.started_at === null || typeof value.started_at === "string") &&
    (value.completed_at === null || typeof value.completed_at === "string") &&
    typeof value.max_retries === "number" &&
    typeof value.max_concurrency === "number" &&
    (value.critic_reanalysis === undefined ||
      value.critic_reanalysis === null ||
      isRecord(value.critic_reanalysis)) &&
    Array.isArray(value.tasks) &&
    value.tasks.every(isWorkflowTask)
  );
}

function isWorkflowEvent(value: unknown): value is WorkflowEvent {
  if (!isRecord(value)) return false;
  return (
    typeof value.id === "string" &&
    (value.workflow_task_id === null || typeof value.workflow_task_id === "string") &&
    typeof value.event_type === "string" &&
    isRecord(value.payload) &&
    typeof value.created_at === "string"
  );
}

export function parseWorkflowSocketMessage(
  value: unknown,
): WorkflowSocketMessage | null {
  if (!isRecord(value)) return null;
  if (
    value.type === "snapshot" &&
    isWorkflow(value.workflow) &&
    Array.isArray(value.events) &&
    value.events.every(isWorkflowEvent)
  ) {
    return {
      type: "snapshot",
      workflow: value.workflow,
      events: value.events,
    };
  }
  if (value.type === "event" && isWorkflowEvent(value.event)) {
    return { type: "event", event: value.event };
  }
  return null;
}

export const workflowsApi = {
  listAll(limit = 50) {
    return apiRequest<WorkflowList>(
      `/workflows/runs?limit=${encodeURIComponent(String(limit))}`,
    );
  },
  listForDecision(decisionId: string) {
    const query = new URLSearchParams({ decision_id: decisionId, limit: "20" });
    return apiRequest<WorkflowList>(`/workflows/runs?${query.toString()}`);
  },
  get(runId: string) {
    return apiRequest<Workflow>(`/workflows/runs/${encodeURIComponent(runId)}`);
  },
  events(runId: string) {
    return apiRequest<WorkflowEvent[]>(
      `/workflows/runs/${encodeURIComponent(runId)}/events?limit=500`,
    );
  },
  validateTeam(team: unknown) {
    return apiRequest<{ agents: unknown[] }>("/agent-factory/validate", {
      method: "POST",
      body: JSON.stringify(team),
    });
  },
  capabilities() {
    return apiRequest<CapabilitySummary[]>("/agent-factory/capabilities");
  },
  start(decisionId: string, team: unknown) {
    return apiRequest<Workflow>(
      `/workflows/decisions/${encodeURIComponent(decisionId)}/runs`,
      {
        method: "POST",
        body: JSON.stringify({
          idempotency_key: crypto.randomUUID(),
          team,
          max_retries: 1,
          max_concurrency: 2,
        }),
      },
    );
  },
  startGeneralTask(taskId: string, team?: unknown) {
    return apiRequest<Workflow>(
      `/workflows/general-tasks/${encodeURIComponent(taskId)}/runs`,
      {
        method: "POST",
        body: JSON.stringify({
          idempotency_key: crypto.randomUUID(),
          ...(team ? { team } : {}),
          max_retries: 1,
          max_concurrency: 2,
        }),
      },
    );
  },
};
