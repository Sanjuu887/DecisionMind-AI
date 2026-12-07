import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { decisionsApi, type Decision, type DecisionInput } from "../api/decisions";
import { documentsApi } from "../api/documents";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import { Input } from "../components/ui/input";

export function DecisionEditorPage() {
  const { decisionId } = useParams();
  const query = useQuery({
    queryKey: ["decisions", decisionId],
    queryFn: () => decisionsApi.get(decisionId!),
    enabled: Boolean(decisionId),
    retry: false,
  });

  if (decisionId && query.isPending) {
    return <p role="status">Loading decision...</p>;
  }
  if (decisionId && query.isError) {
    return (
      <Card className="p-6">
        <p role="alert">{query.error.message}</p>
        <Link className="mt-4 inline-block underline" to="/decisions/history">
          Return to decision history
        </Link>
      </Card>
    );
  }

  if (!decisionId) {
    return <NaturalLanguageDecisionForm />;
  }

  return (
    <DecisionForm
      key={decisionId ?? "new"}
      initialDecision={query.data ?? null}
    />
  );
}

function NaturalLanguageDecisionForm() {
  const [problem, setProblem] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: async () => {
      const cleaned = problem.trim();
      if (!cleaned) throw new Error("Describe the problem or question you want to work through.");
      const titleSource = cleaned.split(/[.!?\n]/)[0].trim();
      const title =
        titleSource.length > 200
          ? `${titleSource.slice(0, 197)}...`
          : titleSource;
      const decision = await decisionsApi.create({
        title: title || "New decision",
        problem_statement: cleaned,
        desired_outcome: null,
        context: null,
        alternatives: [],
        constraints: [],
        resources: [],
        assumptions: [],
        assumptions_acknowledged: false,
        known_evidence: [],
        domain_override: null,
      });
      for (const file of files) {
        const document = await documentsApi.upload(file);
        if (document.processing_status === "READY") {
          await documentsApi.attach(decision.id, document.id);
        }
      }
      return decision;
    },
    onSuccess: async (decision) => {
      await queryClient.invalidateQueries({ queryKey: ["decisions"] });
      await queryClient.invalidateQueries({ queryKey: ["knowledge-documents"] });
      navigate(`/decisions/${decision.id}/understanding`);
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The problem could not be submitted.");
    },
  });

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <header>
        <p className="text-sm text-zinc-500">Decision workspace</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">
          What would you like to work through?
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-6 text-zinc-600">
          Describe the problem in your own words. You can include context, goals,
          constraints and alternatives. File attachments are optional.
        </p>
      </header>
      <Card className="space-y-5 p-5 sm:p-7">
        <textarea
          aria-label="Describe your problem"
          value={problem}
          onChange={(event) => setProblem(event.target.value)}
          placeholder="For example: Which of these career options is best for me, given my family budget and long-term goals?"
          className="min-h-48 w-full resize-y rounded-xl border border-zinc-300 bg-white px-4 py-4 text-base leading-7 outline-none focus:border-zinc-950 focus:ring-4 focus:ring-zinc-950/10"
          maxLength={10000}
        />
        <div className="space-y-2">
          <label className="text-sm font-medium" htmlFor="natural-language-files">
            Optional evidence or data
          </label>
          <input
            id="natural-language-files"
            type="file"
            multiple
            accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
            className="block w-full text-sm text-zinc-600 file:mr-3 file:rounded-md file:border-0 file:bg-zinc-950 file:px-4 file:py-2 file:text-sm file:font-medium file:text-white"
            onChange={(event) => setFiles(Array.from(event.target.files ?? []))}
          />
          {files.length > 0 && (
            <p className="text-xs text-zinc-500">
              {files.length} file{files.length === 1 ? "" : "s"} selected
            </p>
          )}
        </div>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <Button
            disabled={!problem.trim() || mutation.isPending}
            onClick={() => {
              setError("");
              mutation.mutate();
            }}
          >
            {mutation.isPending ? "Preparing..." : "Understand this problem"}
          </Button>
          <span className="text-xs text-zinc-500">
            The next step asks only for missing context.
          </span>
        </div>
      </Card>
    </div>
  );
}

function DecisionForm({ initialDecision }: { initialDecision: Decision | null }) {
  const [title, setTitle] = useState(initialDecision?.title ?? "");
  const [problem, setProblem] = useState(initialDecision?.problem_statement ?? "");
  const [outcome, setOutcome] = useState(initialDecision?.desired_outcome ?? "");
  const [context, setContext] = useState(initialDecision?.context ?? "");
  const [alternatives, setAlternatives] = useState(
    initialDecision?.alternatives.join("\n") ?? "",
  );
  const [constraints, setConstraints] = useState(
    initialDecision?.constraints.join("\n") ?? "",
  );
  const [resources, setResources] = useState(
    initialDecision?.resources.join("\n") ?? "",
  );
  const [assumptions, setAssumptions] = useState(
    initialDecision?.assumptions.join("\n") ?? "",
  );
  const [assumptionsAcknowledged, setAssumptionsAcknowledged] = useState(
    initialDecision?.assumptions_acknowledged ?? false,
  );
  const [knownEvidence, setKnownEvidence] = useState(
    initialDecision?.known_evidence.join("\n") ?? "",
  );
  const [domainOverride, setDomainOverride] = useState(
    initialDecision?.domain_override ?? "",
  );
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const readOnly = initialDecision?.status === "SUBMITTED";

  const saveMutation = useMutation({
    mutationFn: async (submitAfterSave: boolean) => {
      const input: DecisionInput = {
        title,
        problem_statement: problem,
        desired_outcome: outcome || null,
        context: context || null,
        alternatives: alternatives
          .split("\n")
          .map((item) => item.trim())
          .filter(Boolean),
        constraints: toLines(constraints),
        resources: toLines(resources),
        assumptions: toLines(assumptions),
        assumptions_acknowledged: assumptionsAcknowledged,
        known_evidence: toLines(knownEvidence),
        domain_override: domainOverride.trim() || null,
      };
      const saved = initialDecision
        ? await decisionsApi.update(initialDecision.id, input)
        : await decisionsApi.create(input);
      return submitAfterSave ? decisionsApi.submit(saved.id) : saved;
    },
    onSuccess: async (decision) => {
      setError("");
      await queryClient.invalidateQueries({ queryKey: ["decisions"] });
      if (decision.id !== initialDecision?.id || decision.status === "SUBMITTED") {
        navigate(`/decisions/${decision.id}`, { replace: true });
      }
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The decision could not be saved.");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => decisionsApi.delete(initialDecision!.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["decisions"] });
      navigate("/decisions/history", { replace: true });
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The decision could not be deleted.");
    },
  });

  function submitForm(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    saveMutation.mutate(false);
  }

  function submitDecision() {
    setError("");
    saveMutation.mutate(true);
  }

  if (readOnly) {
    return (
      <div className="space-y-6">
        <div>
          <p className="text-sm text-zinc-500">Submitted decision</p>
          <h1 className="mt-1 text-2xl font-semibold">{initialDecision.title}</h1>
        </div>
        <DecisionDetails decision={initialDecision} />
        <div className="flex flex-wrap gap-4">
          <Link
            className="text-sm underline"
            to={`/decisions/${initialDecision.id}/workspace/workflow`}
          >
            Open Decision Workspace
          </Link>
          <Link className="text-sm underline" to="/decisions/history">
            Back to decision history
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <p className="text-sm text-zinc-500">
          {initialDecision ? "Draft decision" : "Decision workspace"}
        </p>
        <h1 className="mt-1 text-2xl font-semibold">
          {initialDecision ? "Edit decision" : "New decision"}
        </h1>
        <p className="mt-2 text-sm text-zinc-600">
          Save a draft to continue later, or submit it when the details are ready.
        </p>
      </div>

      <Card className="p-6">
        <form className="space-y-5" onSubmit={submitForm}>
          <TextField
            id="decision-title"
            label="Decision title"
            required
            value={title}
            onChange={setTitle}
            maxLength={200}
          />
          <TextAreaField
            id="decision-problem"
            label="What decision needs to be made?"
            required
            value={problem}
            onChange={setProblem}
            maxLength={10000}
          />
          <TextAreaField
            id="decision-outcome"
            label="Desired outcome"
            value={outcome}
            onChange={setOutcome}
            maxLength={5000}
          />
          <TextAreaField
            id="decision-context"
            label="Relevant context"
            value={context}
            onChange={setContext}
            maxLength={20000}
          />
          <TextAreaField
            id="decision-alternatives"
            label="Alternatives (one per line)"
            value={alternatives}
            onChange={setAlternatives}
            maxLength={10000}
          />
          <TextAreaField
            id="decision-constraints"
            label="Constraints (optional, one per line)"
            value={constraints}
            onChange={setConstraints}
            maxLength={5000}
          />
          <TextAreaField
            id="decision-resources"
            label="Available resources (optional, one per line)"
            value={resources}
            onChange={setResources}
            maxLength={5000}
          />
          <TextAreaField
            id="decision-assumptions"
            label="Assumptions (optional, one per line)"
            value={assumptions}
            onChange={setAssumptions}
            maxLength={5000}
          />
          {assumptions.trim() && (
            <label className="flex items-start gap-2 text-sm text-zinc-700">
              <input
                type="checkbox"
                checked={assumptionsAcknowledged}
                onChange={(event) => setAssumptionsAcknowledged(event.target.checked)}
              />
              I acknowledge these as assumptions, not verified facts.
            </label>
          )}
          <TextAreaField
            id="decision-evidence"
            label="Known evidence or data (optional, one per line)"
            value={knownEvidence}
            onChange={setKnownEvidence}
            maxLength={5000}
          />
          <TextField
            id="decision-domain"
            label="Domain override (optional)"
            value={domainOverride}
            onChange={setDomainOverride}
            maxLength={100}
          />

          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}

          <div className="flex flex-wrap gap-3">
            <Button type="submit" disabled={saveMutation.isPending}>
              {saveMutation.isPending ? "Saving..." : "Save draft"}
            </Button>
            <Button
              type="button"
              className="bg-white text-zinc-950 ring-1 ring-zinc-300 hover:bg-zinc-100"
              disabled={saveMutation.isPending}
              onClick={submitDecision}
            >
              Submit decision
            </Button>
            {initialDecision && (
              <Button
                type="button"
                className="ml-auto bg-white text-red-700 ring-1 ring-red-200 hover:bg-red-50"
                disabled={deleteMutation.isPending}
                onClick={() => deleteMutation.mutate()}
              >
                Delete draft
              </Button>
            )}
            {initialDecision && (
              <Link
                className="inline-flex h-10 items-center rounded-md px-4 text-sm underline"
                to={`/decisions/${initialDecision.id}/understanding`}
              >
                Understand this decision
              </Link>
            )}
          </div>
        </form>
      </Card>
      {initialDecision && (
        <DecisionAttachments decisionId={initialDecision.id} />
      )}
    </div>
  );
}

function DecisionAttachments({ decisionId }: { decisionId: string }) {
  const [documentId, setDocumentId] = useState("");
  const [error, setError] = useState("");
  const queryClient = useQueryClient();
  const availableQuery = useQuery({
    queryKey: ["knowledge-documents"],
    queryFn: documentsApi.list,
  });
  const attachedQuery = useQuery({
    queryKey: ["decisions", decisionId, "documents"],
    queryFn: () => documentsApi.attachedToDecision(decisionId),
  });
  const attachMutation = useMutation({
    mutationFn: () => documentsApi.attach(decisionId, documentId),
    onSuccess: async () => {
      setDocumentId("");
      setError("");
      await queryClient.invalidateQueries({
        queryKey: ["decisions", decisionId, "documents"],
      });
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The document could not be attached.");
    },
  });
  const detachMutation = useMutation({
    mutationFn: (id: string) => documentsApi.detach(decisionId, id),
    onSuccess: async () => {
      setError("");
      await queryClient.invalidateQueries({
        queryKey: ["decisions", decisionId, "documents"],
      });
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The document could not be detached.");
    },
  });
  const attached = attachedQuery.data?.items ?? [];
  const attachedIds = new Set(attached.map((document) => document.id));
  const available = (availableQuery.data?.items ?? []).filter(
    (document) =>
      document.processing_status === "READY" && !attachedIds.has(document.id),
  );

  return (
    <Card className="space-y-4 p-6">
      <div>
        <h2 className="font-semibold">Decision documents</h2>
        <p className="mt-1 text-sm text-zinc-600">
          Attach processed files from your Knowledge Base. Attachments are shared
          by reference and do not duplicate the file.
        </p>
      </div>
      {(availableQuery.isPending || attachedQuery.isPending) && (
        <p role="status">Loading documents...</p>
      )}
      {(availableQuery.isError || attachedQuery.isError) && (
        <p role="alert" className="text-sm text-red-700">
          {availableQuery.error?.message ?? attachedQuery.error?.message}
        </p>
      )}
      {attached.length === 0 && !attachedQuery.isPending && (
        <p className="text-sm text-zinc-500">No documents are attached.</p>
      )}
      <ul className="space-y-2">
        {attached.map((document) => (
          <li key={document.id} className="flex items-center justify-between gap-3 text-sm">
            <span>{document.original_filename}</span>
            <Button
              className="bg-white text-red-700 ring-1 ring-red-200 hover:bg-red-50"
              disabled={detachMutation.isPending}
              onClick={() => detachMutation.mutate(document.id)}
            >
              Detach
            </Button>
          </li>
        ))}
      </ul>
      {available.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          <label className="sr-only" htmlFor="decision-document-select">
            Select a document to attach
          </label>
          <select
            id="decision-document-select"
            className="h-10 min-w-0 flex-1 rounded-md border border-zinc-300 bg-white px-3 text-sm"
            value={documentId}
            onChange={(event) => setDocumentId(event.target.value)}
          >
            <option value="">Select a processed file</option>
            {available.map((document) => (
              <option key={document.id} value={document.id}>
                {document.original_filename}
              </option>
            ))}
          </select>
          <Button
            disabled={!documentId || attachMutation.isPending}
            onClick={() => attachMutation.mutate()}
          >
            {attachMutation.isPending ? "Attaching..." : "Attach"}
          </Button>
        </div>
      ) : (
        !availableQuery.isPending && (
          <p className="text-sm text-zinc-500">
            No unattached processed files are available. Upload files in the Knowledge Base.
          </p>
        )
      )}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    </Card>
  );
}

function TextField({
  id,
  label,
  value,
  onChange,
  required = false,
  maxLength,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  maxLength: number;
}) {
  return (
    <div className="space-y-1.5">
      <label className="text-sm font-medium" htmlFor={id}>{label}</label>
      <Input
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        required={required}
        maxLength={maxLength}
      />
    </div>
  );
}

function TextAreaField({
  id,
  label,
  value,
  onChange,
  required = false,
  maxLength,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  maxLength: number;
}) {
  return (
    <div className="space-y-1.5">
      <label className="text-sm font-medium" htmlFor={id}>{label}</label>
      <textarea
        id={id}
        className="min-h-24 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm outline-none focus:border-zinc-950 focus:ring-2 focus:ring-zinc-950/10"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        required={required}
        maxLength={maxLength}
      />
    </div>
  );
}

function DecisionDetails({ decision }: { decision: Decision }) {
  const details = [
    ["What decision needs to be made?", decision.problem_statement],
    ["Desired outcome", decision.desired_outcome],
    ["Relevant context", decision.context],
  ] as const;
  const listDetails: Array<[string, string[]]> = [
    ["Constraints", decision.constraints],
    ["Available resources", decision.resources],
    ["Assumptions", decision.assumptions],
    ["Known evidence", decision.known_evidence],
  ];

  return (
    <Card className="space-y-5 p-6">
      {details.map(([label, value]) =>
        value ? (
          <section key={label}>
            <h2 className="text-sm font-semibold">{label}</h2>
            <p className="mt-1 whitespace-pre-wrap text-sm text-zinc-600">{value}</p>
          </section>
        ) : null,
      )}
      {decision.alternatives.length > 0 && (
        <section>
          <h2 className="text-sm font-semibold">Alternatives</h2>
          <ul className="mt-1 list-inside list-disc text-sm text-zinc-600">
            {decision.alternatives.map((alternative) => (
              <li key={alternative}>{alternative}</li>
            ))}
          </ul>
        </section>
      )}
      {listDetails.map(([label, values]) =>
        values.length > 0 ? (
          <section key={label}>
            <h2 className="text-sm font-semibold">{label}</h2>
            <ul className="mt-1 list-inside list-disc text-sm text-zinc-600">
              {values.map((value) => <li key={value}>{value}</li>)}
            </ul>
          </section>
        ) : null,
      )}
      {decision.domain_override && (
        <p className="text-sm text-zinc-600">Domain override: {decision.domain_override}</p>
      )}
      {decision.submitted_at && (
        <p className="text-sm text-zinc-500">
          Submitted {new Date(decision.submitted_at).toLocaleString()}
        </p>
      )}
    </Card>
  );
}

function toLines(value: string): string[] {
  return value.split("\n").map((item) => item.trim()).filter(Boolean);
}
