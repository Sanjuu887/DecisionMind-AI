import { apiRequest } from "./client";

export interface SourceReference {
  document_id: string | null;
  document_name: string | null;
  chunk_id: string | null;
  source: Record<string, object>;
  excerpt: string | null;
}

export interface AlternativeComparison {
  alternative: string;
  advantages: string[];
  disadvantages: string[];
  costs_or_resources: string[];
  risks: string[];
  supporting_evidence: SourceReference[];
  uncertainties: string[];
}

export interface DatasetGroupedStatistics {
  group_by: string;
  groups: Array<{
    value: string;
    count: number;
    mean: number;
    min: number;
    max: number;
  }>;
}

export interface DatasetColumn {
  name: string;
  detected_type: "number" | "text";
  grouped_statistics?: DatasetGroupedStatistics[];
}

export interface DatasetFinding {
  document_id: string;
  document_name: string;
  format: string;
  row_count: number;
  column_count: number;
  missing_values?: number;
  duplicate_rows?: number;
  warnings: string[];
  columns?: DatasetColumn[];
}

export interface ActionItem {
  action_id: string;
  title: string;
  description: string;
  reason: string;
  priority: "LOW" | "MEDIUM" | "HIGH";
  suggested_owner: string | null;
  dependencies: string[];
  required_resources: string[];
  suggested_timeframe: string;
  expected_deliverable: string;
  related_risk_or_evidence: string | null;
}

export interface DecisionResultPayload {
  decision_question: string;
  recommended_alternative: string | null;
  executive_summary: string;
  main_supporting_reasons: string[];
  limitations: string[];
  alternative_comparison: AlternativeComparison[];
  evidence_and_sources: SourceReference[];
  dataset_findings: DatasetFinding[];
  risks_and_limitations: Array<Record<string, unknown>>;
  assumptions: Record<string, object>[];
  uncertainties: string[];
  final_rationale: string;
  status: "READY" | "PARTIAL" | "BLOCKED" | "FAILED";
  trust_assessment: Record<string, unknown>;
}

export interface DecisionResult {
  id: string;
  decision_id: string;
  workflow_run_id: string;
  version: number;
  status: "READY" | "PARTIAL" | "BLOCKED" | "FAILED";
  result: DecisionResultPayload;
  action_plan: ActionItem[];
  created_at: string;
  updated_at: string;
  approved: boolean;
  approved_at: string | null;
  outcome_status: "NOT_REPORTED" | "IN_PROGRESS" | "SUCCEEDED" | "PARTIAL" | "FAILED";
  outcome_notes: string | null;
  memory_snapshot: Record<string, unknown>;
}

export const resultsApi = {
  generate(decisionId: string, workflowRunId: string) {
    return apiRequest<DecisionResult>(
      `/decisions/${encodeURIComponent(decisionId)}/results?workflow_run_id=${encodeURIComponent(workflowRunId)}`,
      { method: "POST" },
    );
  },
  latest(decisionId: string) {
    return apiRequest<DecisionResult>(
      `/decisions/${encodeURIComponent(decisionId)}/results/latest`,
    );
  },
  versions(decisionId: string) {
    return apiRequest<DecisionResult[]>(
      `/decisions/${encodeURIComponent(decisionId)}/results`,
    );
  },
  regenerate(resultId: string) {
    return apiRequest<DecisionResult>(
      `/decisions/results/${encodeURIComponent(resultId)}/regenerate`,
      { method: "POST" },
    );
  },
  updateActionPlan(resultId: string, actions: ActionItem[]) {
    return apiRequest<DecisionResult>(
      `/decisions/results/${encodeURIComponent(resultId)}/action-plan`,
      {
        method: "PATCH",
        body: JSON.stringify({ actions }),
      },
    );
  },
  evidence(resultId: string) {
    return apiRequest<{ items: SourceReference[]; limitations: string[] }>(
      `/decisions/results/${encodeURIComponent(resultId)}/evidence`,
    );
  },
  approve(resultId: string, approved: boolean) {
    return apiRequest<DecisionResult>(
      `/decisions/results/${encodeURIComponent(resultId)}/approval`,
      {
        method: "PATCH",
        body: JSON.stringify({ approved }),
      },
    );
  },
  updateOutcome(
    resultId: string,
    status: DecisionResult["outcome_status"],
    notes: string | null,
  ) {
    return apiRequest<DecisionResult>(
      `/decisions/results/${encodeURIComponent(resultId)}/outcome`,
      {
        method: "PATCH",
        body: JSON.stringify({ status, notes }),
      },
    );
  },
  whatIf(resultId: string, changedAlternatives: string[]) {
    return apiRequest<Record<string, unknown>>(
      `/decisions/results/${encodeURIComponent(resultId)}/what-if`,
      {
        method: "POST",
        body: JSON.stringify({
          changed_alternatives: changedAlternatives,
          changed_constraints: [],
          changed_objective: null,
        }),
      },
    );
  },
};
