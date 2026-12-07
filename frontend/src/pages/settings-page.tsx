import { ArrowRight, Compass, UserRound } from "lucide-react";
import { Link } from "react-router-dom";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import { ThemeSelector } from "../components/theme-selector";
import { useAppStore } from "../store/app-store";
import { useAuthStore } from "../stores/auth-store";

export function SettingsPage() {
  const openTour = useAppStore((state) => state.openTour);
  const user = useAuthStore((state) => state.user);

  return (
    <div className="mx-auto max-w-5xl space-y-7">
      <header data-tour="settings-page" className="rounded-2xl border border-white/[0.09] bg-gradient-to-br from-[#121820] to-[#0d1117] p-6 shadow-xl shadow-black/15 sm:p-8">
        <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-teal-300">
          Workspace preferences
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-[#f5f2eb]">
          Settings
        </h1>
        <p className="mt-2 max-w-xl text-sm leading-6 text-[#9ca6b5]">
          Manage your account details and find your way around the workspace.
        </p>
      </header>
      <div className="grid gap-4 md:grid-cols-2">
        <Card className="min-w-0 rounded-2xl border-white/[0.08] bg-[#10141b] p-6 sm:p-7 md:col-span-2">
          <ThemeSelector />
        </Card>
        <Card className="min-w-0 rounded-2xl border-white/[0.08] bg-[#10141b] p-6 sm:p-7">
          <span className="grid size-11 place-items-center rounded-xl border border-teal-300/15 bg-teal-300/[0.06] text-teal-200">
            <UserRound aria-hidden="true" size={20} />
          </span>
          <h2 className="mt-5 text-lg font-semibold text-[#f5f2eb]">Account</h2>
          <p className="mt-1 text-sm leading-6 text-[#9ca6b5]">
            Update your display name and review the account currently signed in.
          </p>
          <div className="mt-5 rounded-xl border border-white/[0.07] bg-[#080b0f] px-4 py-3">
            <p className="truncate text-sm font-semibold text-[#e2e7ec]">{user?.full_name ?? "Account"}</p>
            <p className="mt-0.5 truncate text-xs text-[#74808e]">{user?.email}</p>
          </div>
          <Link
            to="/profile"
            className="mt-5 inline-flex h-10 items-center gap-2 rounded-xl border border-white/10 px-4 text-sm font-semibold text-[#c2c9d1] hover:bg-white/[0.06] focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
          >
            Manage profile
            <ArrowRight aria-hidden="true" size={15} />
          </Link>
        </Card>
        <Card className="min-w-0 rounded-2xl border-white/[0.08] bg-[#10141b] p-6 sm:p-7">
          <span className="grid size-11 place-items-center rounded-xl border border-amber-300/15 bg-amber-300/[0.06] text-[#e8c477]">
            <Compass aria-hidden="true" size={20} />
          </span>
          <h2 className="mt-5 text-lg font-semibold text-[#f5f2eb]">Help and workspace tour</h2>
          <p className="mt-1 text-sm leading-6 text-[#9ca6b5]">
            Revisit the guide to conversations, your history, knowledge files,
            and workspace controls.
          </p>
          <Button className="mt-5 bg-[#0d9488] text-[#041111] hover:bg-teal-300" onClick={openTour}>
            Replay product tour
          </Button>
        </Card>
      </div>
    </div>
  );
}
