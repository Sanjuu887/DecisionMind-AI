import { Link } from "react-router-dom";

export function DecisionMindMark({
  className = "size-10",
}: {
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={`decisionmind-mark relative inline-grid shrink-0 place-items-center rounded-full ${className}`}
    >
      <span className="decisionmind-mark-orbit absolute inset-[14%] rounded-full border border-teal-300/80" />
      <span className="decisionmind-mark-core size-[22%] rounded-full bg-[#e0ae52]" />
    </span>
  );
}

export function DecisionMindLogo({
  to = "/",
  compact = false,
  className = "",
}: {
  to?: string;
  compact?: boolean;
  className?: string;
}) {
  return (
    <Link
      to={to}
      aria-label="DecisionMind AI home"
      className={`inline-flex min-w-0 items-center gap-3 ${className}`}
    >
      <DecisionMindMark />
      {!compact && (
        <span className="truncate text-[15px] font-semibold tracking-[-0.02em] text-[#f5f2eb]">
          DecisionMind <span className="text-teal-300">AI</span>
        </span>
      )}
    </Link>
  );
}
