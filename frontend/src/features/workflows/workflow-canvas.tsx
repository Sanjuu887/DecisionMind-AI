import { useMemo } from "react";
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type NodeProps,
} from "@xyflow/react";
import type { Workflow, WorkflowEvent } from "../../api/workflows";
import { AgentStatusIndicator } from "./agent-status-indicator";
import {
  createWorkflowGraph,
  type WorkflowNode,
} from "./workflow-graph-data";

const nodeTypes = {
  agent: AgentNode,
  start: StartNode,
};

export function WorkflowCanvas({
  workflow,
  events,
  onAgentSelect,
}: {
  workflow: Workflow;
  events: WorkflowEvent[];
  onAgentSelect: (agentId: string) => void;
}) {
  const graph = useMemo(
    () => createWorkflowGraph(workflow, events),
    [workflow, events],
  );
  return (
    <div
      className="h-[520px] min-w-0 overflow-hidden rounded-lg border border-zinc-200 bg-white sm:h-[640px]"
      role="region"
      aria-label="Workflow dependency graph"
    >
      <ReactFlow
        key={workflow.id}
        nodes={graph.nodes}
        edges={graph.edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2, minZoom: 0.25, maxZoom: 1 }}
        minZoom={0.15}
        maxZoom={1.5}
        nodesDraggable={false}
        nodesConnectable={false}
        onNodeClick={(_, node) => {
          if (node.id !== "workflow-start") onAgentSelect(node.id);
        }}
      >
        <Background color="#e4e4e7" gap={24} size={1} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}

function AgentNode({ data }: NodeProps<WorkflowNode>) {
  if (!data.task) return null;
  return (
    <>
      <Handle type="target" position={Position.Left} className="!bg-zinc-400" />
      <button
        type="button"
        className={`w-[250px] rounded-lg border bg-white p-4 text-left shadow-sm transition-shadow hover:shadow-md focus:outline-none focus:ring-2 focus:ring-zinc-900 ${
          data.status === "RUNNING" || data.status === "RETRYING"
            ? "border-blue-400 ring-2 ring-blue-100 motion-safe:animate-pulse"
            : data.status === "COMPLETED"
              ? "border-green-300"
              : data.status === "FAILED" || data.status === "BLOCKED"
                ? "border-red-300"
                : "border-zinc-200"
        }`}
        aria-label={`Open ${data.task.display_name}, ${data.task.professional_role}, ${data.status.toLowerCase()}`}
      >
        <span className="flex items-start justify-between gap-2">
          <span className="min-w-0">
            <span className="block truncate text-sm font-semibold text-zinc-950">
              {data.task.display_name}
            </span>
            <span className="mt-1 block line-clamp-2 text-xs text-zinc-600">
              {data.task.professional_role}
            </span>
          </span>
          <AgentStatusIndicator status={data.status} compact />
        </span>
        <span className="mt-3 block line-clamp-2 text-xs text-zinc-500">
          {data.task.task_scope[0]}
        </span>
      </button>
      <Handle type="source" position={Position.Right} className="!bg-zinc-400" />
    </>
  );
}

function StartNode({ data }: NodeProps<WorkflowNode>) {
  return (
    <div className="rounded-full border border-zinc-300 bg-zinc-50 px-4 py-3 text-xs font-semibold text-zinc-700 shadow-sm">
      <Handle type="source" position={Position.Right} className="!bg-zinc-500" />
      {data.label}
    </div>
  );
}
