"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";

const RECOVERY_EMAIL_KEY = "ttl_password_recovery_email";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const rememberedEmail = window.sessionStorage.getItem(RECOVERY_EMAIL_KEY) || "";
    if (rememberedEmail) {
      setEmail(rememberedEmail);
      window.sessionStorage.removeItem(RECOVERY_EMAIL_KEY);
    }
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    try {
      setLoading(true);
      setError("");
      await api.forgotPassword({ email: email.trim() });
      setSent(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to process request");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-slate-50 px-6">
      <div className="w-full max-w-md rounded-2xl border bg-white p-8 shadow-sm">
        <h1 className="text-3xl font-bold">Forgot Password</h1>
        <p className="mt-2 text-slate-600">Enter the email address associated with your TTL account. Recovery instructions can only be sent to the verified email address already registered to that account.</p>

        {sent ? (
          <div className="mt-6 rounded-xl border border-green-200 bg-green-50 p-4 text-green-700" role="status">
            If an eligible account exists, recovery instructions will be sent to its verified email address. Check that mailbox and its spam folder.
          </div>
        ) : (
          <form onSubmit={onSubmit} className="mt-6 space-y-4">
            <div>
              <label htmlFor="recovery-email" className="mb-2 block text-sm font-medium">Registered account email</label>
              <input
                id="recovery-email"
                type="email"
                autoComplete="email"
                required
                maxLength={320}
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="you@company.com"
                className="w-full rounded-xl border px-4 py-3"
              />
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-600">
              TTL selects the recovery destination from your account record. You cannot redirect a reset link to another email address.
            </div>

            {error ? <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700" role="alert">{error}</div> : null}

            <button type="submit" disabled={loading || !email.trim()} className="w-full rounded-xl bg-slate-900 px-5 py-3 text-white disabled:opacity-60">
              {loading ? "Submitting request..." : "Send recovery instructions"}
            </button>
          </form>
        )}

        <div className="mt-6 border-t pt-4 text-sm">
          <Link href="/login" className="text-slate-700 hover:underline">Back to login</Link>
        </div>
      </div>
    </main>
  );
}
