import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { decisionsApi } from "../api/decisions";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import { Input } from "../components/ui/input";

export function DecisionHistoryPage() {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<"all" | "DRAFT" | "SUBMITTED">("all");
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["decisions", "list", search, status, page],
    queryFn: () =>
      decisionsApi.list({
        q: search.trim() || undefined,
        status: status === "all" ? undefined : status,
        page,
        page_size: 10,
        sort_by: "updated_at",
        sort_order: "desc",
      }),
  });

  function updateSearch(value: string) {
    setSearch(value);
    setPage(1);
  }

  function updateStatus(value: "all" | "DRAFT" | "SUBMITTED") {
    setStatus(value);
    setPage(1);
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4 rounded-[1.6rem] border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-violet-700">Saved work</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">Decision history</h1>
          <p className="mt-2 text-sm text-slate-600">Find a draft or continue reviewing a submitted decision.</p>
        </div>
        <Link to="/decisions/new" className="inline-flex h-11 items-center rounded-xl bg-violet-700 px-4 text-sm font-semibold text-white hover:bg-violet-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-700">
          New decision
        </Link>
      </header>

      <div className="flex flex-col gap-3 rounded-2xl border border-stone-200 bg-white p-4 sm:flex-row">
        <Input
          aria-label="Search decisions"
          placeholder="Search title and decision details"
          value={search}
          onChange={(event) => updateSearch(event.target.value)}
          className="h-11 rounded-xl border-stone-200 bg-stone-50"
        />
        <select
          aria-label="Filter by status"
          className="h-11 rounded-xl border border-stone-200 bg-white px-3 text-sm text-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-600"
          value={status}
          onChange={(event) =>
            updateStatus(event.target.value as "all" | "DRAFT" | "SUBMITTED")
          }
        >
          <option value="all">All statuses</option>
          <option value="DRAFT">Draft</option>
          <option value="SUBMITTED">Submitted</option>
        </select>
      </div>

      {query.isPending && <p role="status">Loading decisions...</p>}
      {query.isError && <p role="alert">{query.error.message}</p>}
      {query.data && (
        <>
          {query.data.items.length === 0 ? (
            <Card className="rounded-2xl border-stone-200 p-6">
              <p className="font-medium">No decisions found</p>
              <p className="mt-1 text-sm text-zinc-600">
                Create a decision draft to start tracking it here.
              </p>
            </Card>
          ) : (
            <div className="space-y-3">
              {query.data.items.map((decision) => (
                <Link
                  key={decision.id}
                  to={`/decisions/${decision.id}`}
                  className="block rounded-2xl focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-600"
                >
                  <Card className="flex flex-col gap-3 rounded-2xl border-stone-200 p-5 transition-colors hover:border-violet-300 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                      <h2 className="font-semibold text-slate-950">{decision.title}</h2>
                      <p className="mt-1 line-clamp-2 text-sm text-zinc-600">
                        {decision.problem_statement}
                      </p>
                      <p className="mt-2 text-xs text-zinc-500">
                        Updated {new Date(decision.updated_at).toLocaleString()}
                      </p>
                    </div>
                    <span className="w-fit rounded-full bg-violet-50 px-3 py-1 text-xs font-semibold text-violet-800">
                      {decision.status === "DRAFT" ? "Draft" : "Submitted"}
                    </span>
                  </Card>
                </Link>
              ))}
            </div>
          )}

          <div className="flex items-center justify-between text-sm">
            <p>
              {query.data.total} {query.data.total === 1 ? "decision" : "decisions"}
            </p>
            <div className="flex items-center gap-2">
              <Button
                className="bg-white text-zinc-950 ring-1 ring-zinc-300 hover:bg-zinc-100"
                disabled={page <= 1}
                onClick={() => setPage((value) => value - 1)}
              >
                Previous
              </Button>
              <span>Page {query.data.page} of {Math.max(query.data.pages, 1)}</span>
              <Button
                className="bg-white text-zinc-950 ring-1 ring-zinc-300 hover:bg-zinc-100"
                disabled={page >= query.data.pages}
                onClick={() => setPage((value) => value + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
