import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { authApi } from "../../api/client";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { Input } from "../../components/ui/input";

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const [token, setToken] = useState(params.get("token") ?? "");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setMessage("");
    setLoading(true);
    if (password.length < 12) {
      setError("Password must be at least 12 characters.");
      setLoading(false);
      return;
    }
    if (password !== confirmPassword) {
      setError("Password confirmation does not match.");
      setLoading(false);
      return;
    }
    try {
      const result = await authApi.resetPassword({ token, password, confirm_password: confirmPassword });
      setMessage(result.message);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Password reset failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card className="p-6">
      <h1 className="text-2xl font-semibold">Reset password</h1>
      <form className="mt-6 space-y-4" onSubmit={submit}>
        {!params.get("token") && (
          <div>
            <label className="mb-1 block text-sm font-medium" htmlFor="reset-token">Reset token</label>
            <Input id="reset-token" value={token} onChange={(event) => setToken(event.target.value)} required />
          </div>
        )}
        <div>
          <label className="mb-1 block text-sm font-medium" htmlFor="reset-password">New password</label>
          <Input id="reset-password" type="password" autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium" htmlFor="reset-confirm">Confirm password</label>
          <Input id="reset-confirm" type="password" autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} required />
        </div>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        {message && <p role="status" className="text-sm">{message}</p>}
        <Button type="submit" className="w-full" disabled={loading}>{loading ? "Saving…" : "Reset password"}</Button>
      </form>
      <p className="mt-5 text-sm"><Link className="underline" to="/login">Back to sign in</Link></p>
    </Card>
  );
}
