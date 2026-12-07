import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, RefreshCw, Sparkles } from "lucide-react";
import { Link, NavLink, useParams } from "react-router-dom";
import { decisionsApi, type Decision } from "../api/decisions";
import {
  workflowsApi,
  type Workflow,
  type WorkflowEvent,
  type WorkflowSummary,
} from "../api/workflows";
import { understandingApi, type Understanding } from "../api/understanding";
import { documentsApi } from "../api/documents";
import {
  intelligenceApi,
  type DatasetAnalysis,
  type RetrievalResult,
} from "../api/intelligence";
import { resultsApi, type DecisionResult } from "../api/results";
import { AgentDetailsPanel } from "../features/workflows/agent-details-panel";
import { useWorkflowEvents } from "../features/workflows/use-workflow-events";
import { WorkflowStartPanel } from "../features/workflows/workflow-start-panel";
import { WorkflowTimeline } from "../features/workflows/workflow-timeline";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";

const workspaceSections = [
  ["Overview", "overview"],
  ["Progress", "workflow"],
  ["Evidence", "evidence"],
  ["Analysis", "analysis"],
  ["Alternatives", "alternatives"],
  ["Decision", "decision"],
  ["Action Plan", "action-plan"],
] as const;

type WorkspaceSection = (typeof workspaceSections)[number][1];
const WorkflowCanvas = lazy(() =>
  import("../features/workflows/workflow-canvas").then((module) => ({
    default: module.WorkflowCanvas,
  })),
);

export function DecisionWorkspacePage() {
  const { decisionId, "*": wildcardSection } = useParams();
  if (!decisionId) return <DecisionWorkspaceIndexPage />;
  const currentSection = getWorkspaceSection(
    wildcardSection?.split("/")[0],
  );
  return (
    <DecisionWorkspaceDetailPage
      decisionId={decisionId}
      section={currentSection}
    />
  );
}

function DecisionWorkspaceIndexPage() {
  const decisionsQuery = useQuery({
    queryKey: ["decisions", "workspace"],
    queryFn: () => decisionsApi.list({ page: 1, page_size: 50, sort_by: "updated_at", sort_order: "desc" }),
  });

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header>
        <p className="text-sm text-zinc-500">Workspace</p>
        <h1 className="mt-1 text-2xl font-semibold">Decision workspace</h1>
        <p className="mt-2 text-sm text-zinc-600">
          Select a decision to follow its analysis and review the saved results.
        </p>
      </header>
      {decisionsQuery.isPending && <p role="status">Loading decisions...</p>}
      {decisionsQuery.isError && (
        <Card className="p-5">
          <p role="alert" className="text-sm text-red-700">
            {decisionsQuery.error.message}
          </p>
        </Card>
      )}
      {decisionsQuery.data?.items.length === 0 && (
        <Card className="space-y-3 p-5">
          <p className="font-medium">No decisions are available yet.</p>
          <Link className="text-sm underline" to="/decisions/new">
            Create a decision
          </Link>
        </Card>
      )}
      {decisionsQuery.data && decisionsQuery.data.items.length > 0 && (
        <ul className="grid gap-3 md:grid-cols-2">
          {decisionsQuery.data.items.map((decision) => (
            <li key={decision.id}>
              <Link
                to={`/decisions/${decision.id}/workspace/workflow`}
                className="block rounded-lg focus:outline-none focus:ring-2 focus:ring-zinc-950"
              >
                <Card className="h-full p-5 transition-colors hover:border-zinc-400">
                  <div className="flex items-start justify-between gap-3">
                    <h2 className="font-semibold">{decision.title}</h2>
                    <span className="shrink-0 rounded-full bg-zinc-100 px-2.5 py-1 text-xs">
                      {decision.status}
                    </span>
                  </div>
                  <p className="mt-2 line-clamp-3 text-sm text-zinc-600">
                    {decision.problem_statement}
                  </p>
                  <p className="mt-4 text-xs text-zinc-500">
                    Updated {new Date(decision.updated_at).toLocaleString()}
                  </p>
                </Card>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function DecisionWorkspaceDetailPage({
  decisionId,
  section,
}: {
  decisionId: string;
  section: WorkspaceSection;
}) {
  const queryClient = useQueryClient();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const decisionQuery = useQuery({
    queryKey: ["decisions", decisionId],
    queryFn: () => decisionsApi.get(decisionId),
    retry: false,
  });
  const understandingQuery = useQuery({
    queryKey: ["understanding", decisionId],
    queryFn: () => understandingApi.get(decisionId),
    retry: false,
  });
  const workflowListQuery = useQuery({
    queryKey: ["workflows", "decision", decisionId],
    queryFn: () => workflowsApi.listForDecision(decisionId),
    retry: false,
  });

  useEffect(() => {
    const runs = workflowListQuery.data?.items;
    if (!runs) return;
    if (!selectedRunId || !runs.some((run) => run.id === selectedRunId)) {
      setSelectedRunId(runs[0]?.id ?? null);
    }
  }, [selectedRunId, workflowListQuery.data]);

  if (decisionQuery.isPending) {
    return <p role="status">Loading decision workspace...</p>;
  }
  if (decisionQuery.isError || !decisionQuery.data) {
    return (
      <Card className="space-y-4 p-5">
        <h1 className="text-xl font-semibold">Workspace unavailable</h1>
        <p role="alert">
          {decisionQuery.error?.message ?? "The decision could not be loaded."}
        </p>
        <Link className="underline" to="/decisions/history">
          Return to decisions
        </Link>
      </Card>
    );
  }

  const decision = decisionQuery.data;
  const runs = workflowListQuery.data?.items ?? [];
  const selectedSummary =
    runs.find((run) => run.id === selectedRunId) ?? runs[0] ?? null;
  const activeRunExists = runs.some(
    (run) => run.status === "PENDING" || run.status === "RUNNING",
  );
  const canStart = canStartWorkflow(
    decision,
    understandingQuery.data,
  ) && !activeRunExists;

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <Link
        to="/decisions/history"
        className="inline-flex items-center gap-2 text-sm text-zinc-600 hover:text-zinc-950"
      >
        <ArrowLeft aria-hidden="true" className="h-4 w-4" />
        Back to decisions
      </Link>
      <header className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
        <div className="min-w-0">
          <p className="text-sm text-zinc-500">Decision workspace</p>
          <h1 className="mt-1 break-words text-2xl font-semibold">
            {decision.title}
          </h1>
          <p className="mt-2 text-sm text-zinc-600">
            Decision status: <span className="font-medium">{decision.status}</span>
          </p>
        </div>
        <Link
          className="text-sm underline"
          to={`/decisions/${decision.id}/understanding`}
        >
          Problem understanding
        </Link>
      </header>

      <nav
        aria-label="Decision workspace sections"
        className="-mx-1 overflow-x-auto border-b border-zinc-200"
      >
        <ul className="flex min-w-max gap-1 px-1">
          {workspaceSections.map(([label, key]) => (
            <li key={key}>
              <NavLink
                to={`/decisions/${decision.id}/workspace/${key}`}
                className={({ isActive }) =>
                  `block border-b-2 px-3 py-3 text-sm ${
                    isActive
                      ? "border-zinc-950 font-semibold text-zinc-950"
                      : "border-transparent text-zinc-500 hover:text-zinc-950"
                  }`
                }
              >
                {label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>

      {section === "overview" ? (
        <DecisionOverview decision={decision} />
      ) : section === "workflow" ? (
        <>
          {workflowListQuery.isError && (
            <Card className="p-4">
              <p role="alert" className="text-sm text-red-700">
                Workflow history could not be loaded: {workflowListQuery.error.message}
              </p>
            </Card>
          )}
          {workflowListQuery.isPending && (
            <p role="status">Loading workflow history...</p>
          )}
          {selectedSummary && (
            <WorkflowRunView
              key={selectedSummary.id}
              summary={selectedSummary}
              runs={runs}
              onSelectRun={setSelectedRunId}
            />
          )}
          {workflowListQuery.data && !activeRunExists && (
            <WorkflowStartPanel
              decision={decision}
              understanding={understandingQuery.data}
              canStart={canStart}
              onStarted={(workflow) => {
                queryClient.setQueryData(
                  ["workflows", "run", workflow.id],
                  workflow,
                );
                queryClient.setQueryData<{ items: WorkflowSummary[] }>(
                  ["workflows", "decision", decisionId],
                  (current) => ({
                    items: [
                      {
                        id: workflow.id,
                        decision_id: workflow.decision_id,
                        status: workflow.status,
                        created_at: workflow.created_at,
                        started_at: workflow.started_at,
                        completed_at: workflow.completed_at,
                      },
                      ...(current?.items.filter(
                        (run) => run.id !== workflow.id,
                      ) ?? []),
                    ],
                  }),
                );
                setSelectedRunId(workflow.id);
                void queryClient.invalidateQueries({
                  queryKey: ["workflows", "decision", decisionId],
                });
              }}
            />
          )}
        </>
      ) : (
        section === "evidence" ? (
          <EvidenceWorkspace decisionId={decision.id} />
        ) : section === "analysis" ? (
          <DatasetAnalysisWorkspace />
        ) : section === "decision" ? (
          <DecisionResultWorkspace decisionId={decision.id} />
        ) : section === "action-plan" ? (
          <ActionPlanWorkspace decisionId={decision.id} />
        ) : (
          <Card className="p-6">
            <h2 className="text-lg font-semibold">
              {workspaceSections.find(([, key]) => key === section)?.[0]}
            </h2>
            <p className="mt-2 text-sm text-zinc-600">
              This section has no approved synthesis or final decision output in
              the current intelligence batch. No recommendation or action plan
              is fabricated here.
            </p>
          </Card>
        )
      )}
    </div>
  );
}

function WorkflowRunView({
  summary,
  runs,
  onSelectRun,
}: {
  summary: WorkflowSummary;
  runs: WorkflowSummary[];
  onSelectRun: (runId: string) => void;
}) {
  const queryClient = useQueryClient();
  const [events, setEvents] = useState<WorkflowEvent[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [clock, setClock] = useState(Date.now());
  const runQueryKey = useMemo(
    () => ["workflows", "run", summary.id],
    [summary.id],
  );
  const workflowQuery = useQuery({
    queryKey: runQueryKey,
    queryFn: () => workflowsApi.get(summary.id),
    refetchInterval: (query) =>
      query.state.data?.status === "PENDING" ||
      query.state.data?.status === "RUNNING"
        ? 3000
        : false,
  });
  const eventsQuery = useQuery({
    queryKey: ["workflows", "events", summary.id],
    queryFn: () => workflowsApi.events(summary.id),
    enabled: workflowQuery.isSuccess,
  });

  useEffect(() => {
    if (eventsQuery.data) {
      setEvents((current) => mergeEvents(current, eventsQuery.data));
    }
  }, [eventsQuery.data]);
  useEffect(() => {
    if (
      workflowQuery.data?.status !== "PENDING" &&
      workflowQuery.data?.status !== "RUNNING"
    ) {
      return;
    }
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [workflowQuery.data?.status]);

  const onSnapshot = useCallback(
    (workflow: Workflow, persistedEvents: WorkflowEvent[]) => {
      queryClient.setQueryData(runQueryKey, workflow);
      setEvents((current) => mergeEvents(current, persistedEvents));
    },
    [queryClient, runQueryKey],
  );
  const onEvent = useCallback((event: WorkflowEvent) => {
    setEvents((current) => mergeEvents(current, [event]));
  }, []);
  const liveEnabled =
    workflowQuery.data?.status === "PENDING" ||
    workflowQuery.data?.status === "RUNNING";
  const live = useWorkflowEvents(
    summary.id,
    { onSnapshot, onEvent },
    liveEnabled,
  );

  if (workflowQuery.isPending) {
    return <p role="status">Loading persisted workflow state...</p>;
  }
  if (workflowQuery.isError || !workflowQuery.data) {
    return (
      <Card className="space-y-3 p-5">
        <h2 className="font-semibold">Workflow unavailable</h2>
        <p role="alert" className="text-sm text-red-700">
          {workflowQuery.error?.message ?? "The workflow could not be loaded."}
        </p>
        <Button onClick={() => void workflowQuery.refetch()}>Retry</Button>
      </Card>
    );
  }

  const workflow = workflowQuery.data;
  const selectedTask =
    workflow.tasks.find((task) => task.agent_id === selectedAgentId) ?? null;
  const completedTasks = workflow.tasks.filter(
    (task) => task.status === "COMPLETED",
  ).length;
  const elapsed = getElapsedDuration(workflow.started_at, workflow.completed_at, clock);
  const terminal =
    workflow.status !== "PENDING" && workflow.status !== "RUNNING";

  async function refresh() {
    await Promise.all([workflowQuery.refetch(), eventsQuery.refetch()]);
  }

  return (
    <section className="space-y-5">
      {workflow.tasks.length === 0 ? (
        <WorkflowEmptyState />
      ) : (
        <ProcessingExperience workflow={workflow} events={events} />
      )}

      <details className="rounded-lg border border-zinc-200 bg-white p-4">
        <summary className="cursor-pointer text-sm font-medium text-zinc-700">
          Optional developer details
        </summary>
        <div className="mt-4 space-y-4">
          {runs.length > 1 && (
            <label className="flex flex-wrap items-center gap-2 text-sm">
              Previous analysis
              <select
                aria-label="Select workflow run"
                className="max-w-full rounded-md border border-zinc-300 bg-white px-3 py-2"
                value={summary.id}
                onChange={(event) => onSelectRun(event.target.value)}
              >
                {runs.map((run) => (
                  <option key={run.id} value={run.id}>
                    {new Date(run.created_at).toLocaleString()} · {run.status}
                  </option>
                ))}
              </select>
            </label>
          )}
          <Card className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-3">
                <h2 className="text-lg font-semibold">Execution state</h2>
                <WorkflowStatus status={workflow.status} />
              </div>
              <p className="mt-2 text-sm text-zinc-600">
                Started: {workflow.started_at ? new Date(workflow.started_at).toLocaleString() : "Not started"}
                {workflow.started_at && ` · Elapsed: ${elapsed}`}
              </p>
              <p className="mt-1 text-xs text-zinc-500">
                {completedTasks} of {workflow.tasks.length} tasks completed · concurrency {workflow.max_concurrency}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              {!terminal && (
                <span className="text-xs text-zinc-600" role="status">
                  Live updates: {live.connectionState}
                </span>
              )}
              <Button
                className="bg-white text-zinc-950 ring-1 ring-zinc-300 hover:bg-zinc-100"
                disabled={workflowQuery.isFetching || eventsQuery.isFetching}
                onClick={() => void refresh()}
              >
                <RefreshCw aria-hidden="true" className="mr-2 h-4 w-4" />
                Refresh
              </Button>
            </div>
          </Card>
          {live.connectionError && (
            <p role="alert" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              {live.connectionError} Persisted workflow data can still be refreshed.
            </p>
          )}
          {eventsQuery.isError && (
            <p role="alert" className="text-sm text-red-700">
              The persisted event history could not be loaded: {eventsQuery.error.message}
            </p>
          )}
          {workflow.tasks.length > 0 && (
            <Suspense
              fallback={
                <Card className="flex h-96 items-center justify-center text-sm text-zinc-500">
                  Loading technical workflow view...
                </Card>
              }
            >
              <WorkflowCanvas
                workflow={workflow}
                events={events}
                onAgentSelect={setSelectedAgentId}
              />
            </Suspense>
          )}
          <WorkflowTimeline workflow={workflow} events={events} />
        </div>
      </details>

      {selectedTask && (
        <AgentDetailsPanel
          task={selectedTask}
          workflow={workflow}
          events={events}
          onClose={() => setSelectedAgentId(null)}
        />
      )}
    </section>
  );
}

function EvidenceWorkspace({ decisionId }: { decisionId: string }) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<RetrievalResult | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const documentsQuery = useQuery({
    queryKey: ["knowledge-documents"],
    queryFn: documentsApi.list,
  });

  async function retrieve() {
    setPending(true);
    setError("");
    try {
      setResult(await intelligenceApi.retrieve(decisionId, query));
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Evidence retrieval could not be completed.",
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <Card className="space-y-5 p-5 sm:p-6">
      <div>
        <h2 className="text-lg font-semibold">Evidence</h2>
        <p className="mt-2 text-sm text-zinc-600">
          Search only documents attached to this decision. Results come from
          owner-scoped Qdrant evidence points and never invent source citations.
        </p>
      </div>
      {documentsQuery.isPending && <p role="status">Loading attached documents...</p>}
      {documentsQuery.isError && (
        <p role="alert" className="text-sm text-red-700">
          Attached documents could not be loaded.
        </p>
      )}
      {documentsQuery.data?.items.length === 0 && (
        <p className="text-sm text-zinc-600">
          No Knowledge Base documents are available. Attach processed documents
          before evidence retrieval.
        </p>
      )}
      <div className="flex flex-col gap-3 sm:flex-row">
        <input
          aria-label="Evidence query"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search the attached evidence"
          className="h-10 flex-1 rounded-md border border-zinc-300 px-3 text-sm"
        />
        <Button
          disabled={pending || query.trim().length === 0}
          onClick={() => void retrieve()}
        >
          {pending ? "Retrieving..." : "Retrieve evidence"}
        </Button>
      </div>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {result && (
        <div className="space-y-3">
          {result.limitations.map((limitation) => (
            <p key={limitation} className="text-sm text-amber-800">
              {limitation}
            </p>
          ))}
          {result.items.map((item) => (
            <article key={item.chunk_id} className="rounded-md border border-zinc-200 p-4">
              <div className="flex flex-wrap justify-between gap-2">
                <h3 className="font-medium">{item.document_name}</h3>
                <span className="text-xs text-zinc-500">
                  Relevance {item.score.toFixed(3)}
                </span>
              </div>
              <p className="mt-2 whitespace-pre-wrap text-sm text-zinc-700">
                {item.text}
              </p>
              <p className="mt-2 break-all text-xs text-zinc-500">
                {JSON.stringify(item.source)}
              </p>
            </article>
          ))}
        </div>
      )}
    </Card>
  );
}

function DecisionResultWorkspace({ decisionId }: { decisionId: string }) {
  const runs = useQuery({
    queryKey: ["workflows", "decision", decisionId],
    queryFn: () => workflowsApi.listForDecision(decisionId),
  });
  const latest = useQuery({
    queryKey: ["decision-results", "latest", decisionId],
    queryFn: () => resultsApi.latest(decisionId),
    retry: false,
  });
  const queryClient = useQueryClient();
  const generation = useMutation({
    mutationFn: (workflowRunId: string) =>
      resultsApi.generate(decisionId, workflowRunId),
    onSuccess: async (result) => {
      queryClient.setQueryData(
        ["decision-results", "latest", decisionId],
        result,
      );
      await queryClient.invalidateQueries({
        queryKey: ["decision-results", "latest", decisionId],
      });
    },
  });
  const approval = useMutation({
    mutationFn: (approved: boolean) =>
      latest.data
        ? resultsApi.approve(latest.data.id, approved)
        : Promise.reject(new Error("Generate a decision result first.")),
    onSuccess: (result) =>
      queryClient.setQueryData(
        ["decision-results", "latest", decisionId],
        result,
      ),
  });
  const eligibleRun = runs.data?.items.find(
    (run) => run.status === "COMPLETED" || run.status === "PARTIAL",
  );

  return (
    <div className="space-y-5">
      <Card className="p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-sm text-zinc-500">Structured synthesis</p>
            <h2 className="mt-1 text-lg font-semibold">Decision result</h2>
          </div>
          {latest.data && (
            <span className="rounded-full bg-zinc-100 px-3 py-1 text-xs font-medium">
              Version {latest.data.version} · {latest.data.status}
            </span>
          )}
        </div>
        {eligibleRun ? (
          <Button
            className="mt-4"
            disabled={generation.isPending}
            onClick={() => generation.mutate(eligibleRun.id)}
          >
            {generation.isPending
              ? "Generating result..."
              : latest.data
                ? "Regenerate result"
                : "Generate Decision"}
          </Button>
        ) : (
          <p className="mt-4 text-sm text-zinc-600">
            Generate a result only after a workflow reaches COMPLETED or PARTIAL.
          </p>
        )}
        {generation.isError && (
          <p role="alert" className="mt-3 text-sm text-red-700">
            {generation.error.message}
          </p>
        )}
      </Card>

      {latest.isPending && <p role="status">Loading persisted result...</p>}
      {latest.isError && latest.error && (
        <p className="text-sm text-zinc-600">
          No persisted decision result exists yet.
        </p>
      )}
      {latest.data && <DecisionResultSections result={latest.data} />}
      {latest.data && (
        <Card className="space-y-4 p-5 sm:p-6">
          <h2 className="text-lg font-semibold">Human review</h2>
          <p className="text-sm text-zinc-600">
            Consequential actions remain unexecuted until you explicitly approve
            the result and review the action plan.
          </p>
          <div className="flex flex-wrap gap-3">
            <Button
              disabled={approval.isPending}
              onClick={() => approval.mutate(!latest.data.approved)}
            >
              {latest.data.approved
                ? "Withdraw approval"
                : "Approve this result"}
            </Button>
            {latest.data.approved && (
              <span className="inline-flex items-center rounded-full bg-green-50 px-3 py-1 text-xs font-medium text-green-800">
                Approved
              </span>
            )}
          </div>
          {approval.isError && (
            <p role="alert" className="text-sm text-red-700">
              {approval.error.message}
            </p>
          )}
        </Card>
      )}
    </div>
  );
}

function DecisionResultSections({ result }: { result: DecisionResult }) {
  const payload = result.result;
  return (
    <div className="grid gap-4">
      <ResultCard title="Executive Summary">
        <p className="text-sm text-zinc-700">{payload.executive_summary}</p>
        {payload.main_supporting_reasons.length > 0 && (
          <ul className="mt-3 list-inside list-disc text-sm text-zinc-700">
            {payload.main_supporting_reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        )}
        {payload.limitations.map((limitation) => (
          <p key={limitation} className="mt-2 text-xs text-amber-800">
            {limitation}
          </p>
        ))}
      </ResultCard>
      <ResultCard title="Recommended Option">
        <p className="text-lg font-semibold">
          {payload.recommended_alternative ?? "No unique recommendation"}
        </p>
        <p className="mt-2 text-sm text-zinc-700">{payload.final_rationale}</p>
      </ResultCard>
      <ResultCard title="Alternative Comparison">
        {payload.alternative_comparison.length === 0 ? (
          <p className="text-sm text-zinc-500">No alternatives were supplied.</p>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {payload.alternative_comparison.map((alternative) => (
              <Card key={alternative.alternative} className="p-4">
                <h3 className="font-semibold">{alternative.alternative}</h3>
                {[...alternative.advantages, ...alternative.disadvantages].map(
                  (finding) => (
                    <p key={finding} className="mt-2 text-sm text-zinc-700">
                      {finding}
                    </p>
                  ),
                )}
                {alternative.costs_or_resources.map((finding) => (
                  <p key={finding} className="mt-2 text-sm text-zinc-600">
                    {finding}
                  </p>
                ))}
                {alternative.uncertainties.map((uncertainty) => (
                  <p key={uncertainty} className="mt-2 text-xs text-amber-800">
                    {uncertainty}
                  </p>
                ))}
              </Card>
            ))}
          </div>
        )}
      </ResultCard>
      <ResultCard title="Dataset Findings">
        {payload.dataset_findings.length === 0 ? (
          <p className="text-sm text-zinc-500">
            No attached dataset analysis was available.
          </p>
        ) : (
          payload.dataset_findings.map((dataset) => (
            <article
              key={dataset.document_id}
              className="border-t border-zinc-100 py-3 first:border-t-0"
            >
              <h3 className="font-medium">{dataset.document_name}</h3>
              <p className="mt-1 text-sm text-zinc-600">
                {dataset.format.toUpperCase()} · {dataset.row_count} rows ·{" "}
                {dataset.column_count} columns
                {dataset.missing_values !== undefined &&
                  ` · ${dataset.missing_values} missing values`}
                {dataset.duplicate_rows !== undefined &&
                  ` · ${dataset.duplicate_rows} duplicate rows`}
              </p>
              {dataset.warnings.map((warning) => (
                <p key={warning} className="mt-2 text-xs text-amber-800">
                  {warning}
                </p>
              ))}
              {dataset.columns?.flatMap((column) =>
                (column.grouped_statistics ?? []).map((group) => (
                  <div
                    key={`${column.name}-${group.group_by}`}
                    className="mt-3 rounded-md bg-zinc-50 p-3"
                  >
                    <p className="text-sm font-medium">
                      {column.name}, grouped by {group.group_by}
                    </p>
                    <ul className="mt-1 space-y-1 text-sm text-zinc-600">
                      {group.groups.map((item) => (
                        <li key={item.value}>
                          {item.value}: mean {item.mean}, range {item.min} to{" "}
                          {item.max} ({item.count} rows)
                        </li>
                      ))}
                    </ul>
                  </div>
                )),
              )}
            </article>
          ))
        )}
      </ResultCard>
      <ResultCard title="Evidence and Sources">
        {payload.evidence_and_sources.length === 0 ? (
          <p className="text-sm text-zinc-500">
            No approved evidence references were returned.
          </p>
        ) : (
          payload.evidence_and_sources.map((reference, index) => (
            <article key={`${reference.document_id ?? "source"}-${index}`} className="border-t border-zinc-100 py-3 first:border-t-0">
              <p className="text-sm font-medium">
                {reference.document_name ?? "Document reference"}
              </p>
              {reference.excerpt && (
                <p className="mt-1 whitespace-pre-wrap text-sm text-zinc-600">
                  {reference.excerpt}
                </p>
              )}
            </article>
          ))
        )}
      </ResultCard>
      <ResultCard title="Risks and Limitations">
        {payload.risks_and_limitations.length === 0 ? (
          <p className="text-sm text-zinc-500">No persisted risk findings.</p>
        ) : (
          payload.risks_and_limitations.map((risk, index) => (
            <article key={index} className="border-t border-zinc-100 py-3 first:border-t-0">
              {typeof risk === "string" && (
                <p className="text-sm text-zinc-700">{risk}</p>
              )}
              {typeof risk.title === "string" && (
                <h3 className="font-medium">{risk.title}</h3>
              )}
              {typeof risk.description === "string" && (
                <p className="text-sm text-zinc-700">{risk.description}</p>
              )}
              {typeof risk.limitation === "string" && (
                <p className="text-sm text-zinc-700">{risk.limitation}</p>
              )}
              {typeof risk.mitigation === "string" && (
                <p className="mt-1 text-sm text-zinc-600">
                  Possible mitigation: {risk.mitigation}
                </p>
              )}
              {typeof risk === "object" &&
                risk !== null &&
                !["title", "description", "limitation", "mitigation"].some(
                  (key) => typeof risk[key] === "string",
                ) && (
                  <p className="text-sm text-zinc-700">
                    This finding needs review alongside its supporting evidence.
                  </p>
                )}
            </article>
          ))
        )}
      </ResultCard>
      <ResultCard title="Assumptions and Uncertainty">
        {payload.assumptions.length === 0 && payload.uncertainties.length === 0 ? (
          <p className="text-sm text-zinc-500">
            No assumptions or unresolved uncertainties were supplied.
          </p>
        ) : (
          <>
            {payload.assumptions.map((assumption, index) => (
              <article key={index} className="border-t border-zinc-100 py-3 first:border-t-0">
                {typeof assumption.assumption === "string" && (
                  <p className="text-sm text-zinc-700">
                    {assumption.assumption}
                  </p>
                )}
                {typeof assumption.why_needed === "string" && (
                  <p className="mt-1 text-xs text-zinc-600">
                    Why it matters: {assumption.why_needed}
                  </p>
                )}
                {typeof assumption.missing_information === "string" && (
                  <p className="mt-1 text-xs text-zinc-600">
                    Missing information: {assumption.missing_information}
                  </p>
                )}
              </article>
            ))}
            {payload.uncertainties.map((uncertainty) => (
              <p key={uncertainty} className="text-sm text-amber-800">
                {uncertainty}
              </p>
            ))}
          </>
        )}
      </ResultCard>
      <ResultCard title="Final Rationale">
        <p className="text-sm text-zinc-700">{payload.final_rationale}</p>
      </ResultCard>
      <ResultCard title="Trust Assessment">
        {Object.entries(payload.trust_assessment ?? {}).filter(
          ([key]) => key !== "limitations",
        ).length === 0 ? (
          <p className="text-sm text-zinc-500">
            No trust assessment is available for this result.
          </p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2">
            {Object.entries(payload.trust_assessment ?? {})
              .filter(([key]) => key !== "limitations")
              .map(([key, value]) => (
                <div key={key} className="rounded-md bg-zinc-50 p-3">
                  <p className="text-xs uppercase tracking-wide text-zinc-500">
                    {key.replaceAll("_", " ")}
                  </p>
                  <p className="mt-1 text-sm font-medium">{String(value)}</p>
                </div>
              ))}
          </div>
        )}
        {Array.isArray(payload.trust_assessment?.limitations) &&
          payload.trust_assessment.limitations.length > 0 && (
            <ul className="mt-3 list-inside list-disc text-xs text-amber-800">
              {payload.trust_assessment.limitations.map((limitation) =>
                String(limitation),
              ).map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          )}
      </ResultCard>
    </div>
  );
}

function ActionPlanWorkspace({ decisionId }: { decisionId: string }) {
  const latest = useQuery({
    queryKey: ["decision-results", "latest", decisionId],
    queryFn: () => resultsApi.latest(decisionId),
    retry: false,
  });
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(latest.data?.action_plan ?? []);
  useEffect(() => {
    if (latest.data) setDraft(latest.data.action_plan);
  }, [latest.data]);
  const save = useMutation({
    mutationFn: (actions: typeof draft) =>
      latest.data
        ? resultsApi.updateActionPlan(latest.data.id, actions)
        : Promise.reject(new Error("Generate a decision result first.")),
    onSuccess: async (result) => {
      setEditing(false);
      queryClient.setQueryData(
        ["decision-results", "latest", decisionId],
        result,
      );
    },
  });
  const [outcomeStatus, setOutcomeStatus] = useState<
    "NOT_REPORTED" | "IN_PROGRESS" | "SUCCEEDED" | "PARTIAL" | "FAILED"
  >(latest.data?.outcome_status ?? "NOT_REPORTED");
  const [outcomeNotes, setOutcomeNotes] = useState(
    latest.data?.outcome_notes ?? "",
  );
  useEffect(() => {
    if (latest.data) {
      setOutcomeStatus(latest.data.outcome_status);
      setOutcomeNotes(latest.data.outcome_notes ?? "");
    }
  }, [latest.data]);
  const outcomeMutation = useMutation({
    mutationFn: () =>
      latest.data
        ? resultsApi.updateOutcome(
            latest.data.id,
            outcomeStatus,
            outcomeNotes.trim() || null,
          )
        : Promise.reject(new Error("Generate a decision result first.")),
    onSuccess: (result) =>
      queryClient.setQueryData(
        ["decision-results", "latest", decisionId],
        result,
      ),
  });

  if (latest.isPending) return <p role="status">Loading action plan...</p>;
  if (latest.isError || !latest.data) {
    return (
      <Card className="p-6">
        <p className="text-sm text-zinc-600">
          Generate a decision result before creating or editing an action plan.
        </p>
      </Card>
    );
  }

  return (
    <Card className="space-y-4 p-5 sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Action Plan</h2>
        <Button
          className="bg-white text-zinc-950 ring-1 ring-zinc-300 hover:bg-zinc-100"
          onClick={() => setEditing((value) => !value)}
        >
          {editing ? "Cancel" : "Edit plan"}
        </Button>
      </div>
      {draft.map((action, index) => (
        <article key={action.action_id} className="rounded-md border border-zinc-200 p-4">
          {editing ? (
            <div className="space-y-2">
              <input
                aria-label={`Action ${index + 1} title`}
                className="h-10 w-full rounded-md border border-zinc-300 px-3 text-sm"
                value={action.title}
                onChange={(event) =>
                  setDraft((current) =>
                    current.map((item, itemIndex) =>
                      itemIndex === index
                        ? { ...item, title: event.target.value }
                        : item,
                    ),
                  )
                }
              />
              <textarea
                aria-label={`Action ${index + 1} description`}
                className="min-h-20 w-full rounded-md border border-zinc-300 px-3 py-2 text-sm"
                value={action.description}
                onChange={(event) =>
                  setDraft((current) =>
                    current.map((item, itemIndex) =>
                      itemIndex === index
                        ? { ...item, description: event.target.value }
                        : item,
                    ),
                  )
                }
              />
            </div>
          ) : (
            <>
              <div className="flex justify-between gap-3">
                <h3 className="font-semibold">{action.title}</h3>
                <span className="text-xs text-zinc-500">{action.priority}</span>
              </div>
              <p className="mt-2 text-sm text-zinc-700">{action.description}</p>
              <p className="mt-2 text-xs text-zinc-500">
                Timeframe: {action.suggested_timeframe}
              </p>
            </>
          )}
        </article>
      ))}
      <section className="space-y-3 border-t border-zinc-200 pt-4">
        <h3 className="font-semibold">Outcome tracking</h3>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1 text-sm">
            <span className="font-medium">Outcome status</span>
            <select
              className="h-10 w-full rounded-md border border-zinc-300 bg-white px-3"
              value={outcomeStatus}
              onChange={(event) =>
                setOutcomeStatus(
                  event.target.value as typeof outcomeStatus,
                )
              }
            >
              <option value="NOT_REPORTED">Not reported</option>
              <option value="IN_PROGRESS">In progress</option>
              <option value="SUCCEEDED">Succeeded</option>
              <option value="PARTIAL">Partial outcome</option>
              <option value="FAILED">Failed</option>
            </select>
          </label>
          <label className="space-y-1 text-sm">
            <span className="font-medium">Outcome notes</span>
            <input
              className="h-10 w-full rounded-md border border-zinc-300 px-3"
              value={outcomeNotes}
              onChange={(event) => setOutcomeNotes(event.target.value)}
              placeholder="Record actual results or limitations"
            />
          </label>
        </div>
        <Button
          disabled={outcomeMutation.isPending}
          onClick={() => outcomeMutation.mutate()}
        >
          {outcomeMutation.isPending ? "Saving outcome..." : "Save outcome"}
        </Button>
        {outcomeMutation.isError && (
          <p role="alert" className="text-sm text-red-700">
            {outcomeMutation.error.message}
          </p>
        )}
      </section>
      {editing && (
        <Button disabled={save.isPending} onClick={() => save.mutate(draft)}>
          {save.isPending ? "Saving..." : "Save action plan"}
        </Button>
      )}
      {save.isError && (
        <p role="alert" className="text-sm text-red-700">
          {save.error.message}
        </p>
      )}
    </Card>
  );
}

function ResultCard({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <Card className="p-5 sm:p-6">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="mt-3">{children}</div>
    </Card>
  );
}

function DatasetAnalysisWorkspace() {
  const [documentId, setDocumentId] = useState("");
  const [result, setResult] = useState<DatasetAnalysis | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const documentsQuery = useQuery({
    queryKey: ["knowledge-documents"],
    queryFn: documentsApi.list,
  });
  const datasets =
    documentsQuery.data?.items.filter(
      (document) =>
        document.category === "DATASET" &&
        document.processing_status === "READY",
    ) ?? [];

  async function analyze() {
    setPending(true);
    setError("");
    try {
      setResult(await intelligenceApi.analyze(documentId));
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Dataset analysis could not be completed.",
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <Card className="space-y-5 p-5 sm:p-6">
      <div>
        <h2 className="text-lg font-semibold">Dataset analysis</h2>
        <p className="mt-2 text-sm text-zinc-600">
          Deterministic CSV/XLSX analysis of owner-owned datasets. Original
          files are not modified.
        </p>
      </div>
      {documentsQuery.isPending && <p role="status">Loading datasets...</p>}
      {documentsQuery.isError && (
        <p role="alert" className="text-sm text-red-700">
          Knowledge Base data could not be loaded.
        </p>
      )}
      {datasets.length === 0 && !documentsQuery.isPending && (
        <p className="text-sm text-zinc-600">
          No processed CSV or XLSX datasets are available.
        </p>
      )}
      {datasets.length > 0 && (
        <div className="flex flex-col gap-3 sm:flex-row">
          <select
            aria-label="Select dataset"
            value={documentId}
            onChange={(event) => setDocumentId(event.target.value)}
            className="h-10 flex-1 rounded-md border border-zinc-300 bg-white px-3 text-sm"
          >
            <option value="">Select a dataset</option>
            {datasets.map((dataset) => (
              <option key={dataset.id} value={dataset.id}>
                {dataset.original_filename}
              </option>
            ))}
          </select>
          <Button
            disabled={!documentId || pending}
            onClick={() => void analyze()}
          >
            {pending ? "Analyzing..." : "Analyze dataset"}
          </Button>
        </div>
      )}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {result && (
        <section className="space-y-4">
          <h3 className="font-semibold">{result.document_name}</h3>
          <p className="text-sm text-zinc-600">
            {result.format} · {result.row_count} rows · {result.column_count} columns
          </p>
          <div className="grid gap-3 sm:grid-cols-3">
            <Card className="p-4">
              <p className="text-xs text-zinc-500">Missing cells</p>
              <p className="mt-1 text-xl font-semibold">{result.missing_values}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-zinc-500">Duplicate rows</p>
              <p className="mt-1 text-xl font-semibold">{result.duplicate_rows}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-zinc-500">Warnings</p>
              <p className="mt-1 text-xl font-semibold">{result.warnings.length}</p>
            </Card>
          </div>
          {result.warnings.length > 0 && (
            <ul className="list-inside list-disc text-sm text-amber-800">
              {result.warnings.map((warning) => <li key={warning}>{warning}</li>)}
            </ul>
          )}
          <pre className="max-h-96 overflow-auto rounded-md bg-zinc-50 p-4 text-xs">
            {JSON.stringify(result.columns, null, 2)}
          </pre>
        </section>
      )}
    </Card>
  );
}

function DecisionOverview({ decision }: { decision: Decision }) {
  return (
    <Card className="space-y-5 p-5 sm:p-6">
      <section>
        <h2 className="font-semibold">Decision to make</h2>
        <p className="mt-2 whitespace-pre-wrap text-sm text-zinc-700">
          {decision.problem_statement}
        </p>
      </section>
      {decision.desired_outcome && (
        <section>
          <h2 className="font-semibold">Desired outcome</h2>
          <p className="mt-2 whitespace-pre-wrap text-sm text-zinc-700">
            {decision.desired_outcome}
          </p>
        </section>
      )}
      {decision.context && (
        <section>
          <h2 className="font-semibold">Context</h2>
          <p className="mt-2 whitespace-pre-wrap text-sm text-zinc-700">
            {decision.context}
          </p>
        </section>
      )}
      <p className="text-xs text-zinc-500">
        Decision updated {new Date(decision.updated_at).toLocaleString()}
      </p>
    </Card>
  );
}

function ProcessingExperience({
  workflow,
  events,
}: {
  workflow: Workflow;
  events: WorkflowEvent[];
}) {
  const status = workflow.status;
  const latest = events.at(-1);
  const message =
    status === "PENDING"
      ? "Preparing your workspace."
      : status === "RUNNING"
        ? latest?.event_type === "task.started"
          ? "Analyzing relevant information."
          : latest?.event_type === "task.retrying"
            ? "Checking the results and retrying carefully."
            : "Understanding your request."
        : status === "COMPLETED"
          ? "Analysis complete. Review the saved results before making a decision."
          : status === "PARTIAL"
            ? "Some findings are ready, with uncertainties noted."
            : status === "NOT_CONFIGURED"
              ? "The analysis cannot run until a local capability is available."
              : status === "FAILED" || status === "INTERRUPTED"
                ? "The analysis could not be completed. Review the saved details or try again."
                : "The analysis is waiting for a required step.";

  return (
    <Card className="flex min-h-72 flex-col items-center justify-center p-8 text-center">
      <div
        className={`relative flex h-28 w-28 items-center justify-center rounded-full ${
          status === "RUNNING" || status === "PENDING"
            ? "bg-zinc-100 motion-safe:animate-pulse"
            : status === "COMPLETED"
              ? "bg-green-50"
              : "bg-zinc-100"
        }`}
        aria-label={message}
      >
        <div
          className={`absolute inset-3 rounded-full border ${
            status === "RUNNING"
              ? "border-zinc-950 motion-safe:animate-spin"
              : "border-zinc-300"
          }`}
        />
        <Sparkles
          aria-hidden="true"
          className={`h-8 w-8 ${
            status === "COMPLETED" ? "text-green-700" : "text-zinc-900"
          }`}
        />
      </div>
      <h2 className="mt-5 text-xl font-semibold">{message}</h2>
      <p className="mt-2 max-w-md text-sm text-zinc-600">
        {status === "COMPLETED"
          ? "Open the Decision tab to review the explanation, evidence and next steps."
          : status === "PARTIAL"
            ? "Missing or failed findings are shown explicitly; no unsupported conclusion is presented as certain."
            : "You can leave this page and return later. Progress is saved."}
      </p>
    </Card>
  );
}

function WorkflowEmptyState() {
  return (
    <Card className="p-6">
      <h2 className="font-semibold">No analysis has started yet</h2>
      <p className="mt-2 text-sm text-zinc-600">
        Prepare the analysis when you are ready to continue.
      </p>
    </Card>
  );
}

function WorkflowStatus({ status }: { status: Workflow["status"] }) {
  const classes =
    status === "COMPLETED"
      ? "bg-green-50 text-green-800"
      : status === "FAILED" || status === "PARTIAL"
        ? "bg-red-50 text-red-800"
        : status === "NOT_CONFIGURED"
          ? "bg-amber-50 text-amber-900"
          : "bg-zinc-100 text-zinc-700";
  return (
    <span className={`rounded-full px-3 py-1 text-xs font-medium ${classes}`}>
      {status.replaceAll("_", " ")}
    </span>
  );
}

function canStartWorkflow(
  decision: Decision,
  understanding: Understanding | undefined,
): boolean {
  if (!understanding || decision.status !== "DRAFT") return false;
  if (
    understanding.readiness_status !== "CONFIRMED" ||
    !understanding.confirmed_at
  ) {
    return false;
  }
  const confirmedAt = new Date(understanding.confirmed_at).getTime();
  const decisionUpdatedAt = new Date(decision.updated_at).getTime();
  return Number.isFinite(confirmedAt) && confirmedAt > decisionUpdatedAt;
}

function getWorkspaceSection(value: string | undefined): WorkspaceSection {
  const found = workspaceSections.find(([, key]) => key === value);
  return found?.[1] ?? "workflow";
}

function mergeEvents(
  current: WorkflowEvent[],
  incoming: WorkflowEvent[],
): WorkflowEvent[] {
  const byId = new Map(current.map((event) => [event.id, event] as const));
  for (const event of incoming) byId.set(event.id, event);
  return [...byId.values()].sort((left, right) => {
    const timeOrder =
      new Date(left.created_at).getTime() - new Date(right.created_at).getTime();
    return timeOrder || left.id.localeCompare(right.id);
  });
}

function getElapsedDuration(
  startedAt: string | null,
  completedAt: string | null,
  now: number,
): string {
  if (!startedAt) return "Not started";
  const start = new Date(startedAt).getTime();
  const end = completedAt ? new Date(completedAt).getTime() : now;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) {
    return "Not available";
  }
  const seconds = Math.floor((end - start) / 1000);
  const minutes = Math.floor(seconds / 60);
  return `${minutes}m ${seconds % 60}s`;
}
