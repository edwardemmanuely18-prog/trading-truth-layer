"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, getStoredActiveWorkspaceId, setStoredActiveWorkspaceId } from "../../lib/api";
import {
  clearPostAuthRedirect,
  PENDING_INVITE_SESSION_KEY,
  readPostAuthRedirect,
} from "../../lib/active-workspace-context";
import { resolvePostAuthenticationDestinationWithAccess } from "../../lib/active-workspace-api";
import { useAuth } from "../../components/AuthProvider";
import { getPasskeyAssertion } from "../../lib/webauthn";

const CHALLENGE_KEY = "ttl_mfa_challenge";
const SETUP_KEY = "ttl_mfa_setup_required";
const PASSKEY_KEY = "ttl_mfa_passkey_available";
const TOTP_KEY = "ttl_mfa_totp_available";

export default function MFAAuthenticationPage() {
  const router = useRouter();
  const { refresh } = useAuth();
  const [challenge, setChallenge] = useState("");
  const [setupRequired, setSetupRequired] = useState(false);
  const [passkeyAvailable, setPasskeyAvailable] = useState(false);
  const [totpAvailable, setTotpAvailable] = useState(false);
  const [setup, setSetup] = useState<{ qr_data_url: string; manual_key_available: boolean } | null>(null);
  const [manualKey, setManualKey] = useState("");
  const [manualKeyVisible, setManualKeyVisible] = useState(false);
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [passkeyLoading, setPasskeyLoading] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [error, setError] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [verified, setVerified] = useState(false);

  useEffect(() => {
    const token = window.sessionStorage.getItem(CHALLENGE_KEY) || "";
    const setup = window.sessionStorage.getItem(SETUP_KEY) === "true";
    const passkey = window.sessionStorage.getItem(PASSKEY_KEY) === "true";
    const totp = window.sessionStorage.getItem(TOTP_KEY) === "true";
    setChallenge(token);
    setSetupRequired(setup);
    setPasskeyAvailable(passkey);
    setTotpAvailable(totp);
    if (!token) setError("Authentication challenge is missing or has expired. Sign in again.");
  }, []);

  async function beginSetup() {
    if (!challenge) return;
    try {
      setLoading(true); setError(""); setManualKey(""); setManualKeyVisible(false);
      const result = await api.mfaSetup(challenge);
      setSetup({ qr_data_url: result.qr_data_url, manual_key_available: result.manual_key_available });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to start authenticator setup.");
    } finally { setLoading(false); }
  }

  async function rotateSetupSecret() {
    if (!challenge || !setup) return;
    const confirmed = window.confirm("Generate a new authenticator secret? The current QR code and manual setup key will stop working.");
    if (!confirmed) return;
    try {
      setLoading(true); setError(""); setManualKey(""); setManualKeyVisible(false); setCode("");
      const result = await api.mfaSetupRotate(challenge);
      setSetup({ qr_data_url: result.qr_data_url, manual_key_available: result.manual_key_available });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to generate a fresh authenticator secret.");
    } finally { setLoading(false); }
  }

  async function revealManualKey() {
    if (!challenge || !setup) return;
    try {
      setLoading(true); setError("");
      const result = await api.mfaManualKey(challenge);
      setManualKey(result.manual_key);
      setManualKeyVisible(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to retrieve the manual setup key.");
    } finally { setLoading(false); }
  }

  async function copyManualKey() {
    if (!manualKey) return;
    try {
      await navigator.clipboard.writeText(manualKey);
    } catch {
      setError("Clipboard access was unavailable. You can reveal the key and enter it manually.");
    }
  }

  async function submitCode(event: FormEvent) {
    event.preventDefault();
    if (!challenge) return;
    let authenticationSucceeded = false;
    try {
      setLoading(true); setError("");
      const result = await api.mfaVerify(challenge, code.trim());
      authenticationSucceeded = true;
      // Lock the challenge form immediately after the server accepts MFA.
      // Session refresh and destination resolution happen after this render.
      setRedirecting(true);
      window.sessionStorage.removeItem(CHALLENGE_KEY);
      window.sessionStorage.removeItem(SETUP_KEY);
      window.sessionStorage.removeItem(PASSKEY_KEY);
      window.sessionStorage.removeItem(TOTP_KEY);
      setManualKey(""); setManualKeyVisible(false); setSetup(null);
      const issuedRecoveryCodes = result.recovery_codes || [];
      if (issuedRecoveryCodes.length > 0) {
        // Reveal one-time recovery codes immediately after the server confirms
        // MFA; do not wait for the secondary session-context refresh.
        setRedirecting(false);
        setRecoveryCodes(issuedRecoveryCodes);
        setVerified(true);
        try {
          await refresh();
        } catch {
          // The session is authenticated. Continue resolves it again via /me.
        }
        return;
      }
      try {
        await refresh();
      } catch {
        // navigateToApplication performs its own authenticated /me check.
      }
      await navigateToApplication();
    } catch (err) {
      if (authenticationSucceeded) {
        // The challenge may already be consumed. Never show it again after
        // the server has accepted MFA; resolve the authenticated destination.
        await navigateToApplication();
        return;
      }
      setRedirecting(false);
      setError(err instanceof Error ? err.message : "Authenticator verification failed.");
    } finally { setLoading(false); }
  }

  async function authenticateWithPasskey() {
    if (!challenge) return;
    let authenticationSucceeded = false;
    try {
      setPasskeyLoading(true); setError("");
      const options = await api.mfaPasskeyOptions(challenge);
      const credential = await getPasskeyAssertion(options.public_key);
      await api.mfaPasskeyVerify(options.challenge_token, challenge, credential);
      authenticationSucceeded = true;
      // Hide and lock the challenge before session refresh or routing.
      setRedirecting(true);
      window.sessionStorage.removeItem(CHALLENGE_KEY);
      window.sessionStorage.removeItem(SETUP_KEY);
      window.sessionStorage.removeItem(PASSKEY_KEY);
      window.sessionStorage.removeItem(TOTP_KEY);
      try {
        await refresh();
      } catch {
        // The destination resolver performs a fresh authenticated /me read.
      }
      await navigateToApplication();
    } catch (err) {
      if (authenticationSucceeded) {
        await navigateToApplication();
        return;
      }
      setRedirecting(false);
      setError(err instanceof Error ? err.message : "Passkey authentication failed. Start a fresh login and try again.");
    } finally { setPasskeyLoading(false); }
  }

  async function navigateToApplication() {
    setRedirecting(true);
    const pendingInvite = window.sessionStorage.getItem(PENDING_INVITE_SESSION_KEY);
    if (pendingInvite) {
      clearPostAuthRedirect(window.sessionStorage);
      router.replace("/invites/accept");
      return;
    }
    try {
      const me = await api.getMe();
      const billingOnboarding = window.sessionStorage.getItem("ttl_billing_onboarding_pending") === "true";
      const destination = await resolvePostAuthenticationDestinationWithAccess(me.workspaces || [], {
        billingOnboarding,
        billingPlan: window.sessionStorage.getItem("ttl_billing_onboarding_plan"),
        billingInterval: window.sessionStorage.getItem("ttl_billing_onboarding_interval"),
        preferredWorkspaceId: getStoredActiveWorkspaceId(),
        redirect: readPostAuthRedirect(window.sessionStorage),
      });
      clearPostAuthRedirect(window.sessionStorage);
      if (destination.workspaceId !== null) {
        setStoredActiveWorkspaceId(destination.workspaceId);
      }
      if (destination.reason === "billing_onboarding") {
        window.sessionStorage.removeItem("ttl_billing_onboarding_pending");
        window.sessionStorage.removeItem("ttl_billing_onboarding_plan");
        window.sessionStorage.removeItem("ttl_billing_onboarding_interval");
      }
      router.replace(destination.href);
      return;
    } catch {
      // Keep the saved redirect for a fresh sign-in; the session may have expired.
    }
    router.replace("/");
  }

  function continueToApplication() {
    void navigateToApplication();
  }

  if (redirecting) {
    return (
      <main className="min-h-screen bg-slate-50 px-6 py-14">
        <div className="mx-auto max-w-lg rounded-2xl border bg-white p-8 shadow-sm">
          <div role="status" aria-live="polite" className="flex items-center gap-3 text-sm font-medium text-slate-700">
            <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-900" aria-hidden="true" />
            Authentication confirmed. Opening your secure TTL workspace…
          </div>
          <p className="mt-3 text-sm leading-6 text-slate-500">
            Your session is established. TTL is resolving your permitted workspace destination.
          </p>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 px-6 py-14">
      <div className="mx-auto max-w-lg rounded-2xl border bg-white p-8 shadow-sm">
        <div className="text-sm text-slate-500">Trading Truth Layer Security</div>
        <h1 className="mt-2 text-3xl font-bold">Multi-Factor Authentication</h1>
        {verified ? (
          <>
            <div className="mt-5 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-800">
              Authentication succeeded. Your secure browser session has been established.
            </div>
            {recoveryCodes.length ? (
              <div className="mt-5">
                <h2 className="font-semibold">One-time recovery codes</h2>
                <p className="mt-2 text-sm text-slate-600">Save these codes somewhere secure. They are shown only once.</p>
                <div className="mt-3 grid grid-cols-2 gap-2 rounded-xl bg-slate-50 p-4 font-mono text-sm">
                  {recoveryCodes.map((item) => <div key={item}>{item}</div>)}
                </div>
              </div>
            ) : null}
            <div className="mt-6 rounded-xl border p-4">
              <h2 className="font-semibold">Add a passkey to this account</h2>
              <p className="mt-1 text-sm text-slate-600">Use Windows Hello, your phone, a platform authenticator or a hardware security key for faster future sign-ins.</p>
              <button type="button" onClick={() => router.push("/security/passkeys?enroll=1")} className="mt-3 w-full rounded-xl border border-slate-300 px-4 py-3 font-semibold">Register a passkey</button>
            </div>
            <button type="button" onClick={continueToApplication} disabled={loading || passkeyLoading} className="mt-6 w-full rounded-xl bg-slate-900 px-5 py-3 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">Continue to TTL</button>
          </>
        ) : (
          <>
            <p className="mt-3 text-sm text-slate-600">
              {setupRequired
                ? "This account has privileged access and must enroll an authenticator or passkey before continuing."
                : "Verify your identity using an authenticator code, recovery code or registered passkey."}
            </p>
            {setupRequired && !setup ? (
              <button type="button" onClick={() => void beginSetup()} disabled={loading || passkeyLoading || !challenge} className="mt-5 w-full rounded-xl bg-slate-900 px-5 py-3 font-semibold text-white disabled:opacity-50">
                {loading ? "Preparing..." : "Set Up Authenticator"}
              </button>
            ) : null}
            {setup ? (
              <div className="mt-5 rounded-xl border p-4">
                <p className="text-sm font-medium">Scan this QR code using your authenticator app</p>
                <img src={setup.qr_data_url} alt="Authenticator setup QR code" className="mx-auto mt-4 h-48 w-48" />
                <p className="mt-2 text-xs text-slate-500">Keep this QR code private. It contains the authenticator secret. Generate a new one if this code has been exposed.</p>
                <button type="button" onClick={() => void rotateSetupSecret()} disabled={loading || passkeyLoading} className="mt-3 rounded-lg border border-amber-300 px-3 py-2 text-sm font-semibold text-amber-800 disabled:opacity-50">Generate a new QR code</button>
                <div className="mt-4 rounded-lg border bg-slate-50 p-3">
                  <p className="text-sm font-medium">Manual setup alternative</p>
                  <p className="mt-1 text-xs text-slate-600">The setup key is hidden unless you explicitly reveal it. Anyone who obtains it can generate your codes.</p>
                  {!manualKeyVisible ? (
                    <button type="button" onClick={() => void revealManualKey()} disabled={loading || passkeyLoading} className="mt-3 rounded-lg border px-3 py-2 text-sm font-semibold">{loading ? "Loading..." : "Reveal manual key"}</button>
                  ) : (
                    <>
                      <code className="mt-3 block break-all rounded-lg bg-white p-3 font-mono text-sm">{manualKey}</code>
                      <div className="mt-2 flex gap-2">
                        <button type="button" onClick={() => void copyManualKey()} className="rounded-lg border px-3 py-2 text-sm font-semibold">Copy key</button>
                        <button type="button" onClick={() => { setManualKey(""); setManualKeyVisible(false); }} className="rounded-lg border px-3 py-2 text-sm font-semibold">Hide key</button>
                      </div>
                    </>
                  )}
                </div>
              </div>
            ) : null}
            {((setupRequired && setup) || totpAvailable) ? (
              <form onSubmit={submitCode} aria-busy={loading} className="mt-5 space-y-4">
                <fieldset disabled={loading || passkeyLoading} className="min-w-0 space-y-4 disabled:opacity-70">
                <label className="block text-sm font-medium">
                  {setupRequired ? "Enter the six-digit code generated by your authenticator" : "Authenticator or one-time recovery code"}
                  <input value={code} onChange={(event) => setCode(event.target.value)} inputMode="text" autoComplete="one-time-code" required className="mt-2 w-full rounded-xl border px-4 py-3 font-mono" placeholder="123456" />
                </label>
                {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div> : null}
                <button type="submit" disabled={loading || !challenge || (setupRequired && !setup)} className="w-full rounded-xl bg-slate-900 px-5 py-3 font-semibold text-white disabled:opacity-50">{loading ? "Verifying..." : "Verify and Continue"}</button>
                  </fieldset>
              </form>
            ) : null}
            {passkeyAvailable ? (
              <button type="button" onClick={() => void authenticateWithPasskey()} disabled={passkeyLoading || loading || !challenge} className="mt-3 w-full rounded-xl border border-slate-300 px-5 py-3 font-semibold disabled:opacity-50">
                {passkeyLoading ? "Waiting for your device..." : "Use a passkey instead"}
              </button>
            ) : null}
            {!setupRequired && passkeyAvailable && !totpAvailable ? <p className="mt-4 text-sm text-slate-600">This account uses a registered passkey for its second factor. Approve the security prompt on your device.</p> : null}
            {error && (setupRequired && !setup || !setupRequired) ? <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div> : null}
          </>
        )}
      </div>
    </main>
  );
}
