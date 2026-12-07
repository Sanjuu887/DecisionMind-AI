import { useState } from "react";
import { Link } from "react-router-dom";
import { authApi } from "../../api/client";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Input } from "../../components/ui/input";

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [resetToken, setResetToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setLoading(true);
    setMessage("");
    setResetToken("");
    setError("");
    try {
      const result = await authApi.forgotPassword(email);
      setMessage(result.message);
      if (result.reset_token) setResetToken(result.reset_token);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "The password reset request could not be completed.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card className="p-6">
      <h1 className="text-2xl font-semibold">Forgot password</h1>
      <form className="mt-6 space-y-4" onSubmit={submit}>
        <div>
          <label className="mb-1 block text-sm font-medium" htmlFor="forgot-email">Email</label>
          <Input id="forgot-email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
        </div>
        {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
        {message && <p role="status" className="text-sm">{message}</p>}
        {resetToken && (
          <p className="rounded-md bg-zinc-100 p-3 text-xs text-zinc-700">
            Development reset token: <Link className="underline" to={`/reset-password?token=${encodeURIComponent(resetToken)}`}>Open reset page</Link>
          </p>
        )}
        <Button type="submit" className="w-full" disabled={loading}>{loading ? "Submitting…" : "Request reset"}</Button>
      </form>
      <p className="mt-5 text-sm"><Link className="underline" to="/login">Back to sign in</Link></p>
    </Card>
  );
}
