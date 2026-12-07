import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAppStore } from "../store/app-store";

const steps = [
  {
    target: '[data-tour="new-chat"]',
    path: "/tasks/new",
    title: "Your new workspace",
    body: "Describe a task in your own words. You do not need to choose a model or specialist.",
    sidebar: true,
  },
  {
    target: '[data-tour="composer"]',
    path: "/tasks/new",
    title: "Describe what you need",
    body: "Write naturally. The composer grows with your message, and Enter sends while Shift+Enter adds a line.",
    sidebar: false,
  },
  {
    target: '[data-tour="attachment"]',
    path: "/tasks/new",
    title: "Add relevant material",
    body: "Attach a supported file when it helps. Files are only required when the task cannot proceed without them.",
    sidebar: false,
  },
  {
    target: '[data-tour="clarification"]',
    path: "/tasks/new",
    title: "Clarify only what matters",
    body: "If an essential detail is missing, a follow-up appears in the conversation. Answer or skip optional questions there.",
    sidebar: false,
  },
  {
    target: '[data-tour="processing"]',
    path: "/tasks/new",
    title: "See the real work",
    body: "After submission, this workspace changes to show saved planning and execution status. Simple tasks stay lightweight.",
    sidebar: false,
  },
  {
    target: '[data-tour="agent-activity"]',
    path: "/agent-activity",
    title: "Review workflow activity",
    body: "This page lists persisted workflow runs. It is empty until a task or decision actually creates one.",
    sidebar: false,
  },
  {
    target: '[data-tour="research-evidence"]',
    path: "/knowledge-base",
    title: "Keep evidence in view",
    body: "Add or review documents and datasets here. Search and retrieval are used only when the task calls for them.",
    sidebar: false,
  },
  {
    target: '[data-tour="final-result"]',
    path: "/tasks/new",
    title: "Read the result in context",
    body: "Completed answers, relevant evidence, assumptions, and limitations stay with the conversation.",
    sidebar: false,
  },
  {
    target: '[data-tour="history-page"]',
    path: "/tasks/history",
    title: "Return to previous work",
    body: "Search and filter saved conversations, then reopen them with their persisted messages and results.",
    sidebar: false,
  },
  {
    target: '[data-tour="knowledge-base"]',
    path: "/knowledge-base",
    title: "Manage your Knowledge Base",
    body: "Review file status, inspect processed details, retry processing, or remove a document.",
    sidebar: false,
  },
  {
    target: '[data-tour="settings-page"]',
    path: "/settings",
    title: "Manage your workspace",
    body: "Update account details, replay this guide, or return to your conversations from the main navigation.",
    sidebar: false,
  },
];

interface SpotlightRect {
  top: number;
  left: number;
  width: number;
  height: number;
}

interface TooltipPosition {
  top: number;
  left: number;
  width: number;
  pointerOffset: number;
  placement: "above" | "below" | "center";
}

export function ProductTour({ userId }: { userId: string }) {
  const isOpen = useAppStore((state) => state.isTourOpen);
  const closeTour = useAppStore((state) => state.closeTour);
  const isNavigationOpen = useAppStore((state) => state.isNavigationOpen);
  const openNavigation = useAppStore((state) => state.openNavigation);
  const closeNavigation = useAppStore((state) => state.closeNavigation);
  const [stepIndex, setStepIndex] = useState(0);
  const [spotlight, setSpotlight] = useState<SpotlightRect | null>(null);
  const [position, setPosition] = useState<TooltipPosition | null>(null);
  const [missingTarget, setMissingTarget] = useState(false);
  const dialogRef = useRef<HTMLElement>(null);
  const tooltipRef = useRef<HTMLElement>(null);
  const dismissRef = useRef<() => void>(() => {});
  const taskContextPathRef = useRef<string | null>(null);
  const location = useLocation();
  const navigate = useNavigate();

  function dismiss() {
    window.localStorage.setItem(`decisionmind-tour-completed:${userId}`, "true");
    setStepIndex(0);
    setSpotlight(null);
    setPosition(null);
    closeNavigation();
    closeTour();
  }

  dismissRef.current = dismiss;

  useEffect(() => {
    if (!isOpen) return;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const focusable = () =>
      Array.from(
        dialog.querySelectorAll<HTMLElement>(
          'button:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])',
        ),
      );
    focusable()[0]?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        dismissRef.current();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusable();
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      previousFocus?.focus();
    };
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) {
      taskContextPathRef.current = null;
      return;
    }

    const taskId = location.pathname.split("/")[2];
    if (taskId && taskId !== "new" && taskId !== "history") {
      taskContextPathRef.current = location.pathname;
    }
  }, [isOpen, location.pathname]);

  useEffect(() => {
    if (!isOpen) return;
    const step = steps[stepIndex] ?? steps[0];
    const usesTaskContext = [3, 4, 7].includes(stepIndex);
    const targetPath =
      usesTaskContext && taskContextPathRef.current
        ? taskContextPathRef.current
        : step.path;
    if (location.pathname !== targetPath) {
      navigate(targetPath, { replace: true });
      return;
    }
    if (step.sidebar && window.innerWidth < 1024) openNavigation();
    else closeNavigation();
  }, [
    closeNavigation,
    isOpen,
    location.pathname,
    navigate,
    openNavigation,
    stepIndex,
  ]);

  useLayoutEffect(() => {
    if (!isOpen) return;
    let frame = 0;
    let disposed = false;

    const updatePosition = () => {
      if (disposed) return;
      const step = steps[stepIndex] ?? steps[0];
      const target = document.querySelector<HTMLElement>(step.target);
      const isReducedMotion =
        window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
      if (target) {
        setMissingTarget(false);
        const initialRect = target.getBoundingClientRect();
        if (
          initialRect.top < 8 ||
          initialRect.bottom > window.innerHeight - 8 ||
          initialRect.left < 0 ||
          initialRect.right > window.innerWidth
        ) {
          target.scrollIntoView?.({
            block: "center",
            inline: "nearest",
            behavior: isReducedMotion ? "auto" : "smooth",
          });
        }
        const rect = target.getBoundingClientRect();
        setSpotlight({
          top: Math.max(4, rect.top - 5),
          left: Math.max(4, rect.left - 5),
          width: Math.min(rect.width + 10, window.innerWidth - 8),
          height: Math.min(rect.height + 10, window.innerHeight - 8),
        });

        const tooltipWidth = Math.min(360, window.innerWidth - 32);
        const tooltipHeight = tooltipRef.current?.offsetHeight ?? 240;
        const targetCenter = rect.left + rect.width / 2;
        const left = Math.max(
          16,
          Math.min(targetCenter - tooltipWidth / 2, window.innerWidth - tooltipWidth - 16),
        );
        const below = rect.bottom + 18;
        const placement =
          below + tooltipHeight <= window.innerHeight - 16 ? "below" : "above";
        const top =
          placement === "below"
            ? below
            : Math.max(16, rect.top - tooltipHeight - 18);
        setPosition({
          top,
          left,
          width: tooltipWidth,
          pointerOffset: Math.max(
            18,
            Math.min(targetCenter - left, tooltipWidth - 18),
          ),
          placement,
        });
      } else {
        setMissingTarget(true);
        setSpotlight(null);
        const tooltipWidth = Math.min(420, window.innerWidth - 32);
        const tooltipHeight = tooltipRef.current?.offsetHeight ?? 240;
        setPosition({
          top: Math.max(16, (window.innerHeight - tooltipHeight) / 2),
          left: (window.innerWidth - tooltipWidth) / 2,
          width: tooltipWidth,
          pointerOffset: tooltipWidth / 2,
          placement: "center",
        });
      }
    };

    frame = window.requestAnimationFrame(updatePosition);
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      disposed = true;
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [isNavigationOpen, isOpen, location.pathname, stepIndex]);

  if (!isOpen) return null;

  const step = steps[stepIndex] ?? steps[0];

  return (
    <div className="fixed inset-0 z-[70]" aria-label="Product tour">
      {spotlight ? (
        <>
          <div
            aria-hidden="true"
            className="fixed inset-x-0 top-0 bg-[#030508]/75 backdrop-blur-[1px]"
            style={{ height: Math.max(0, spotlight.top) }}
          />
          <div
            aria-hidden="true"
            className="fixed left-0 bg-[#030508]/75 backdrop-blur-[1px]"
            style={{
              top: spotlight.top,
              width: Math.max(0, spotlight.left),
              height: spotlight.height,
            }}
          />
          <div
            aria-hidden="true"
            className="fixed right-0 bg-[#030508]/75 backdrop-blur-[1px]"
            style={{
              top: spotlight.top,
              left: spotlight.left + spotlight.width,
              height: spotlight.height,
            }}
          />
          <div
            aria-hidden="true"
            className="fixed inset-x-0 bottom-0 bg-[#030508]/75 backdrop-blur-[1px]"
            style={{ top: spotlight.top + spotlight.height }}
          />
          <div
            aria-hidden="true"
            className="pointer-events-none fixed rounded-xl border-2 border-teal-300 shadow-[0_0_0_4px_rgba(94,234,212,0.2)]"
            style={{
              top: spotlight.top,
              left: spotlight.left,
              width: spotlight.width,
              height: spotlight.height,
            }}
          />
        </>
      ) : (
        <div aria-hidden="true" className="fixed inset-0 bg-[#030508]/75 backdrop-blur-[1px]" />
      )}
      <section
        ref={dialogRef}
        aria-labelledby="product-tour-title"
        aria-modal="true"
        className="fixed rounded-2xl border border-white/10 bg-gradient-to-b from-[#141a22] to-[#0d1117] p-5 text-[#f5f2eb] shadow-2xl shadow-black/60 sm:p-6"
        role="dialog"
        style={{
          top: position?.top ?? "50%",
          left: position?.left ?? "50%",
          width: position?.width ?? "min(420px, calc(100vw - 32px))",
          transform: position ? undefined : "translate(-50%, -50%)",
        }}
      >
        {position && position.placement !== "center" && (
          <span
            aria-hidden="true"
            data-testid="product-tour-pointer"
            data-placement={position?.placement}
            className={`pointer-events-none absolute size-3 rotate-45 border-[#283440] bg-[#141a22] ${
              position?.placement === "below"
                ? "-top-[7px] border-l border-t"
                : "-bottom-[7px] border-b border-r"
            }`}
            style={{
              left: position?.pointerOffset ?? "50%",
              transform: "translateX(-50%) rotate(45deg)",
            }}
          />
        )}
        <div className="flex items-center justify-between gap-4">
          <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-teal-300">
            Workspace guide
          </p>
          <button
            type="button"
            aria-label="Close product tour"
            className="rounded-lg p-1.5 text-[#74808e] hover:bg-white/[0.07] hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
            onClick={dismiss}
          >
            <X aria-hidden="true" size={18} />
          </button>
        </div>
        <div className="mt-4 flex items-center gap-3">
          <div
            aria-label={`Step ${stepIndex + 1} of ${steps.length}`}
            className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/10"
            role="progressbar"
            aria-valuemin={1}
            aria-valuemax={steps.length}
            aria-valuenow={stepIndex + 1}
          >
            <div
              className="h-full rounded-full bg-gradient-to-r from-teal-400 to-[#e0ae52] transition-[width] duration-300"
              style={{ width: `${((stepIndex + 1) / steps.length) * 100}%` }}
            />
          </div>
          <p className="shrink-0 font-mono text-[10px] tabular-nums text-[#74808e]">
            {stepIndex + 1} / {steps.length}
          </p>
        </div>
        <h2
          id="product-tour-title"
          className="mt-5 text-xl font-semibold tracking-tight"
        >
          {step.title}
        </h2>
        <p         className="mt-2 text-sm leading-6 text-[#aeb7c2]">{step.body}</p>
        {missingTarget && (
          <p
            role="status"
            className="mt-3 rounded-lg border border-amber-300/20 bg-amber-300/[0.07] px-3 py-2 text-xs leading-5 text-amber-100"
          >
            This part is not available on the current screen. Continue to the
            next step or return to it when the relevant task is open.
          </p>
        )}
        <div className="mt-6 flex items-center justify-between gap-3">
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-sm font-medium text-[#9ca6b5] hover:bg-white/[0.06] hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
            onClick={dismiss}
          >
            Skip tour
          </button>
          <div className="flex gap-2">
            <button
              type="button"
              className="inline-flex h-10 items-center gap-2 rounded-lg border border-white/10 px-3 text-sm font-medium text-[#c2c9d1] hover:bg-white/[0.06] disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
              disabled={stepIndex === 0}
              onClick={() => setStepIndex((current) => current - 1)}
            >
              <ArrowLeft aria-hidden="true" size={15} />
              Previous
            </button>
            {stepIndex < steps.length - 1 ? (
              <button
                type="button"
                className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#0d9488] px-4 text-sm font-semibold text-[#041111] hover:bg-teal-300 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300"
                onClick={() => setStepIndex((current) => current + 1)}
              >
                Next
                <ArrowRight aria-hidden="true" size={15} />
              </button>
            ) : (
              <button
                type="button"
                className="h-10 rounded-lg bg-[#0d9488] px-4 text-sm font-semibold text-[#041111] hover:bg-teal-300 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300"
                onClick={dismiss}
              >
                Finish
              </button>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
