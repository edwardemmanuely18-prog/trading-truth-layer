"use client";

import { FormEvent, useState } from "react";
import type { StepUpChallenge } from "../lib/account-security-api";

type AccountSecurityStepUpDialogProps = {
  challenge: StepUpChallenge;
  busy: boolean;
  error: string;
  onClose: () => void;
  onVerifyTotp: (code: string) => Promise<void>;
  onVerifyPasskey: () => Promise<void>;
};

export function AccountSecurityStepUpDialog({
  challenge,
  busy,
  error,
  onClose,
  onVerifyTotp,
  onVerifyPasskey,
}: AccountSecurityStepUpDialogProps) {
  const [code, setCode] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!code.trim()) return;
    await onVerifyTotp(code.trim());
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/55 p-4" role="presentation">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="step-up-title"
        className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Account Security</p>
            <h2 id="step-up-title" className="mt-1 text-xl font-bold text-slate-950">Verify it&apos;s you</h2>
          </div>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close verification dialog" className="rounded-lg px-2 py-1 text-xl text-slate-500 hover:bg-slate-100 disabled:opacity-40">×</button>
        </div>
        <p className="mt-3 text-sm leading-6 text-slate-600">
          A recent multi-factor check is required for this security change. Verification applies to your current browser session and will not sign you out.
        </p>

        {challenge.totp_available ? (
          <form onSubmit={submit} className="mt-5 space-y-3">
            <label htmlFor="step-up-code" className="block text-sm font-semibold text-slate-800">
              Authenticator code or recovery code
            </label>
            <input
              id="step-up-code"
              value={code}
              onChange={(event) => setCode(event.target.value)}
              autoComplete="one-time-code"
              inputMode="text"
              maxLength={32}
              placeholder="Enter your code"
              required
              className="w-full rounded-xl border border-slate-300 px-4 py-3 font-mono text-base tracking-wider outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
            />
            <button type="submit" disabled={busy || !code.trim()} className="w-full rounded-xl bg-slate-950 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">
              {busy ? "Verifying…" : "Verify and continue"}
            </button>
          </form>
        ) : null}

        {challenge.passkey_available ? (
          <button
            type="button"
            onClick={() => void onVerifyPasskey()}
            disabled={busy}
            className="mt-3 w-full rounded-xl border border-slate-300 px-4 py-3 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? "Waiting for your authenticator…" : "Use a passkey instead"}
          </button>
        ) : null}

        {error ? <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div> : null}
        <p className="mt-4 text-xs leading-5 text-slate-500">
          This challenge expires after {Math.floor(challenge.expires_in_seconds / 60)} minutes. If it expires, close this dialog and start the action again.
        </p>
        <button type="button" onClick={onClose} disabled={busy} className="mt-4 w-full rounded-xl px-4 py-2.5 text-sm font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-40">
          Cancel
        </button>
      </section>
    </div>
  );
}
