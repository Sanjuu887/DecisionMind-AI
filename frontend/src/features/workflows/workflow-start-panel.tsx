import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { workflowsApi, type Workflow } from "../../api/workflows";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import type { Decision } from "../../api/decisions";
import type { Understanding } from "../../api/understanding";
import { intelligenceApi } from "../../api/intelligence";

const exampleSpecification = `{
  "team_name": "Decision-specific team",
  "agents": [
    {
      "agent_id": "specialist-review",
      "display_name": "Decision specialist",
      "professional_role": "Describe the professional role",
      "description": "Explain the perspective this role contributes.",
      "responsibility": "Review only the confirmed decision context.",
      "objective": "Return bounded, structured observations.",
      "task_scope": ["Describe the specific task for this decision."],
      "required_capabilities": ["structured_output_contract"],
      "input_contract": {
        "fields": [
          {"name": "decision_context", "type": "string", "description": "Confirmed decision snapshot."},
          {"name": "dependency_results", "type": "string", "description": "Completed prerequisite outputs."}
        ]
      },
      "output_contract": {
        "fields": [
          {"name": "observations", "type": "string", "description": "Bounded structured observations."}
        ]
      },
      "dependencies": [],
      "execution_priority": 50,
      "permission_boundaries": {"allowed_permissions": ["agent.configuration.validate"]}
    }
  ]
}`;

export function WorkflowStartPanel({
  decision,
  understanding,
  canStart,
  onStarted,
}: {
  decision: Decision;
  understanding: Understanding | undefined;
  canStart: boolean;
  onStarted: (workflow: Workflow) => void;
}) {
  const [specification, setSpecification] = useState("");
  const [localError, setLocalError] = useState("");
  const capabilityQuery = useQuery({
    queryKey: ["agent-factory", "capabilities"],
    queryFn: workflowsApi.capabilities,
  });
  const planAndStartMutation = useMutation({
    mutationFn: async () => {
      const plan = await intelligenceApi.plan(decision.id);
      await workflowsApi.validateTeam(plan.team);
      return workflowsApi.start(decision.id, plan.team);
    },
    onSuccess: (workflow) => {
      setLocalError("");
      onStarted(workflow);
    },
    onError: (error) => {
      setLocalError(
        error instanceof Error
          ? error.message
          : "The analysis workflow could not be prepared.",
      );
    },
  });
  const startMutation = useMutation({
    mutationFn: async () => {
      let parsed: unknown;
      try {
        parsed = JSON.parse(specification);
      } catch {
        throw new Error("Enter a valid JSON agent team specification.");
      }
      await workflowsApi.validateTeam(parsed);
      return workflowsApi.start(decision.id, parsed);
    },
    onSuccess: (workflow) => {
      setLocalError("");
      onStarted(workflow);
    },
    onError: (error) => {
      setLocalError(
        error instanceof Error
          ? error.message
          : "The workflow could not be started.",
      );
    },
  });

  const confirmedAt = understanding?.confirmed_at
    ? new Date(understanding.confirmed_at).getTime()
    : Number.NaN;
  const decisionUpdatedAt = new Date(decision.updated_at).getTime();
  const currentConfirmation =
    understanding?.readiness_status === "CONFIRMED" &&
    Number.isFinite(confirmedAt) &&
    confirmedAt > decisionUpdatedAt;

  return (
    <Card className="space-y-5 p-5 sm:p-6">
      <div>
        <p className="text-sm text-zinc-500">Decision analysis</p>
        <h2 className="mt-1 text-lg font-semibold">Prepare the analysis</h2>
        <p className="mt-2 text-sm text-zinc-600">
          We will prepare an analysis suited to this decision and validate it
          before getting started.
        </p>
      </div>

      {!canStart && (
        <div className="rounded-md border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          <p>
            A current, explicitly confirmed understanding on a draft decision is
            required before a workflow can start.
          </p>
          <Link
            className="mt-2 inline-block font-medium underline"
            to={`/decisions/${decision.id}/understanding`}
          >
            Review and confirm this decision
          </Link>
        </div>
      )}

      <div className="space-y-2">
        <Button
          type="button"
          disabled={
            !canStart ||
            !currentConfirmation ||
            decision.status !== "DRAFT" ||
            planAndStartMutation.isPending
          }
          onClick={() => {
            setLocalError("");
            planAndStartMutation.mutate();
          }}
        >
          {planAndStartMutation.isPending
            ? "Preparing your analysis..."
            : "Start analysis"}
        </Button>
      </div>

      <details className="rounded-lg border border-zinc-200 bg-zinc-50 p-3">
        <summary className="cursor-pointer text-xs font-medium text-zinc-600">
          Developer options (optional)
        </summary>
        <div className="mt-3 space-y-4">
          <section aria-label="Registered capabilities">
            <h3 className="text-sm font-semibold">Registered capabilities</h3>
            {capabilityQuery.isPending && (
              <p role="status" className="mt-1 text-sm text-zinc-500">
                Loading registered capabilities...
              </p>
            )}
            {capabilityQuery.isError && (
              <p role="alert" className="mt-1 text-sm text-red-700">
                Registered capabilities could not be loaded: {capabilityQuery.error.message}
              </p>
            )}
            {capabilityQuery.data && (
              <ul className="mt-2 space-y-2">
                {capabilityQuery.data.map((capability) => (
                  <li
                    key={capability.capability_id}
                    className="flex flex-wrap items-baseline justify-between gap-2 rounded-md bg-white px-3 py-2 text-sm"
                  >
                    <span className="font-medium">{capability.name}</span>
                    <span className="text-xs text-zinc-600">
                      {capability.capability_id} · {capability.execution_status}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="space-y-2">
            <p className="text-xs text-zinc-600">
              Manually configure and validate a team instead of using automatic planning.
            </p>
            <label
              htmlFor="agent-team-specification"
              className="text-sm font-medium"
            >
              Team specification (JSON)
            </label>
            <textarea
              id="agent-team-specification"
              value={specification}
              onChange={(event) => {
                setSpecification(event.target.value);
                setLocalError("");
              }}
              placeholder={exampleSpecification}
              spellCheck={false}
              className="min-h-72 w-full rounded-md border border-zinc-300 bg-white p-3 font-mono text-xs leading-5 outline-none focus:border-zinc-950 focus:ring-2 focus:ring-zinc-950/10"
            />
            <Button
              disabled={
                !canStart ||
                !currentConfirmation ||
                decision.status !== "DRAFT" ||
                !specification.trim() ||
                startMutation.isPending ||
                capabilityQuery.isPending ||
                capabilityQuery.isError
              }
              onClick={() => {
                setLocalError("");
                startMutation.mutate();
              }}
            >
              {startMutation.isPending ? "Validating and starting..." : "Start configured team"}
            </Button>
          </section>
        </div>
      </details>

      {localError && <p role="alert" className="text-sm text-red-700">{localError}</p>}
      {startMutation.isSuccess && (
        <p role="status" className="text-sm text-green-800">
          Configured workflow created. Its persisted state is loading below.
        </p>
      )}
    </Card>
  );
}
