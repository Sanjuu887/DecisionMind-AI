import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  BriefcaseBusiness,
  FileSearch,
  MessageSquareText,
  Sparkles,
} from "lucide-react";
import { Link } from "react-router-dom";
import { decisionsApi } from "../api/decisions";
import { intelligenceApi } from "../api/intelligence";
import { Card } from "../components/ui/card";
import { useAuthStore } from "../stores/auth-store";

export function OverviewPage() {
  const user = useAuthStore((state) => state.user);
  const decisions = useQuery({
    queryKey: ["decisions", "summary"],
    queryFn: decisionsApi.summary,
  });
  const tasks = useQuery({
    queryKey: ["general-tasks"],
    queryFn: intelligenceApi.listTasks,
  });

  return (
    <div className="mx-auto max-w-6xl space-y-8">
      <section className="relative overflow-hidden rounded-[1.75rem] border border-stone-200 bg-white p-6 shadow-sm sm:p-9">
        <div className="relative z-10 max-w-2xl">
          <p className="inline-flex items-center gap-2 rounded-full bg-teal-50 px-3 py-1.5 text-xs font-semibold text-teal-800">
            <Sparkles aria-hidden="true" size={14} />
            Your decision workspace
          </p>
          <h1 className="mt-5 text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">
            Welcome back, {user?.full_name?.split(/\s+/)[0] ?? "there"}.
          </h1>
          <p className="mt-3 max-w-xl text-sm leading-6 text-slate-600 sm:text-base">
            Start with the question on your mind. DecisionMind keeps the context,
            evidence, and next steps together as you work through it.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Link
              to="/tasks/new"
              className="inline-flex h-11 items-center gap-2 rounded-xl bg-teal-700 px-4 text-sm font-semibold text-white shadow-sm hover:bg-teal-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
            >
              <MessageSquareText aria-hidden="true" size={17} />
              Start a conversation
            </Link>
            <Link
              to="/decisions/new"
              className="inline-flex h-11 items-center gap-2 rounded-xl border border-stone-200 bg-white px-4 text-sm font-semibold text-slate-700 hover:bg-stone-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600"
            >
              Create a decision
              <ArrowRight aria-hidden="true" size={16} />
            </Link>
          </div>
        </div>
        <div aria-hidden="true" className="pointer-events-none absolute -right-10 -top-14 size-64 rounded-full border-[38px] border-teal-50 sm:right-8 sm:top-1/2 sm:-translate-y-1/2" />
      </section>

      <section className="grid gap-3 sm:grid-cols-3" aria-label="Start with a task">
        {[
          { icon: BriefcaseBusiness, title: "Compare options", body: "Explore a choice with your priorities in view." },
          { icon: FileSearch, title: "Research a question", body: "Review available evidence and its limitations." },
          { icon: MessageSquareText, title: "Analyze a dataset", body: "Bring a supported file when the task needs it." },
        ].map(({ icon: Icon, title, body }) => (
          <Link
            key={title}
            to="/tasks/new"
            className="group rounded-2xl border border-stone-200 bg-white p-5 transition-colors hover:border-teal-300 hover:bg-teal-50/30 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600"
          >
            <span className="grid size-10 place-items-center rounded-xl bg-stone-100 text-teal-800 transition-colors group-hover:bg-teal-100">
              <Icon aria-hidden="true" size={19} />
            </span>
            <h2 className="mt-4 font-semibold text-slate-900">{title}</h2>
            <p className="mt-1 text-sm leading-5 text-slate-600">{body}</p>
          </Link>
        ))}
      </section>

      <section className="grid gap-4 sm:grid-cols-3" aria-label="Decision metrics">
        {[
          ["Total decisions", decisions.data?.total],
          ["In progress", decisions.data?.drafts],
          ["Submitted", decisions.data?.submitted],
        ].map(([label, value]) => (
          <Card key={label} className="rounded-2xl border-stone-200 p-5">
            <p className="text-xs font-medium text-slate-500">{label}</p>
            {decisions.isPending ? (
              <p className="mt-3 text-sm text-slate-500" role="status">Loading…</p>
            ) : decisions.isError ? (
              <p className="mt-3 text-sm text-rose-700">Unavailable</p>
            ) : (
              <p className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">{value}</p>
            )}
          </Card>
        ))}
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <Card className="min-h-48 rounded-2xl border-stone-200 p-5 sm:p-6">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">Decision work</p>
              <h2 className="mt-1 text-lg font-semibold">Recent decisions</h2>
            </div>
            <Link to="/decisions/history" className="text-sm font-semibold text-teal-700 hover:text-teal-900">View all</Link>
          </div>
          {decisions.isPending && <p role="status" className="mt-5 text-sm text-slate-500">Loading decisions…</p>}
          {decisions.isError && (
            <p role="alert" className="mt-5 text-sm text-rose-700">
              Decision data could not be loaded.
            </p>
          )}
          {decisions.data && decisions.data.recent_decisions.length === 0 && (
            <p className="mt-5 rounded-xl bg-stone-50 p-4 text-sm text-slate-600">Your saved decisions will appear here.</p>
          )}
          {decisions.data?.recent_decisions.map((decision) => (
            <Link
              key={decision.id}
              to={`/decisions/${decision.id}`}
              className="mt-4 flex items-center justify-between gap-3 border-t border-stone-100 pt-4 text-sm hover:text-teal-800"
            >
              <span className="truncate font-medium">{decision.title}</span>
              <span className="shrink-0 rounded-full bg-stone-100 px-2.5 py-1 text-xs text-slate-600">
                {decision.status === "DRAFT" ? "Draft" : "Submitted"}
              </span>
            </Link>
          ))}
        </Card>
        <Card className="min-h-48 rounded-2xl border-stone-200 p-5 sm:p-6">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">Conversations</p>
              <h2 className="mt-1 text-lg font-semibold">Recent chats</h2>
            </div>
            <Link to="/tasks/history" className="text-sm font-semibold text-teal-700 hover:text-teal-900">View all</Link>
          </div>
          {tasks.isPending && <p role="status" className="mt-5 text-sm text-slate-500">Loading conversations…</p>}
          {tasks.isError && (
            <p role="alert" className="mt-5 text-sm text-rose-700">
              Task data could not be loaded.
            </p>
          )}
          {tasks.data?.items.length === 0 && (
            <p className="mt-5 rounded-xl bg-stone-50 p-4 text-sm text-slate-600">Your conversations will be saved here.</p>
          )}
          {tasks.data?.items.slice(0, 4).map((task) => (
            <Link
              key={task.id}
              to={`/tasks/${task.id}`}
              className="mt-4 flex items-center justify-between gap-3 border-t border-stone-100 pt-4 text-sm hover:text-teal-800"
            >
              <span className="truncate font-medium">{task.intent.title}</span>
              <span className="shrink-0 rounded-full bg-teal-50 px-2.5 py-1 text-xs text-teal-800">
                {task.status.replaceAll("_", " ").toLowerCase()}
              </span>
            </Link>
          ))}
        </Card>
      </section>
    </div>
  );
}
