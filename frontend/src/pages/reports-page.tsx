import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { intelligenceApi } from "../api/intelligence";
import { Card } from "../components/ui/card";

export function ReportsPage() {
  const tasks = useQuery({
    queryKey: ["general-tasks"],
    queryFn: intelligenceApi.listTasks,
  });
  const completed = tasks.data?.items.filter((task) => task.result) ?? [];

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="rounded-[1.6rem] border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-700">Your results</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">Reports</h1>
        <p className="mt-2 max-w-xl text-sm leading-6 text-slate-600">
          Open reports from completed tasks. Only saved results are listed here.
        </p>
      </header>
      {tasks.isPending && <p role="status" className="text-sm text-slate-600">Loading saved reports…</p>}
      {tasks.isError && (
        <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{tasks.error.message}</p>
      )}
      {completed.length === 0 && (
        <Card className="rounded-2xl border-stone-200 p-6">
          <p className="font-semibold text-slate-950">No completed task reports yet</p>
          <p className="mt-1 text-sm text-slate-600">
            Reports will appear when a task returns persisted results.
          </p>
        </Card>
      )}
      {completed.map((task) => (
        <Link key={task.id} to={`/tasks/${task.id}`} className="block rounded-2xl focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-600">
          <Card className="rounded-2xl border-stone-200 p-5 transition-colors hover:border-violet-300">
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-violet-700">
              {task.intent.task_type.replaceAll("_", " ").toLowerCase()}
            </p>
            <h2 className="mt-1 font-semibold text-slate-950">{task.intent.title}</h2>
            <p className="mt-2 text-sm text-slate-600">
              Open the persisted task report
            </p>
          </Card>
        </Link>
      ))}
    </div>
  );
}
