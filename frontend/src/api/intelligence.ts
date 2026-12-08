import { apiRequest } from "./client";

export interface EvidenceItem {
  document_id: string;
  document_name: string;
  chunk_id: string;
  text: string;
  source: Record<string, object>;
  score: number;
  origin: string;
}

export interface RetrievalResult {
  items: EvidenceItem[];
  limitations: string[];
}

export interface DatasetAnalysis {
  document_name: string;
  format: string;
  row_count: number;
  column_count: number;
  missing_values: number;
  duplicate_rows: number;
  columns: Array<Record<string, unknown>>;
  warnings: string[];
}

export interface IntelligenceStatus {
  provider: string;
  available: boolean;
  model?: string;
  model_available?: boolean;
  embedding_model?: string;
  embedding_model_available?: boolean;
  reason?: string;
}

export interface MetaAgentPlan {
  team_name: string;
  agents: Array<{
    agent_id: string;
    display_name: string;
    role: string;
    responsibility: string;
    objective: string;
    task_scope: string[];
    required_capabilities: string[];
    dependencies: string[];
    execution_priority: number;
  }>;
  team: {
    team_name: string;
    agents: unknown[];
  };
}

export type TaskType =
  | "DECISION"
  | "RESEARCH"
  | "COMPARISON"
  | "DATA_ANALYSIS"
  | "PLANNING"
  | "PROBLEM_SOLVING";

export type TaskComplexity = "SIMPLE" | "MODERATE" | "COMPLEX";

export type TaskDomain =
  | "AGRICULTURE"
  | "BUSINESS"
  | "CAREER"
  | "EDUCATION"
  | "FINANCE"
  | "GENERAL"
  | "GENERAL_DECISION"
  | "HEALTHCARE"
  | "MARKETING"
  | "OPERATIONS"
  | "RESEARCH"
  | "TECHNOLOGY";

export interface TaskInformationState {
  topic: string;
  status: "UNKNOWN" | "NOT_DECIDED" | "CANNOT_PROVIDE";
  necessity: "REQUIRED" | "OPTIONAL";
  detail: string | null;
}

export interface TaskIntent {
  task_type: TaskType;
  complexity: TaskComplexity;
  domains: TaskDomain[];
  title: string;
  goal: string;
  entities: string[];
  required_capabilities: string[];
  constraints: string[];
  alternatives: string[];
  attachment_need: "NONE" | "OPTIONAL" | "REQUIRED";
  missing_information: string[];
  information_states?: TaskInformationState[];
  output_type: string;
}

export interface TaskConversationMessage {
  id: string;
  question_id?: string | null;
  role: "USER" | "ASSISTANT";
  kind: "PROMPT" | "FOLLOW_UP" | "CLARIFICATION" | "UNDERSTANDING" | "STATUS";
  content: string;
  created_at: string;
}

export interface GeneralTaskQuestion {
  id: string;
  context_key: string;
  information_gap: string;
  question_text: string;
  required: boolean;
  answer_kind: "TEXT" | "FILE";
  status: "PENDING" | "ANSWERED" | "SKIPPED";
  answer: string | null;
}

export interface TaskConversation {
  revision: number;
  messages: TaskConversationMessage[];
  questions: GeneralTaskQuestion[];
  previous_results: Array<{
    id: string;
    title: string;
    task_type: TaskType;
    result: Record<string, unknown>;
    created_at: string;
  }>;
}

export interface GeneralTask {
  id: string;
  prompt: string;
  intent: TaskIntent;
  conversation: TaskConversation;
  document_ids: string[];
  status: string;
  result: Record<string, unknown> | null;
  created_at: string;
}

export interface GeneralTaskList {
  items: GeneralTask[];
  total: number;
}

export const intelligenceApi = {
  status() {
    return apiRequest<IntelligenceStatus>("/intelligence/status");
  },
  retrieve(decisionId: string, query: string, limit = 8) {
    return apiRequest<RetrievalResult>("/intelligence/retrieval", {
      method: "POST",
      body: JSON.stringify({
        decision_id: decisionId,
        query,
        limit,
      }),
    });
  },
  analyze(documentId: string) {
    return apiRequest<DatasetAnalysis>(
      `/intelligence/documents/${encodeURIComponent(documentId)}/analysis`,
      { method: "POST" },
    );
  },
  indexDocument(documentId: string) {
    return apiRequest<{ status: string; indexed_chunks: number; reason?: string }>(
      `/intelligence/documents/${encodeURIComponent(documentId)}/index`,
      { method: "POST" },
    );
  },
  plan(decisionId: string) {
    return apiRequest<MetaAgentPlan>(
      `/intelligence/decisions/${encodeURIComponent(decisionId)}/plan`,
      {
        method: "POST",
        body: JSON.stringify({}),
      },
    );
  },
  createTask(
    prompt: string,
    additionalContext?: string,
    documentIds: string[] = [],
  ) {
    return apiRequest<GeneralTask>("/intelligence/tasks", {
      method: "POST",
      body: JSON.stringify({
        prompt,
        additional_context: additionalContext,
        document_ids: documentIds,
      }),
    });
  },
  listTasks() {
    return apiRequest<GeneralTaskList>("/intelligence/tasks");
  },
  getTask(taskId: string) {
    return apiRequest<GeneralTask>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}`,
    );
  },
  attachTaskDocuments(taskId: string, documentIds: string[]) {
    return apiRequest<GeneralTask>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}/documents`,
      {
        method: "PUT",
        body: JSON.stringify({ document_ids: documentIds }),
      },
    );
  },
  planTask(taskId: string) {
    return apiRequest<{ task: GeneralTask; team: Record<string, unknown> }>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}/plan`,
      { method: "POST" },
    );
  },
  answerTaskQuestion(
    taskId: string,
    questionId: string,
    expectedRevision: number,
    answer: string,
  ) {
    return apiRequest<GeneralTask>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}/questions/${encodeURIComponent(questionId)}/answer`,
      {
        method: "POST",
        body: JSON.stringify({
          expected_revision: expectedRevision,
          answer,
        }),
      },
    );
  },
  skipTaskQuestion(taskId: string, questionId: string, expectedRevision: number) {
    return apiRequest<GeneralTask>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}/questions/${encodeURIComponent(questionId)}/skip`,
      {
        method: "POST",
        body: JSON.stringify({ expected_revision: expectedRevision }),
      },
    );
  },
  skipOptionalTaskQuestions(taskId: string, expectedRevision: number) {
    return apiRequest<GeneralTask>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}/questions/skip-optional`,
      {
        method: "POST",
        body: JSON.stringify({ expected_revision: expectedRevision }),
      },
    );
  },
  reassessTask(taskId: string, expectedRevision: number) {
    return apiRequest<GeneralTask>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}/reassess`,
      {
        method: "POST",
        body: JSON.stringify({ expected_revision: expectedRevision }),
      },
    );
  },
  continueTask(taskId: string, expectedRevision: number, content: string) {
    return apiRequest<GeneralTask>(
      `/intelligence/tasks/${encodeURIComponent(taskId)}/messages`,
      {
        method: "POST",
        body: JSON.stringify({
          expected_revision: expectedRevision,
          content,
        }),
      },
    );
  },
};
