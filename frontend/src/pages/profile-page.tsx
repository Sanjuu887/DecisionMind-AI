import { useState } from "react";
import { ArrowLeft, UserRound } from "lucide-react";
import { Link } from "react-router-dom";
import { authApi } from "../api/client";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import { Input } from "../components/ui/input";
import { useAuthStore } from "../stores/auth-store";

export function ProfilePage() {
  const user = useAuthStore((state) => state.user);
  const setUser = useAuthStore((state) => state.setUser);
  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [status, setStatus] = useState("");
  const [isSaving, setIsSaving] = useState(false);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setStatus("");
    setIsSaving(true);
    try {
      const updated = await authApi.updateProfile(fullName);
      setUser(updated);
      setStatus("Profile updated.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Profile update failed.");
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-7">
      <header className="rounded-2xl border border-white/[0.09] bg-gradient-to-br from-[#121820] to-[#0d1117] p-6 shadow-xl shadow-black/15 sm:p-8">
        <Link
          to="/settings"
          className="inline-flex items-center gap-2 text-sm font-semibold text-[#9ca6b5] hover:text-teal-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
        >
          <ArrowLeft aria-hidden="true" size={16} />
          Settings
        </Link>
        <div className="mt-5 flex items-center gap-4">
          <span className="grid size-12 place-items-center rounded-2xl border border-teal-300/15 bg-teal-300/[0.06] text-teal-200">
            <UserRound aria-hidden="true" size={22} />
          </span>
          <div>
            <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-teal-300">Your account</p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#f5f2eb]">Profile</h1>
          </div>
        </div>
        <p className="mt-3 max-w-xl text-sm leading-6 text-[#9ca6b5]">
          Your name is shown in your workspace. Your sign-in email stays attached
          to this account.
        </p>
      </header>
      <Card className="max-w-2xl rounded-2xl border-white/[0.08] bg-[#10141b] p-6 sm:p-8">
        <form className="space-y-5" onSubmit={save}>
          <div>
            <label className="mb-2 block text-sm font-semibold text-[#c2c9d1]" htmlFor="full-name">Full name</label>
            <Input
              id="full-name"
              autoComplete="name"
              value={fullName}
              onChange={(event) => setFullName(event.target.value)}
              className="h-11 rounded-xl border-white/10 bg-[#080b0f] text-[#f5f2eb] focus:border-teal-400 focus:ring-teal-400/10"
            />
          </div>
          <div>
            <span className="mb-2 block text-sm font-semibold text-[#c2c9d1]">Email</span>
            <p className="rounded-xl border border-white/10 bg-[#080b0f] px-3 py-3 text-sm text-[#9ca6b5]">{user?.email}</p>
          </div>
          {status && (
            <p
              className={`text-sm ${status === "Profile updated." ? "text-teal-300" : "text-rose-200"}`}
              role={status === "Profile updated." ? "status" : "alert"}
            >
              {status}
            </p>
          )}
          <Button type="submit" className="bg-[#0d9488] text-[#041111] hover:bg-teal-300" disabled={fullName.trim().length < 2 || isSaving}>
            {isSaving ? "Saving profile…" : "Save changes"}
          </Button>
        </form>
      </Card>
    </div>
  );
}
