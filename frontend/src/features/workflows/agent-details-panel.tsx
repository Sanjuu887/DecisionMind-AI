import { X } from "lucide-react";
import type { Workflow, WorkflowEvent, WorkflowTask } from "../../api/workflows";
import { AgentStatusIndicator } from "./agent-status-indicator";
import { getAgentVisualStatus } from "./workflow-graph-data";

export function AgentDetailsPanel({
  task,
  workflow,
  events,
  onClose,
}: {
  task: WorkflowTask;
  workflow: Workflow;
  events: WorkflowEvent[];
  onClose: () => void;
}) {
  const status = getAgentVisualStatus(task, workflow.tasks, events);
  return (
    <aside
      className="fixed inset-x-0 bottom-0 z-20 max-h-[75vh] overflow-y-auto border-t border-zinc-200 bg-white p-5 shadow-2xl sm:inset-y-0 sm:right-0 sm:left-auto sm:max-h-none sm:w-[min(28rem,90vw)] sm:border-t-0 sm:border-l"
      aria-labelledby="agent-details-title"
      aria-label="Agent details"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">
            Agent details
          </p>
          <h2 id="agent-details-title" className="mt-1 text-xl font-semibold">
            {task.display_name}
          </h2>
          <p className="mt-1 text-sm text-zinc-600">{task.professional_role}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close agent details"
          className="rounded-md p-2 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-950"
        >
          <X aria-hidden="true" className="h-5 w-5" />
        </button>
      </div>

      <div className="mt-4">
        <AgentStatusIndicator status={status} />
      </div>
      <div className="mt-5 space-y-5 text-sm">
        <DetailSection title="Description">{task.description}</DetailSection>
        <DetailSection title="Responsibility">{task.responsibility}</DetailSection>
        <DetailSection title="Objective">{task.objective}</DetailSection>
        <DetailSection title="Assigned task">
          <ul className="list-inside list-disc space-y-1">
            {task.task_scope.map((scope) => <li key={scope}>{scope}</li>)}
          </ul>
        </DetailSection>
        <DetailSection title="Required capabilities">
          {task.required_capabilities.length > 0 ? (
            <ul className="flex flex-wrap gap-2">
              {task.required_capabilities.map((capability) => (
                <li
                  key={capability}
                  className="rounded-full bg-zinc-100 px-2.5 py-1 text-xs"
                >
                  {capability}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-zinc-500">No capabilities required.</p>
          )}
        </DetailSection>
        <DetailSection title="Execution">
          <dl className="grid grid-cols-2 gap-2 text-xs">
            <dt className="text-zinc-500">Started</dt>
            <dd>{formatTimestamp(task.started_at)}</dd>
            <dt className="text-zinc-500">Completed</dt>
            <dd>{formatTimestamp(task.completed_at)}</dd>
            <dt className="text-zinc-500">Attempts</dt>
            <dd>{task.attempt_count}</dd>
            <dt className="text-zinc-500">Retries</dt>
            <dd>{task.retry_count}</dd>
          </dl>
        </DetailSection>
        {task.output ? (
          <DetailSection title="Structured output">
            <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md bg-zinc-50 p-3 text-xs">
              {JSON.stringify(task.output, null, 2)}
            </pre>
          </DetailSection>
        ) : (
          <DetailSection title="Structured output">
            <p className="text-zinc-500">No output is available for this task.</p>
          </DetailSection>
        )}
        <DetailSection title="Evidence references">
          {task.evidence_references.length > 0 ? (
            <ul className="space-y-1 break-all text-xs">
              {task.evidence_references.map((reference) => (
                <li key={reference}>{reference}</li>
              ))}
            </ul>
          ) : (
            <p className="text-zinc-500">No evidence references are attached.</p>
          )}
        </DetailSection>
        {task.error_message && (
          <DetailSection title="Execution message">
            <p className="text-red-700">{task.error_message}</p>
            {task.error_code && (
              <p className="mt-1 text-xs text-zinc-500">
                Error code: {task.error_code}
              </p>
            )}
          </DetailSection>
        )}
      </div>
    </aside>
  );
}

function DetailSection({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section>
      <h3 className="mb-1.5 font-semibold">{title}</h3>
      <div className="text-zinc-700">{children}</div>
    </section>
  );
}

function formatTimestamp(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "Not available";
}
