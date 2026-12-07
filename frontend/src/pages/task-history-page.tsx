import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { MessageSquarePlus, Search } from "lucide-react";
import { intelligenceApi } from "../api/intelligence";
import { Card } from "../components/ui/card";

export function TaskHistoryPage() {
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const query = useQuery({
    queryKey: ["general-tasks"],
    queryFn: intelligenceApi.listTasks,
  });
  const filteredTasks = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (query.data?.items ?? []).filter((task) => {
      if (typeFilter !== "all" && task.intent.task_type !== typeFilter) return false;
      if (!needle) return true;
      return [task.intent.title, task.prompt, task.intent.task_type]
        .join(" ")
        .toLowerCase()
        .includes(needle);
    });
  }, [query.data?.items, search, typeFilter]);
  const taskTypes = useMemo(
    () => [...new Set((query.data?.items ?? []).map((task) => task.intent.task_type))],
    [query.data?.items],
  );

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header data-tour="history-page" className="flex flex-wrap items-end justify-between gap-5 rounded-2xl border border-white/[0.09] bg-gradient-to-br from-[#121820] to-[#0d1117] p-6 shadow-xl shadow-black/15 sm:p-8">
        <div>
          <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-teal-300">
            Your conversations
          </p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-[#f5f2eb]">
            History
          </h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-[#9ca6b5]">
            Search your saved conversations and return to the context and results
            you were working through.
          </p>
        </div>
        <Link
          to="/tasks/new"
          className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#0d9488] px-4 text-sm font-semibold text-[#041111] hover:bg-teal-300 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300"
        >
          <MessageSquarePlus aria-hidden="true" size={17} />
          New chat
        </Link>
      </header>

      <div className="flex flex-col gap-3 rounded-2xl border border-white/[0.08] bg-[#10141b] p-4 sm:flex-row">
        <label className="relative block min-w-0 flex-1">
          <span className="sr-only">Search conversations</span>
          <Search
            aria-hidden="true"
            size={17}
            className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#74808e]"
          />
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search titles, prompts, and task types"
            className="h-11 w-full rounded-xl border border-white/10 bg-[#080b0f] pl-10 pr-4 text-sm text-[#f5f2eb] outline-none placeholder:text-[#74808e] focus:border-teal-400 focus:bg-[#080b0f] focus:ring-4 focus:ring-teal-500/10"
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-[#9ca6b5]">
          <span className="sr-only">Filter conversations by type</span>
          <select
            aria-label="Filter conversations by type"
            value={typeFilter}
            onChange={(event) => setTypeFilter(event.target.value)}
            className="h-11 w-full rounded-xl border border-white/10 bg-[#080b0f] px-3 text-sm text-[#c2c9d1] outline-none focus:border-teal-400 focus:ring-4 focus:ring-teal-500/10 sm:w-52"
          >
            <option value="all">All task types</option>
            {taskTypes.map((type) => (
              <option key={type} value={type}>
                {type.replaceAll("_", " ").toLowerCase()}
              </option>
            ))}
          </select>
        </label>
      </div>

      {query.isPending && (
        <p role="status" className="text-sm text-[#9ca6b5]">
          Loading conversations…
        </p>
      )}
      {query.isError && (
        <div
            role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-300/20 bg-rose-300/[0.07] p-4 text-sm text-rose-100"
        >
          <p>{query.error.message}</p>
          <button
            type="button"
            className="font-semibold underline underline-offset-2"
            onClick={() => void query.refetch()}
          >
            Retry
          </button>
        </div>
      )}
      {!query.isPending && !query.isError && filteredTasks.length === 0 && (
        <Card className="rounded-2xl border-white/[0.08] bg-[#10141b] px-6 py-12 text-center">
          <p className="font-semibold text-[#f5f2eb]">
            {search ? "No conversations match that search" : "No conversations yet"}
          </p>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-[#9ca6b5]">
            {search
              ? "Try a different title or phrase."
              : "Start with a question or task. Your conversations will be saved here."}
          </p>
          {!search && (
            <Link
              to="/tasks/new"
              className="mt-5 inline-flex items-center gap-2 text-sm font-semibold text-teal-300 hover:text-teal-100"
            >
              Start a conversation
              <MessageSquarePlus aria-hidden="true" size={16} />
            </Link>
          )}
        </Card>
      )}
      <section
        aria-label="Saved conversations"
        className="grid w-full min-w-0 gap-3"
      >
      {filteredTasks.map((task) => (
        <Link
          key={task.id}
          to={`/tasks/${task.id}`}
          className="group block w-full min-w-0 max-w-full rounded-2xl focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
        >
          <Card className="flex w-full min-w-0 max-w-full flex-col gap-4 rounded-2xl border-white/[0.08] bg-[#10141b] px-5 py-5 transition-[border-color,box-shadow] group-hover:border-teal-300/40 group-hover:shadow-lg group-hover:shadow-black/20 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0 flex-1">
              <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.12em] text-teal-300">
                {task.intent.task_type.replaceAll("_", " ").toLowerCase()}
              </p>
              <h2 className="mt-1 truncate font-semibold text-[#f5f2eb]">
                {task.intent.title}
              </h2>
              <p className="mt-1 truncate text-sm text-[#9ca6b5]">
                {task.prompt}
              </p>
              <p className="mt-2 text-xs text-[#74808e]">
                Started {new Date(task.created_at).toLocaleString()}
              </p>
            </div>
            <span className="w-fit shrink-0 rounded-full border border-teal-300/20 bg-teal-300/[0.07] px-3 py-1.5 text-xs font-semibold text-teal-200">
              {task.status.replaceAll("_", " ").toLowerCase()}
            </span>
          </Card>
        </Link>
      ))}
      </section>
    </div>
  );
}
