import { useQuery } from "@tanstack/react-query";
import { decisionsApi } from "../api/decisions";
import { intelligenceApi } from "../api/intelligence";
import { Card } from "../components/ui/card";

export function AnalyticsPage() {
  const decisions = useQuery({
    queryKey: ["decisions", "summary"],
    queryFn: decisionsApi.summary,
  });
  const tasks = useQuery({
    queryKey: ["general-tasks"],
    queryFn: intelligenceApi.listTasks,
  });

  const completedTasks =
    tasks.data?.items.filter((task) => task.status === "COMPLETED").length ?? 0;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="rounded-[1.6rem] border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-700">Workspace summary</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">Analytics &amp; outcomes</h1>
        <p className="mt-2 max-w-xl text-sm leading-6 text-slate-600">
          A summary of persisted decisions and completed task conversations.
        </p>
      </header>
      {decisions.isError || tasks.isError ? (
        <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          Some workspace metrics could not be loaded.
        </p>
      ) : null}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          ["Total decisions", decisions.data?.total],
          ["Draft decisions", decisions.data?.drafts],
          ["Submitted decisions", decisions.data?.submitted],
          ["Completed tasks", completedTasks],
        ].map(([label, value]) => (
          <Card key={label} className="rounded-2xl border-stone-200 p-5">
            <p className="text-xs font-medium text-slate-500">{label}</p>
            <p className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">
              {decisions.isPending || tasks.isPending ? "..." : String(value ?? 0)}
            </p>
          </Card>
        ))}
      </section>
      <Card className="rounded-2xl border-stone-200 p-5 sm:p-6">
        <h2 className="font-semibold text-slate-950">Outcome tracking</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Outcome tracking is available on versioned decision results. Task-level
          analytics will update as completed task results are persisted.
        </p>
      </Card>
    </div>
  );
}
