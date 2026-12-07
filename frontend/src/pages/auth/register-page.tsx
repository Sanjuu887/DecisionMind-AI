import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { authApi, setAccessToken } from "../../api/client";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Input } from "../../components/ui/input";
import { useAuthStore } from "../../stores/auth-store";

export function RegisterPage() {
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const setUser = useAuthStore((state) => state.setUser);
  const navigate = useNavigate();

  function submitForm(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (fullName.trim().length < 2) {
      setError("Enter your full name.");
      return;
    }
    if (!email.includes("@")) {
      setError("Enter a valid email address.");
      return;
    }
    if (password.length < 12) {
      setError("Password must be at least 12 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Password confirmation does not match.");
      return;
    }
    setLoading(true);
    authApi.register({ full_name: fullName, email, password, confirm_password: confirmPassword })
      .then((result) => {
        setAccessToken(result.access_token);
        setUser(result.user);
        navigate("/tasks/new", { replace: true });
      })
      .catch((caught: unknown) => setError(caught instanceof Error ? caught.message : "Registration failed."))
      .finally(() => setLoading(false));
  }

  return (
    <Card className="rounded-2xl border-white/[0.09] bg-gradient-to-b from-[#11161d] to-[#0b0e13] p-6 shadow-2xl shadow-black/30 sm:p-8">
      <p className="font-mono text-[9px] font-semibold uppercase tracking-[0.16em] text-[#e0ae52]">
        Start with a clear question
      </p>
      <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-[#f5f2eb]">
        Create your account
      </h1>
      <p className="mt-2 text-sm leading-5 text-[#9ca6b5]">
        Keep your conversations, files, and analysis together.
      </p>
      <form className="mt-6 space-y-4" onSubmit={submitForm}>
        <div>
          <label className="mb-1.5 block font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-[#74808e]" htmlFor="register-name">Full name</label>
          <Input id="register-name" className="border-white/10 bg-[#040507] text-[#f5f2eb] focus:border-teal-400 focus:ring-teal-400/10" autoComplete="name" value={fullName} onChange={(event) => setFullName(event.target.value)} required />
        </div>
        <div>
          <label className="mb-1.5 block font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-[#74808e]" htmlFor="register-email">Email</label>
          <Input id="register-email" className="border-white/10 bg-[#040507] text-[#f5f2eb] focus:border-teal-400 focus:ring-teal-400/10" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
        </div>
        <div>
          <label className="mb-1.5 block font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-[#74808e]" htmlFor="register-password">Password</label>
          <div className="flex gap-2">
            <Input id="register-password" className="border-white/10 bg-[#040507] text-[#f5f2eb] focus:border-teal-400 focus:ring-teal-400/10" type={showPassword ? "text" : "password"} autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
            <Button type="button" className="shrink-0 border border-white/10 bg-[#161c25] text-[#c2c9d1] hover:bg-[#202833]" onClick={() => setShowPassword((value) => !value)}>{showPassword ? "Hide" : "Show"}</Button>
          </div>
          <p className="mt-1.5 text-xs text-[#74808e]">Use at least 12 characters.</p>
        </div>
        <div>
          <label className="mb-1.5 block font-mono text-[9px] font-medium uppercase tracking-[0.12em] text-[#74808e]" htmlFor="register-confirm">Confirm password</label>
          <Input id="register-confirm" className="border-white/10 bg-[#040507] text-[#f5f2eb] focus:border-teal-400 focus:ring-teal-400/10" type={showPassword ? "text" : "password"} autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} required />
        </div>
        {error && <p role="alert" className="rounded-lg border border-rose-400/20 bg-rose-400/[0.06] px-3 py-2 text-sm text-rose-200">{error}</p>}
        <Button type="submit" className="mt-2 w-full bg-gradient-to-r from-[#14b8a6] to-[#0d9488] text-[#041111] shadow-[0_8px_24px_rgba(20,184,166,0.12)] hover:brightness-110 focus-visible:outline-teal-300" disabled={loading}>{loading ? "Creating account..." : "Create account"}</Button>
      </form>
      <p className="mt-5 text-sm text-[#9ca6b5]">Already have an account? <Link className="font-semibold text-teal-200 underline underline-offset-4" to="/login">Sign in</Link></p>
    </Card>
  );
}
