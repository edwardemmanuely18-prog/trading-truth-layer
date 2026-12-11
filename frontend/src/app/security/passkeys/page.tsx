"use client";

import { useCallback, useEffect, useState } from "react";
import { AccountSecurityShell } from "../../../components/AccountSecurityShell";
import { AccountSecurityStepUpDialog } from "../../../components/AccountSecurityStepUpDialog";
import { api } from "../../../lib/api";
import {
  accountSecurityApi,
  type StepUpChallenge,
} from "../../../lib/account-security-api";
import { createPasskeyCredential, getPasskeyAssertion } from "../../../lib/webauthn";

interface PasskeyRow {
  id: number;
  display_name: string;
  device_type?: string | null;
  backed_up: boolean;
  transports: string[];
  created_at?: string | null;
  last_used_at?: string | null;
}

type PendingPasskeyAction =
  | { type: "register" }
  | { type: "revoke"; id: number };

function isMfaRecent(value: string | null | undefined): boolean {
  if (!value) return false;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) && Date.now() - timestamp < 14 * 60 * 1000;
}

export default function PasskeyManagementPage() {
  const [rows, setRows] = useState<PasskeyRow[]>([]);
  const [name, setName] = useState("This device");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [stepUpChallenge, setStepUpChallenge] = useState<StepUpChallenge | null>(null);
  const [pendingAction, setPendingAction] = useState<PendingPasskeyAction | null>(null);
  const [stepUpBusy, setStepUpBusy] = useState(false);
  const [stepUpError, setStepUpError] = useState("");

  const load = useCallback(async () => {
    try {
      setError("");
      const result = await api.passkeyList();
      setRows(result.passkeys || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load passkeys.");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function performAction(action: PendingPasskeyAction) {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      if (action.type === "register") {
        const label = name.trim() || "This device";
        const options = await api.passkeyRegistrationOptions(label);
        const credential = await createPasskeyCredential(options.public_key);
        const result = await api.passkeyRegistrationVerify(options.challenge_token, credential, label);
        setNotice(`Passkey registered: ${result.passkey.display_name}`);
      } else {
        await api.passkeyRevoke(action.id);
        setNotice("Passkey revoked.");
      }
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The passkey action could not be completed.");
    } finally {
      setLoading(false);
    }
  }

  async function beginProtectedAction(action: PendingPasskeyAction) {
    if (action.type === "revoke" && !window.confirm("Revoke this passkey? It will no longer be accepted for TTL authentication.")) return;
    setError("");
    setNotice("");
    setLoading(true);
    try {
      const result = await accountSecurityApi.listSessions();
      const current = result.sessions.find((session) => session.is_current);
      if (!current) throw new Error("The current browser session could not be identified. Refresh and try again.");
      if (isMfaRecent(current.mfa_verified_at)) {
        setLoading(false);
        await performAction(action);
        return;
      }
      const challenge = await accountSecurityApi.issueStepUpChallenge();
      setPendingAction(action);
      setStepUpChallenge(challenge);
      setStepUpError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to prepare this passkey action.");
    } finally {
      setLoading(false);
    }
  }

  function closeStepUp() {
    if (stepUpBusy) return;
    setStepUpChallenge(null);
    setPendingAction(null);
    setStepUpError("");
  }

  async function finishStepUp() {
    const action = pendingAction;
    setStepUpChallenge(null);
    setPendingAction(null);
    setStepUpError("");
    await load();
    if (action) await performAction(action);
  }

  async function verifyStepUpTotp(code: string) {
    if (!stepUpChallenge || !code.trim()) return;
    setStepUpBusy(true);
    setStepUpError("");
    try {
      await accountSecurityApi.verifyStepUpTotp(stepUpChallenge.challenge_token, code.trim());
      await finishStepUp();
    } catch (err) {
      setStepUpError(err instanceof Error ? err.message : "Verification failed. Try a fresh code.");
    } finally {
      setStepUpBusy(false);
    }
  }

  async function verifyStepUpPasskey() {
    if (!stepUpChallenge) return;
    setStepUpBusy(true);
    setStepUpError("");
    try {
      const options = await accountSecurityApi.getStepUpPasskeyOptions(stepUpChallenge.challenge_token);
      const credential = await getPasskeyAssertion(options.public_key);
      await accountSecurityApi.verifyStepUpPasskey(
        options.challenge_token,
        stepUpChallenge.challenge_token,
        credential,
      );
      await finishStepUp();
    } catch (err) {
      setStepUpError(err instanceof Error ? err.message : "Passkey verification failed. Try again.");
    } finally {
      setStepUpBusy(false);
    }
  }

  return (
    <AccountSecurityShell
      activeTab="passkeys"
      title="Passkeys and trusted devices"
      description="Register Windows Hello, Face ID, Android biometrics or a compatible security key. Your private key remains with the authenticator; TTL stores only the public credential."
    >
      <div className="space-y-6">
        {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div> : null}
        {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</div> : null}

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-lg font-semibold text-slate-950">Register a passkey</h2>
          <label className="mt-4 block text-sm font-medium text-slate-800">Device label
            <input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} className="mt-2 w-full rounded-xl border border-slate-300 px-4 py-3 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" placeholder="e.g. Office laptop" />
          </label>
          <button type="button" onClick={() => void beginProtectedAction({ type: "register" })} disabled={loading} className="mt-4 w-full rounded-xl bg-slate-950 px-5 py-3 font-semibold text-white hover:bg-slate-800 disabled:opacity-50">
            {loading ? "Preparing…" : "Register this device"}
          </button>
          <p className="mt-3 text-xs leading-5 text-slate-500">Your browser will open the device&apos;s own security prompt. Approve with your PIN, fingerprint, face recognition or security key. Recent MFA verification is required for registration.</p>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold text-slate-950">Registered passkeys</h2>
              <p className="mt-1 text-sm text-slate-600">Manage the authenticators associated with this account.</p>
            </div>
            <button type="button" onClick={() => void load()} disabled={loading} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 disabled:opacity-50">Refresh</button>
          </div>
          {rows.length === 0 ? <p className="mt-4 rounded-xl bg-slate-50 p-4 text-sm text-slate-600">No active passkeys are registered.</p> : (
            <div className="mt-4 divide-y divide-slate-200">
              {rows.map((row) => (
                <div key={row.id} className="flex flex-col justify-between gap-3 py-4 sm:flex-row sm:items-center">
                  <div>
                    <p className="font-semibold text-slate-950">{row.display_name}</p>
                    <p className="mt-1 text-xs text-slate-500">{row.device_type || "Device authenticator"} · {row.backed_up ? "Synced / backed up" : "Device-bound or backup state unavailable"}</p>
                    <p className="mt-1 text-xs text-slate-500">Added {row.created_at ? new Date(row.created_at).toLocaleString() : "date unavailable"}{row.last_used_at ? ` · Last used ${new Date(row.last_used_at).toLocaleString()}` : ""}</p>
                  </div>
                  <button type="button" onClick={() => void beginProtectedAction({ type: "revoke", id: row.id })} disabled={loading} className="rounded-lg border border-red-200 px-3 py-2 text-sm font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50">Revoke</button>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {stepUpChallenge ? (
        <AccountSecurityStepUpDialog
          challenge={stepUpChallenge}
          busy={stepUpBusy}
          error={stepUpError}
          onClose={closeStepUp}
          onVerifyTotp={verifyStepUpTotp}
          onVerifyPasskey={verifyStepUpPasskey}
        />
      ) : null}
    </AccountSecurityShell>
  );
}
