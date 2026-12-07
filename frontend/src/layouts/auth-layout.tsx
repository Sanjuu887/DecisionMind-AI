import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";
import { Outlet } from "react-router-dom";
import { DecisionMindLogo } from "../components/decisionmind-logo";
import { OrbitalIntelligenceCore } from "../components/orbital-intelligence-core";

export function AuthLayout() {
  return (
    <main className="grid min-h-screen bg-[#040507] text-[#f5f2eb] lg:grid-cols-[1.05fr_0.95fr]">
      <section className="order-2 relative flex min-h-[270px] flex-col overflow-hidden border-b border-white/[0.08] bg-[#090b0f] px-6 py-6 sm:px-10 sm:py-8 lg:order-1 lg:min-h-screen lg:border-b-0 lg:border-r lg:border-white/[0.08] lg:px-12">
        <div aria-hidden="true" className="absolute -left-20 top-20 size-72 rounded-full bg-teal-400/[0.06] blur-3xl" />
        <div className="relative z-10 flex items-center justify-between gap-4">
          <DecisionMindLogo />
          <Link
            to="/"
            className="inline-flex items-center gap-1 text-xs text-[#9ca6b5] hover:text-white"
          >
            Learn about the product
            <ArrowUpRight aria-hidden="true" size={14} />
          </Link>
        </div>

        <div className="relative my-auto grid items-center gap-4 py-8 sm:grid-cols-[minmax(190px,0.8fr)_1fr] lg:block lg:py-12">
          <OrbitalIntelligenceCore mode="auth" className="mx-auto w-full max-w-[250px] sm:max-w-[230px] lg:max-w-[min(100%,520px)]" label="DecisionMind 3D orbital intelligence core" />
          <div className="relative z-10 mx-auto max-w-lg text-center sm:text-left lg:absolute lg:bottom-[9%] lg:left-[5%] lg:max-w-md">
            <p className="font-mono text-[9px] uppercase tracking-[0.18em] text-teal-300">Evidence before opinion</p>
            <h2 className="mt-3 text-2xl font-semibold leading-tight tracking-[-0.04em] sm:text-3xl lg:text-4xl">
              Clarity before action.
            </h2>
            <p className="mt-3 text-sm leading-6 text-[#9ca6b5]">
              Think through a complex question in a workspace that keeps useful
              context, evidence, and uncertainty together.
            </p>
          </div>
        </div>
        <p className="relative mt-auto pt-3 font-mono text-[9px] uppercase tracking-[0.12em] text-[#646e7e]">
          DecisionMind AI · Think clearly. Move forward.
        </p>
      </section>

      <section className="order-1 flex min-h-[calc(100vh-270px)] items-center justify-center bg-[#040507] px-5 py-10 sm:px-10 lg:order-2 lg:min-h-screen lg:px-12">
        <div className="w-full max-w-md">
          <div className="mb-6">
            <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.16em] text-teal-300">
              DecisionMind account
            </p>
          </div>
          <Outlet />
        </div>
      </section>
    </main>
  );
}
