import {
  ArrowDownRight,
  ArrowRight,
  BookOpenCheck,
  Check,
  CircleHelp,
  Compass,
  Database,
  GitCompareArrows,
  Layers3,
  Menu,
  Network,
  Search,
  ShieldCheck,
  Sparkles,
  Workflow,
  X,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { DecisionMindLogo } from "../components/decisionmind-logo";
import { OrbitalIntelligenceCore } from "../components/orbital-intelligence-core";

const capabilities = [
  ["Intent understanding", "Interpret the goal, constraints, and output the task calls for.", Sparkles],
  ["Adaptive clarification", "Ask a focused follow-up only when an important detail is missing.", CircleHelp],
  ["Intelligent routing", "Use a direct answer for simple work and saved specialists when needed.", Workflow],
  ["Specialist execution", "Coordinate assigned work in parallel or in sequence, as dependencies allow.", Network],
  ["Research and retrieval", "Use configured public sources or your available documents when relevant.", Search],
  ["Evidence-aware results", "Keep source limits, assumptions, and unresolved questions visible.", ShieldCheck],
  ["Document and data analysis", "Work with uploaded files and provide calculations from available data.", Database],
  ["Persistent conversations", "Return to saved conversations, materials, and results.", BookOpenCheck],
  ["Decision analysis", "Compare alternatives using the evidence and criteria available.", GitCompareArrows],
];

const useCases = [
  { title: "Learn a concept", prompt: "Explain a machine-learning concept in simple language with an everyday example.", icon: Sparkles, category: "learning" },
  { title: "Compare technologies", prompt: "Compare Python and Java for AI engineering, including trade-offs and limitations.", icon: GitCompareArrows, category: "comparison" },
  { title: "Evaluate a business idea", prompt: "Evaluate the feasibility of a small business idea and identify the financial inputs that are still missing.", icon: Compass, category: "business" },
  { title: "Research a current topic", prompt: "Research recent developments in AI agents and summarize the findings with traceable sources.", icon: Search, category: "research" },
  { title: "Analyze a dataset", prompt: "Analyze my uploaded dataset, calculate relevant totals, and explain what the data cannot show.", icon: Database, category: "data" },
  { title: "Compare constrained options", prompt: "Compare my alternatives against the constraints and priorities I provide.", icon: Layers3, category: "comparison" },
];

const caseFilters = [
  { id: "all", label: "All" },
  { id: "learning", label: "Learning" },
  { id: "comparison", label: "Comparisons" },
  { id: "business", label: "Business" },
  { id: "research", label: "Research" },
  { id: "data", label: "Data" },
] as const;

const pageLinks = [
  { label: "Home", href: "#top" },
  { label: "About", href: "#about" },
  { label: "Capabilities", href: "#features" },
  { label: "How it works", href: "#how-it-works" },
  { label: "Use cases", href: "#cases" },
  { label: "FAQ", href: "#faq" },
];

const workflowSteps = [
  ["01", "Describe the goal", "Start in natural language. DecisionMind classifies the request and its stated context."],
  ["02", "Clarify what matters", "For complex work, answer or skip relevant follow-ups in the conversation."],
  ["03", "Use the right depth", "Simple questions get direct answers; complex tasks use only saved assignments and available evidence."],
  ["04", "Inspect the result", "Read the answer first, then open supported analysis, sources, assumptions, and limitations."],
];

const faqs = [
  ["Does every question use specialist agents?", "No. Simple questions use a direct response path. Specialist assignments appear only when the saved workflow creates them."],
  ["Does DecisionMind always search the web?", "No. External research is used only when the server has a provider configured and enabled for the task. Results should identify the sources actually retrieved."],
  ["Can it assess a budget without cost information?", "It should say that budget adequacy cannot be assessed unless the task or available evidence contains the necessary financial inputs."],
  ["Can I use my own documents?", "You can attach supported documents or datasets. Their processing status and any limits are shown in the workspace."],
];

function startWithExample(prompt: string, navigate: ReturnType<typeof useNavigate>) {
  window.sessionStorage.setItem("decisionmind-task-draft", prompt);
  navigate("/register", { state: { draftPrompt: prompt } });
}

export function HomePage() {
  const reduceMotion = useReducedMotion();
  const navigate = useNavigate();
  const [previewMode, setPreviewMode] = useState<"simple" | "complex">("simple");
  const [selectedCaseFilter, setSelectedCaseFilter] =
    useState<(typeof caseFilters)[number]["id"]>("all");
  const [caseScrollProgress, setCaseScrollProgress] = useState(0);
  const caseRailRef = useRef<HTMLDivElement>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const visibleUseCases = useCases.filter(
    (useCase) =>
      selectedCaseFilter === "all" ||
      useCase.category === selectedCaseFilter,
  );
  const revealInitial = reduceMotion ? false : { opacity: 0, y: 18 };
  const revealAnimate = { opacity: 1, y: 0 };

  return (
    <main id="top" data-page="landing" className="min-h-screen overflow-x-clip bg-[#040507] text-[#f5f2eb]">
      <header className="sticky top-0 z-30 px-3 pt-3 sm:px-5">
        <div className="mx-auto flex h-[66px] max-w-7xl items-center justify-between gap-3 rounded-full border border-white/[0.1] bg-[#090b0f]/85 px-4 shadow-[0_12px_42px_rgba(0,0,0,0.28)] backdrop-blur-2xl sm:gap-5 sm:px-6">
          <DecisionMindLogo />
          <nav aria-label="Main navigation" className="hidden items-center gap-3 text-xs text-[#9ca6b5] xl:flex">
            {pageLinks.map(({ label, href }) => (
              <a
                key={href}
                className="rounded-full px-2.5 py-2 transition-colors hover:bg-white/[0.06] hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
                href={href}
              >
                {label}
              </a>
            ))}
          </nav>
          <div className="flex items-center gap-2 sm:gap-3">
            <Link to="/login" className="hidden rounded-full px-3 py-2 text-sm font-medium text-[#c2c9d1] hover:bg-white/[0.06] hover:text-white sm:inline-flex">Sign in</Link>
            <Link to="/register" className="inline-flex h-10 items-center gap-2 rounded-full bg-[#0d9488] px-3.5 text-sm font-semibold text-white hover:bg-[#14b8a6] sm:px-4">
              Start free <ArrowRight aria-hidden="true" size={15} />
            </Link>
            <button
              type="button"
              aria-label={mobileMenuOpen ? "Close main navigation" : "Open main navigation"}
              aria-expanded={mobileMenuOpen}
              aria-controls="mobile-main-navigation"
              className="inline-flex size-10 items-center justify-center rounded-full border border-white/10 bg-white/[0.035] text-[#c2c9d1] hover:border-teal-300/30 hover:text-white xl:hidden"
              onClick={() => setMobileMenuOpen((open) => !open)}
            >
              {mobileMenuOpen ? <X aria-hidden="true" size={18} /> : <Menu aria-hidden="true" size={18} />}
            </button>
          </div>
        </div>
        {mobileMenuOpen && (
          <nav
            id="mobile-main-navigation"
            aria-label="Mobile main navigation"
            className="mx-auto mt-2 grid max-w-7xl grid-cols-2 gap-1 rounded-3xl border border-white/10 bg-[#090b0f]/95 p-3 shadow-2xl backdrop-blur-2xl xl:hidden"
          >
            {pageLinks.map(({ label, href }) => (
              <a
                key={href}
                href={href}
                onClick={() => setMobileMenuOpen(false)}
                className="rounded-xl px-3 py-3 text-sm text-[#c2c9d1] hover:bg-white/[0.06] hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
              >
                {label}
              </a>
            ))}
            <Link
              to="/login"
              onClick={() => setMobileMenuOpen(false)}
              className="rounded-xl px-3 py-3 text-sm text-[#c2c9d1] hover:bg-white/[0.06] hover:text-white"
            >
              Sign in
            </Link>
          </nav>
        )}
      </header>

      <section className="relative mx-auto grid min-h-[650px] max-w-7xl items-center gap-10 px-5 py-16 sm:px-8 lg:min-h-[710px] lg:grid-cols-[0.94fr_1.06fr] lg:py-20">
        <div aria-hidden="true" className="pointer-events-none absolute -left-44 top-20 size-[440px] rounded-full bg-teal-500/[0.055] blur-[110px]" />
        <motion.div
          initial={reduceMotion ? false : { opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: reduceMotion ? 0 : 0.45 }}
          className="relative z-10"
        >
          <p className="inline-flex items-center gap-2 rounded-full border border-teal-400/20 bg-teal-300/[0.06] px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-teal-200">
            <span className="size-1.5 rounded-full bg-teal-300" />
            Evidence before opinion · clarity before action
          </p>
          <h1 className="mt-7 max-w-2xl text-[2.7rem] font-semibold leading-[1.07] tracking-[-0.055em] sm:text-6xl xl:text-[4.25rem]">
            Think clearly.
            <span className="mt-2 block text-teal-300">Decide confidently.</span>
          </h1>
          <p className="mt-6 max-w-xl text-base leading-7 text-[#aeb7c2] sm:text-lg sm:leading-8">
            DecisionMind understands your objective, identifies what information matters,
            coordinates specialist analysis when needed, and delivers clear,
            evidence-grounded answers and decisions.
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Link to="/register" className="inline-flex h-12 items-center gap-2 rounded-lg bg-[#0d9488] px-5 text-sm font-semibold text-white shadow-[0_8px_30px_rgba(13,148,136,0.16)] hover:bg-[#14b8a6]">
              Open workspace <ArrowRight aria-hidden="true" size={16} />
            </Link>
            <a href="#orbital-hub" className="inline-flex h-12 items-center gap-2 rounded-lg border border-white/15 bg-white/[0.035] px-5 text-sm font-semibold text-[#d8dde3] hover:border-teal-300/40 hover:bg-white/[0.07]">
              Watch 3D hub <ArrowDownRight aria-hidden="true" size={16} />
            </a>
          </div>
          <div className="mt-10 flex flex-wrap gap-x-6 gap-y-2 text-xs text-[#818c9a]">
            {["Task-adaptive depth", "Saved workflow activity", "Evidence limits made visible"].map((item) => (
              <span key={item} className="inline-flex items-center gap-2"><Check aria-hidden="true" size={14} className="text-teal-300" />{item}</span>
            ))}
          </div>
        </motion.div>

        <motion.div
          id="orbital-hub"
          initial={
            reduceMotion
              ? false
              : { opacity: 0, clipPath: "circle(0% at 50% 50%)" }
          }
          whileInView={{
            opacity: 1,
            clipPath: "circle(75% at 50% 50%)",
          }}
          viewport={{ once: true, amount: 0.15 }}
          transition={{ duration: reduceMotion ? 0 : 0.7, ease: "easeOut" }}
          className="relative mx-auto w-full max-w-[610px] scroll-mt-24"
        >
          <OrbitalIntelligenceCore className="mx-auto max-w-[440px]" label="Illustrative DecisionMind 3D orbital intelligence core" />
          <p className="mt-2 text-center text-[10px] text-[#74808e]">
            Move pointer to explore · focus the hub and use arrow keys
          </p>
          <div className="pointer-events-none absolute left-1 top-[16%] rounded-xl border border-teal-300/20 bg-[#090b0f]/90 px-3.5 py-2.5 shadow-xl shadow-black/30 backdrop-blur">
            <p className="font-mono text-[9px] uppercase tracking-[0.14em] text-[#72818c]">Routing preview</p>
            <p className="mt-1 text-xs font-medium text-teal-200">Adapts to the task</p>
          </div>
          <div className="pointer-events-none absolute bottom-[14%] right-0 rounded-xl border border-amber-300/20 bg-[#090b0f]/90 px-3.5 py-2.5 shadow-xl shadow-black/30 backdrop-blur">
            <p className="font-mono text-[9px] uppercase tracking-[0.14em] text-[#72818c]">Evidence posture</p>
            <p className="mt-1 text-xs font-medium text-[#e8c477]">Sources when available</p>
          </div>
          <div className="absolute bottom-3 left-1/2 w-[min(100%,340px)] -translate-x-1/2 rounded-2xl border border-white/10 bg-[#0b0e13]/90 p-3 shadow-2xl shadow-black/40 backdrop-blur-xl sm:bottom-5">
            <div className="flex items-center justify-between gap-3">
              <p className="font-mono text-[9px] uppercase tracking-[0.13em] text-[#82909f]">Illustrative depth preview</p>
              <div role="group" aria-label="Preview task complexity" className="flex rounded-lg border border-white/10 bg-black/30 p-0.5">
                <button type="button" aria-pressed={previewMode === "simple"} onClick={() => setPreviewMode("simple")} className={`rounded-md px-2.5 py-1 text-[10px] ${previewMode === "simple" ? "bg-teal-500/15 text-teal-200" : "text-[#8993a0]"}`}>Simple</button>
                <button type="button" aria-pressed={previewMode === "complex"} onClick={() => setPreviewMode("complex")} className={`rounded-md px-2.5 py-1 text-[10px] ${previewMode === "complex" ? "bg-teal-500/15 text-teal-200" : "text-[#8993a0]"}`}>Complex</button>
              </div>
            </div>
            <p className="mt-2 text-xs leading-5 text-[#c8ced5]">
              {previewMode === "simple"
                ? "Simple questions can receive a direct conversational answer."
                : "Complex work may involve saved specialist assignments and evidence review."}
            </p>
            <p className="mt-1 font-mono text-[9px] text-[#65717e]">Conceptual preview · no work is running</p>
          </div>
        </motion.div>
      </section>

      <div aria-label="DecisionMind capabilities" className="overflow-hidden border-y border-white/[0.08] bg-[#090b0f] py-4">
        <div className="capability-ticker flex min-w-max items-center gap-9 px-5 font-mono text-[10px] uppercase tracking-[0.15em] text-[#a8b2bc]">
          {[...capabilities, ...capabilities].map(([label], index) => (
            <span key={`${String(label)}-${index}`} className="inline-flex items-center gap-3">
              <span className="size-1.5 rounded-full bg-teal-400/75" />{String(label)}
            </span>
          ))}
        </div>
      </div>

      <motion.section
        id="about"
        initial={revealInitial}
        whileInView={revealAnimate}
        viewport={{ once: true, amount: 0.16 }}
        transition={{ duration: reduceMotion ? 0 : 0.5 }}
        className="mx-auto grid max-w-7xl gap-10 px-5 py-20 sm:px-8 lg:grid-cols-[0.85fr_1.15fr] lg:py-28"
      >
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-teal-300">Why DecisionMind</p>
          <h2 className="mt-4 max-w-xl text-3xl font-semibold leading-tight tracking-[-0.04em] sm:text-4xl">Not every question deserves the same kind of work.</h2>
        </div>
        <div className="max-w-2xl">
          <p className="text-base leading-7 text-[#aeb7c2]">
            A quick factual question should not become a research project. A complex decision
            should not be reduced to a confident-sounding guess. DecisionMind adapts its
            workflow to the task and keeps what is known, missing, and inferred easy to inspect.
          </p>
          <div className="mt-7 grid gap-3 sm:grid-cols-2">
            <article className="rounded-xl border border-white/10 bg-[#10141b] p-5">
              <p className="font-mono text-[9px] uppercase tracking-[0.14em] text-teal-300">01 · Clear answer</p>
              <h3 className="mt-3 font-semibold">Executive summary</h3>
              <p className="mt-2 text-sm leading-6 text-[#9ca6b5]">Start with the direct answer or conclusion that the available information supports.</p>
            </article>
            <article className="rounded-xl border border-white/10 bg-[#10141b] p-5">
              <p className="font-mono text-[9px] uppercase tracking-[0.14em] text-[#e0ae52]">02 · Inspectable detail</p>
              <h3 className="mt-3 font-semibold">Deeper analysis and evidence</h3>
              <p className="mt-2 text-sm leading-6 text-[#9ca6b5]">Open the supporting findings, sources, calculations, assumptions, and limitations when they exist.</p>
            </article>
          </div>
        </div>
      </motion.section>

      <motion.section
        id="how-it-works"
        initial={revealInitial}
        whileInView={revealAnimate}
        viewport={{ once: true, amount: 0.12 }}
        transition={{ duration: reduceMotion ? 0 : 0.5 }}
        className="border-y border-white/[0.08] bg-[#090b0f]"
      >
        <div className="mx-auto max-w-7xl px-5 py-20 sm:px-8 lg:py-24">
          <div className="max-w-2xl">
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-teal-300">
              How it works
            </p>
            <h2 className="mt-4 text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">
              The work follows the question.
            </h2>
          </div>
          <div className="mt-9 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {workflowSteps.map(([number, title, body], index) => (
              <motion.article
                key={number}
                initial={reduceMotion ? false : { opacity: 0, y: 12 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.25 }}
                transition={{
                  duration: reduceMotion ? 0 : 0.35,
                  delay: reduceMotion ? 0 : index * 0.055,
                }}
                className="group min-h-48 rounded-2xl border border-white/[0.09] bg-[#10141b] p-5 transition-[border-color,transform] hover:-translate-y-0.5 hover:border-teal-300/30"
              >
                <p className="font-mono text-xs tracking-[0.13em] text-teal-300">
                  {number}
                </p>
                <h3 className="mt-7 text-sm font-semibold text-[#f5f2eb]">
                  {title}
                </h3>
                <p className="mt-2 text-xs leading-5 text-[#9ca6b5]">{body}</p>
              </motion.article>
            ))}
          </div>
        </div>
      </motion.section>

      <motion.section
        id="features"
        initial={revealInitial}
        whileInView={revealAnimate}
        viewport={{ once: true, amount: 0.12 }}
        transition={{ duration: reduceMotion ? 0 : 0.5 }}
        className="border-y border-white/[0.08] bg-[#090b0f]"
      >
        <div className="mx-auto max-w-7xl px-5 py-20 sm:px-8 lg:py-24">
          <div className="max-w-2xl">
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-teal-300">Capabilities</p>
            <h2 className="mt-4 text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">A workflow built around your question.</h2>
            <p className="mt-4 text-sm leading-6 text-[#9ca6b5]">Capabilities are used when available and relevant. The workspace reports unavailable providers and missing evidence instead of pretending they ran.</p>
          </div>
          <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {capabilities.map(([title, body, Icon], index) => {
              const CapabilityIcon = Icon as typeof Sparkles;
              return (
                <motion.article
                  key={String(title)}
                  initial={reduceMotion ? false : { opacity: 0, y: 12 }}
                  whileInView={{ opacity: 1, y: 0 }}
                  viewport={{ once: true, amount: 0.2 }}
                  transition={{
                    duration: reduceMotion ? 0 : 0.35,
                    delay: reduceMotion ? 0 : index * 0.025,
                  }}
                  className="group rounded-xl border border-white/[0.09] bg-[#10141b] p-5 transition-[border-color,background-color,transform] hover:-translate-y-0.5 hover:border-teal-300/25 hover:bg-[#121922]"
                >
                  <div className="flex items-center justify-between">
                    <span className="grid size-10 place-items-center rounded-lg border border-teal-300/15 bg-teal-300/[0.06] text-teal-200"><CapabilityIcon aria-hidden="true" size={18} /></span>
                    <span className="font-mono text-[9px] text-[#5f6975]">0{index + 1}</span>
                  </div>
                  <h3 className="mt-5 text-sm font-semibold">{String(title)}</h3>
                  <p className="mt-2 text-xs leading-5 text-[#9ca6b5]">{String(body)}</p>
                </motion.article>
              );
            })}
          </div>
        </div>
      </motion.section>

      <motion.section
        id="meaning"
        initial={revealInitial}
        whileInView={revealAnimate}
        viewport={{ once: true, amount: 0.12 }}
        transition={{ duration: reduceMotion ? 0 : 0.5 }}
        className="mx-auto max-w-7xl px-5 py-20 sm:px-8 lg:py-24"
      >
        <div className="grid gap-12 lg:grid-cols-[0.8fr_1.2fr]">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-teal-300">What it means</p>
            <h2 className="mt-4 text-3xl font-semibold leading-tight tracking-[-0.04em] sm:text-4xl">A thinking partner that knows when to go deeper.</h2>
            <p className="mt-4 text-sm leading-6 text-[#9ca6b5]">For founders, analysts, students, and everyday users: ask naturally, then inspect how the answer was prepared.</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {[
              ["Founders and businesses", "Explore feasibility, trade-offs, and missing financial inputs without invented assumptions."],
              ["Researchers and analysts", "Organize research questions and inspect available sources and evidence limits."],
              ["Students and learners", "Get clear explanations that match the question, with examples where useful."],
              ["Everyday decisions", "Compare options against your stated priorities and constraints."],
            ].map(([title, body]) => (
              <article key={title} className="rounded-xl border border-white/10 bg-[#10141b] p-5">
                <h3 className="text-sm font-semibold">{title}</h3>
                <p className="mt-2 text-xs leading-5 text-[#9ca6b5]">{body}</p>
              </article>
            ))}
          </div>
        </div>
        <div className="mt-12 overflow-hidden rounded-xl border border-white/10">
          <div className="grid sm:grid-cols-2">
            <div className="border-b border-white/10 bg-[#0b0e13] p-5 sm:border-b-0 sm:border-r">
              <p className="font-mono text-[9px] uppercase tracking-[0.15em] text-[#778390]">Conventional answer</p>
              <p className="mt-3 text-sm font-medium">One response, same depth for every request.</p>
              <p className="mt-2 text-xs leading-5 text-[#8e99a7]">May miss important context or blur the line between evidence and interpretation.</p>
            </div>
            <div className="bg-[#101a1a] p-5">
              <p className="font-mono text-[9px] uppercase tracking-[0.15em] text-teal-300">DecisionMind approach</p>
              <p className="mt-3 text-sm font-medium">Direct when simple. Structured when needed.</p>
              <p className="mt-2 text-xs leading-5 text-[#aeb7c2]">Clarifies material gaps and surfaces actual workflow activity, evidence, and limitations.</p>
            </div>
          </div>
        </div>
      </motion.section>

      <motion.section
        id="cases"
        initial={revealInitial}
        whileInView={revealAnimate}
        viewport={{ once: true, amount: 0.1 }}
        transition={{ duration: reduceMotion ? 0 : 0.5 }}
        className="border-y border-white/[0.08] bg-[#090b0f]"
      >
        <div className="mx-auto max-w-7xl px-5 py-20 sm:px-8 lg:py-24">
          <div className="flex flex-wrap items-end justify-between gap-5">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-teal-300">Try a starting point</p>
              <h2 className="mt-4 text-3xl font-semibold tracking-[-0.04em] sm:text-4xl">Bring a real question.</h2>
            </div>
            <p className="max-w-md text-sm leading-6 text-[#9ca6b5]">Choose an example to carry it into your workspace after you sign in. No sample answer is presented as real analysis.</p>
          </div>
          <div
            role="group"
            aria-label="Filter use cases"
            className="mt-7 flex flex-wrap gap-2"
          >
            {caseFilters.map(({ id, label }) => (
              <button
                key={id}
                type="button"
                aria-pressed={selectedCaseFilter === id}
                onClick={() => {
                  setSelectedCaseFilter(id);
                  setCaseScrollProgress(0);
                  if (caseRailRef.current) caseRailRef.current.scrollLeft = 0;
                }}
                className={`rounded-full border px-3.5 py-2 text-xs font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300 ${
                  selectedCaseFilter === id
                    ? "border-teal-300/35 bg-teal-300/10 text-teal-100"
                    : "border-white/10 bg-[#10141b] text-[#9ca6b5] hover:border-white/20 hover:text-white"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="mt-5 flex items-center gap-3">
            <div
              role="progressbar"
              aria-label="Use-case carousel position"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(caseScrollProgress * 100)}
              className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/10"
            >
              <span
                aria-hidden="true"
                className="block h-full origin-left rounded-full bg-teal-300 transition-transform"
                style={{ transform: `scaleX(${caseScrollProgress})` }}
              />
            </div>
            <span className="shrink-0 text-[10px] text-[#74808e]">
              Swipe or scroll to explore
            </span>
          </div>
          <div
            ref={caseRailRef}
            role="region"
            aria-label="Use-case examples"
            tabIndex={0}
            onKeyDown={(event) => {
              const rail = event.currentTarget;
              const distance = Math.max(220, rail.clientWidth * 0.82);
              const behavior = reduceMotion ? "auto" : "smooth";
              if (event.key === "ArrowRight") {
                event.preventDefault();
                rail.scrollBy({ left: distance, behavior });
              } else if (event.key === "ArrowLeft") {
                event.preventDefault();
                rail.scrollBy({ left: -distance, behavior });
              } else if (event.key === "Home") {
                event.preventDefault();
                rail.scrollTo({ left: 0, behavior });
              } else if (event.key === "End") {
                event.preventDefault();
                rail.scrollTo({ left: rail.scrollWidth, behavior });
              }
            }}
            onScroll={(event) => {
              const rail = event.currentTarget;
              const maxScroll = rail.scrollWidth - rail.clientWidth;
              setCaseScrollProgress(
                maxScroll > 0
                  ? Math.min(1, Math.max(0, rail.scrollLeft / maxScroll))
                  : 0,
              );
            }}
            className="use-case-rail mt-4 flex snap-x snap-mandatory gap-3 overflow-x-auto overscroll-x-contain pb-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
          >
            {visibleUseCases.map(({ title, prompt, icon: Icon }, index) => (
              <motion.button
                key={title}
                type="button"
                initial={reduceMotion ? false : { opacity: 0, y: 10 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.2 }}
                transition={{
                  duration: reduceMotion ? 0 : 0.3,
                  delay: reduceMotion ? 0 : index * 0.04,
                }}
                onClick={() => startWithExample(prompt, navigate)}
                className="group flex min-h-32 w-[min(84vw,340px)] shrink-0 snap-start flex-col items-start rounded-xl border border-white/10 bg-[#10141b] p-5 text-left transition-[border-color,background-color,transform] hover:-translate-y-0.5 hover:border-teal-300/30 hover:bg-[#121922] focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300 sm:w-[calc((100%-0.75rem)/2)] lg:w-[calc((100%-1.5rem)/3)]"
              >
                <span className="flex w-full items-center justify-between">
                  <Icon aria-hidden="true" size={18} className="text-teal-200" />
                  <ArrowRight aria-hidden="true" size={15} className="text-[#596573] transition group-hover:translate-x-1 group-hover:text-teal-200" />
                </span>
                <span className="mt-5 text-sm font-semibold">{title}</span>
                <span className="mt-1 line-clamp-2 text-xs leading-5 text-[#8994a1]">{prompt}</span>
              </motion.button>
            ))}
          </div>
        </div>
      </motion.section>

      <motion.section
        id="faq"
        initial={revealInitial}
        whileInView={revealAnimate}
        viewport={{ once: true, amount: 0.15 }}
        transition={{ duration: reduceMotion ? 0 : 0.5 }}
        className="mx-auto max-w-7xl scroll-mt-24 px-5 py-20 sm:px-8 lg:py-24"
      >
        <div className="grid gap-10 lg:grid-cols-[0.7fr_1.3fr]">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-teal-300">
              FAQ
            </p>
            <h2 className="mt-4 text-3xl font-semibold leading-tight tracking-[-0.04em] sm:text-4xl">
              Clear about what the system can do.
            </h2>
          </div>
          <div className="divide-y divide-white/10 border-y border-white/10">
            {faqs.map(([question, answer]) => (
              <details key={question} className="group py-4">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-sm font-semibold text-[#e2e7ec] marker:content-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300">
                  {question}
                  <span
                    aria-hidden="true"
                    className="grid size-7 shrink-0 place-items-center rounded-full border border-white/10 text-teal-200 transition-transform group-open:rotate-45"
                  >
                    +
                  </span>
                </summary>
                <p className="max-w-3xl pt-3 text-sm leading-6 text-[#9ca6b5]">
                  {answer}
                </p>
              </details>
            ))}
          </div>
        </div>
      </motion.section>

      <footer className="mx-auto max-w-7xl px-5 py-10 sm:px-8">
        <div className="grid gap-8 border-y border-white/10 py-8 sm:grid-cols-2 lg:grid-cols-[1.3fr_1fr_1fr_1fr]">
          <div>
            <DecisionMindLogo />
            <p className="mt-3 max-w-xs text-xs leading-5 text-[#828d9a]">
              Evidence before opinion. Clarity before action.
            </p>
          </div>
          <nav aria-label="Product navigation" className="grid content-start gap-3 text-xs text-[#9ca6b5]">
            <a href="#features" className="hover:text-teal-200">Capabilities</a>
            <a href="#how-it-works" className="hover:text-teal-200">How it works</a>
            <a href="#cases" className="hover:text-teal-200">Use cases</a>
            <a href="#faq" className="hover:text-teal-200">FAQ</a>
          </nav>
          <nav aria-label="Workspace navigation" className="grid content-start gap-3 text-xs text-[#9ca6b5]">
            <Link to="/login" className="hover:text-teal-200">Workspace</Link>
            <Link to="/login" className="hover:text-teal-200">Knowledge Base</Link>
            <Link to="/login" className="hover:text-teal-200">History</Link>
            <Link to="/login" className="hover:text-teal-200">Product tour</Link>
          </nav>
          <nav aria-label="Account navigation" className="grid content-start gap-3 text-xs text-[#9ca6b5]">
            <Link to="/login" className="hover:text-teal-200">Sign in</Link>
            <Link to="/register" className="hover:text-teal-200">Create account</Link>
            <button
              type="button"
              className="w-fit text-left hover:text-teal-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
              onClick={() =>
                window.scrollTo({
                  top: 0,
                  behavior: reduceMotion ? "auto" : "smooth",
                })
              }
            >
              Back to top ↑
            </button>
          </nav>
        </div>
        <p className="pt-5 font-mono text-[9px] uppercase tracking-[0.12em] text-[#596573]">
          © {new Date().getFullYear()} DecisionMind AI · Answers stay honest about
          what is known and what is missing.
        </p>
      </footer>
    </main>
  );
}
