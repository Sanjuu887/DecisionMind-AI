import {
  AlertCircle,
  Ban,
  CheckCircle2,
  Circle,
  CircleDot,
  LoaderCircle,
  Settings2,
} from "lucide-react";
import type { AgentVisualStatus } from "./workflow-graph-data";

type Status = AgentVisualStatus | "STARTED" | "INTERRUPTED";

const statusDetails: Record<
  Status,
  { label: string; className: string; icon: typeof Circle }
> = {
  PENDING: {
    label: "Pending",
    className: "border-zinc-200 bg-zinc-100 text-zinc-600",
    icon: Circle,
  },
  READY: {
    label: "Ready",
    className: "border-blue-200 bg-blue-50 text-blue-800",
    icon: CircleDot,
  },
  RUNNING: {
    label: "Running",
    className: "border-blue-300 bg-blue-100 text-blue-900",
    icon: LoaderCircle,
  },
  RETRYING: {
    label: "Retrying",
    className: "border-amber-300 bg-amber-50 text-amber-900",
    icon: LoaderCircle,
  },
  COMPLETED: {
    label: "Completed",
    className: "border-green-200 bg-green-50 text-green-800",
    icon: CheckCircle2,
  },
  FAILED: {
    label: "Failed",
    className: "border-red-200 bg-red-50 text-red-800",
    icon: AlertCircle,
  },
  BLOCKED: {
    label: "Blocked",
    className: "border-red-200 bg-red-50 text-red-800",
    icon: Ban,
  },
  INTERRUPTED: {
    label: "Interrupted",
    className: "border-amber-300 bg-amber-50 text-amber-900",
    icon: AlertCircle,
  },
  NOT_CONFIGURED: {
    label: "Not configured",
    className: "border-amber-200 bg-amber-50 text-amber-900",
    icon: Settings2,
  },
  STARTED: {
    label: "Started",
    className: "border-zinc-300 bg-white text-zinc-700",
    icon: CircleDot,
  },
};

export function AgentStatusIndicator({
  status,
  compact = false,
}: {
  status: Status;
  compact?: boolean;
}) {
  const detail = statusDetails[status];
  const Icon = detail.icon;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${detail.className}`}
      aria-label={`Status: ${detail.label}`}
    >
      <Icon
        aria-hidden="true"
        className={`h-3.5 w-3.5 ${
          status === "RUNNING" || status === "RETRYING"
            ? "motion-safe:animate-spin"
            : ""
        }`}
      />
      {!compact && detail.label}
    </span>
  );
}
