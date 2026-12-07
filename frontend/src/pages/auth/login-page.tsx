import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { authApi, setAccessToken } from "../../api/client";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Input } from "../../components/ui/input";
import { useAuthStore } from "../../stores/auth-store";

export function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [demoAvailability, setDemoAvailability] = useState<
    "checking" | "enabled" | "disabled" | "error"
  >("checking");
  const setUser = useAuthStore((state) => state.setUser);
  const location = useLocation();
  const navigate = useNavigate();
  const logoutWarning =
    typeof location.state === "object" &&
    location.state !== null &&
    "logoutWarning" in location.state &&
    typeof location.state.logoutWarning === "string"
      ? location.state.logoutWarning
      : "";

  useEffect(() => {
    if (!import.meta.env.DEV) {
      setDemoAvailability("disabled");
      return;
    }
    let active = true;
    void authApi
      .demoStatus()
      .then((status) => {
        if (active) setDemoAvailability(status.enabled ? "enabled" : "disabled");
      })
      .catch(() => {
        if (active) setDemoAvailability("error");
      });
    return () => {
      active = false;
    };
  }, []);

  async function submitDemoLogin() {
    setError("");
    setLoading(true);
    try {
      const result = await authApi.demoLogin();
      setAccessToken(result.access_token);
      setUser(result.user);
      navigate("/tasks/new", { replace: true });
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Demo sign-in failed.",
      );
    } finally {
      setLoading(false);
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (!email.includes("@") || password.length < 1) {
      setError("Enter a valid email address and password.");
      return;
    }
    setLoading(true);
    try {
      const result = await authApi.login({ email, password });
      setAccessToken(result.access_token);
      setUser(result.user);
      navigate("/tasks/new", { replace: true });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Login failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card className="rounded-2xl border-white/[0.09] bg-gradient-to-b from-[#11161d] to-[#0b0e13] p-6 shadow-2xl shadow-black/30 sm:p-8">
      <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-[#e0ae52]">
        Welcome back
      </p>
      <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-[#f5f2eb]">
        Sign in to DecisionMind
      </h1>
      <p className="mt-2 text-sm leading-5 text-[#9ca6b5]">
        Enter your workspace credentials to continue.
      </p>
      {logoutWarning && (
        <p role="status" className="mt-4 rounded-lg border border-amber-400/20 bg-amber-300/[0.06] px-3 py-2 text-sm text-amber-200">
          {logoutWarning}
        </p>
      )}
      <form className="mt-6 space-y-4" onSubmit={submit}>
        <div>
          <label className="mb-1.5 block font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-[#74808e]" htmlFor="login-email">Work email</label>
          <Input id="login-email" className="border-white/10 bg-[#040507] text-[#f5f2eb] placeholder:text-[#646e7e] focus:border-teal-400 focus:ring-teal-400/10" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
        </div>
        <div>
          <label className="mb-1.5 block font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-[#74808e]" htmlFor="login-password">Password</label>
          <div className="flex gap-2">
            <Input id="login-password" className="border-white/10 bg-[#040507] text-[#f5f2eb] placeholder:text-[#646e7e] focus:border-teal-400 focus:ring-teal-400/10" type={showPassword ? "text" : "password"} autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
            <Button type="button" className="shrink-0 border border-white/10 bg-[#161c25] text-[#c2c9d1] hover:bg-[#202833]" onClick={() => setShowPassword((value) => !value)}>
              {showPassword ? "Hide" : "Show"}
            </Button>
          </div>
        </div>
        {error && <p role="alert" className="rounded-lg border border-rose-400/20 bg-rose-400/[0.06] px-3 py-2 text-sm text-rose-200">{error}</p>}
        <Button type="submit" aria-label="Sign in" className="mt-2 w-full bg-gradient-to-r from-[#14b8a6] to-[#0d9488] text-[#041111] shadow-[0_8px_24px_rgba(20,184,166,0.12)] hover:brightness-110 focus-visible:outline-teal-300" disabled={loading}>{loading ? "Signing in..." : "Continue to workspace"}</Button>
      </form>
      <div className="mt-5 flex flex-wrap justify-between gap-3 text-xs">
        <Link className="text-[#9ca6b5] underline underline-offset-4 hover:text-teal-200" to="/forgot-password">Forgot password</Link>
        <Link className="text-[#9ca6b5] underline underline-offset-4 hover:text-teal-200" to="/register">Create account</Link>
      </div>
      {import.meta.env.DEV && demoAvailability === "enabled" && (
        <div className="mt-6 border-t border-white/[0.08] pt-5">
          <p className="mb-3 text-center font-mono text-[10px] uppercase tracking-[0.12em] text-teal-200">
            Development demo · isolated test data
          </p>
          <Button
            type="button"
            className="w-full border border-teal-300/20 bg-[#132022] text-teal-100 hover:bg-[#1a3031]"
            disabled={loading}
            onClick={() => void submitDemoLogin()}
          >
            {loading ? "Opening demo workspace..." : "Demo for Testing"}
          </Button>
        </div>
      )}
      {import.meta.env.DEV && demoAvailability === "disabled" && (
        <p role="status" className="mt-4 text-center text-xs text-[#74808e]">
          Development demo sign-in is disabled in this environment.
        </p>
      )}
      {import.meta.env.DEV && demoAvailability === "error" && (
        <p role="status" className="mt-4 text-center text-xs text-amber-200">
          Demo availability could not be checked. Standard sign-in is still available.
        </p>
      )}
    </Card>
  );
}
