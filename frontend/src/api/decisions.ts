import { apiRequest } from "./client";

export type DecisionStatus = "DRAFT" | "SUBMITTED" | (string & {});

export interface Decision {
  id: string;
  title: string;
  problem_statement: string;
  desired_outcome: string | null;
  context: string | null;
  alternatives: string[];
  constraints: string[];
  resources: string[];
  assumptions: string[];
  assumptions_acknowledged: boolean;
  known_evidence: string[];
  domain_override: string | null;
  status: DecisionStatus;
  created_at: string;
  updated_at: string;
  submitted_at: string | null;
}

export interface DecisionInput {
  title: string;
  problem_statement: string;
  desired_outcome: string | null;
  context: string | null;
  alternatives: string[];
  constraints: string[];
  resources: string[];
  assumptions: string[];
  assumptions_acknowledged: boolean;
  known_evidence: string[];
  domain_override: string | null;
}

export interface DecisionList {
  items: Decision[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface DecisionSummary {
  total: number;
  drafts: number;
  submitted: number;
  recent_decisions: Decision[];
}

export interface DecisionListParams {
  page?: number;
  page_size?: number;
  q?: string;
  status?: "DRAFT" | "SUBMITTED";
  sort_by?: "created_at" | "updated_at" | "title";
  sort_order?: "asc" | "desc";
}

export const decisionsApi = {
  list(params: DecisionListParams = {}) {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== "") query.set(key, String(value));
    });
    const suffix = query.size > 0 ? `?${query.toString()}` : "";
    return apiRequest<DecisionList>(`/decisions${suffix}`);
  },
  summary() {
    return apiRequest<DecisionSummary>("/decisions/summary");
  },
  get(id: string) {
    return apiRequest<Decision>(`/decisions/${encodeURIComponent(id)}`);
  },
  create(input: DecisionInput) {
    return apiRequest<Decision>("/decisions", {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  update(id: string, input: Partial<DecisionInput>) {
    return apiRequest<Decision>(`/decisions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(input),
    });
  },
  submit(id: string) {
    return apiRequest<Decision>(
      `/decisions/${encodeURIComponent(id)}/submit`,
      { method: "POST" },
    );
  },
  delete(id: string) {
    return apiRequest<void>(`/decisions/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
  },
};
