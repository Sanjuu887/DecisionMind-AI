import type { Edge, Node } from "@xyflow/react";
import type { Workflow, WorkflowEvent, WorkflowTask } from "../../api/workflows";

export type AgentVisualStatus =
  | "PENDING"
  | "READY"
  | "RUNNING"
  | "RETRYING"
  | "COMPLETED"
  | "FAILED"
  | "BLOCKED"
  | "NOT_CONFIGURED";

export interface WorkflowNodeData {
  [key: string]: unknown;
  label: string;
  status: AgentVisualStatus | "STARTED";
  task: WorkflowTask | null;
}

export type WorkflowNode = Node<WorkflowNodeData, "agent" | "start">;

export function getAgentVisualStatus(
  task: WorkflowTask,
  tasks: WorkflowTask[],
  events: WorkflowEvent[],
): AgentVisualStatus {
  if (task.status === "PENDING") {
    const completed = new Set(
      tasks.filter((candidate) => candidate.status === "COMPLETED").map(
        (candidate) => candidate.agent_id,
      ),
    );
    return task.dependencies.every((dependency) => completed.has(dependency))
      ? "READY"
      : "PENDING";
  }
  if (task.status === "RUNNING") {
    const latestTransition = events
      .filter(
        (event) =>
          event.payload.agent_id === task.agent_id &&
          (event.event_type === "task.retrying" ||
            event.event_type === "task.started"),
      )
      .at(-1);
    return latestTransition?.event_type === "task.retrying"
      ? "RETRYING"
      : "RUNNING";
  }
  if (task.status === "COMPLETED") return "COMPLETED";
  if (task.status === "FAILED") return "FAILED";
  if (task.status === "NOT_CONFIGURED") return "NOT_CONFIGURED";
  return "BLOCKED";
}

export function createWorkflowGraph(
  workflow: Workflow,
  events: WorkflowEvent[],
): { nodes: WorkflowNode[]; edges: Edge[] } {
  const taskById = new Map(
    workflow.tasks.map((task) => [task.agent_id, task] as const),
  );
  const depthCache = new Map<string, number>();

  function getDepth(agentId: string, ancestors: Set<string> = new Set()): number {
    const cached = depthCache.get(agentId);
    if (cached !== undefined) return cached;
    if (ancestors.has(agentId)) return 1;
    const task = taskById.get(agentId);
    if (!task || task.dependencies.length === 0) {
      depthCache.set(agentId, 1);
      return 1;
    }
    const nextAncestors = new Set(ancestors).add(agentId);
    const depth =
      Math.max(
        ...task.dependencies.map((dependency) =>
          getDepth(dependency, nextAncestors),
        ),
      ) + 1;
    depthCache.set(agentId, depth);
    return depth;
  }

  const tasksByDepth = new Map<number, WorkflowTask[]>();
  for (const task of workflow.tasks) {
    const depth = getDepth(task.agent_id);
    const layer = tasksByDepth.get(depth) ?? [];
    layer.push(task);
    tasksByDepth.set(depth, layer);
  }

  const maxRows = Math.max(
    1,
    ...Array.from(tasksByDepth.values(), (layer) => layer.length),
  );
  const nodes: WorkflowNode[] = [
    {
      id: "workflow-start",
      type: "start",
      position: { x: 20, y: (maxRows - 1) * 90 + 45 },
      data: { label: "Workflow start", status: "STARTED", task: null },
      draggable: false,
    },
  ];

  for (const [depth, layer] of tasksByDepth) {
    layer.sort((left, right) => left.agent_id.localeCompare(right.agent_id));
    for (const [index, task] of layer.entries()) {
      nodes.push({
        id: task.agent_id,
        type: "agent",
        position: {
          x: depth * 300,
          y: index * 180 + (maxRows - layer.length) * 90,
        },
        data: {
          label: task.display_name,
          status: getAgentVisualStatus(task, workflow.tasks, events),
          task,
        },
        draggable: false,
      });
    }
  }

  const edges: Edge[] = [];
  for (const task of workflow.tasks) {
    const dependencies = task.dependencies.filter((dependency) =>
      taskById.has(dependency),
    );
    const sources = dependencies.length > 0
      ? dependencies
      : ["workflow-start"];
    for (const source of sources) {
      const sourceTask = taskById.get(source);
      const sourceStatus = sourceTask
        ? getAgentVisualStatus(sourceTask, workflow.tasks, events)
        : "COMPLETED";
      const targetStatus = getAgentVisualStatus(task, workflow.tasks, events);
      const color = getEdgeColor(sourceStatus, targetStatus);
      edges.push({
        id: `${source}-${task.agent_id}`,
        source,
        target: task.agent_id,
        type: "smoothstep",
        markerEnd: { type: "arrowclosed", color },
        style: { stroke: color, strokeWidth: 2 },
      });
    }
  }

  return { nodes, edges };
}

function getEdgeColor(
  source: AgentVisualStatus | "COMPLETED",
  target: AgentVisualStatus,
): string {
  if (source === "FAILED" || source === "BLOCKED" || source === "NOT_CONFIGURED") {
    return "#dc2626";
  }
  if (source === "COMPLETED" && target === "COMPLETED") return "#16a34a";
  if (target === "RUNNING" || target === "RETRYING") return "#18181b";
  return "#a1a1aa";
}
