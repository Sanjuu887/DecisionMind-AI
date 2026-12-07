import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import {
  understandingApi,
  type ContextChanges,
  type FollowUpQuestion,
  type Understanding,
  type UnderstandingField,
} from "../api/understanding";

type ReviewForm = {
  problem_statement: string;
  actual_decision: string;
  desired_outcome: string;
  context: string;
  alternatives: string;
  constraints: string;
  resources: string;
  assumptions: string;
  assumptions_acknowledged: boolean;
  known_evidence: string;
  domain_override: string;
};

const emptyForm: ReviewForm = {
  problem_statement: "",
  actual_decision: "",
  desired_outcome: "",
  context: "",
  alternatives: "",
  constraints: "",
  resources: "",
  assumptions: "",
  assumptions_acknowledged: false,
  known_evidence: "",
  domain_override: "",
};

function fieldText(field: UnderstandingField): string {
  if (Array.isArray(field.value)) return field.value.join("\n");
  return field.value ?? "";
}

function toLines(value: string): string[] {
  return value.split("\n").map((line) => line.trim()).filter(Boolean);
}

export function UnderstandingPage() {
  const { decisionId = "" } = useParams();
  const queryClient = useQueryClient();
  const hydrated = useRef(false);
  const formDirty = useRef(false);
  const [form, setForm] = useState<ReviewForm>(emptyForm);
  const [error, setError] = useState("");
  const queryKey = ["understanding", decisionId];
  const query = useQuery({
    queryKey,
    queryFn: () => understandingApi.start(decisionId),
    enabled: Boolean(decisionId),
  });

  function hydrate(data: Understanding) {
    formDirty.current = false;
    setForm({
      problem_statement: fieldText(data.fields.original_problem),
      actual_decision: fieldText(data.fields.actual_decision),
      desired_outcome: fieldText(data.fields.objective),
      context: fieldText(data.fields.relevant_context),
      alternatives: fieldText(data.fields.available_alternatives),
      constraints: fieldText(data.fields.constraints),
      resources: fieldText(data.fields.available_resources),
      assumptions: fieldText(data.fields.assumptions),
      assumptions_acknowledged:
        data.fields.assumptions.provenance === "USER_ACKNOWLEDGED_ASSUMPTION",
      known_evidence: fieldText(data.fields.known_evidence),
      domain_override: fieldText(data.fields.domain_override),
    });
  }

  useEffect(() => {
    if (query.data && !hydrated.current) {
      hydrate(query.data);
      hydrated.current = true;
    }
  }, [query.data]);

  const refresh = (data: Understanding) => {
    queryClient.setQueryData(queryKey, data);
  };
  const updateMutation = useMutation({
    mutationFn: (changes: ContextChanges) =>
      understandingApi.updateContext(decisionId, changes),
    onSuccess: (data) => {
      setError("");
      refresh(data);
      hydrate(data);
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "Context could not be saved.");
      void queryClient.invalidateQueries({ queryKey });
    },
  });
  const answerMutation = useMutation({
    mutationFn: ({
      questionId,
      expectedVersion,
      value,
    }: {
      questionId: string;
      expectedVersion: number;
      value: unknown;
    }) => understandingApi.answer(decisionId, questionId, expectedVersion, value),
    onSuccess: (data) => {
      setError("");
      refresh(data);
      if (!formDirty.current) hydrate(data);
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The answer could not be saved.");
      void queryClient.invalidateQueries({ queryKey });
    },
  });
  const skipMutation = useMutation({
    mutationFn: ({
      questionId,
      expectedVersion,
    }: {
      questionId: string;
      expectedVersion: number;
    }) => understandingApi.skip(decisionId, questionId, expectedVersion),
    onSuccess: (data) => {
      setError("");
      refresh(data);
      if (!formDirty.current) hydrate(data);
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The question could not be skipped.");
      void queryClient.invalidateQueries({ queryKey });
    },
  });
  const reassessMutation = useMutation({
    mutationFn: (expectedVersion: number) =>
      understandingApi.reassess(decisionId, expectedVersion),
    onSuccess: (data) => {
      refresh(data);
      if (!formDirty.current) hydrate(data);
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "Understanding could not be reassessed.");
      void queryClient.invalidateQueries({ queryKey });
    },
  });
  const confirmMutation = useMutation({
    mutationFn: (expectedVersion: number) =>
      understandingApi.confirm(decisionId, expectedVersion),
    onSuccess: refresh,
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "Understanding could not be confirmed.");
      void queryClient.invalidateQueries({ queryKey });
    },
  });

  function setField<K extends keyof ReviewForm>(key: K, value: ReviewForm[K]) {
    formDirty.current = true;
    setForm((current) => ({ ...current, [key]: value }));
  }

  function saveContext(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!query.data) return;
    setError("");
    updateMutation.mutate({
      expected_version: query.data.version,
      problem_statement: form.problem_statement,
      actual_decision: form.actual_decision || null,
      desired_outcome: form.desired_outcome || null,
      context: form.context || null,
      alternatives: toLines(form.alternatives),
      constraints: toLines(form.constraints),
      resources: toLines(form.resources),
      assumptions: toLines(form.assumptions),
      assumptions_acknowledged: form.assumptions_acknowledged,
      known_evidence: toLines(form.known_evidence),
      domain_override: form.domain_override || null,
    });
  }

  if (query.isPending) return <p role="status">Loading problem understanding...</p>;
  if (query.isError || !query.data) {
    return (
      <Card className="space-y-4 p-6">
        <h1 className="text-xl font-semibold">Understanding unavailable</h1>
        <p role="alert">{query.error?.message ?? "The decision could not be loaded."}</p>
        <Button onClick={() => void query.refetch()}>Retry</Button>
        <Link className="underline" to="/decisions/history">Return to decision history</Link>
      </Card>
    );
  }

  const data = query.data;
  const hasUnacceptedSuggestions = Object.values(data.fields).some(
    (field) =>
      field.provenance === "SYSTEM_DETECTED" &&
      field.source_detail?.includes("review and save explicitly"),
  );
  const busy =
    updateMutation.isPending ||
    answerMutation.isPending ||
    skipMutation.isPending ||
    reassessMutation.isPending ||
    confirmMutation.isPending;
  const openGaps = data.gaps.filter((gap) => gap.status !== "RESOLVED");
  const openGapIds = new Set(
    data.gaps.filter((gap) => gap.status === "OPEN").map((gap) => gap.id),
  );
  const pendingQuestions = data.questions.filter(
    (question) => question.status === "PENDING" && openGapIds.has(question.gap_id),
  );
  const completedQuestions = data.questions.filter(
    (question) => !pendingQuestions.includes(question),
  );

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header className="space-y-2">
        <p className="text-sm text-zinc-500">Decision preparation · Revision {data.version}</p>
        <h1 className="text-2xl font-semibold">Understand this decision</h1>
        <p className="text-sm text-zinc-600">
          Local semantic review considers your decision and context, with explicit
          checks for essential information. Optional questions can be skipped.
          This preparation step does not produce a recommendation or start analysis.
        </p>
      </header>

      {data.fields.missing_information.source_detail?.includes("unavailable") && (
        <p role="status" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          Local semantic review is unavailable right now. Basic information checks
          are still active; you can review or reassess later.
        </p>
      )}

      <Card className="space-y-3 border-l-4 border-l-zinc-800 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-sm font-semibold">Readiness: {data.readiness_status.replaceAll("_", " ")}</p>
            <p className="mt-1 text-sm text-zinc-600">{data.readiness_explanation}</p>
          </div>
          <div className="flex gap-2">
            <Button
              className="bg-white text-zinc-950 ring-1 ring-zinc-300 hover:bg-zinc-100"
              disabled={busy}
              onClick={() => reassessMutation.mutate(data.version)}
            >
              Reassess
            </Button>
            <Button
              disabled={busy || data.readiness_status !== "READY_FOR_REVIEW"}
              onClick={() => confirmMutation.mutate(data.version)}
            >
              {data.readiness_status === "CONFIRMED" ? "Confirmed" : "Confirm understanding"}
            </Button>
            {data.readiness_status === "CONFIRMED" && (
              <Link
                className="inline-flex h-10 items-center rounded-md bg-zinc-950 px-4 text-sm font-medium text-white hover:bg-zinc-800"
                to={`/decisions/${decisionId}/workspace/workflow`}
              >
                Continue to analysis
              </Link>
            )}
          </div>
        </div>
      </Card>

      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Structured understanding</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <FieldCard label="Original problem" field={data.fields.original_problem} />
          <FieldCard label="Actual decision" field={data.fields.actual_decision} />
          <FieldCard label="Objective" field={data.fields.objective} />
          <FieldCard label="Detected domain" field={data.fields.detected_domain} />
          <FieldCard label="Domain override" field={data.fields.domain_override} />
          <FieldCard label="Relevant context" field={data.fields.relevant_context} />
          <FieldCard label="Constraints" field={data.fields.constraints} />
          <FieldCard label="Available resources" field={data.fields.available_resources} />
          <FieldCard label="Alternatives" field={data.fields.available_alternatives} />
          <FieldCard label="Assumptions" field={data.fields.assumptions} />
          <FieldCard label="Known evidence" field={data.fields.known_evidence} />
        </div>
      </section>

      <section className="space-y-3">
        <div>
          <h2 className="text-lg font-semibold">Information gaps</h2>
          <p className="text-sm text-zinc-600">
            Questions are ordered by impact. Optional gaps can remain documented.
          </p>
        </div>
        {openGaps.length === 0 ? (
          <Card className="p-5 text-sm text-zinc-600">No unresolved information gaps.</Card>
        ) : (
          <div className="space-y-3">
            {openGaps.map((gap) => (
              <Card key={gap.id} className="space-y-2 p-5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold">{gap.category}</span>
                  <span className="rounded bg-zinc-100 px-2 py-1 text-xs">{gap.severity}</span>
                  {gap.status === "DEFERRED" && (
                    <span className="text-xs text-zinc-500">Deferred</span>
                  )}
                  {gap.blocks_readiness && (
                    <span className="text-xs font-medium text-red-700">Blocks readiness</span>
                  )}
                </div>
                <p className="text-sm">{gap.description}</p>
                <p className="text-sm text-zinc-600">{gap.why_it_matters}</p>
                <p className="text-sm text-zinc-600">Suggested resolution: {gap.recommended_resolution}</p>
              </Card>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div>
          <h2 className="text-lg font-semibold">Follow-up questions</h2>
          <p className="text-sm text-zinc-600">Only the current small batch is requested at a time.</p>
        </div>
        {pendingQuestions.length === 0 ? (
          <Card className="p-5 text-sm text-zinc-600">No questions are currently pending.</Card>
        ) : (
          <div className="space-y-3">
            {pendingQuestions.map((question) => (
              <QuestionCard
                key={question.id}
                question={question}
                version={data.version}
                busy={busy}
                onAnswer={(value) =>
                  answerMutation.mutate({
                    questionId: question.id,
                    expectedVersion: data.version,
                    value,
                  })
                }
                onSkip={() =>
                  skipMutation.mutate({
                    questionId: question.id,
                    expectedVersion: data.version,
                  })
                }
              />
            ))}
          </div>
        )}
        {completedQuestions.length > 0 && (
          <details className="rounded-lg border border-zinc-200 bg-white p-4">
            <summary className="cursor-pointer text-sm font-medium">
              Previous questions and answers ({completedQuestions.length})
            </summary>
            <div className="mt-3 space-y-3">
              {completedQuestions.map((question) => (
                <QuestionCard
                  key={question.id}
                  question={question}
                  version={data.version}
                  busy
                  inactive={question.status === "PENDING"}
                  onAnswer={() => undefined}
                  onSkip={() => undefined}
                />
              ))}
            </div>
          </details>
        )}
      </section>

      {data.attachment_guidance.length > 0 && (
        <section className="space-y-3">
          <div>
            <h2 className="text-lg font-semibold">Files that may help</h2>
            <p className="text-sm text-zinc-600">
              File requests are based on this task. Optional files can be skipped;
              the analysis can continue without them.
            </p>
          </div>
          <Card className="space-y-4 p-5">
            <ul className="space-y-3">
              {data.attachment_guidance.map((guidance) => (
                <li
                  key={`${guidance.kind}-${guidance.necessity}-${guidance.reason}`}
                  className="space-y-1"
                >
                  <p className="text-sm font-medium">
                    {guidance.kind === "DOCUMENT" ? "Document" : "Dataset"} ·{" "}
                    {guidance.necessity === "ESSENTIAL" ? "Needed" : "Optional"}
                  </p>
                  <p className="text-sm text-zinc-600">{guidance.reason}</p>
                  {guidance.necessity === "ESSENTIAL" && (
                    <p className="text-sm text-amber-800">
                      Without this source, a reliable result may not be possible.
                      You can continue, but the result may be partial.
                    </p>
                  )}
                </li>
              ))}
            </ul>
            <Link
              className="inline-block text-sm font-medium underline"
              to={`/decisions/${decisionId}`}
            >
              Manage files for this decision
            </Link>
          </Card>
        </section>
      )}

      <section className="space-y-3">
        <div>
          <h2 className="text-lg font-semibold">Review and correct</h2>
          <p className="text-sm text-zinc-600">
            Changes are versioned. Assumptions remain unconfirmed unless you explicitly acknowledge them.
          </p>
        </div>
        <Card className="p-5">
          {hasUnacceptedSuggestions && (
            <p className="mb-4 rounded-md bg-zinc-100 p-3 text-sm text-zinc-700" role="note">
              Suggested values are not saved decision facts. Review or edit them, then save the fields you want to use.
            </p>
          )}
          <form className="space-y-4" onSubmit={saveContext}>
            <ReviewTextArea label="Original problem" value={form.problem_statement} onChange={(v) => setField("problem_statement", v)} required />
            <ReviewTextArea label="Actual decision" value={form.actual_decision} onChange={(v) => setField("actual_decision", v)} />
            <ReviewTextArea label="Desired objective" value={form.desired_outcome} onChange={(v) => setField("desired_outcome", v)} />
            <ReviewTextArea label="Relevant context" value={form.context} onChange={(v) => setField("context", v)} />
            <ReviewTextArea label="Alternatives (one per line)" value={form.alternatives} onChange={(v) => setField("alternatives", v)} />
            <ReviewTextArea label="Constraints (one per line)" value={form.constraints} onChange={(v) => setField("constraints", v)} />
            <ReviewTextArea label="Available resources (one per line)" value={form.resources} onChange={(v) => setField("resources", v)} />
            <ReviewTextArea label="Assumptions (one per line)" value={form.assumptions} onChange={(v) => setField("assumptions", v)} />
            {form.assumptions.trim() && (
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={form.assumptions_acknowledged}
                  onChange={(event) => setField("assumptions_acknowledged", event.target.checked)}
                />
                I acknowledge these as assumptions, not verified facts.
              </label>
            )}
            <ReviewTextArea label="Known evidence or data (one per line)" value={form.known_evidence} onChange={(v) => setField("known_evidence", v)} />
            <div className="space-y-1">
              <label className="text-sm font-medium" htmlFor="domain-override">Domain override (optional; any domain)</label>
              <Input
                id="domain-override"
                value={form.domain_override}
                onChange={(event) => setField("domain_override", event.target.value)}
                maxLength={100}
              />
            </div>
            <Button type="submit" disabled={busy}>
              {updateMutation.isPending ? "Saving..." : "Save corrections"}
            </Button>
          </form>
        </Card>
      </section>
    </div>
  );
}

function FieldCard({ label, field }: { label: string; field: UnderstandingField }) {
  const display = Array.isArray(field.value)
    ? field.value.length ? field.value.join(", ") : "Not provided"
    : field.value || "Not provided";
  return (
    <Card className="space-y-2 p-4">
      <h3 className="text-sm font-semibold">{label}</h3>
      <p className="whitespace-pre-wrap text-sm text-zinc-700">{display}</p>
      <p className="text-xs text-zinc-500">
        Source: {field.provenance.replaceAll("_", " ").toLowerCase()}
        {field.source_detail ? ` · ${field.source_detail}` : ""}
      </p>
    </Card>
  );
}

function ReviewTextArea({
  label,
  value,
  onChange,
  required = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
}) {
  const id = `review-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return (
    <div className="space-y-1">
      <label className="text-sm font-medium" htmlFor={id}>{label}</label>
      <textarea
        id={id}
        className="min-h-20 w-full rounded-md border border-zinc-300 px-3 py-2 text-sm"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        required={required}
        maxLength={20000}
      />
    </div>
  );
}

function QuestionCard({
  question,
  version,
  busy,
  inactive = false,
  onAnswer,
  onSkip,
}: {
  question: FollowUpQuestion;
  version: number;
  busy: boolean;
  inactive?: boolean;
  onAnswer: (value: unknown) => void;
  onSkip: () => void;
}) {
  const [text, setText] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [booleanValue, setBooleanValue] = useState("");

  if (question.status !== "PENDING" || inactive) {
    return (
      <Card className="space-y-2 p-4">
        <p className="text-sm font-medium">{question.question_text}</p>
        <p className="text-xs text-zinc-500">
          {inactive ? "No longer needed" : question.status.toLowerCase()}
        </p>
        {question.status === "ANSWERED" && (
          <p className="whitespace-pre-wrap text-sm text-zinc-700">
            Answer: {Array.isArray(question.answer) ? question.answer.join(", ") : String(question.answer)}
          </p>
        )}
      </Card>
    );
  }

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const type = question.expected_response_type;
    if (type === "BOOLEAN") {
      onAnswer(booleanValue === "true");
    } else if (type === "NUMBER") {
      onAnswer(Number(text));
    } else if (type === "MULTIPLE_CHOICE") {
      onAnswer(selected);
    } else if (type === "SINGLE_CHOICE") {
      onAnswer(text);
    } else {
      onAnswer(text);
    }
  }

  return (
    <Card className="space-y-3 p-5">
      <div>
        <p className="font-medium">{question.question_text}</p>
        <p className="mt-1 text-sm text-zinc-600">{question.purpose}</p>
        <p className="mt-1 text-xs text-zinc-500">
          {question.priority} priority · {question.required ? "Required" : "Optional"}
        </p>
      </div>
      <form className="space-y-3" onSubmit={submit}>
        {question.expected_response_type === "LONG_TEXT" ? (
          <textarea
            aria-label={`Answer: ${question.question_text}`}
            className="min-h-24 w-full rounded-md border border-zinc-300 px-3 py-2 text-sm"
            value={text}
            onChange={(event) => setText(event.target.value)}
            required={question.required}
          />
        ) : question.expected_response_type === "BOOLEAN" ? (
          <select
            aria-label={`Answer: ${question.question_text}`}
            className="h-10 rounded-md border border-zinc-300 px-3 text-sm"
            value={booleanValue}
            onChange={(event) => setBooleanValue(event.target.value)}
            required
          >
            <option value="">Select</option>
            <option value="true">Yes</option>
            <option value="false">No</option>
          </select>
        ) : question.expected_response_type === "SINGLE_CHOICE" ? (
          <select
            aria-label={`Answer: ${question.question_text}`}
            className="h-10 rounded-md border border-zinc-300 px-3 text-sm"
            value={text}
            onChange={(event) => setText(event.target.value)}
            required
          >
            <option value="">Select an option</option>
            {question.available_options.map((option) => <option key={option}>{option}</option>)}
          </select>
        ) : question.expected_response_type === "MULTIPLE_CHOICE" ? (
          <select
            aria-label={`Answer: ${question.question_text}`}
            className="min-h-20 w-full rounded-md border border-zinc-300 px-3 py-2 text-sm"
            multiple
            value={selected}
            onChange={(event) =>
              setSelected(Array.from(event.target.selectedOptions, (option) => option.value))
            }
            required
          >
            {question.available_options.map((option) => <option key={option}>{option}</option>)}
          </select>
        ) : (
          <Input
            aria-label={`Answer: ${question.question_text}`}
            type={
              question.expected_response_type === "NUMBER"
                ? "number"
                : question.expected_response_type === "DATE"
                  ? "date"
                  : "text"
            }
            value={text}
            onChange={(event) => setText(event.target.value)}
            required={question.required}
          />
        )}
        <div className="flex gap-2">
          <Button type="submit" disabled={busy || (version < 1)}>
            Save answer
          </Button>
          {!question.required && (
            <Button
              type="button"
              className="bg-white text-zinc-950 ring-1 ring-zinc-300 hover:bg-zinc-100"
              disabled={busy}
              onClick={onSkip}
            >
              Skip
            </Button>
          )}
        </div>
      </form>
    </Card>
  );
}
