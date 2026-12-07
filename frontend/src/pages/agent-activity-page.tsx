import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { workflowsApi } from "../api/workflows";
import { Card } from "../components/ui/card";

export function AgentActivityPage() {
  const query = useQuery({
    queryKey: ["workflows", "all"],
    queryFn: () => workflowsApi.listAll(),
  });

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header data-tour="agent-activity" className="rounded-[1.6rem] border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-700">Workflow history</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">Agent activity</h1>
        <p className="mt-2 max-w-xl text-sm leading-6 text-slate-600">
          Review saved workflow runs and open the task or decision they belong to.
        </p>
      </header>
      {query.isPending && <p role="status" className="text-sm text-slate-600">Loading saved activity…</p>}
      {query.isError && (
        <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{query.error.message}</p>
      )}
      {query.data?.items.length === 0 && (
        <Card className="rounded-2xl border-stone-200 p-6">
          <p className="font-semibold text-slate-950">No workflow activity yet</p>
          <p className="mt-1 text-sm text-slate-600">
            Start a task or decision analysis to create a workflow.
          </p>
        </Card>
      )}
      <div className="grid gap-3">
        {query.data?.items.map((run) => {
          const target = run.general_task_id
            ? `/tasks/${run.general_task_id}`
            : run.decision_id
              ? `/decisions/${run.decision_id}/workspace/workflow`
              : "/overview";
          return (
            <Link key={run.id} to={target} className="block">
              <Card className="flex items-center justify-between gap-4 rounded-2xl border-stone-200 p-5 transition-colors hover:border-violet-300">
                <div>
                  <p className="font-semibold text-slate-950">
                    {run.general_task_id ? "General task workflow" : "Decision workflow"}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Created {new Date(run.created_at).toLocaleString()}
                  </p>
                </div>
                <span className="rounded-full bg-violet-50 px-3 py-1 text-xs font-semibold text-violet-800">
                  {run.status.replaceAll("_", " ").toLowerCase()}
                </span>
              </Card>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
