import type { GeneralTask } from "../api/intelligence";

export function isSimpleConversationTask(
  task: Pick<GeneralTask, "intent" | "document_ids">,
): boolean {
  const capabilities = task.intent.required_capabilities;
  return (
    task.intent.task_type === "PROBLEM_SOLVING" &&
    task.intent.alternatives.length === 0 &&
    task.document_ids.length === 0 &&
    capabilities.includes("local_llm_reasoning") &&
    capabilities.every((capability) => capability === "local_llm_reasoning")
  );
}
