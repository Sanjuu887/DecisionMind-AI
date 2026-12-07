import { apiRequest } from "./client";
import type { DecisionInput } from "./decisions";

export type Provenance =
  | "USER_PROVIDED"
  | "DERIVED"
  | "SYSTEM_DETECTED"
  | "USER_ACKNOWLEDGED_ASSUMPTION";

export type ReadinessStatus =
  | "NEEDS_INFORMATION"
  | "READY_FOR_REVIEW"
  | "CONFIRMED"
  | "BLOCKED";

export interface UnderstandingField {
  value: string | string[] | null;
  provenance: Provenance;
  source_detail: string | null;
}

export interface UnderstandingFields {
  original_problem: UnderstandingField;
  actual_decision: UnderstandingField;
  objective: UnderstandingField;
  detected_domain: UnderstandingField;
  domain_override: UnderstandingField;
  relevant_context: UnderstandingField;
  constraints: UnderstandingField;
  available_resources: UnderstandingField;
  available_alternatives: UnderstandingField;
  assumptions: UnderstandingField;
  known_evidence: UnderstandingField;
  missing_information: UnderstandingField;
  ambiguous_information: UnderstandingField;
  contradictory_information: UnderstandingField;
}

export interface InformationGap {
  id: string;
  gap_key: string;
  category: string;
  severity: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  description: string;
  why_it_matters: string;
  blocks_readiness: boolean;
  recommended_resolution: string;
  status: "OPEN" | "RESOLVED" | "DEFERRED";
}

export type QuestionResponseType =
  | "SHORT_TEXT"
  | "LONG_TEXT"
  | "NUMBER"
  | "DATE"
  | "SINGLE_CHOICE"
  | "MULTIPLE_CHOICE"
  | "BOOLEAN";

export interface FollowUpQuestion {
  id: string;
  gap_id: string;
  question_key: string;
  question_text: string;
  purpose: string;
  priority: InformationGap["severity"];
  expected_response_type: QuestionResponseType;
  required: boolean;
  available_options: string[];
  status: "PENDING" | "ANSWERED" | "SKIPPED";
  answer: unknown;
}

export interface AttachmentGuidance {
  kind: "DOCUMENT" | "DATASET";
  necessity: "OPTIONAL" | "ESSENTIAL";
  reason: string;
}

export interface Understanding {
  decision_id: string;
  version: number;
  fields: UnderstandingFields;
  gaps: InformationGap[];
  questions: FollowUpQuestion[];
  attachment_guidance: AttachmentGuidance[];
  readiness_status: ReadinessStatus;
  readiness_explanation: string;
  confirmed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ContextChanges extends Partial<DecisionInput> {
  problem_statement?: string;
  actual_decision?: string | null;
  expected_version: number;
}

export interface Readiness {
  status: ReadinessStatus;
  explanation: string;
  unresolved_blocking_gaps: string[];
}

function basePath(decisionId: string): string {
  return `/decisions/${encodeURIComponent(decisionId)}/understanding`;
}

export const understandingApi = {
  start(decisionId: string) {
    return apiRequest<Understanding>(basePath(decisionId), { method: "POST" });
  },
  get(decisionId: string) {
    return apiRequest<Understanding>(basePath(decisionId));
  },
  gaps(decisionId: string) {
    return apiRequest<InformationGap[]>(`${basePath(decisionId)}/gaps`);
  },
  questions(decisionId: string) {
    return apiRequest<FollowUpQuestion[]>(`${basePath(decisionId)}/questions`);
  },
  readiness(decisionId: string) {
    return apiRequest<Readiness>(`${basePath(decisionId)}/readiness`);
  },
  updateContext(decisionId: string, changes: ContextChanges) {
    return apiRequest<Understanding>(`${basePath(decisionId)}/context`, {
      method: "PATCH",
      body: JSON.stringify(changes),
    });
  },
  reassess(decisionId: string, expected_version: number) {
    return apiRequest<Understanding>(`${basePath(decisionId)}/reassess`, {
      method: "POST",
      body: JSON.stringify({ expected_version }),
    });
  },
  answer(
    decisionId: string,
    questionId: string,
    expected_version: number,
    value: unknown,
  ) {
    return apiRequest<Understanding>(
      `${basePath(decisionId)}/questions/${encodeURIComponent(questionId)}/answer`,
      { method: "POST", body: JSON.stringify({ expected_version, value }) },
    );
  },
  skip(decisionId: string, questionId: string, expected_version: number) {
    return apiRequest<Understanding>(
      `${basePath(decisionId)}/questions/${encodeURIComponent(questionId)}/skip`,
      { method: "POST", body: JSON.stringify({ expected_version }) },
    );
  },
  confirm(decisionId: string, expected_version: number) {
    return apiRequest<Understanding>(`${basePath(decisionId)}/confirm`, {
      method: "POST",
      body: JSON.stringify({ expected_version, confirm: true }),
    });
  },
};
