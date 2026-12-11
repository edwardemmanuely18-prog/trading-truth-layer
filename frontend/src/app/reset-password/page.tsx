"use client";

export const dynamic = "force-dynamic";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { api } from "../../lib/api";

export default function ResetPasswordPage() {
  const [token, setToken] = useState("");
  const [password, setPassword] = useState("");
  const [passwordConfirmation, setPasswordConfirmation] = useState("");
  const [loading, setLoading] = useState(false);
  const [success, setSuccess] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const fragment = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const params = new URLSearchParams(window.location.search);
    setToken(fragment.get("token") || params.get("token") || "");
    if (window.location.hash || params.has("token")) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!token) {
      setError("Reset token is missing or invalid.");
      return;
    }
    if (password !== passwordConfirmation) {
      setError("The password confirmation does not match.");
      return;
    }

    try {
      setLoading(true);
      setError("");
      await api.resetPassword({
        token,
        password,
        password_confirmation: passwordConfirmation,
      });
      setSuccess(true);
      setToken("");
      setPassword("");
      setPasswordConfirmation("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Password reset failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-slate-50 px-6">
      <div className="w-full max-w-md rounded-2xl border bg-white p-8 shadow-sm">
        <h1 className="text-3xl font-bold">Reset Password</h1>

        {success ? (
          <>
            <div className="mt-6 rounded-xl border border-green-200 bg-green-50 p-4 text-green-700" role="status">
              Your password was updated successfully. Existing sessions were revoked. A security notification will be sent to your registered email address.
            </div>
            <Link href="/login" className="mt-6 inline-block rounded-xl bg-slate-900 px-5 py-3 text-white">Login</Link>
          </>
        ) : (
          <form onSubmit={onSubmit} className="mt-6 space-y-4">
            <p className="text-sm text-slate-600">Choose a new password with at least 12 characters and enter it again to confirm.</p>

            <div>
              <label htmlFor="new-password" className="mb-2 block text-sm font-medium">New password</label>
              <input id="new-password" type="password" required minLength={12} maxLength={200} value={password} onChange={(event) => setPassword(event.target.value)} placeholder="New password" autoComplete="new-password" className="w-full rounded-xl border px-4 py-3" />
            </div>

            <div>
              <label htmlFor="confirm-password" className="mb-2 block text-sm font-medium">Confirm new password</label>
              <input id="confirm-password" type="password" required minLength={12} maxLength={200} value={passwordConfirmation} onChange={(event) => setPasswordConfirmation(event.target.value)} placeholder="Re-enter new password" autoComplete="new-password" className="w-full rounded-xl border px-4 py-3" />
            </div>

            {error ? <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700" role="alert">{error}</div> : null}

            <button type="submit" disabled={loading || !token || !password || !passwordConfirmation} className="w-full rounded-xl bg-slate-900 px-5 py-3 text-white disabled:opacity-50">
              {loading ? "Updating password..." : "Update password"}
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
