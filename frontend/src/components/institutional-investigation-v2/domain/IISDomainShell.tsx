"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { usePathname } from "next/navigation";
import IISActionButton from "../shared/IISActionButton";
import { IISOperationFeedbackBanner } from "../shared/IISStates";
import { IIS_OPERATION_FEEDBACK_EVENT, type IISOperationFeedback } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import {
  buildIISAccessPurposeStorageKey,
  IIS_ACCESS_PURPOSE_LOGOUT_EVENT,
  createIISAccessPurposeRecord,
  pruneIISAccessPurposeRecordsForUser,
  readIISAccessPurposeRecordWithWorkspaceSharing,
  resolveIISAccessPurposeScope,
  writeIISAccessPurposeRecord,
  writeIISAccessPurposeRecordWithWorkspaceSharing,
  type IISAccessPurposeScope,
} from "@/lib/iis-access-purpose-session";
import { isIISAccessPurposeHeaderByteSafe, normalizeIISAccessPurposeHeaderValue } from "@/lib/iis-text-integrity";

interface IISAccessPurposeContextValue {
  accessPurpose: string;
  draftPurpose: string;
  purposeHydrated: boolean;
  setDraftPurpose: (value: string) => void;
  setAccessPurpose: (value: string) => boolean;
}

type PurposeSnapshot = {
  key: string;
  scope: IISAccessPurposeScope;
  draft: string;
  applied: string;
  storageAvailable: boolean;
};

const IISAccessPurposeContext = createContext<IISAccessPurposeContextValue | null>(null);

export function useIISAccessPurpose(): IISAccessPurposeContextValue {
  const value = useContext(IISAccessPurposeContext);
  if (!value) throw new Error("useIISAccessPurpose must be used inside IISDomainShell.");
  return value;
}

type PurposeNotice = "idle" | "applying" | "success" | "error";

function AccessPurposeCapture({
  value,
  draft,
  hydrated,
  canApply,
  persistenceAvailable,
  sharedWorkspaceScope,
  onDraftChange,
  onApply,
}: {
  value: string;
  draft: string;
  hydrated: boolean;
  canApply: boolean;
  persistenceAvailable: boolean;
  sharedWorkspaceScope: boolean;
  onDraftChange: (value: string) => void;
  onApply: (value: string) => boolean;
}) {
  const [notice, setNotice] = useState("");
  const [noticeType, setNoticeType] = useState<PurposeNotice>("idle");
  const [applying, setApplying] = useState(false);
  const [expandedOverride, setExpandedOverride] = useState<boolean | null>(null);
  const expanded = expandedOverride ?? (value.trim().length < 8 || draft.trim() !== value.trim());

  const normalizedDraft = normalizeIISAccessPurposeHeaderValue(draft);
  const headerByteSafe = isIISAccessPurposeHeaderByteSafe(normalizedDraft);
  const hasValidDraft = normalizedDraft.length >= 8 && normalizedDraft.length <= 2_000 && headerByteSafe;
  const currentDraftApplied = hasValidDraft && normalizedDraft === value;
  const statusLabel = !hydrated
    ? "Restoring session…"
    : applying
      ? "Applying…"
      : currentDraftApplied
        ? persistenceAvailable
          ? "Purpose applied"
          : sharedWorkspaceScope
            ? "Applied · cross-tab sync unavailable"
            : "Active · not persisted"
        : value.length >= 8
          ? "Unsaved change"
          : "Purpose required";

  function applyPurpose() {
    if (applying || !hydrated || !canApply) return;
    const normalized = normalizeIISAccessPurposeHeaderValue(draft);
    if (!isIISAccessPurposeHeaderByteSafe(normalized)) {
      setNoticeType("error");
      setNotice("This purpose contains characters that cannot be represented safely in the required HTTP header. Replace unsupported characters and apply again.");
      return;
    }
    if (normalized.length < 8) {
      setNoticeType("error");
      setNotice("Enter a specific purpose of at least eight characters.");
      return;
    }
    if (normalized.length > 2_000) {
      setNoticeType("error");
      setNotice("The purpose cannot exceed 2,000 characters.");
      return;
    }
    if (normalized === value) {
      setNoticeType(persistenceAvailable ? "success" : "error");
      setNotice(persistenceAvailable
        ? (sharedWorkspaceScope
            ? "This purpose is already applied and saved for this workspace across same-origin tabs."
            : "This purpose is already applied and saved for this tab session.")
        : (sharedWorkspaceScope
            ? "This purpose is active, but cross-tab persistence is unavailable."
            : "This purpose is active in the current view, but session persistence is unavailable."));
      setExpandedOverride(false);
      return;
    }

    setApplying(true);
    setNoticeType("applying");
    setNotice("Applying purpose to this IIS access context…");
    window.requestAnimationFrame(() => {
      // Preserve the exact editable draft in session storage; the context/API
      // layer normalizes it separately for the applied HTTP header value.
      const persisted = onApply(draft);
      setApplying(false);
      setNoticeType(persisted ? "success" : "error");
      setNotice(persisted
        ? (sharedWorkspaceScope
            ? "Purpose applied and saved for this workspace across same-origin tabs. It remains subject to Authorization and IIS case-access policy."
            : "Purpose applied and saved for this tab session. It remains subject to Authorization and IIS case-access policy.")
        : (sharedWorkspaceScope
            ? "The purpose could not be confirmed in both tab and shared storage. Another tab may require the purpose to be applied again."
            : "Purpose is active for this view, but browser session storage could not save it. A refresh or navigation may require re-entry."));
      setExpandedOverride(false);
    });
  }

  function cancelEdit() {
    onDraftChange(value);
    setNotice("");
    setNoticeType("idle");
    setExpandedOverride(false);
  }

  if (hydrated && value.trim().length >= 8 && !expanded) {
    return (
      <section aria-label="IIS case access purpose" className="mt-4 flex flex-col gap-3 rounded-xl border border-emerald-200 bg-emerald-50/60 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[10px] font-bold uppercase tracking-[0.16em] text-emerald-800">Access purpose active</span>
            <span className="rounded-full bg-white px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-emerald-700">
              {persistenceAvailable ? (sharedWorkspaceScope ? "Saved for this workspace" : "Saved for this tab session") : (sharedWorkspaceScope ? "Cross-tab sync unavailable" : "Session persistence unavailable")}
            </span>
          </div>
          <p className="mt-1 max-w-5xl overflow-hidden text-ellipsis whitespace-nowrap text-xs text-slate-700" title={value}>{value}</p>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Purpose accompanies subsequent IIS requests. It does not grant access or replace a case assignment.</p>
        </div>
        <button
          type="button"
          onClick={() => { onDraftChange(value); setNotice(""); setNoticeType("idle"); setExpandedOverride(true); }}
          className="inline-flex min-h-9 shrink-0 items-center justify-center rounded-lg border border-emerald-300 bg-white px-3 py-2 text-xs font-semibold text-emerald-900 transition hover:bg-emerald-100"
        >
          Edit purpose
        </button>
      </section>
    );
  }

  return (
    <section aria-label="IIS case access purpose" className="mt-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="max-w-4xl">
          <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500">Case access control</div>
          <label htmlFor="iis-access-purpose" className="mt-1 block text-sm font-semibold text-slate-950">Access purpose / need-to-know justification</label>
          <p className="mt-1 text-xs leading-5 text-slate-500">Required for case portfolio and case-detail reads. This value is sent as <code className="rounded bg-slate-100 px-1 py-0.5">X-IIS-Access-Purpose</code>; line breaks are converted to spaces before transmission. It does not grant access or replace your case assignment.</p>
        </div>
        <span className={
          !hydrated || applying
            ? "rounded-lg bg-blue-50 px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-wide text-blue-700"
            : currentDraftApplied && persistenceAvailable
              ? "rounded-lg bg-emerald-50 px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-wide text-emerald-700"
              : "rounded-lg bg-amber-50 px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-wide text-amber-700"
        }>
          {statusLabel}
        </span>
      </div>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
        <textarea
          id="iis-access-purpose"
          value={draft}
          onChange={(event) => { onDraftChange(event.target.value); setNotice(""); setNoticeType("idle"); }}
          maxLength={2_000}
          rows={2}
          disabled={!hydrated || applying}
          aria-invalid={noticeType === "error"}
          aria-describedby="iis-access-purpose-feedback iis-access-purpose-count"
          placeholder="Example: Review assigned case evidence for the current investigation mandate and prepare the case overview."
          className="min-h-[68px] flex-1 resize-y rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm leading-5 text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:cursor-wait disabled:bg-slate-50"
        />
        <div className="flex shrink-0 gap-2">
          {currentDraftApplied && value.trim().length >= 8 ? (
            <button type="button" onClick={cancelEdit} disabled={!hydrated || applying} className="inline-flex min-h-10 items-center justify-center rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Done</button>
          ) : (
            <>
              {value.trim().length >= 8 ? <button type="button" onClick={cancelEdit} disabled={!hydrated || applying} className="inline-flex min-h-10 items-center justify-center rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Discard edits</button> : null}
              <IISActionButton type="button" onClick={applyPurpose} disabled={!canApply || !hasValidDraft} pending={applying} pendingLabel="Applying purpose…" className="inline-flex min-h-10 items-center justify-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60">
                Apply purpose
              </IISActionButton>
            </>
          )}
        </div>
      </div>
      {!headerByteSafe && draft.trim().length > 0 ? <p role="alert" className="mt-2 text-xs text-rose-700">This request header cannot carry some characters in the draft. Replace emoji or other non-single-byte characters before applying the purpose.</p> : null}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <span id="iis-access-purpose-feedback" role={noticeType === "error" ? "alert" : "status"} aria-live="polite" className={noticeType === "success" ? "text-xs text-emerald-700" : noticeType === "error" ? "text-xs text-rose-700" : noticeType === "applying" ? "text-xs text-blue-700" : "text-xs text-amber-700"}>
          {notice || (!hydrated
            ? "Restoring this tab's IIS purpose context before protected case data is requested."
            : currentDraftApplied
              ? persistenceAvailable
                ? "Purpose is active and saved for this tab session."
                : "Purpose is active in this view only; session storage is unavailable."
              : value.length >= 8
                ? persistenceAvailable
                  ? "Your draft is saved, but the previously applied purpose remains active until you apply these changes."
                  : "Your draft is not persisted; the previously applied in-memory purpose remains active until changed."
                : persistenceAvailable
                  ? "Drafts are saved as you type. Apply a purpose before protected case reads."
                  : "Session storage is unavailable. This draft is held only in page memory and may be lost on refresh."
          )}
        </span>
        <span id="iis-access-purpose-count" className="text-[10px] tabular-nums text-slate-400">{draft.length.toLocaleString()} / 2,000 characters</span>
      </div>
      <p className="mt-2 text-[10px] leading-4 text-slate-400">Editable drafts remain in this browser tab. Applied workspace purposes are shared across same-origin tabs and scoped to the authenticated user and workspace; case-specific purposes remain tab-local. This is not a server-side approval or authorization grant.</p>
    </section>
  );
}

export default function IISDomainShell({ workspaceId, children }: { workspaceId: number; children: ReactNode }) {
  const pathname = usePathname() || "";
  const {
    user,
    loading: authLoading,
    sessionRevalidating,
    sessionRevalidationRequired,
    sessionRevalidationError,
    retrySessionRevalidation,
  } = useAuth();
  const userId = Number.isSafeInteger(user?.id) && (user?.id ?? 0) > 0 ? user!.id : null;
  const isCaseWorkspacePath = /^\/workspace\/\d+\/institutional-investigation-v2\/cases\/[^/]+(?:\/|$)/.test(pathname);
  const scope = useMemo(() => resolveIISAccessPurposeScope(pathname, workspaceId), [pathname, workspaceId]);
  const validWorkspaceId = Number.isSafeInteger(workspaceId) && workspaceId > 0;
  const storageKey = userId && validWorkspaceId
    ? buildIISAccessPurposeStorageKey(userId, workspaceId, scope)
    : null;
  const stateKey = storageKey ?? `anonymous:${workspaceId}:${scope.kind}:${scope.id}`;
  const [snapshot, setSnapshot] = useState<PurposeSnapshot | null>(null);
  const [operationFeedbackState, setOperationFeedbackState] = useState<{
    workspaceId: number;
    feedback: IISOperationFeedback;
  } | null>(null);
  const operationFeedback =
    operationFeedbackState?.workspaceId === workspaceId
      ? operationFeedbackState.feedback
      : null;
  const dismissOperationFeedback = useCallback(() => {
    setOperationFeedbackState(null);
  }, []);
  const purposeHydrated = !authLoading && !sessionRevalidating && !sessionRevalidationRequired && snapshot?.key === stateKey;
  const accessPurpose = purposeHydrated ? snapshot?.applied ?? "" : "";
  const draftPurpose = purposeHydrated ? snapshot?.draft ?? "" : "";
  const persistenceAvailable = purposeHydrated && Boolean(snapshot?.storageAvailable);

  useEffect(() => {
    if (authLoading) return;

    let cancelled = false;
    let frameId: number | null = null;
    const commitSnapshot = (next: PurposeSnapshot) => {
      frameId = window.requestAnimationFrame(() => {
        if (!cancelled) setSnapshot(next);
      });
    };

    if (!userId || !storageKey || !validWorkspaceId) {
      commitSnapshot({ key: stateKey, scope, draft: "", applied: "", storageAvailable: false });
    } else {
      try {
        const sessionStore = window.sessionStorage;
        const sharedStore = window.localStorage;
        const sessionPruned = pruneIISAccessPurposeRecordsForUser(sessionStore, userId);
        const sharedPruned = pruneIISAccessPurposeRecordsForUser(sharedStore, userId);

        // Always migrate an already-applied workspace purpose, even when the
        // current IIS route is a case page. The workspace and case records have
        // separate keys; only the validated workspace record is mirrored, and
        // the helper writes a draft-free copy to shared storage.
        const workspaceScope = { kind: "workspace" as const, id: "workspace" };
        const workspaceStorageKey = buildIISAccessPurposeStorageKey(
          userId,
          workspaceId,
          workspaceScope,
        );
        const workspaceRecord = readIISAccessPurposeRecordWithWorkspaceSharing(
          sessionStore,
          sharedStore,
          workspaceStorageKey,
          { userId, workspaceId, scope: workspaceScope },
        );

        // Preserve the current route's own scope. Case-specific purpose data
        // remains exclusively in this tab's session storage.
        const record = scope.kind === "workspace"
          ? workspaceRecord
          : readIISAccessPurposeRecordWithWorkspaceSharing(
              sessionStore,
              sessionStore,
              storageKey,
              { userId, workspaceId, scope },
            );
        commitSnapshot({
          key: stateKey,
          scope,
          draft: record?.draft ?? "",
          applied: record?.applied ?? "",
          storageAvailable: sessionPruned && (scope.kind === "workspace" ? sharedPruned : true),
        });
      } catch {
        commitSnapshot({ key: stateKey, scope, draft: "", applied: "", storageAvailable: false });
      }
    }

    return () => {
      cancelled = true;
      if (frameId !== null) window.cancelAnimationFrame(frameId);
    };
  }, [authLoading, userId, storageKey, stateKey, validWorkspaceId, workspaceId, scope]);

  useEffect(() => {
    function handleIISLogout() {
      setSnapshot({ key: `logged-out:${stateKey}`, scope, draft: "", applied: "", storageAvailable: false });
    }
    function handleSharedPurposeChange(event: StorageEvent) {
      if (scope.kind !== "workspace" || event.storageArea !== window.localStorage || event.key !== storageKey || !storageKey || !userId) return;
      if (event.newValue === null) {
        try { window.sessionStorage.removeItem(storageKey); } catch { /* session store is optional */ }
        setSnapshot({ key: stateKey, scope, draft: "", applied: "", storageAvailable: false });
        return;
      }
      const record = readIISAccessPurposeRecordWithWorkspaceSharing(
        window.sessionStorage,
        window.localStorage,
        storageKey,
        { userId, workspaceId, scope },
      );
      setSnapshot({
        key: stateKey,
        scope,
        draft: record?.draft ?? "",
        applied: record?.applied ?? "",
        storageAvailable: Boolean(record?.applied),
      });
    }
    window.addEventListener(IIS_ACCESS_PURPOSE_LOGOUT_EVENT, handleIISLogout);
    window.addEventListener("storage", handleSharedPurposeChange);
    return () => {
      window.removeEventListener(IIS_ACCESS_PURPOSE_LOGOUT_EVENT, handleIISLogout);
      window.removeEventListener("storage", handleSharedPurposeChange);
    };
  }, [stateKey, scope, storageKey, userId, workspaceId]);

  useEffect(() => {
    // A shared layout can survive navigation between workspaces. Never allow
    // operation feedback from one tenant to appear in another tenant's IIS shell.
    const workspaceResetFrame = window.requestAnimationFrame(() => {
      setOperationFeedbackState((current) =>
        current && current.workspaceId !== workspaceId ? null : current
      );
    });

    function handleOperationFeedback(event: Event) {
      const detail = (event as CustomEvent<IISOperationFeedback | null>).detail;

      if (detail === null) {
        setOperationFeedbackState(null);
        return;
      }

      if (
        !detail ||
        typeof detail.workspace_id !== "number" ||
        !Number.isSafeInteger(detail.workspace_id) ||
        !Number.isSafeInteger(workspaceId) ||
        detail.workspace_id !== workspaceId
      ) {
        return;
      }

      setOperationFeedbackState({
        workspaceId: detail.workspace_id,
        feedback: detail,
      });
    }
    window.addEventListener(IIS_OPERATION_FEEDBACK_EVENT, handleOperationFeedback);
    return () => {
      window.cancelAnimationFrame(workspaceResetFrame);
      window.removeEventListener(IIS_OPERATION_FEEDBACK_EVENT, handleOperationFeedback);
    };
  }, [workspaceId]);

  const setDraftPurpose = useCallback((value: string) => {
    if (!purposeHydrated || !snapshot || snapshot.key !== stateKey) return;
    const normalizedDraft = value.slice(0, 2_000);
    let storageAvailable = false;
    if (userId && storageKey) {
      try {
        const record = createIISAccessPurposeRecord(userId, workspaceId, scope, normalizedDraft, snapshot.applied);
        storageAvailable = writeIISAccessPurposeRecord(window.sessionStorage, storageKey, record);
      } catch {
        storageAvailable = false;
      }
    }
    setSnapshot({ ...snapshot, draft: normalizedDraft, storageAvailable });
  }, [purposeHydrated, snapshot, stateKey, userId, storageKey, workspaceId, scope]);

  const setAccessPurpose = useCallback((value: string): boolean => {
    if (!purposeHydrated || !snapshot || snapshot.key !== stateKey || !userId || !storageKey) return false;
    const applied = normalizeIISAccessPurposeHeaderValue(value);
    if (applied.length < 8 || applied.length > 2_000 || !isIISAccessPurposeHeaderByteSafe(applied)) return false;
    const normalizedDraft = String(value || "").trim().slice(0, 2_000);
    let storageAvailable = false;
    try {
      const record = createIISAccessPurposeRecord(userId, workspaceId, scope, normalizedDraft, applied);
      const saved = writeIISAccessPurposeRecordWithWorkspaceSharing(
        window.sessionStorage,
        scope.kind === "workspace" ? window.localStorage : window.sessionStorage,
        storageKey,
        record,
      );
      storageAvailable = saved.persisted;
    } catch {
      storageAvailable = false;
    }
    setSnapshot({ ...snapshot, draft: normalizedDraft, applied, storageAvailable });
    return storageAvailable;
  }, [purposeHydrated, snapshot, stateKey, userId, storageKey, workspaceId, scope]);

  const contextValue = useMemo(() => ({
    accessPurpose,
    draftPurpose,
    purposeHydrated,
    setDraftPurpose,
    setAccessPurpose,
  }), [accessPurpose, draftPurpose, purposeHydrated, setDraftPurpose, setAccessPurpose]);

  return (
    <IISAccessPurposeContext.Provider value={contextValue}>
      <IISOperationFeedbackBanner feedback={operationFeedback} onDismiss={dismissOperationFeedback} />
      <main className={isCaseWorkspacePath ? "mx-auto w-full max-w-[1680px] px-4 pb-8 pt-2 sm:px-6 xl:px-8" : "mx-auto w-full max-w-[1680px] px-4 pb-12 pt-6 sm:px-6 xl:px-8"}>
        <div className={isCaseWorkspacePath ? "mb-3" : "rounded-[24px] border border-slate-200 bg-white p-4 shadow-sm sm:p-6"}>
          {!isCaseWorkspacePath ? (
          <div className="flex flex-col gap-3 xl:flex-row xl:items-end xl:justify-between">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-lg border border-slate-300 bg-slate-50 px-2 py-1 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-700">IIS</span>
                <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">Workspace #{workspaceId}</span>
              </div>
              <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">Institutional Investigation Centre</h1>
              <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">Governed case intake, triage and investigation workspace. Case visibility remains bounded by Authorization and the IIS case-access policy.</p>
            </div>
          </div>
          ) : null}
          <AccessPurposeCapture
            key={stateKey}
            value={accessPurpose}
            draft={draftPurpose}
            hydrated={purposeHydrated}
            canApply={purposeHydrated && Boolean(userId) && validWorkspaceId}
            persistenceAvailable={persistenceAvailable}
            sharedWorkspaceScope={scope.kind === "workspace"}
            onDraftChange={setDraftPurpose}
            onApply={setAccessPurpose}
          />
        </div>
        <div className={isCaseWorkspacePath ? "mt-3 min-w-0" : "mt-5 min-w-0"}>
          {purposeHydrated ? children : (
            <section aria-live="polite" className="rounded-xl border border-blue-200 bg-blue-50 px-4 py-5 text-sm text-blue-900">
              {sessionRevalidationError ? (
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <p role="alert">The current sign-in could not be verified. Protected case data remains unavailable until verification succeeds.</p>
                  <button
                    type="button"
                    onClick={() => void retrySessionRevalidation()}
                    disabled={sessionRevalidating}
                    className="inline-flex min-h-9 shrink-0 items-center justify-center rounded-lg border border-blue-300 bg-white px-3 py-2 text-xs font-semibold text-blue-900 hover:bg-blue-100 disabled:cursor-wait disabled:opacity-60"
                  >
                    {sessionRevalidating ? "Verifying…" : "Retry session verification"}
                  </button>
                </div>
              ) : sessionRevalidating ? (
                "Verifying the changed authenticated session. Protected case data remains unavailable until verification completes."
              ) : sessionRevalidationRequired ? (
                "A sign-in change was detected in another tab. Waiting to verify the current authenticated session before loading protected case data."
              ) : (
                "Restoring this session&apos;s IIS access-purpose context. Protected case data will not be requested until restoration completes."
              )}
            </section>
          )}
        </div>
      </main>
    </IISAccessPurposeContext.Provider>
  );
}
