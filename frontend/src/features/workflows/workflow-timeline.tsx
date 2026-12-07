import type { Workflow, WorkflowEvent } from "../../api/workflows";

export function WorkflowTimeline({
  workflow,
  events,
}: {
  workflow: Workflow;
  events: WorkflowEvent[];
}) {
  const taskNames = new Map(
    workflow.tasks.map((task) => [task.agent_id, task.display_name] as const),
  );
  const orderedEvents = [...events].sort((left, right) => {
    const timeOrder =
      new Date(left.created_at).getTime() - new Date(right.created_at).getTime();
    return timeOrder || left.id.localeCompare(right.id);
  });

  return (
    <section aria-labelledby="workflow-timeline-title">
      <div className="flex items-center justify-between gap-3">
        <h2 id="workflow-timeline-title" className="text-lg font-semibold">
          Workflow timeline
        </h2>
        <span className="text-xs text-zinc-500">
          {orderedEvents.length} persisted {orderedEvents.length === 1 ? "event" : "events"}
        </span>
      </div>
      {orderedEvents.length === 0 ? (
        <p className="mt-3 rounded-md bg-zinc-50 p-4 text-sm text-zinc-500">
          No workflow events have been recorded yet.
        </p>
      ) : (
        <ol className="mt-4 space-y-0" aria-live="polite">
          {orderedEvents.map((event) => {
            const details = describeEvent(event, taskNames);
            return (
              <li
                key={event.id}
                className="relative grid grid-cols-[1rem_minmax(0,1fr)] gap-3 pb-5 last:pb-0"
              >
                <span
                  aria-hidden="true"
                  className="relative mt-1 flex h-3 w-3 items-center justify-center rounded-full border border-zinc-400 bg-white before:absolute before:top-3 before:h-full before:w-px before:bg-zinc-200 last:before:hidden"
                />
                <div className="min-w-0">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                    <p className="text-sm font-medium">{details.title}</p>
                    <time
                      className="text-xs text-zinc-500"
                      dateTime={event.created_at}
                    >
                      {new Date(event.created_at).toLocaleString()}
                    </time>
                  </div>
                  {details.description && (
                    <p className="mt-1 break-words text-xs text-zinc-600">
                      {details.description}
                    </p>
                  )}
                  {details.extra && (
                    <p className="mt-1 break-words text-xs text-zinc-500">
                      {details.extra}
                    </p>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

function describeEvent(
  event: WorkflowEvent,
  taskNames: Map<string, string>,
): { title: string; description?: string; extra?: string } {
  const agentId =
    typeof event.payload.agent_id === "string" ? event.payload.agent_id : null;
  const taskName = agentId ? taskNames.get(agentId) ?? agentId : null;

  switch (event.event_type) {
    case "run.created":
      return {
        title: "Workflow created",
        description:
          typeof event.payload.task_count === "number"
            ? `${event.payload.task_count} agent task${event.payload.task_count === 1 ? "" : "s"} validated.`
            : undefined,
      };
    case "run.started":
      return { title: "Workflow execution started" };
    case "run.resumed":
      return {
        title: "Workflow resumed",
        description:
          typeof event.payload.recovered_task_count === "number"
            ? `${event.payload.recovered_task_count} interrupted task${event.payload.recovered_task_count === 1 ? "" : "s"} recovered.`
            : undefined,
      };
    case "task.started":
      return {
        title: `${taskName ?? "Agent task"} started`,
        description:
          typeof event.payload.attempt === "number"
            ? `Attempt ${event.payload.attempt}.`
            : undefined,
      };
    case "task.retrying":
      return {
        title: `${taskName ?? "Agent task"} retrying`,
        description:
          typeof event.payload.retry_count === "number"
            ? `Retry ${event.payload.retry_count}.`
            : undefined,
      };
    case "task.completed":
      return { title: `${taskName ?? "Agent task"} completed` };
    case "task.finished": {
      const status =
        typeof event.payload.status === "string"
          ? event.payload.status.toLowerCase().replaceAll("_", " ")
          : "finished";
      const error =
        typeof event.payload.error_code === "string"
          ? `Code: ${event.payload.error_code}`
          : undefined;
      return {
        title: `${taskName ?? "Agent task"} ${status}`,
        extra: error,
      };
    }
    case "task.blocked":
      return {
        title: `${taskName ?? "Agent task"} blocked`,
        description:
          typeof event.payload.reason === "string"
            ? event.payload.reason
            : undefined,
      };
    case "task.interrupted":
      return {
        title: `${taskName ?? "Agent task"} interrupted`,
        description:
          event.payload.retry_scheduled === true
            ? "A retry was scheduled."
            : undefined,
      };
    case "run.completed": {
      const status =
        typeof event.payload.status === "string"
          ? event.payload.status
          : "COMPLETED";
      const title =
        status === "PARTIAL"
          ? "Workflow partially completed"
          : status === "NOT_CONFIGURED"
            ? "Workflow finished; capabilities are not configured"
            : "Workflow completed";
      return {
        title,
        description:
          typeof event.payload.task_count === "number"
            ? `${event.payload.task_count} tasks recorded.`
            : undefined,
      };
    }
    case "run.failed":
      return {
        title: "Workflow failed",
        description:
          typeof event.payload.error_code === "string"
            ? `Code: ${event.payload.error_code}`
            : undefined,
      };
    default:
      return { title: `Workflow event: ${event.event_type}` };
  }
}
