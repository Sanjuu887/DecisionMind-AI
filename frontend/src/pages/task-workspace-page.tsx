import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  intelligenceApi,
  type GeneralTask,
  type GeneralTaskQuestion,
} from "../api/intelligence";
import { documentsApi } from "../api/documents";
import {
  workflowsApi,
  type Workflow,
  type WorkflowEvent,
  type WorkflowTask,
} from "../api/workflows";
import { ConversationComposer } from "../components/conversation-composer";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import {
  AlertCircle,
  ArrowRight,
  Check,
  Circle,
  LoaderCircle,
  Sparkles,
} from "lucide-react";
import { AgentStatusIndicator } from "../features/workflows/agent-status-indicator";
import { getAgentVisualStatus } from "../features/workflows/workflow-graph-data";
import { useWorkflowEvents } from "../features/workflows/use-workflow-events";
import { OrbitalIntelligenceCore } from "../components/orbital-intelligence-core";
import { isSimpleConversationTask } from "../lib/task-presentation";

const examples = [
  "Compare AI Engineer and Software Development Engineer careers.",
  "Evaluate the feasibility of starting a small business.",
  "Research multi-agent AI systems and identify research gaps.",
  "Analyze an uploaded sales dataset.",
];

export function TaskWorkspacePage() {
  const { taskId, runId } = useParams();
  if (taskId) return <ExistingTaskWorkspace taskId={taskId} initialRunId={runId} />;
  return <NewTaskWorkspace />;
}

function NewTaskWorkspace() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [prompt, setPrompt] = useState(() => {
    const draft = window.sessionStorage.getItem("decisionmind-task-draft");
    if (draft) window.sessionStorage.removeItem("decisionmind-task-draft");
    return draft ?? "";
  });
  const [files, setFiles] = useState<File[]>([]);
  const [sourceUrl, setSourceUrl] = useState("");
  const [sourceUrls, setSourceUrls] = useState<string[]>([]);
  const [sourceUrlError, setSourceUrlError] = useState("");
  const [error, setError] = useState("");
  const reduceMotion = useReducedMotion();

  const submitMutation = useMutation({
    mutationFn: async () => {
      const cleaned = prompt.trim();
      if (!cleaned) throw new Error("Describe the task you want help with.");
      setError("");

      const documentIds: string[] = [];
      for (const file of files) {
        const document = await documentsApi.upload(file);
        if (document.processing_status !== "READY") {
          throw new Error(
            document.processing_error ??
              `${file.name} is not ready yet. Wait for processing, then submit again.`,
          );
        }
        if (document.category === "DOCUMENT") {
          await intelligenceApi.indexDocument(document.id);
        }
        documentIds.push(document.id);
      }
      for (const url of sourceUrls) {
        const document = await documentsApi.importUrl(url);
        if (document.processing_status !== "READY") {
          throw new Error(
            document.processing_error ??
              "The public page could not be processed. Remove it or try another URL.",
          );
        }
        await intelligenceApi.indexDocument(document.id);
        documentIds.push(document.id);
      }

      const task = await intelligenceApi.createTask(cleaned, undefined, documentIds);
      await queryClient.invalidateQueries({ queryKey: ["general-tasks"] });
      return task;
    },
    onSuccess: (task) => {
      navigate(`/tasks/${task.id}`);
    },
    onError: (caught) => {
      setError(caught instanceof Error ? caught.message : "The task could not be submitted.");
    },
  });

  return (
    <div className="mx-auto flex min-h-[calc(100vh-132px)] max-w-4xl flex-col justify-center py-8">
      <motion.header
        initial={reduceMotion ? false : { opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: reduceMotion ? 0 : 0.3 }}
        className="mb-8 text-center"
      >
        <span className="mx-auto grid size-12 place-items-center rounded-2xl bg-teal-100 text-teal-800">
          <Sparkles aria-hidden="true" size={22} />
        </span>
        <p className="mt-5 text-xs font-semibold uppercase tracking-[0.18em] text-teal-800">
          A thoughtful place to begin
        </p>
        <h1 className="mt-3 text-3xl font-semibold tracking-[-0.035em] text-slate-900 sm:text-4xl">
          What should we think through?
        </h1>
        <p className="mx-auto mt-3 max-w-xl text-sm leading-6 text-slate-600 sm:text-base">
          Ask a question, explore a decision, or bring a task. We’ll take it one
          useful step at a time.
        </p>
      </motion.header>

      <section aria-label="New conversation" className="mx-auto w-full max-w-3xl">
        <ConversationComposer
          value={prompt}
          onChange={setPrompt}
          files={files}
          onFilesChange={setFiles}
          onSend={() => {
            setError("");
            submitMutation.mutate();
          }}
          label="Describe your task"
          placeholder="Ask a question or describe what you’re trying to accomplish…"
          sendLabel="Start conversation"
          isSending={submitMutation.isPending}
          canSend={Boolean(prompt.trim())}
        />
        <form
          className="mt-3 flex flex-wrap items-end gap-2 rounded-xl border border-stone-200 bg-white/80 p-3"
          onSubmit={(event) => {
            event.preventDefault();
            const cleaned = sourceUrl.trim();
            if (!cleaned) return;
            if (sourceUrls.includes(cleaned)) {
              setSourceUrlError("This URL has already been added.");
              return;
            }
            setSourceUrls((current) => [...current, cleaned]);
            setSourceUrl("");
            setSourceUrlError("");
          }}
        >
          <label className="min-w-[220px] flex-1 text-xs font-medium text-slate-700">
            Add a public source URL
            <input
              aria-label="Public source URL"
              type="url"
              inputMode="url"
              autoComplete="url"
              placeholder="https://example.com/article or a YouTube/GitHub URL"
              value={sourceUrl}
              onChange={(event) => {
                setSourceUrl(event.target.value);
                setSourceUrlError("");
              }}
              disabled={submitMutation.isPending}
              className="mt-1 h-10 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm text-slate-900 focus:border-teal-500 focus:outline-none focus:ring-4 focus:ring-teal-500/10"
            />
          </label>
          <Button
            type="submit"
            className="h-10 bg-white text-slate-700 ring-1 ring-stone-300 hover:bg-stone-50"
            disabled={!sourceUrl.trim() || submitMutation.isPending}
          >
            Add URL
          </Button>
          {sourceUrlError && (
            <p role="alert" className="w-full text-xs text-rose-700">
              {sourceUrlError}
            </p>
          )}
          {sourceUrls.length > 0 && (
            <ul aria-label="Public source URLs" className="flex w-full flex-wrap gap-2">
              {sourceUrls.map((url) => (
                <li
                  key={url}
                  className="flex max-w-full items-center gap-2 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 text-xs text-slate-700"
                >
                  <span className="max-w-72 truncate">{url}</span>
                  <button
                    type="button"
                    aria-label={`Remove ${url}`}
                    disabled={submitMutation.isPending}
                    className="rounded px-1 text-slate-500 hover:bg-stone-200 hover:text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600"
                    onClick={() =>
                      setSourceUrls((current) => current.filter((item) => item !== url))
                    }
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
        </form>
        <p className="mt-2 px-2 text-xs text-slate-500">
          Enter to send · Shift+Enter for a new line · Files are optional unless your task needs one
        </p>
        <p className="mt-1 px-2 text-xs text-slate-500">
          Public pages, YouTube transcripts, and selected files from public GitHub
          repositories can be imported. When enabled by the server, up to 500
          characters of your task prompt may be sent as a public search query.
          Avoid including sensitive personal information.
        </p>
        <ol
          aria-label="How a task moves through the workspace"
          className="mt-8 grid gap-4 border-y border-stone-200 py-5 sm:grid-cols-3 sm:gap-5"
        >
          <li className="border-l-2 border-amber-400 pl-3">
            <p className="text-[10px] font-semibold uppercase tracking-[0.15em] text-amber-800">01 · Context</p>
            <p className="mt-1 text-xs leading-5 text-slate-600">We ask a follow-up only when an important detail is missing.</p>
          </li>
          <li className="border-l-2 border-teal-600 pl-3">
            <p className="text-[10px] font-semibold uppercase tracking-[0.15em] text-teal-800">02 · Work</p>
            <p className="mt-1 text-xs leading-5 text-slate-600">The workspace shows saved plan and execution activity, not simulated progress.</p>
          </li>
          <li className="border-l-2 border-slate-500 pl-3">
            <p className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-700">03 · Result</p>
            <p className="mt-1 text-xs leading-5 text-slate-600">Your answer and relevant limits stay with the conversation.</p>
          </li>
        </ol>
        {error && (
          <div
            role="alert"
            className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
          >
            <p>{error}</p>
            <button
              type="button"
              className="font-semibold underline underline-offset-2"
              onClick={() => submitMutation.mutate()}
            >
              Try again
            </button>
          </div>
        )}
        <div className="mt-9">
          <p className="mb-3 text-center text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
            A few ways to start
          </p>
          <div className="flex flex-wrap justify-center gap-2">
            {examples.map((example) => (
              <button
                key={example}
                type="button"
                onClick={() => setPrompt(example)}
                className="inline-flex max-w-full items-center gap-2 rounded-full border border-stone-300 bg-white/80 px-3.5 py-2 text-left text-xs leading-5 text-slate-700 transition-colors hover:border-teal-300 hover:bg-white hover:text-teal-800 sm:text-sm"
              >
                {example}
                <ArrowRight aria-hidden="true" size={14} className="shrink-0 text-teal-600" />
              </button>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}

function ExistingTaskWorkspace({
  taskId,
  initialRunId,
}: {
  taskId: string;
  initialRunId?: string;
}) {
  const navigate = useNavigate();
  const reduceMotion = useReducedMotion();
  const [workflowId, setWorkflowId] = useState<string | null>(initialRunId ?? null);
  const [error, setError] = useState("");
  const [questionError, setQuestionError] = useState("");
  const [answerDrafts, setAnswerDrafts] = useState<Record<string, string>>({});
  const [reviewQuestionId, setReviewQuestionId] = useState<string | null>(null);
  const [questionFiles, setQuestionFiles] = useState<File[]>([]);
  const [followUpText, setFollowUpText] = useState("");
  const [followUpFiles, setFollowUpFiles] = useState<File[]>([]);
  const [liveEvents, setLiveEvents] = useState<WorkflowEvent[]>([]);
  const autoExecutionRevision = useRef<string | null>(null);
  const queryClient = useQueryClient();

  const taskQuery = useQuery({
    queryKey: ["general-task", taskId],
    queryFn: () => intelligenceApi.getTask(taskId),
    retry: false,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "RUNNING" ? 2000 : false;
    },
  });
  const previousRunsQuery = useQuery({
    queryKey: ["workflows", "task", taskId],
    queryFn: () => workflowsApi.listAll(),
    enabled:
      !workflowId &&
      Boolean(
        taskQuery.data &&
          !["READY", "NEEDS_INPUT"].includes(taskQuery.data.status),
      ),
  });

  const planMutation = useMutation({
    mutationFn: () => intelligenceApi.planTask(taskId),
    onSuccess: async (planned) => {
      setError("");
      await queryClient.invalidateQueries({ queryKey: ["general-task", taskId] });
      const workflow = await workflowsApi.startGeneralTask(taskId, planned.team);
      setWorkflowId(workflow.id);
      navigate(`/tasks/${taskId}/workflow/${workflow.id}`, { replace: true });
    },
    onError: (caught) => {
      setError(
        caught instanceof Error
          ? caught.message
          : "The specialist plan could not be prepared.",
      );
    },
  });

  const workflowQuery = useQuery({
    queryKey: ["workflows", "run", workflowId],
    queryFn: () => workflowsApi.get(workflowId!),
    enabled: Boolean(workflowId && taskQuery.data),
    retry: false,
    refetchInterval: (query) =>
      ["PENDING", "RUNNING"].includes(query.state.data?.status ?? "")
        ? 1500
        : false,
  });

  const eventsQuery = useQuery({
    queryKey: ["workflows", "events", workflowId],
    queryFn: () => workflowsApi.events(workflowId!),
    enabled: Boolean(workflowId && taskQuery.data),
    retry: false,
    refetchInterval: ["PENDING", "RUNNING"].includes(
      workflowQuery.data?.status ?? "",
    )
      ? 1500
      : false,
  });
  const workflowIsActive =
    workflowQuery.data?.status === "PENDING" ||
    workflowQuery.data?.status === "RUNNING";
  const onWorkflowSnapshot = useCallback(
    (workflow: Workflow, events: WorkflowEvent[]) => {
      queryClient.setQueryData(["workflows", "run", workflow.id], workflow);
      setLiveEvents(events);
    },
    [queryClient],
  );
  const onWorkflowEvent = useCallback((event: WorkflowEvent) => {
    setLiveEvents((current) => mergeWorkflowEvents(current, [event]));
  }, []);
  const liveWorkflow = useWorkflowEvents(
    workflowId ?? "",
    { onSnapshot: onWorkflowSnapshot, onEvent: onWorkflowEvent },
    Boolean(workflowId && workflowIsActive),
  );
  useEffect(() => {
    setLiveEvents([]);
  }, [workflowId]);
  useEffect(() => {
    if (eventsQuery.data) {
      setLiveEvents((current) =>
        mergeWorkflowEvents(current, eventsQuery.data ?? []),
      );
    }
  }, [eventsQuery.data]);

  const skipMutation = useMutation({
    mutationFn: (questionId: string) => {
      const currentTask = taskQuery.data;
      if (!currentTask) throw new Error("Task details are unavailable.");
      return intelligenceApi.skipTaskQuestion(
        taskId,
        questionId,
        currentTask.conversation.revision,
      );
    },
    onSuccess: async (updated) => {
      setQuestionError("");
      setReviewQuestionId(null);
      queryClient.setQueryData(["general-task", taskId], updated);
      await queryClient.invalidateQueries({ queryKey: ["general-task", taskId] });
    },
    onError: (caught) => {
      setQuestionError(
        caught instanceof Error ? caught.message : "The question could not be skipped.",
      );
    },
  });

  const skipOptionalMutation = useMutation({
    mutationFn: () => {
      const currentTask = taskQuery.data;
      if (!currentTask) throw new Error("Task details are unavailable.");
      return intelligenceApi.skipOptionalTaskQuestions(
        taskId,
        currentTask.conversation.revision,
      );
    },
    onSuccess: async (updated) => {
      setQuestionError("");
      setReviewQuestionId(null);
      queryClient.setQueryData(["general-task", taskId], updated);
      await queryClient.invalidateQueries({ queryKey: ["general-task", taskId] });
    },
    onError: (caught) => {
      setQuestionError(
        caught instanceof Error
          ? caught.message
          : "Optional questions could not be skipped.",
      );
    },
  });

  const reassessMutation = useMutation({
    mutationFn: () => {
      const currentTask = taskQuery.data;
      if (!currentTask) throw new Error("Task details are unavailable.");
      return intelligenceApi.reassessTask(
        taskId,
        currentTask.conversation.revision,
      );
    },
    onSuccess: async (updated) => {
      setQuestionError("");
      queryClient.setQueryData(["general-task", taskId], updated);
      await queryClient.invalidateQueries({ queryKey: ["general-task", taskId] });
    },
    onError: (caught) => {
      setQuestionError(
        caught instanceof Error ? caught.message : "The task could not be reassessed.",
      );
    },
  });

  const questionSubmissionMutation = useMutation({
    mutationFn: async ({
      questionId,
      answerText,
      files,
    }: {
      questionId: string;
      answerText: string;
      files: File[];
    }) => {
      const currentTask = taskQuery.data;
      if (!currentTask) throw new Error("Task details are unavailable.");
      let updatedTask = currentTask;
      if (files.length > 0) {
        updatedTask = await uploadAndAttachTaskFiles(taskId, currentTask, files);
        queryClient.setQueryData(["general-task", taskId], updatedTask);
      }
      const question = updatedTask.conversation.questions.find(
        (item) => item.id === questionId,
      );
      if (!question) throw new Error("This follow-up is no longer available.");
      if (question.answer_kind === "FILE") return updatedTask;
      const content =
        answerText.trim() ||
        `Supporting file(s) attached: ${files.map((file) => file.name).join(", ")}.`;
      if (!content.trim()) throw new Error("Add an answer or supporting file.");
      return intelligenceApi.answerTaskQuestion(
        taskId,
        questionId,
        updatedTask.conversation.revision,
        content,
      );
    },
    onSuccess: async (updated, variables) => {
      setAnswerDrafts((current) => {
        const next = { ...current };
        delete next[variables.questionId];
        return next;
      });
      setQuestionFiles([]);
      setQuestionError("");
      setReviewQuestionId(null);
      queryClient.setQueryData(["general-task", taskId], updated);
      await queryClient.invalidateQueries({ queryKey: ["general-task", taskId] });
    },
    onError: (caught) => {
      setQuestionError(
        caught instanceof Error ? caught.message : "Your response could not be saved.",
      );
    },
  });

  const continueMutation = useMutation({
    mutationFn: async ({
      content,
      files,
    }: {
      content: string;
      files: File[];
    }) => {
      const currentTask = taskQuery.data;
      if (!currentTask) throw new Error("Task details are unavailable.");
      const updatedTask =
        files.length > 0
          ? await uploadAndAttachTaskFiles(taskId, currentTask, files)
          : currentTask;
      if (files.length > 0) {
        queryClient.setQueryData(["general-task", taskId], updatedTask);
      }
      return intelligenceApi.continueTask(
        taskId,
        updatedTask.conversation.revision,
        content,
      );
    },
    onSuccess: async (updated) => {
      setFollowUpText("");
      setFollowUpFiles([]);
      setQuestionError("");
      setWorkflowId(null);
      queryClient.setQueryData(["general-task", taskId], updated);
      navigate(`/tasks/${taskId}`, { replace: true });
      await queryClient.invalidateQueries({ queryKey: ["general-task", taskId] });
    },
    onError: (caught) => {
      setQuestionError(
        caught instanceof Error ? caught.message : "The follow-up could not be added.",
      );
    },
  });

  useEffect(() => {
    if (workflowId) return;
    const previousRun = previousRunsQuery.data?.items.find(
      (run) => run.general_task_id === taskId,
    );
    if (previousRun) setWorkflowId(previousRun.id);
  }, [previousRunsQuery.data, taskId, workflowId]);

  useEffect(() => {
    if (workflowQuery.data) {
      void queryClient.invalidateQueries({ queryKey: ["general-task", taskId] });
    }
  }, [workflowQuery.data?.status, queryClient, taskId]);

  useEffect(() => {
    const currentTask = taskQuery.data;
    if (
      !currentTask ||
      !isSimpleConversationTask(currentTask) ||
      currentTask.status !== "READY" ||
      currentTask.result ||
      workflowId ||
      (currentTask.conversation.questions.length > 0 &&
        currentTask.conversation.questions.every(
          (question) => question.status !== "PENDING",
        )) ||
      planMutation.isPending ||
      currentTask.conversation.questions.some(
        (question) => question.status === "PENDING",
      )
    ) {
      return;
    }
    const revisionKey = `${currentTask.id}:${currentTask.conversation.revision}`;
    if (autoExecutionRevision.current === revisionKey) return;
    autoExecutionRevision.current = revisionKey;
    planMutation.mutate();
  }, [
    planMutation.isPending,
    planMutation.mutate,
    taskQuery.data,
    workflowId,
  ]);

  if (taskQuery.isPending) {
    return <p role="status">Loading task...</p>;
  }
  if (taskQuery.isError) {
    return (
      <Card className="space-y-4 p-6" role="alert">
        <p>{taskQuery.error.message}</p>
        <Button onClick={() => void taskQuery.refetch()}>Retry loading task</Button>
      </Card>
    );
  }

  const task = taskQuery.data;
  const simpleConversation = isSimpleConversationTask(task);
  const allQuestions = task.conversation.questions;
  const pendingQuestions = task.conversation.questions.filter(
    (question) => question.status === "PENDING",
  );
  const currentQuestion =
    allQuestions.find((question) => question.id === reviewQuestionId) ??
    pendingQuestions.find((question) => question.required) ?? pendingQuestions[0];
  const currentQuestionIndex = currentQuestion
    ? allQuestions.findIndex((question) => question.id === currentQuestion.id)
    : -1;
  const navigateToQuestion = (index: number) => {
    const target = allQuestions[index];
    if (!target) return;
    setReviewQuestionId(target.id);
    setQuestionFiles([]);
    setQuestionError("");
  };
  const returnToTaskSummary = () => {
    setReviewQuestionId(null);
    setQuestionFiles([]);
  };
  const questionNavigationDisabled =
    questionSubmissionMutation.isPending ||
    skipMutation.isPending ||
    skipOptionalMutation.isPending;
  const confirmationRequired =
    !simpleConversation &&
    task.status === "READY" &&
    pendingQuestions.length === 0 &&
    !workflowId &&
    !currentQuestion;
  const visibleMessages = task.conversation.messages.filter((message) => {
    if (message.kind !== "CLARIFICATION" || !message.question_id) return true;
    const question = task.conversation.questions.find(
      (item) => item.id === message.question_id,
    );
    return (
      !question ||
      question.status !== "PENDING" ||
      question.id === currentQuestion?.id
    );
  });
  const attachmentRequired =
    task.intent.attachment_need === "REQUIRED" &&
    (task.document_ids.length === 0 ||
      pendingQuestions.some((question) => question.answer_kind === "FILE"));
  const currentQuestionHasMessage = Boolean(
    currentQuestion &&
      task.conversation.messages.some(
        (message) => message.question_id === currentQuestion.id,
      ),
  );
  const renderQuestionReply = (question: GeneralTaskQuestion) => (
    <QuestionReply
      question={question}
      answer={answerDrafts[question.id] ?? question.answer ?? ""}
      onAnswerChange={(value) =>
        setAnswerDrafts((current) => ({ ...current, [question.id]: value }))
      }
      files={questionFiles}
      onFilesChange={setQuestionFiles}
      onSend={() =>
        questionSubmissionMutation.mutate({
          questionId: question.id,
          answerText: answerDrafts[question.id] ?? question.answer ?? "",
          files: questionFiles,
        })
      }
      onSkip={() => skipMutation.mutate(question.id)}
      onSkipAll={() => skipOptionalMutation.mutate()}
      isSending={questionSubmissionMutation.isPending}
      isSkipping={
        skipMutation.isPending ||
        skipOptionalMutation.isPending ||
        questionSubmissionMutation.isPending
      }
      showSkipAll={pendingQuestions.some((item) => !item.required)}
      onPrevious={() => navigateToQuestion(currentQuestionIndex - 1)}
      onNext={() => navigateToQuestion(currentQuestionIndex + 1)}
      canGoPrevious={currentQuestionIndex > 0}
      canGoNext={currentQuestionIndex < allQuestions.length - 1}
      onReturnToSummary={returnToTaskSummary}
      showReturnToSummary={
        pendingQuestions.length === 0 && question.status !== "PENDING"
      }
      navigationDisabled={questionNavigationDisabled}
    />
  );
  const canContinue =
    !currentQuestion &&
    !["READY", "NEEDS_INPUT", "PENDING", "RUNNING"].includes(task.status) &&
    !planMutation.isPending &&
    !["PENDING", "RUNNING"].includes(workflowQuery.data?.status ?? "");
  const workflow = workflowQuery.data;
  const activityEvents =
    liveEvents.length > 0 ? liveEvents : (eventsQuery.data ?? []);
  const isProcessing =
    planMutation.isPending ||
    (task.status === "RUNNING" && !workflowId) ||
    Boolean(
      workflowId &&
        (workflowQuery.isPending ||
          workflow?.status === "PENDING" ||
          workflow?.status === "RUNNING"),
    );

  return (
    <div
      className={`mx-auto pb-12 ${
        isProcessing ? "max-w-6xl" : "max-w-4xl"
      }`}
    >
      <header className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-teal-300">
            Conversation
          </p>
          <h1 className="mt-2 max-w-3xl text-xl font-semibold tracking-tight text-[#f5f2eb] sm:text-2xl">
            {task.intent.title}
          </h1>
        </div>
        {!simpleConversation && <TaskStatus status={task.status} />}
      </header>

      {!simpleConversation && !confirmationRequired && (
        <details className="mb-5 rounded-xl border border-white/10 bg-[#10141b] px-4 py-3 text-sm">
          <summary className="cursor-pointer font-medium text-[#dce1e6]">
            What I understand so far
          </summary>
          <p className="mt-3 leading-6 text-[#aeb7c2]">{task.intent.goal}</p>
          {task.intent.missing_information.length > 0 && (
            <p className="mt-2 text-xs leading-5 text-[#8994a1]">
              Still to explore: {task.intent.missing_information.join(" · ")}
            </p>
          )}
          {task.intent.missing_information.length > 0 &&
            task.status === "READY" &&
            !currentQuestion && (
              <button
                type="button"
                className="mt-3 text-xs font-semibold text-teal-200 underline underline-offset-2 hover:text-white disabled:opacity-50"
                disabled={reassessMutation.isPending}
                onClick={() => reassessMutation.mutate()}
              >
                {reassessMutation.isPending
                  ? "Reviewing details…"
                  : "Check for important missing details"}
              </button>
            )}
        </details>
      )}

      <AnimatePresence mode="wait" initial={false}>
        {isProcessing ? (
          <motion.div
            key="task-processing"
            initial={reduceMotion ? false : { opacity: 0, y: 12, scale: 0.99 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={reduceMotion ? undefined : { opacity: 0, y: -8, scale: 0.99 }}
            transition={{ duration: reduceMotion ? 0 : 0.22 }}
          >
            {simpleConversation ? (
              <SimpleAnswerProcessing
                workflow={workflow}
                events={activityEvents}
                planning={planMutation.isPending}
                waitingForWorkflow={Boolean(
                  workflowId && workflowQuery.isPending,
                )}
              />
            ) : (
              <TaskProcessingExperience
                task={task}
                workflow={workflow}
                events={activityEvents}
                planning={planMutation.isPending}
                waitingForWorkflow={Boolean(workflowId && workflowQuery.isPending)}
                connectionState={liveWorkflow.connectionState}
                connectionError={liveWorkflow.connectionError}
                eventLoadError={
                  eventsQuery.isError ? eventsQuery.error.message : null
                }
                onRetry={() => {
                  setWorkflowId(null);
                  setError("");
                  planMutation.mutate();
                }}
              />
            )}
          </motion.div>
        ) : (
      <motion.section
        key="task-conversation"
        initial={reduceMotion ? false : { opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
        transition={{ duration: reduceMotion ? 0 : 0.2 }}
        aria-label="Conversation messages"
        data-tour={
          task.conversation.messages.some(
            (message) => message.kind === "CLARIFICATION",
          )
            ? "clarification"
            : undefined
        }
        className="rounded-[1.6rem] border border-white/[0.08] bg-[#0b0e13] px-4 py-5 shadow-2xl shadow-black/15 sm:px-7 sm:py-7"
      >
        <ol className="space-y-5">
          {task.conversation.messages.length === 0 && (
            <li className="flex justify-end">
              <article               className="max-w-[88%] rounded-2xl rounded-br-md border border-teal-400/20 bg-[#172b2c] px-4 py-3 text-[#f5f2eb]">
                <p className="mb-1 text-[11px] font-semibold text-teal-100">You</p>
                <p className="whitespace-pre-wrap text-sm leading-6">{task.prompt}</p>
              </article>
            </li>
          )}
          <AnimatePresence initial={false}>
            {visibleMessages.map((message) => {
              const isUser = message.role === "USER";
              return (
                <motion.li
                  key={message.id}
                  layout={!reduceMotion}
                  initial={reduceMotion ? false : { opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduceMotion ? undefined : { opacity: 0, y: -4 }}
                  transition={{ duration: reduceMotion ? 0 : 0.18 }}
                  className={`flex ${isUser ? "justify-end" : "justify-start"}`}
                >
                  <article
                    className={`w-full max-w-[92%] rounded-2xl px-4 py-3 sm:max-w-[86%] ${
                      isUser
                        ? "rounded-br-md border border-teal-400/20 bg-[#172b2c] text-[#f5f2eb]"
                        : "rounded-bl-md border border-white/[0.08] bg-[#10141b] text-[#e2e7ec]"
                    }`}
                  >
                    <p
                      className={`mb-1 text-[11px] font-semibold ${
                        isUser ? "text-teal-100" : "text-teal-200"
                      }`}
                    >
                      {isUser
                        ? "You"
                        : message.kind === "CLARIFICATION"
                          ? "A little more context"
                          : "DecisionMind AI"}
                    </p>
                    {isUser ? (
                      <p className="whitespace-pre-wrap text-sm leading-6">
                        {message.content}
                      </p>
                    ) : (
                      <AssistantMessageContent content={message.content} />
                    )}
                  </article>
                </motion.li>
              );
            })}
          </AnimatePresence>
          {currentQuestion && currentQuestionHasMessage && (
            <li className="flex justify-start">
              <article className="w-full max-w-[92%] rounded-2xl rounded-bl-md border border-white/[0.08] bg-[#10141b] px-4 py-3 text-[#e2e7ec] sm:max-w-[86%]">
                {renderQuestionReply(currentQuestion)}
              </article>
            </li>
          )}
          {currentQuestion && !currentQuestionHasMessage && (
            <li className="flex justify-start">
              <article className="w-full max-w-[92%] rounded-2xl rounded-bl-md border border-white/[0.08] bg-[#10141b] px-4 py-3 text-[#e2e7ec] sm:max-w-[86%]">
                <p className="mb-1 text-[11px] font-semibold text-teal-200">
                  A little more context
                </p>
                <AssistantMessageContent content={currentQuestion.question_text} />
                {renderQuestionReply(currentQuestion)}
              </article>
            </li>
          )}
          {confirmationRequired && (
            <li className="flex justify-start">
              <article
                role="region"
                aria-label="Task confirmation"
                className="w-full max-w-[92%] rounded-2xl rounded-bl-md border border-teal-300/20 bg-[#101820] px-4 py-4 text-[#e2e7ec] sm:max-w-[86%] sm:px-5"
              >
                <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.15em] text-teal-200">
                  Before I begin
                </p>
                <h2 className="mt-2 text-sm font-semibold text-[#f5f2eb]">
                  Here is my understanding
                </h2>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-[#c2c9d1]">
                  {task.intent.goal}
                </p>
                {task.intent.alternatives.length > 0 && (
                  <p className="mt-2 text-xs leading-5 text-[#aeb7c2]">
                    Options: {task.intent.alternatives.join(" · ")}
                  </p>
                )}
                {task.intent.constraints.length > 0 && (
                  <p className="mt-2 text-xs leading-5 text-[#aeb7c2]">
                    Constraints: {task.intent.constraints.join(" · ")}
                  </p>
                )}
                {(task.intent.information_states?.length ?? 0) > 0 && (
                  <div
                    role="region"
                    aria-label="Known information limits"
                    className="mt-3 rounded-xl border border-amber-300/15 bg-amber-300/[0.04] p-3"
                  >
                    <p className="text-xs font-semibold text-amber-100">
                      Known information limits
                    </p>
                    <ul className="mt-2 space-y-1.5 text-xs leading-5 text-[#c2c9d1]">
                      {task.intent.information_states?.map((state) => (
                        <li key={`${state.topic}:${state.status}`}>
                          <span className="font-medium text-[#f5f2eb]">
                            {state.topic}
                          </span>
                          : {state.status.replaceAll("_", " ").toLowerCase()}
                          {state.necessity === "REQUIRED"
                            ? " · required for a precise analysis"
                            : " · optional context"}
                        </li>
                      ))}
                    </ul>
                    <p className="mt-2 text-xs leading-5 text-[#aeb7c2]">
                      These details will not be invented; conclusions that depend
                      on them will be qualified.
                    </p>
                  </div>
                )}
                <p className="mt-3 text-xs leading-5 text-[#8994a1]">
                  Confirm to start the task, or add another message below.
                </p>
                {allQuestions.length > 0 && (
                  <button
                    type="button"
                    className="mt-3 block text-xs font-semibold text-teal-200 underline underline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
                    onClick={() => navigateToQuestion(allQuestions.length - 1)}
                  >
                    Review clarifications
                  </button>
                )}
                <Button
                  className="mt-4 bg-[#0d9488] text-[#041111] hover:bg-teal-300"
                  onClick={() => planMutation.mutate()}
                  disabled={planMutation.isPending}
                >
                  Confirm and start analysis
                </Button>
              </article>
            </li>
          )}
          {simpleConversation && task.result && (
            <li className="flex justify-start">
              <ConversationAnswer result={task.result} />
            </li>
          )}
          {questionError && (
            <li>
              <p
                role="alert"
                className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
              >
                {questionError}
              </p>
            </li>
          )}
          <li aria-live="polite">
            {workflowId && workflowQuery.isError && (
              <div role="alert" className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4">
                <p className="text-sm text-rose-900">{workflowQuery.error.message}</p>
                <Button
                  className="mt-3 bg-white text-slate-700 ring-1 ring-stone-300 hover:bg-stone-50"
                  onClick={() => void workflowQuery.refetch()}
                >
                  Retry loading status
                </Button>
              </div>
            )}
            {eventsQuery.isError && (
              <div
                role="alert"
                className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stone-200 bg-stone-50 p-4"
              >
                <p className="text-sm text-slate-700">
                  Saved activity could not be loaded: {eventsQuery.error.message}
                </p>
                <Button
                  className="bg-white text-slate-700 ring-1 ring-stone-300 hover:bg-stone-50"
                  onClick={() => void eventsQuery.refetch()}
                >
                  Retry activity
                </Button>
              </div>
            )}
            {previousRunsQuery.isError && (
              <p role="alert" className="mt-3 text-sm text-rose-700">
                Previous execution details could not be loaded.{" "}
                <button
                  type="button"
                  className="font-semibold underline"
                  onClick={() => void previousRunsQuery.refetch()}
                >
                  Retry
                </button>
              </p>
            )}
          </li>
        </ol>

        {attachmentRequired && (
          <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
            <p className="text-sm font-semibold text-amber-950">
              This task needs its dataset before analysis can begin.
            </p>
            <p className="mt-1 text-xs leading-5 text-amber-900">
              Upload a CSV or XLSX file here, or choose one from your Knowledge Base.
            </p>
            <Link
              to="/knowledge-base"
              className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-amber-950 underline underline-offset-2"
            >
              Open Knowledge Base
              <ArrowRight aria-hidden="true" size={13} />
            </Link>
          </div>
        )}

        {canContinue ? (
          <div className="mt-7 border-t border-white/[0.08] pt-5">
            {!simpleConversation && (
              <p className="mb-3 text-xs font-medium text-[#8994a1]">
                Add a detail or refine this task
              </p>
            )}
            <ConversationComposer
              value={followUpText}
              onChange={setFollowUpText}
              files={followUpFiles}
              onFilesChange={setFollowUpFiles}
              onSend={() =>
                continueMutation.mutate({
                  content: followUpText.trim(),
                  files: followUpFiles,
                })
              }
              label={simpleConversation ? "Ask a follow-up" : "Follow-up message"}
              placeholder={
                simpleConversation
                  ? "Ask a follow-up question…"
                  : "Add a detail, ask for a refinement, or continue…"
              }
              sendLabel={simpleConversation ? "Send message" : "Send follow-up"}
              isSending={continueMutation.isPending}
              canSend={Boolean(followUpText.trim())}
            />
            {questionError && (
              <p role="alert" className="mt-3 text-sm text-rose-700">
                {questionError}
              </p>
            )}
          </div>
        ) : currentQuestion ? (
          <p className="mt-5 text-center text-xs text-slate-500">
            {currentQuestion.status !== "PENDING"
              ? "You are reviewing a saved clarification; use the navigation controls to continue."
              : currentQuestion.required
                ? "This detail is needed before analysis can continue."
                : "Answer or skip this detail to continue."}
          </p>
        ) : null}
      </motion.section>
        )}
      </AnimatePresence>

      {error && (
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
        >
          <p>{error}</p>
          {task.status === "PLANNED" && !workflowId && (
            <button
              type="button"
              className="font-semibold underline underline-offset-2"
              onClick={() => planMutation.mutate()}
            >
              {simpleConversation ? "Retry answer" : "Retry analysis"}
            </button>
          )}
        </div>
      )}
      {task.status === "PLANNED" && !workflowId && !planMutation.isPending && !error && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-teal-200 bg-teal-50 px-4 py-3">
          <p className="text-sm text-teal-950">
            {simpleConversation
              ? "Your direct answer is ready to retry."
              : "Your request is ready to run."}
          </p>
          <Button onClick={() => planMutation.mutate()}>
            {simpleConversation ? "Retry answer" : "Continue analysis"}
          </Button>
        </div>
      )}

      {!isProcessing &&
        task.conversation.previous_results.map((snapshot) =>
          snapshot.task_type === "PROBLEM_SOLVING" ? (
            <div key={snapshot.id} className="mt-4">
              <ConversationAnswer
                result={snapshot.result}
                label={`Earlier answer · ${snapshot.title}`}
              />
            </div>
          ) : (
            <div key={snapshot.id} className="mt-6">
              <TaskResult
                result={snapshot.result}
                title={`Earlier result · ${snapshot.title}`}
                taskType={snapshot.task_type}
              />
            </div>
          ),
        )}
      {!isProcessing &&
        workflow &&
        ["PARTIAL", "FAILED", "INTERRUPTED", "NOT_CONFIGURED"].includes(
          workflow.status,
        ) && (
          <motion.div
            key={`task-execution-summary:${workflow.id}`}
            initial={reduceMotion ? false : { opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-5"
          >
            {simpleConversation ? (
              <SimpleAnswerWorkflowOutcome
                workflow={workflow}
                onRetry={() => {
                  setWorkflowId(null);
                  setError("");
                  planMutation.mutate();
                }}
              />
            ) : (
              <TaskProcessingExperience
                task={task}
                workflow={workflow}
                events={activityEvents}
                planning={false}
                waitingForWorkflow={false}
                connectionState={liveWorkflow.connectionState}
                connectionError={null}
                eventLoadError={
                  eventsQuery.isError ? eventsQuery.error.message : null
                }
                onRetry={() => {
                  setWorkflowId(null);
                  setError("");
                  planMutation.mutate();
                }}
              />
            )}
          </motion.div>
        )}
      {!isProcessing && task.result && !simpleConversation && (
        <motion.div
          key={`task-result:${task.id}:${task.conversation.revision}`}
          initial={reduceMotion ? false : { opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: reduceMotion ? 0 : 0.3 }}
          className="mt-6"
        >
          <TaskResult
            result={task.result}
            taskType={task.intent.task_type}
            workflow={workflow}
          />
        </motion.div>
      )}
    </div>
  );
}

function QuestionReply({
  question,
  answer,
  onAnswerChange,
  files,
  onFilesChange,
  onSend,
  onSkip,
  onSkipAll,
  isSending,
  isSkipping,
  showSkipAll,
  onPrevious,
  onNext,
  canGoPrevious,
  canGoNext,
  onReturnToSummary,
  showReturnToSummary,
  navigationDisabled,
}: {
  question: GeneralTaskQuestion;
  answer: string;
  onAnswerChange: (value: string) => void;
  files: File[];
  onFilesChange: (files: File[]) => void;
  onSend: () => void;
  onSkip: () => void;
  onSkipAll: () => void;
  isSending: boolean;
  isSkipping: boolean;
  showSkipAll: boolean;
  onPrevious: () => void;
  onNext: () => void;
  canGoPrevious: boolean;
  canGoNext: boolean;
  onReturnToSummary: () => void;
  showReturnToSummary: boolean;
  navigationDisabled: boolean;
}) {
  const isFileQuestion = question.answer_kind === "FILE";
  return (
    <div className="mt-4 border-t border-stone-200 pt-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <span
          className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${
            question.required
              ? "bg-amber-100 text-amber-900"
              : "bg-teal-100 text-teal-800"
          }`}
        >
          {question.required ? "Needed to proceed" : "Optional detail"}
        </span>
        {isFileQuestion && (
          <span className="text-xs text-slate-500">
            CSV or XLSX · maximum 50 MB
          </span>
        )}
      </div>
      <ConversationComposer
        value={answer}
        onChange={onAnswerChange}
        files={files}
        onFilesChange={onFilesChange}
        onSend={onSend}
        label={isFileQuestion ? "Attach the required dataset" : "Your answer"}
        placeholder={
          isFileQuestion
            ? "Choose the dataset needed for this calculation…"
            : "Share a short answer or attach supporting material…"
        }
        sendLabel={
          isFileQuestion
            ? "Upload required file"
            : question.status === "PENDING"
              ? "Send answer"
              : "Save changes"
        }
        isSending={isSending}
        canSend={
          isFileQuestion
            ? files.length > 0
            : Boolean(answer.trim() || files.length > 0)
        }
      />
      <div className="mt-3 flex flex-wrap gap-2">
        {question.status !== "PENDING" && (
          <p className="w-full text-xs text-slate-500">
            {question.status === "SKIPPED"
              ? "This question was skipped. You can answer it now if you have the information."
              : "You can edit this saved answer; later questions and skipped states are preserved."}
          </p>
        )}
        {question.status === "PENDING" && !question.required && (
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-white hover:text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600 disabled:opacity-50"
            disabled={isSkipping}
            onClick={onSkip}
          >
            Skip this question
          </button>
        )}
        {showSkipAll && (
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-xs font-semibold text-teal-700 hover:bg-teal-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600 disabled:opacity-50"
            disabled={isSkipping}
            onClick={onSkipAll}
          >
            Skip all optional questions
          </button>
        )}
      </div>
      <nav
        aria-label="Clarification navigation"
        className="mt-3 flex flex-wrap items-center gap-2 border-t border-stone-200 pt-3"
      >
        <button
          type="button"
          className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-white hover:text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600 disabled:cursor-not-allowed disabled:opacity-50"
          disabled={!canGoPrevious || navigationDisabled}
          onClick={onPrevious}
        >
          Previous question
        </button>
        <button
          type="button"
          className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-white hover:text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600 disabled:cursor-not-allowed disabled:opacity-50"
          disabled={!canGoNext || navigationDisabled}
          onClick={onNext}
        >
          Next question
        </button>
        {showReturnToSummary && (
          <button
            type="button"
            className="ml-auto rounded-lg px-3 py-2 text-xs font-semibold text-teal-700 hover:bg-teal-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600 disabled:opacity-50"
            disabled={navigationDisabled}
            onClick={onReturnToSummary}
          >
            Return to task summary
          </button>
        )}
      </nav>
    </div>
  );
}

async function uploadAndAttachTaskFiles(
  taskId: string,
  task: GeneralTask,
  files: File[],
): Promise<GeneralTask> {
  const uploaded = [];
  for (const file of files) {
    const document = await documentsApi.upload(file);
    if (document.processing_status !== "READY") {
      throw new Error(
        document.processing_error ??
          `${file.name} is not ready yet. Wait for processing, then try again.`,
      );
    }
    uploaded.push(document);
  }
  const pendingRequiredFileQuestion = task.conversation.questions.some(
    (question) =>
      question.status === "PENDING" &&
      question.required &&
      question.answer_kind === "FILE",
  );
  if (
    pendingRequiredFileQuestion &&
    !uploaded.some((document) => document.category === "DATASET")
  ) {
    throw new Error("This task needs a CSV or XLSX dataset to proceed.");
  }
  const documentIds = new Set(task.document_ids);
  for (const document of uploaded) documentIds.add(document.id);
  return intelligenceApi.attachTaskDocuments(taskId, Array.from(documentIds));
}

function TaskStatus({ status }: { status: string }) {
  const style =
    status === "COMPLETED"
      ? "border-teal-200 bg-teal-50 text-teal-900"
      : status === "FAILED" || status === "PARTIAL"
        ? "border-rose-200 bg-rose-50 text-rose-800"
        : "border-stone-200 bg-white text-slate-600";
  const label =
    status === "NEEDS_INPUT"
      ? "Waiting for your input"
      : status === "RUNNING"
        ? "In progress"
        : status.replaceAll("_", " ").toLowerCase();
  return <span className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${style}`}>{label}</span>;
}

function SimpleAnswerProcessing({
  workflow,
  events,
  planning,
  waitingForWorkflow,
}: {
  workflow?: Workflow;
  events: WorkflowEvent[];
  planning: boolean;
  waitingForWorkflow: boolean;
}) {
  const answerTask = workflow?.tasks.find((task) =>
    task.agent_id.startsWith("result-synthesizer"),
  );
  const latestEvent = events.at(-1);
  const latestEventAgentId =
    typeof latestEvent?.payload.agent_id === "string"
      ? latestEvent.payload.agent_id
      : null;
  const message = planning
    ? "Preparing a direct answer."
    : waitingForWorkflow
      ? "Loading the saved execution status."
      : workflow?.status === "PENDING"
        ? "Your answer is queued."
        : workflow?.status === "RUNNING" && answerTask?.status === "RUNNING"
          ? "Writing your answer."
          : workflow?.status === "RUNNING"
            ? "Working on your question."
            : workflow?.status === "COMPLETED"
              ? "Execution finished. Loading your answer."
              : "Checking the saved execution status.";

  return (
    <section
      aria-label="Direct answer processing"
      aria-live="polite"
      aria-busy={planning || waitingForWorkflow || workflow?.status === "RUNNING"}
      data-tour="processing"
      className="mx-auto max-w-3xl rounded-2xl border border-white/[0.08] bg-[#10141b] px-4 py-4 shadow-xl shadow-black/15 sm:px-6"
    >
      <div className="flex items-start gap-3">
        <span
          aria-hidden="true"
          className="mt-1 size-2 shrink-0 rounded-full bg-teal-300 shadow-[0_0_14px_rgba(20,184,166,0.65)] motion-safe:animate-pulse"
        />
        <div className="min-w-0">
          <p className="text-sm font-medium text-[#e2e7ec]">{message}</p>
          {latestEvent && (
            <p className="mt-1 text-xs leading-5 text-[#8994a1]">
              Latest saved activity:{" "}
              {activityLabel(
                latestEvent.event_type,
                latestEventAgentId,
                true,
              )}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function SimpleAnswerWorkflowOutcome({
  workflow,
  onRetry,
}: {
  workflow: Workflow;
  onRetry: () => void;
}) {
  const answerTask = workflow.tasks.find((task) =>
    task.agent_id.startsWith("result-synthesizer"),
  );
  const message =
    answerTask?.error_message ??
    `The direct-answer workflow ended with status ${workflow.status.toLowerCase()}.`;

  return (
    <section
      aria-label="Direct answer status"
      role="alert"
      className="mt-5 rounded-2xl border border-rose-300/20 bg-rose-300/[0.06] p-4 sm:p-5"
    >
      <h2 className="text-sm font-semibold text-rose-100">
        The answer could not be completed
      </h2>
      <p className="mt-2 text-sm leading-6 text-rose-100/80">{message}</p>
      <Button
        className="mt-4 border border-rose-200/20 bg-[#171013] text-rose-100 hover:bg-[#251417]"
        onClick={onRetry}
      >
        Try again
      </Button>
    </section>
  );
}

type ProcessingStageState = "complete" | "active" | "waiting" | "attention";

interface ProcessingStage {
  label: string;
  detail: string;
  state: ProcessingStageState;
  tasks?: WorkflowTask[];
}

function TaskProcessingExperience({
  task,
  workflow,
  events,
  planning,
  waitingForWorkflow,
  connectionState,
  connectionError,
  eventLoadError,
  onRetry,
}: {
  task: GeneralTask;
  workflow?: Workflow;
  events: WorkflowEvent[];
  planning: boolean;
  waitingForWorkflow: boolean;
  connectionState: string;
  connectionError: string | null;
  eventLoadError: string | null;
  onRetry: () => void;
}) {
  const reduceMotion = useReducedMotion();
  const tasks = workflow?.tasks ?? [];
  const specialists = tasks.filter(
    (item) => !item.agent_id.startsWith("result-synthesizer"),
  );
  const activeSpecialists = specialists.filter(
    (item) => item.status === "RUNNING",
  ).length;
  const stages = getProcessingStages(task, workflow, planning);
  const activeStage = stages.find((stage) => stage.state === "active");
  const attentionStage = stages.find((stage) => stage.state === "attention");
  const liveWork = planning || workflow?.status === "RUNNING";
  const currentStageLabel =
    activeStage?.label ??
    (attentionStage
      ? "Needs attention"
      : workflow?.status === "PENDING"
        ? "Queued"
        : "Waiting for execution");
  const latestEvent = events.at(-1);
  const latestAgentId =
    typeof latestEvent?.payload.agent_id === "string"
      ? latestEvent.payload.agent_id
      : null;
  const latestAgent = tasks.find((item) => item.agent_id === latestAgentId);
  const header = !workflow
    ? "Planning your response"
    : workflow.status === "PENDING"
      ? "Your workflow is queued"
      : workflow.status === "RUNNING"
        ? "Working through your request"
        : workflow.status === "PARTIAL"
          ? "Some assignments need attention"
          : workflow.status === "FAILED" || workflow.status === "INTERRUPTED"
            ? "The workflow did not complete"
            : workflow.status === "NOT_CONFIGURED"
              ? "A required service is not configured"
              : "Workflow status";
  const subtitle =
    latestEvent && latestAgent
      ? `${activityLabel(
          latestEvent.event_type,
          latestAgent.agent_id,
          specialists.length === 0,
        )} · ${latestAgent.professional_role}`
      : latestEvent
        ? activityLabel(latestEvent.event_type, latestAgentId, specialists.length === 0)
        : waitingForWorkflow
          ? "Loading the saved workflow state."
          : planning
            ? "The task is being planned. Specialist assignments appear after the plan is saved."
            : "Waiting for the first persisted workflow event.";

  return (
    <section
      aria-label="Task processing"
      data-tour="processing"
      aria-live="polite"
      aria-busy={planning || waitingForWorkflow || workflow?.status === "RUNNING"}
      className="mx-auto w-full max-w-6xl"
    >
      <Card className="overflow-hidden rounded-[1.6rem] border-white/[0.08] bg-gradient-to-br from-[#10161d] via-[#0d1117] to-[#090b0f] p-5 shadow-2xl shadow-black/25 sm:p-8">
        <div className="mx-auto max-w-none">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <span className="grid size-11 shrink-0 place-items-center rounded-2xl bg-teal-100 text-teal-800">
                <Sparkles aria-hidden="true" size={20} />
              </span>
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.15em] text-teal-800">
                  Processing
                </p>
                <h2 className="mt-1 text-xl font-semibold tracking-tight text-slate-900 sm:text-2xl">
                  {header}
                </h2>
                <p className="mt-2 text-sm leading-6 text-slate-600">
                  {subtitle}
                </p>
              </div>
            </div>
            {workflow?.status === "RUNNING" && (
              <span className="inline-flex items-center gap-2 rounded-full bg-teal-50 px-3 py-1.5 text-xs font-medium text-teal-800">
                <LoaderCircle
                  aria-hidden="true"
                  className="motion-safe:animate-spin"
                  size={14}
                />
                Live
              </span>
            )}
          </div>

          <div className="mt-7 grid items-center gap-6 border-y border-white/[0.08] py-6 md:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] md:gap-8 md:py-8">
            <OrbitalIntelligenceCore
              mode="processing"
              label={`Processing hub. ${currentStageLabel}. ${activeSpecialists} specialist agents currently executing.`}
              className="mx-auto max-w-[360px]"
              agents={specialists.slice(0, 6).map((specialist) => ({
                id: specialist.id,
                name: specialist.professional_role,
                status: specialist.status,
              }))}
            />
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-teal-800">
                {liveWork ? "Current activity" : "Saved workflow state"}
              </p>
              <h3 className="mt-1 text-base font-semibold text-slate-950">
                {currentStageLabel}
              </h3>
              <p className="mt-2 text-sm leading-6 text-slate-600">
                {activeStage?.detail ??
                  attentionStage?.detail ??
                  (workflow?.status === "PENDING"
                    ? "The workflow is queued. No agent is shown as running."
                    : "The stages below reflect saved task context and workflow assignments.")}
              </p>
              {specialists.length > 0 && (
                <p className="mt-3 text-xs leading-5 text-slate-500">
                  The orbital labels show actual specialist assignments and
                  saved statuses for this run.
                </p>
              )}
            </div>
          </div>

          <ol aria-label="Processing stages" className="mt-7 space-y-2">
            {stages.map((stage, index) => (
              <motion.li
                key={stage.label}
                initial={reduceMotion ? false : { opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{
                  duration: reduceMotion ? 0 : 0.18,
                  delay: reduceMotion ? 0 : index * 0.035,
                }}
                className={`flex items-start gap-3 rounded-xl border px-3 py-3 ${
                  stage.state === "active"
                    ? "border-teal-200 bg-teal-50/70"
                    : stage.state === "attention"
                      ? "border-amber-200 bg-amber-50/70"
                      : "border-stone-200 bg-white"
                }`}
              >
                <StageIcon state={stage.state} />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">
                      {stage.label}
                    </h3>
                    <span className="text-xs text-slate-500">
                      {stageStateLabel(stage.state)}
                    </span>
                  </div>
                  <p className="mt-1 text-xs leading-5 text-slate-600">
                    {stage.detail}
                  </p>
                </div>
              </motion.li>
            ))}
          </ol>

          {tasks.length > 0 && specialists.length === 0 && (
            <p className="mt-5 rounded-xl border border-stone-200 bg-stone-50 px-4 py-3 text-sm leading-6 text-slate-700">
              This is a single-step response. No specialist agents were assigned.
            </p>
          )}

          {specialists.length > 0 && (
            <div className="mt-6">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">
                  Assigned specialists
                </h3>
                <p className="text-xs text-slate-500">
                  {activeSpecialists > 1
                    ? `${activeSpecialists} are executing in parallel`
                    : (workflow?.max_concurrency ?? 1) > 1 &&
                        specialists.filter((item) => item.dependencies.length === 0)
                          .length > 1
                      ? "Independent assignments may run in parallel"
                      : "Status follows saved workflow events"}
                </p>
              </div>
              <ul className="mt-3 space-y-3">
                {specialists.map((specialist, index) => (
                  <motion.li
                    key={specialist.id}
                    layout={!reduceMotion}
                    initial={reduceMotion ? false : { opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{
                      duration: reduceMotion ? 0 : 0.18,
                      delay: reduceMotion ? 0 : index * 0.025,
                    }}
                    className="rounded-xl border border-stone-200 bg-white p-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-slate-900">
                          {specialist.professional_role}
                        </p>
                        <p className="mt-1 text-xs font-medium text-slate-500">
                          {specialist.display_name}
                        </p>
                      </div>
                      <AgentStatusIndicator
                        status={
                          specialist.status === "INTERRUPTED"
                            ? "INTERRUPTED"
                            : getAgentVisualStatus(
                                specialist,
                                tasks,
                                events,
                              )
                        }
                      />
                    </div>
                    <p className="mt-3 text-sm leading-6 text-slate-700">
                      {specialist.objective}
                    </p>
                    {specialist.dependencies.length > 0 && (
                      <p className="mt-2 text-xs leading-5 text-slate-500">
                        Waiting on:{" "}
                        {specialist.dependencies
                          .map(
                            (dependency) =>
                              tasks.find(
                                (candidate) =>
                                  candidate.agent_id === dependency,
                              )?.display_name ?? dependency,
                          )
                          .join(", ")}
                      </p>
                    )}
                    {specialist.error_message && (
                      <p
                        role="alert"
                        className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs leading-5 text-rose-900"
                      >
                        {specialist.error_message}
                      </p>
                    )}
                  </motion.li>
                ))}
              </ul>
            </div>
          )}

          {events.length > 0 && (
            <div className="mt-6 border-t border-stone-200 pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Recent saved activity
              </h3>
              <ol className="mt-3 space-y-2">
                {events.slice(-5).reverse().map((event) => {
                  const agent =
                    typeof event.payload.agent_id === "string"
                      ? tasks.find(
                          (candidate) =>
                            candidate.agent_id === event.payload.agent_id,
                        )
                      : undefined;
                  return (
                    <li
                      key={event.id}
                      className="flex items-baseline justify-between gap-3 text-xs"
                    >
                      <span className="text-slate-700">
                        {activityLabel(
                          event.event_type,
                          agent?.agent_id,
                          specialists.length === 0,
                        )}
                        {agent ? ` · ${agent.professional_role}` : ""}
                      </span>
                      <time className="shrink-0 text-stone-500">
                        {new Date(event.created_at).toLocaleTimeString()}
                      </time>
                    </li>
                  );
                })}
              </ol>
            </div>
          )}

          {workflow && workflow.status === "RUNNING" && (
            <p className="mt-5 text-xs text-slate-500" role="status">
              Live updates: {connectionState}
            </p>
          )}
          {connectionError && (
            <p
              role="alert"
              className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950"
            >
              {connectionError} Saved state will continue to be checked.
            </p>
          )}
          {eventLoadError && (
            <p
              role="alert"
              className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950"
            >
              Saved activity could not be loaded: {eventLoadError}
            </p>
          )}
        </div>
      </Card>

      {workflow &&
        ["FAILED", "PARTIAL", "INTERRUPTED"].includes(workflow.status) && (
          <Card className="mt-4 flex flex-wrap items-center justify-between gap-4 border-rose-200 bg-rose-50 p-4">
            <div className="flex items-start gap-2">
              <AlertCircle
                aria-hidden="true"
                className="mt-0.5 shrink-0 text-rose-800"
                size={17}
              />
              <p className="text-sm leading-6 text-rose-900">
                The saved workflow did not complete fully. Its failed or blocked
                assignments are shown above; retry starts a new run.
              </p>
            </div>
            <Button onClick={onRetry}>Retry analysis</Button>
          </Card>
        )}
    </section>
  );
}

function getProcessingStages(
  task: GeneralTask,
  workflow: Workflow | undefined,
  planning: boolean,
): ProcessingStage[] {
  const tasks = workflow?.tasks ?? [];
  const stages: ProcessingStage[] = [
    {
      label: "Understanding query",
      detail: "The request and its classified task context are saved.",
      state: "complete",
    },
    {
      label: "Planning",
      detail: planning
        ? "The backend planner is preparing a task-specific execution plan."
        : workflow
          ? "The execution plan was saved with this workflow."
          : "Waiting for planning to start.",
      state: planning ? "active" : workflow ? "complete" : "waiting",
    },
    {
      label: "Agent assignment",
      detail:
        tasks.length > 0
          ? `${tasks.length} workflow assignment${tasks.length === 1 ? " was" : "s were"} saved by the backend.`
          : "Assignments appear here only after the backend saves a workflow.",
      state: tasks.length > 0 ? "complete" : "waiting",
    },
  ];
  const specialists = tasks.filter(
    (item) => !item.agent_id.startsWith("result-synthesizer"),
  );
  const groups: Array<{
    label: string;
    detail: string;
    matches: (item: WorkflowTask) => boolean;
  }> = [
    {
      label: "Research",
      detail: "Source-gathering assignments from the saved plan.",
      matches: (item) =>
        item.required_capabilities.includes("evidence_retrieval") ||
        /\b(research|source|evidence)\b/i.test(item.professional_role),
    },
    {
      label: "Analysis",
      detail: "Analysis assignments from the saved plan.",
      matches: (item) =>
        item.required_capabilities.some((capability) =>
          ["dataset_analysis", "risk_identification", "alternative_comparison"].includes(
            capability,
          ),
        ) ||
        /\b(analyst|analysis|evaluator|comparison|career planner|business planner)\b/i.test(
          item.professional_role,
        ),
    },
    {
      label: "Verification",
      detail: "Verification assignments from the saved plan.",
      matches: (item) =>
        item.required_capabilities.some((capability) =>
          /\b(verif|contradiction)\b/i.test(capability),
        ) || /\b(verif|quality check)\b/i.test(item.professional_role),
    },
  ];
  for (const group of groups) {
    const assigned = specialists.filter(group.matches);
    if (assigned.length === 0) continue;
    stages.push({
      label: group.label,
      detail: group.detail,
      state: aggregateTaskStage(assigned),
      tasks: assigned,
    });
  }
  const synthesisTasks = tasks.filter((item) =>
    item.agent_id.startsWith("result-synthesizer"),
  );
  if (synthesisTasks.length > 0) {
    const simpleResponse = specialists.length === 0;
    stages.push({
      label: simpleResponse ? "Preparing answer" : "Final synthesis",
      detail: simpleResponse
        ? "The configured answer handler is processing this direct response."
        : "The final result handler is working from saved specialist outputs.",
      state: aggregateTaskStage(synthesisTasks),
      tasks: synthesisTasks,
    });
  } else if (task.status === "RUNNING" && workflow) {
    stages.push({
      label: "Final synthesis",
      detail: "No final synthesis assignment is present in the saved plan.",
      state: "attention",
    });
  }
  return stages;
}

function aggregateTaskStage(tasks: WorkflowTask[]): ProcessingStageState {
  if (
    tasks.some((task) =>
      ["FAILED", "NOT_CONFIGURED", "BLOCKED", "INTERRUPTED"].includes(
        task.status,
      ),
    )
  ) {
    return "attention";
  }
  if (tasks.some((task) => task.status === "RUNNING")) return "active";
  if (tasks.every((task) => task.status === "COMPLETED")) return "complete";
  return "waiting";
}

function StageIcon({ state }: { state: ProcessingStageState }) {
  if (state === "complete") {
    return (
      <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-teal-100 text-teal-800">
        <Check aria-hidden="true" size={14} />
      </span>
    );
  }
  if (state === "active") {
    return (
      <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-teal-100 text-teal-800">
        <LoaderCircle
          aria-hidden="true"
          className="motion-safe:animate-spin"
          size={15}
        />
      </span>
    );
  }
  if (state === "attention") {
    return (
      <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-amber-100 text-amber-800">
        <AlertCircle aria-hidden="true" size={15} />
      </span>
    );
  }
  return (
    <span className="mt-0.5 grid size-6 shrink-0 place-items-center text-slate-400">
      <Circle aria-hidden="true" size={16} />
    </span>
  );
}

function stageStateLabel(state: ProcessingStageState): string {
  if (state === "complete") return "Complete";
  if (state === "active") return "In progress";
  if (state === "attention") return "Needs attention";
  return "Waiting";
}

function mergeWorkflowEvents(
  current: WorkflowEvent[],
  incoming: WorkflowEvent[],
): WorkflowEvent[] {
  const merged = new Map(current.map((event) => [event.id, event]));
  for (const event of incoming) merged.set(event.id, event);
  return Array.from(merged.values()).sort(
    (left, right) =>
      left.created_at.localeCompare(right.created_at) ||
      left.id.localeCompare(right.id),
  );
}

function activityLabel(
  eventType: string,
  agentId?: string | null,
  directAnswer = false,
): string {
  if (agentId?.startsWith("result-synthesizer")) {
    const synthesisLabels: Record<string, string> = directAnswer
      ? {
          "task.started": "Direct answer started",
          "task.completed": "Direct answer prepared",
          "task.finished": "Direct answer ended without a completed result",
          "task.interrupted": "Direct answer was interrupted",
        }
      : {
          "task.started": "Final synthesis started",
          "task.completed": "Final synthesis completed",
          "task.finished": "Final synthesis ended without a completed result",
          "task.interrupted": "Final synthesis was interrupted",
        };
    if (synthesisLabels[eventType]) return synthesisLabels[eventType];
  }
  const labels: Record<string, string> = {
    "run.created": "Execution queued",
    "run.started": "Analysis started",
    "task.started": "A specialist began its assigned work",
    "task.completed": "A specialist completed its work",
    "task.finished": "A specialist finished without a completed result",
    "task.retrying": "A failed step is being retried",
    "task.blocked": "A step is waiting on a prerequisite",
    "task.interrupted": "A specialist step was interrupted",
    "run.completed": "Analysis finished",
    "run.failed": "Analysis failed",
    "run.resumed": "Analysis resumed",
  };
  return labels[eventType] ?? eventType.replaceAll(".", " ");
}

function ConversationAnswer({
  result,
  label = "DecisionMind AI",
}: {
  result: Record<string, unknown>;
  label?: string;
}) {
  const answer = typeof result.answer === "string" ? result.answer : "";
  const citations = Array.isArray(result.citations)
    ? result.citations.filter(
        (citation): citation is Record<string, unknown> =>
          typeof citation === "object" && citation !== null,
      )
    : [];
  const sources = Array.isArray(result.sources) ? result.sources : [];

  return (
    <article
      data-tour="final-result"
      className="w-full max-w-[92%] rounded-2xl rounded-bl-md border border-white/[0.08] bg-[#10141b] px-4 py-4 text-[#e2e7ec] sm:max-w-[86%] sm:px-5"
    >
      <p className="mb-2 text-[11px] font-semibold text-teal-200">{label}</p>
      {answer ? (
        <AssistantMessageContent content={answer} />
      ) : (
        <p className="text-sm leading-6 text-[#aeb7c2]">
          No direct answer was saved.
        </p>
      )}
      {citations.length > 0 && (
        <ul aria-label="Sources cited" className="mt-4 space-y-2 border-t border-white/[0.08] pt-3">
          {citations.map((citation, index) => {
            const reference =
              typeof citation.reference === "string"
                ? citation.reference
                : "";
            const source = sources.find(
              (item): item is Record<string, unknown> =>
                typeof item === "object" &&
                item !== null &&
                item.reference === reference,
            );
            const url = source ? safeHttpUrl(source.url) : null;
            const sourceTitle =
              source && typeof source.title === "string"
                ? source.title
                : reference;
            return (
              <li
                key={`${reference}:${index}`}
                className="text-xs leading-5 text-[#aeb7c2]"
              >
                {typeof citation.claim === "string" && (
                  <span>{citation.claim} </span>
                )}
                {url ? (
                  <a
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-medium text-teal-200 underline underline-offset-2 hover:text-white"
                  >
                    {sourceTitle || "Open source"}
                  </a>
                ) : (
                  sourceTitle && <span>{sourceTitle}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </article>
  );
}

interface AnswerBlock {
  kind: "paragraph" | "heading" | "unordered-list" | "ordered-list" | "code";
  lines: string[];
  level?: number;
  language?: string;
}

function AssistantMessageContent({ content }: { content: string }) {
  const blocks = parseAnswerBlocks(content);
  return (
    <div className="space-y-3 text-sm leading-6 text-[#e2e7ec]">
      {blocks.map((block, index) => {
        if (block.kind === "heading") {
          const Heading = (`h${block.level ?? 3}`) as "h2" | "h3" | "h4" | "h5";
          return (
            <Heading
              key={index}
              className="pt-1 font-semibold leading-6 text-[#f5f2eb]"
            >
              {renderInlineAnswer(block.lines.join(" "))}
            </Heading>
          );
        }
        if (block.kind === "unordered-list" || block.kind === "ordered-list") {
          const List = block.kind === "unordered-list" ? "ul" : "ol";
          return (
            <List
              key={index}
              className={`space-y-1 pl-5 ${
                block.kind === "unordered-list" ? "list-disc" : "list-decimal"
              }`}
            >
              {block.lines.map((line, itemIndex) => (
                <li key={itemIndex}>{renderInlineAnswer(line)}</li>
              ))}
            </List>
          );
        }
        if (block.kind === "code") {
          return (
            <pre
              key={index}
              className="overflow-x-auto rounded-xl border border-white/10 bg-[#080b0f] p-3 text-xs leading-5 text-teal-100"
            >
              <code data-language={block.language || undefined}>
                {block.lines.join("\n")}
              </code>
            </pre>
          );
        }
        return (
          <p key={index} className="whitespace-pre-wrap">
            {renderInlineAnswer(block.lines.join("\n"))}
          </p>
        );
      })}
    </div>
  );
}

function parseAnswerBlocks(content: string): AnswerBlock[] {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: AnswerBlock[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }

    const openingFence = line.match(/^```([\w+-]*)\s*$/);
    if (openingFence) {
      const codeLines: string[] = [];
      index += 1;
      while (index < lines.length && !/^```\s*$/.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      blocks.push({
        kind: "code",
        lines: codeLines,
        language: openingFence[1],
      });
      continue;
    }

    const heading = line.match(/^(#{1,4})\s+(.+)$/);
    if (heading) {
      blocks.push({
        kind: "heading",
        lines: [heading[2]],
        level: Math.min(5, heading[1].length + 1),
      });
      index += 1;
      continue;
    }

    const listItem = line.match(/^\s*(?:[-*+]\s+|\d+[.)]\s+)(.+)$/);
    if (listItem) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items = [listItem[1]];
      index += 1;
      while (index < lines.length) {
        const nextItem = lines[index].match(
          /^\s*(?:[-*+]\s+|\d+[.)]\s+)(.+)$/,
        );
        if (!nextItem || /^\s*\d+[.)]\s+/.test(lines[index]) !== ordered) break;
        items.push(nextItem[1]);
        index += 1;
      }
      blocks.push({
        kind: ordered ? "ordered-list" : "unordered-list",
        lines: items,
      });
      continue;
    }

    const paragraph = [line];
    index += 1;
    while (
      index < lines.length &&
      lines[index].trim() &&
      !/^```/.test(lines[index]) &&
      !/^#{1,4}\s+/.test(lines[index]) &&
      !/^\s*(?:[-*+]\s+|\d+[.)]\s+)/.test(lines[index])
    ) {
      paragraph.push(lines[index]);
      index += 1;
    }
    blocks.push({ kind: "paragraph", lines: paragraph });
  }
  return blocks;
}

function renderInlineAnswer(value: string) {
  return value.split(/(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g).map((part, index) => {
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={index}
          className="rounded bg-black/30 px-1 py-0.5 font-mono text-[0.9em] text-teal-100"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={index} className="font-semibold text-[#f5f2eb]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("*") && part.endsWith("*")) {
      return <em key={index}>{part.slice(1, -1)}</em>;
    }
    return part;
  });
}

function TaskResult({
  result,
  title = "Decision Brief",
  taskType,
  workflow,
}: {
  result: Record<string, unknown> | null;
  title?: string;
  taskType?: string;
  workflow?: Workflow;
}) {
  if (!result) return null;
  const answer = typeof result.answer === "string" ? result.answer : "";
  const sections = Array.isArray(result.sections)
    ? result.sections.filter(
        (section): section is Record<string, unknown> =>
          typeof section === "object" && section !== null,
      )
    : [];
  const nextSteps = stringItems(result.next_steps);
  const assumptions = stringItems(result.assumptions);
  const limitations = stringItems(result.limitations);
  const citations = Array.isArray(result.citations)
    ? result.citations.filter(
        (citation): citation is Record<string, unknown> =>
          typeof citation === "object" && citation !== null,
      )
    : [];
  const claimEvidence = Array.isArray(result.claim_evidence)
    ? result.claim_evidence
        .map(asResultRecord)
        .filter(
          (claim): claim is Record<string, unknown> => claim !== null,
        )
    : [];
  const findings = Array.isArray(result.findings) ? result.findings : [];
  const sources = Array.isArray(result.sources) ? result.sources : [];
  const specialists = Array.isArray(result.specialists)
    ? result.specialists.filter(
        (specialist): specialist is Record<string, unknown> =>
          typeof specialist === "object" && specialist !== null,
      )
    : [];
  const evidenceReferences = Array.isArray(result.evidence_references)
    ? result.evidence_references
    : [];
  const taskTypeLabel = taskType
    ? taskType.replaceAll("_", " ").toLowerCase()
    : "task";
  const assignedAgents = (workflow?.tasks ?? []).filter(
    (task) => task.agent_id !== "result-synthesizer",
  );
  const verificationTask = assignedAgents.find(
    (task) =>
      task.required_capabilities.includes("verification") ||
      /verif/i.test(`${task.agent_id} ${task.professional_role}`),
  );
  const verification = verificationTask
    ? asResultRecord(asResultRecord(verificationTask.output)?.verification)
    : null;
  const verifiedReferences = stringItems(verification?.evidence_references);
  const verificationClaims = Array.isArray(verification?.claim_assessment)
    ? verification.claim_assessment
        .map(asResultRecord)
        .filter(
          (claim): claim is Record<string, unknown> => claim !== null,
        )
    : [];
  const [copyError, setCopyError] = useState("");

  async function copyResult() {
    const text = [
      answer,
      ...sections.map((section) =>
        [String(section.title ?? ""), String(section.content ?? "")].join("\n"),
      ),
      ...(nextSteps.length > 0
        ? ["Next steps", ...nextSteps.map((step) => `- ${step}`)]
        : []),
      ...(citations.length > 0
        ? [
            "Source references",
            ...citations.map(
              (citation) =>
                `- ${String(citation.claim ?? "")} (${String(citation.reference ?? "")})`,
            ),
          ]
        : []),
    ]
      .filter(Boolean)
      .join("\n\n");
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard access is unavailable in this browser.");
      }
      await navigator.clipboard.writeText(text);
      setCopyError("");
    } catch {
      setCopyError("This result could not be copied in the current browser.");
    }
  }

  return (
    <section className="space-y-4">
      <header
        data-tour="final-result"
        className="flex flex-wrap items-end justify-between gap-4 border-b border-white/[0.08] pb-5"
      >
        <div>
          <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-teal-300">
            {taskTypeLabel} · saved result
          </p>
          <h2 className="mt-1 text-2xl font-semibold tracking-tight text-[#f5f2eb]">
            {title}
          </h2>
        </div>
        {answer && (
          <Button
            className="border border-white/10 bg-[#151b23] text-[#c2c9d1] hover:bg-[#202833]"
            onClick={() => void copyResult()}
          >
            Copy result
          </Button>
        )}
      </header>
      {copyError && (
        <p role="alert" className="text-sm text-rose-700">
          {copyError}
        </p>
      )}
      {answer ? (
        <Card className="relative overflow-hidden rounded-2xl border-white/[0.09] bg-gradient-to-br from-[#141b23] via-[#111820] to-[#0b1115] p-5 shadow-xl shadow-black/15 sm:p-7">
          <span aria-hidden="true" className="absolute inset-y-0 left-0 w-1 bg-gradient-to-b from-teal-300 to-[#e0ae52]" />
          <h3 className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-teal-300">
            Executive Summary
          </h3>
          <div className="mt-3 text-base leading-7 text-[#f5f2eb] sm:text-[17px]">
            <AssistantMessageContent content={answer} />
          </div>
        </Card>
      ) : (
        <Card role="status" className="p-5 text-sm text-slate-600">
          A direct answer was not saved for this run. Check the execution status
          above and retry if available.
        </Card>
      )}
      {sections.length > 0 && (
        <section aria-label="Key Findings" className="space-y-3">
          <div className="flex items-center justify-between gap-3 px-1">
            <h3 className="font-mono text-[9px] font-semibold uppercase tracking-[0.15em] text-[#e0ae52]">
              Key Findings
            </h3>
            <span className="text-[10px] text-[#74808e]">
              {sections.length} saved section{sections.length === 1 ? "" : "s"}
            </span>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {sections.map((section, index) => (
              <Card
                key={`${String(section.title ?? "section")}:${index}`}
                className="rounded-xl border-white/[0.08] bg-[#10141b] p-5"
              >
                <h4 className="font-semibold text-[#f5f2eb]">
                  {typeof section.title === "string"
                    ? section.title
                    : "Additional finding"}
                </h4>
                {typeof section.content === "string" && (
                  <div className="mt-3">
                    <AssistantMessageContent content={section.content} />
                  </div>
                )}
              </Card>
            ))}
          </div>
        </section>
      )}
      {nextSteps.length > 0 && (
        <Card className="rounded-xl border-white/[0.08] bg-[#10141b] p-5 text-[#dce1e6]">
          <h3 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-teal-200">
            Recommended Next Steps
          </h3>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm leading-6 text-[#c2c9d1]">
            {nextSteps.map((step, index) => <li key={index}>{step}</li>)}
          </ul>
        </Card>
      )}
      {assumptions.length > 0 && (
        <Card className="p-5">
          <h3 className="font-semibold">Assumptions</h3>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm leading-6 text-slate-700">
            {assumptions.map((item, index) => <li key={index}>{item}</li>)}
          </ul>
        </Card>
      )}
      {limitations.length > 0 && (
        <Card className="border-amber-200 bg-amber-50 p-5">
          <h3 className="font-semibold text-amber-950">Limitations</h3>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm leading-6 text-amber-950">
            {limitations.map((item, index) => <li key={index}>{item}</li>)}
          </ul>
        </Card>
      )}
      <details className="rounded-xl border border-white/[0.08] bg-[#10141b] px-4 py-3">
        <summary className="cursor-pointer text-sm font-semibold text-[#e2e7ec]">
          Agent Intelligence
        </summary>
        <p className="mt-3 text-xs leading-5 text-[#8994a1]">
          How DecisionMind reached this answer, based on the saved workflow
          assignments and outputs.
        </p>
        {assignedAgents.length > 0 && (
          <div className="mt-4 space-y-3">
            {assignedAgents.map((agent) => (
              <article
                key={agent.id}
                className="rounded-lg border border-white/[0.08] bg-[#080b0f] p-4"
              >
                <header className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold text-[#e2e7ec]">
                      {agent.display_name}
                    </h3>
                    <p className="mt-1 text-xs text-[#9ca6b5]">
                      {agent.professional_role}
                    </p>
                  </div>
                  <span className="rounded-full border border-white/10 px-2 py-1 text-[10px] font-medium uppercase tracking-wide text-[#c2c9d1]">
                    {agent.status.replaceAll("_", " ").toLowerCase()}
                  </span>
                </header>
                <dl className="mt-4 space-y-3">
                  <div>
                    <dt className="text-[10px] font-semibold uppercase tracking-wide text-[#74808e]">
                      Responsibility
                    </dt>
                    <dd className="mt-1 text-sm leading-6 text-[#c2c9d1]">
                      {agent.responsibility}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] font-semibold uppercase tracking-wide text-[#74808e]">
                      Objective
                    </dt>
                    <dd className="mt-1 text-sm leading-6 text-[#c2c9d1]">
                      {agent.objective}
                    </dd>
                  </div>
                  {agent.task_scope.length > 0 && (
                    <div>
                      <dt className="text-[10px] font-semibold uppercase tracking-wide text-[#74808e]">
                        Assigned work
                      </dt>
                      <dd>
                        <ul className="mt-1 list-disc space-y-1 pl-5 text-sm leading-6 text-[#c2c9d1]">
                          {agent.task_scope.map((scope, index) => (
                            <li key={`${agent.id}:scope:${index}`}>{scope}</li>
                          ))}
                        </ul>
                      </dd>
                    </div>
                  )}
                  {agent.output ? (
                    <div>
                      <dt className="text-[10px] font-semibold uppercase tracking-wide text-[#74808e]">
                        Findings and work output
                      </dt>
                      <dd className="mt-1">
                        <ResultValue value={agent.output} />
                      </dd>
                    </div>
                  ) : agent.error_message ? (
                    <div role="alert" className="text-sm text-rose-300">
                      {agent.error_message}
                    </div>
                  ) : (
                    <p className="text-xs text-[#8994a1]">
                      No output was saved for this assignment.
                    </p>
                  )}
                  {agent.evidence_references.length > 0 && (
                    <div>
                      <dt className="text-[10px] font-semibold uppercase tracking-wide text-[#74808e]">
                        Evidence references
                      </dt>
                      <dd className="mt-1 break-all text-xs text-[#9ca6b5]">
                        {agent.evidence_references.join(" · ")}
                      </dd>
                    </div>
                  )}
                </dl>
              </article>
            ))}
          </div>
        )}
        {specialists.length > 0 && (
          <ul className="mt-4 space-y-2 text-sm text-[#c2c9d1]">
            {specialists.map((specialist, index) => (
              <li key={index} className="flex justify-between gap-3">
                <span>
                  {typeof specialist.role === "string"
                    ? specialist.role
                    : "Analysis step"}
                </span>
                <span className="shrink-0 text-[#74808e]">
                  {typeof specialist.status === "string"
                    ? specialist.status.replaceAll("_", " ").toLowerCase()
                    : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
        {evidenceReferences.length > 0 && (
          <p className="mt-3 text-xs text-[#74808e]">
            {evidenceReferences.length} source reference
            {evidenceReferences.length === 1 ? "" : "s"} were attached to the workflow findings.
          </p>
        )}
        {assignedAgents.length === 0 && specialists.length === 0 && (
          <p className="mt-4 text-sm text-[#9ca6b5]">
            No specialist assignments were saved for this result.
          </p>
        )}
        {findings.length > 0 && (
          <div className="mt-4 space-y-3 border-t border-white/[0.08] pt-4">
            {findings.map((finding: unknown, index: number) => {
              const item =
                typeof finding === "object" && finding !== null
                  ? (finding as Record<string, unknown>)
                  : {};
              return (
                <article
                  key={`${String(item.agent_id ?? "finding")}:${index}`}
                  className="rounded-lg border border-white/[0.06] bg-[#080b0f] p-3"
                >
                  <h3 className="text-xs font-semibold text-[#c2c9d1]">
                    {typeof item.role === "string" ? item.role : "Finding"}
                  </h3>
                  {item.output !== undefined && (
                    <div className="mt-2">
                      <ResultValue value={item.output} />
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </details>
      <section
        aria-label="Evidence Explorer"
        className="space-y-4 rounded-xl border border-white/[0.08] bg-[#10141b] p-5"
      >
        <div>
          <h3 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-teal-200">
            Evidence Explorer
          </h3>
          <p className="mt-1 text-xs leading-5 text-[#8994a1]">
            Retrieved sources and saved verification results are shown separately
            from the answer. A citation alone does not establish support.
          </p>
        </div>
        {citations.length > 0 ? (
          <div className="space-y-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[#c2c9d1]">
              Claims with source references
            </h4>
            {citations.map((citation, index) => {
              const reference =
                typeof citation.reference === "string"
                  ? citation.reference
                  : "";
              const matchingSources = sources.filter(
                (candidate): candidate is Record<string, unknown> =>
                  typeof candidate === "object" &&
                  candidate !== null &&
                  (candidate as Record<string, unknown>).reference === reference,
              );
              const claimAssessment = claimEvidence.find(
                (claim) => claim.claim === citation.claim,
              );
              const claimSourceItems = Array.isArray(
                claimAssessment?.supporting_sources,
              )
                ? claimAssessment.supporting_sources
                    .map(asResultRecord)
                    .filter(
                      (item): item is Record<string, unknown> =>
                        item !== null,
                    )
                : [];
              const claimSource = claimSourceItems.find(
                (item) => item.source_id === reference,
              );
              const source =
                claimSource
                  ? {
                      reference,
                      title: claimSource.title,
                      source_type: claimSource.source_type,
                      url: claimSource.url,
                      location: claimSource.location,
                      excerpt: claimSource.passage,
                    }
                  : matchingSources.find(
                        (candidate) =>
                          typeof citation.claim === "string" &&
                          candidate.excerpt === citation.claim,
                      ) ??
                    (matchingSources.length === 1
                      ? matchingSources[0]
                      : undefined);
              const sourceUrl = source ? safeHttpUrl(source.url) : null;
              const sourceLocation =
                source &&
                typeof source.location === "object" &&
                source.location !== null
                  ? (source.location as Record<string, unknown>)
                  : {};
              const sourceLocationText = Object.entries(sourceLocation)
                .map(
                  ([key, value]) =>
                    `${formatResultLabel(key)}: ${String(value)}`,
                )
                .join(" · ");
              return (
                <article
                  key={`${reference}:${index}`}
                  className="rounded-lg border border-white/[0.08] bg-[#080b0f] p-3"
                >
                  <p className="text-sm leading-6 text-[#dce1e6]">
                    {typeof citation.claim === "string"
                      ? citation.claim
                      : "Claim"}
                  </p>
                  {claimAssessment &&
                    typeof claimAssessment.verification_status === "string" && (
                      <p className="mt-1 text-xs text-[#9ca6b5]">
                        Claim assessment:{" "}
                        {formatResultLabel(claimAssessment.verification_status)}
                      </p>
                    )}
                  {source && (
                    <div className="mt-2 text-xs text-[#9ca6b5]">
                      <span>Source: </span>
                      {sourceUrl ? (
                        <a
                          href={sourceUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="font-medium text-teal-300 underline underline-offset-2 hover:text-teal-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-400"
                        >
                          {typeof source.title === "string"
                            ? source.title
                            : reference}
                        </a>
                      ) : (
                        <span>
                          {typeof source.title === "string"
                            ? source.title
                            : reference}
                        </span>
                      )}
                      {sourceLocationText && (
                        <p className="mt-1 text-[11px] text-[#8994a1]">
                          {sourceLocationText}
                        </p>
                      )}
                      {typeof source.source_type === "string" && (
                        <p className="mt-1 text-[11px] text-[#8994a1]">
                          Source type: {formatResultLabel(source.source_type)}
                        </p>
                      )}
                      {typeof source.excerpt === "string" && (
                        <p className="mt-2 leading-5 text-[#8994a1]">
                          {source.excerpt}
                        </p>
                      )}
                      {verificationTask && reference && (
                        <p className="mt-2 text-[#8994a1]">
                          Verifier source check:{" "}
                          {verifiedReferences.includes(reference)
                            ? "included in evidence checks"
                            : "not included in evidence checks"}
                        </p>
                      )}
                    </div>
                  )}
                  {!source && reference && (
                    <p className="mt-2 break-all text-xs text-[#74808e]">
                      Reference: {reference}
                    </p>
                  )}
                </article>
              );
            })}
          </div>
        ) : sources.length > 0 ? (
          <div className="space-y-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[#c2c9d1]">
              Retrieved sources
            </h4>
            {sources.map((source, index) => (
              <SourceReference key={index} source={source} />
            ))}
          </div>
        ) : (
          <p className="text-sm text-[#9ca6b5]">
            No source references were saved for this result.
          </p>
        )}
        <div className="border-t border-white/[0.08] pt-3">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-[#c2c9d1]">
            Cross-verification
          </h4>
          {verificationTask ? (
            <div className="mt-2 space-y-1 text-sm text-[#c2c9d1]">
              <p>
                Status:{" "}
                <strong className="font-semibold text-[#e2e7ec]">
                  {typeof verification?.evidence_status === "string"
                    ? verification.evidence_status
                    : verificationTask.status.replaceAll("_", " ")}
                </strong>
              </p>
              {typeof verification?.evidence_references_checked === "number" && (
                <p className="text-xs text-[#8994a1]">
                  {verification.evidence_references_checked} evidence reference
                  {verification.evidence_references_checked === 1 ? "" : "s"} checked
                </p>
              )}
              {verificationClaims.length > 0 && (
                <ul className="mt-3 space-y-2 border-t border-white/[0.08] pt-3">
                  {verificationClaims.map((claim, index) => (
                    <li
                      key={`verification-claim:${index}`}
                      className="rounded-md bg-[#080b0f] p-3 text-xs leading-5"
                    >
                      <p className="text-[#dce1e6]">
                        {typeof claim.claim === "string"
                          ? claim.claim
                          : "Claim assessment"}
                      </p>
                      <p className="mt-1 text-[#9ca6b5]">
                        Assessment:{" "}
                        {typeof claim.status === "string"
                          ? claim.status
                          : "not recorded"}
                      </p>
                      {stringItems(claim.source_references).length > 0 && (
                        <p className="mt-1 break-all text-[#74808e]">
                          References: {stringItems(claim.source_references).join(" · ")}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {typeof verification?.evidence_status !== "string" && (
                <p className="text-xs text-[#8994a1]">
                  The verification task did not save a structured evidence status.
                </p>
              )}
            </div>
          ) : workflow ? (
            <p className="mt-2 text-sm text-[#9ca6b5]">
              No independent verification assignment was saved for this workflow.
            </p>
          ) : (
            <p className="mt-2 text-sm text-[#9ca6b5]">
              Verification details are not attached to this saved result.
            </p>
          )}
        </div>
      </section>
    </section>
  );
}

function asResultRecord(value: unknown): Record<string, unknown> | null {
  let candidate = value;
  if (typeof candidate === "string") {
    try {
      candidate = JSON.parse(candidate);
    } catch {
      return null;
    }
  }
  return typeof candidate === "object" && candidate !== null && !Array.isArray(candidate)
    ? (candidate as Record<string, unknown>)
    : null;
}

function SourceReference({ source }: { source: unknown }) {
  if (typeof source !== "object" || source === null) return null;
  const item = source as Record<string, unknown>;
  const sourceLocation =
    typeof item.location === "object" && item.location !== null
      ? (item.location as Record<string, unknown>)
      : {};
  const url = safeHttpUrl(
    typeof item.url === "string" ? item.url : sourceLocation.url,
  );
  const publisher =
    typeof item.publisher === "string"
      ? item.publisher
      : typeof sourceLocation.publisher === "string"
        ? sourceLocation.publisher
        : "";
  const publicationDate =
    typeof item.publication_date === "string"
      ? item.publication_date
      : typeof sourceLocation.published_at === "string"
        ? sourceLocation.published_at
        : "";
  const retrievedAt =
    typeof item.retrieved_at === "string"
      ? item.retrieved_at
      : typeof sourceLocation.retrieved_at === "string"
        ? sourceLocation.retrieved_at
        : "";
  const location =
    Object.keys(sourceLocation).length > 0
      ? Object.entries(sourceLocation)
          .map(([key, value]) => `${formatResultLabel(key)}: ${String(value)}`)
          .join(" · ")
      : "";
  return (
    <article className="rounded-lg border border-white/[0.08] bg-[#080b0f] p-3 text-sm">
      <h4 className="font-medium text-[#e2e7ec]">
        {typeof item.title === "string" ? item.title : "Attached document"}
      </h4>
      {publisher && <p className="mt-1 text-xs text-[#9ca6b5]">{publisher}</p>}
      {location && <p className="mt-1 text-xs text-[#9ca6b5]">{location}</p>}
      {publicationDate && (
        <p className="mt-1 text-xs text-[#9ca6b5]">
          Published: {publicationDate}
        </p>
      )}
      {retrievedAt && (
        <p className="mt-1 text-xs text-[#9ca6b5]">
          Retrieved: {new Date(retrievedAt).toLocaleString()}
        </p>
      )}
      {url && (
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-2 inline-flex text-xs font-semibold text-teal-300 underline underline-offset-2 hover:text-teal-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-400"
        >
          Open source
        </a>
      )}
      {typeof item.excerpt === "string" && item.excerpt && (
        <p className="mt-2 whitespace-pre-wrap text-xs leading-5 text-[#c2c9d1]">
          {item.excerpt}
        </p>
      )}
    </article>
  );
}

function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:"
      ? url.toString()
      : null;
  } catch {
    return null;
  }
}

function stringItems(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];
}

function ResultValue({ value, depth = 0 }: { value: unknown; depth?: number }) {
  if (typeof value === "string") {
    let parsed: unknown;
    try {
      parsed = JSON.parse(value);
    } catch {
      parsed = undefined;
    }
    if (parsed !== undefined && depth < 4) {
      return <ResultValue value={parsed} depth={depth + 1} />;
    }
    return (
      <p className="whitespace-pre-wrap text-sm leading-6 text-[#c2c9d1]">
        {value}
      </p>
    );
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return <p className="text-sm text-[#c2c9d1]">{String(value)}</p>;
  }
  if (Array.isArray(value)) {
    return (
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-[#c2c9d1]">
        {value.map((item, index) => (
          <li key={index}>
            <ResultValue value={item} depth={depth + 1} />
          </li>
        ))}
      </ul>
    );
  }
  if (typeof value === "object" && value !== null) {
    return (
      <dl className="mt-3 space-y-3">
        {Object.entries(value).map(([key, item]) => (
          <div key={key}>
            <dt className="text-xs font-medium uppercase tracking-wide text-[#74808e]">
              {formatResultLabel(key)}
            </dt>
            <dd className="mt-1">
              <ResultValue value={item} depth={depth + 1} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  if (value === null) {
    return <p className="text-sm text-[#8994a1]">Not provided</p>;
  }
  return null;
}

function formatResultLabel(value: string): string {
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}
