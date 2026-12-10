"use client";

import { isApiError, type IISOperationFeedback } from "@/lib/api";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { FocusEvent, ReactNode } from "react";
import IISActionButton from "./IISActionButton";

export type IISFailureKind = "access_denied" | "authentication" | "not_found" | "error";

export function classifyIISFailure(error: unknown): IISFailureKind {
  if (isApiError(error)) {
    if (error.status === 401) return "authentication";
    if (error.status === 403) return "access_denied";
    if (error.status === 404) return "not_found";
  }
  return "error";
}

export function getIISFailureMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message;
  return "The IIS request could not be completed. Please retry.";
}

export function IISLoadingState({ label = "Loading institutional investigation data" }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex items-center gap-3">
        <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-slate-800" aria-hidden="true" />
        <span className="text-sm font-medium text-slate-700">{label}…</span>
      </div>
      <div className="mt-5 grid gap-3 sm:grid-cols-3">
        <div className="h-16 animate-pulse rounded-xl bg-slate-100" />
        <div className="h-16 animate-pulse rounded-xl bg-slate-100" />
        <div className="h-16 animate-pulse rounded-xl bg-slate-100" />
      </div>
      <div className="mt-3 h-24 animate-pulse rounded-xl bg-slate-100" />
    </div>
  );
}

function getStructuredIISDenial(error: unknown): {
  message?: string;
  requiredActor?: string;
  nextStep?: string;
  reasonCode?: string;
  auditRecorded?: boolean;
} | null {
  if (!isApiError(error)) return null;
  const payload = error.payload;
  if (!payload) return null;
  const code = String(payload.code || "").toLowerCase();
  const reasonCode = String(payload.reason_code || "").toUpperCase();
  const structured = Boolean(
    payload.required_actor || payload.next_step || reasonCode ||
    ["missing_workspace_capability", "missing_investigation_capability", "workspace_domain_access_denied", "workspace_resource_domain_access_denied"].includes(code)
  );
  if (!structured) return null;

  let requiredActor = payload.required_actor;
  let nextStep = payload.next_step;
  if (!requiredActor && code === "missing_workspace_capability") requiredActor = "A workspace Authorization administrator";
  if (!nextStep && code === "missing_workspace_capability") nextStep = "Ask the workspace Authorization administrator to review your current role and grant the required capability if appropriate. A case assignment does not replace a workspace capability.";
  if (!requiredActor && code === "missing_investigation_capability") requiredActor = "A workspace Authorization administrator";
  if (!nextStep && code === "missing_investigation_capability") nextStep = "Ask the workspace Authorization administrator to review the capability grant for this exact investigation. IIS case assignment and Authorization V2 are separate controls.";
  if (!requiredActor && ["workspace_domain_access_denied", "workspace_resource_domain_access_denied"].includes(code)) requiredActor = "A workspace Authorization administrator";
  if (!nextStep && ["workspace_domain_access_denied", "workspace_resource_domain_access_denied"].includes(code)) {
    nextStep = `The operation requires ${payload.required_level || "a higher"} domain access; the current level is ${payload.actual_level || "not granted"}. Ask the workspace Authorization administrator to review the applicable domain/resource grant.`;
  }

  const denialMessage = typeof payload.message === "string" && payload.message.trim()
    ? payload.message
    : ["workspace_domain_access_denied", "workspace_resource_domain_access_denied"].includes(code)
      ? `This operation requires ${payload.required_level || "a higher"} level of ${payload.domain || "workspace"} access. Your current access level is ${payload.actual_level || "not granted"}.`
      : code === "missing_workspace_capability"
        ? "Your current workspace Authorization grants do not include the capability required for this operation."
        : code === "missing_investigation_capability"
          ? "Your current Authorization grants do not include the capability required for this investigation operation."
          : error.message;

  return {
    message: denialMessage,
    requiredActor,
    nextStep,
    reasonCode: reasonCode || undefined,
    auditRecorded: payload.audit_recorded,
  };
}

export function IISAccessDeniedState({
  title = "Access not granted",
  description = "Your current workspace capability or IIS case-level access does not permit this operation.",
  error,
}: {
  title?: string;
  description?: string;
  error?: unknown;
}) {
  const denial = getStructuredIISDenial(error);
  return (
    <section role="alert" className="rounded-2xl border border-amber-200 bg-amber-50 p-6">
      <div className="flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-amber-100 text-lg font-bold text-amber-800" aria-hidden="true">!</span>
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-amber-950">{title}</h2>
          <p className="mt-1 max-w-3xl text-sm leading-6 text-amber-900">{denial?.message || description}</p>
          {denial?.reasonCode ? <p className="mt-2 text-[10px] font-semibold uppercase tracking-wide text-amber-800">Policy reason: {denial.reasonCode.replaceAll("_", " ").toLowerCase()}</p> : null}
          {denial?.requiredActor ? <p className="mt-3 text-sm leading-6 text-amber-950"><strong>Who can complete this:</strong> {denial.requiredActor}.</p> : null}
          {denial?.nextStep ? <p className="mt-2 text-sm leading-6 text-amber-950"><strong>What to do next:</strong> {denial.nextStep}</p> : null}
          {denial?.auditRecorded === true ? <p className="mt-2 text-[10px] text-amber-800">This denied access decision was recorded in the IIS access-decision audit trail. No operation change was applied.</p> : null}
          {!denial ? <p className="mt-3 text-xs leading-5 text-amber-800">Access is evaluated by Authorization and the IIS case-access policy. Ask an authorized workspace administrator to review your capability, case assignment, clearance and any conflict or recusal restrictions. Do not try another workspace or broaden the access purpose to bypass this decision.</p> : null}
        </div>
      </div>
    </section>
  );
}

const IIS_SUCCESS_AUTO_DISMISS_MS = 8_000;

type IISNotificationPosition = {
  edge: "top" | "bottom";
  offset: number;
};

export function IISOperationFeedbackBanner({
  feedback,
  onDismiss,
}: {
  feedback: IISOperationFeedback | null;
  onDismiss: () => void;
}) {
  const titleId = useId();
  const messageId = useId();
  const autoDismissTimerRef = useRef<number | null>(null);
  const pointerInsideRef = useRef(false);
  const focusInsideRef = useRef(false);
  const [position, setPosition] = useState<IISNotificationPosition | null>(null);

  const success = feedback?.outcome === "success";
  const generic403 = !success && feedback?.status === 403 && !feedback.required_actor && !feedback.next_step;
  const role = feedback?.required_actor || (generic403 ? "The appropriate IIS Case Manager or workspace Authorization administrator, depending on the denied control" : "");
  const next = feedback?.next_step || (generic403
    ? "Ask the Case Manager or Authorization administrator to review the operation's case assignment, role, clearance, scope and capability requirements. Do not switch workspaces or change the access purpose to bypass the denial."
    : "Review the response above and the affected IIS register. For a state conflict, refresh the register before retrying.");

  const clearAutoDismissTimer = useCallback(() => {
    if (autoDismissTimerRef.current !== null) {
      window.clearTimeout(autoDismissTimerRef.current);
      autoDismissTimerRef.current = null;
    }
  }, []);

  const scheduleAutoDismiss = useCallback(() => {
    clearAutoDismissTimer();
    if (!feedback || feedback.outcome !== "success" || pointerInsideRef.current || focusInsideRef.current) return;

    autoDismissTimerRef.current = window.setTimeout(() => {
      autoDismissTimerRef.current = null;
      onDismiss();
    }, IIS_SUCCESS_AUTO_DISMISS_MS);
  }, [clearAutoDismissTimer, feedback, onDismiss]);

  useEffect(() => {
    clearAutoDismissTimer();
    if (!feedback) {
      pointerInsideRef.current = false;
      focusInsideRef.current = false;
      return clearAutoDismissTimer;
    }
    scheduleAutoDismiss();
    return clearAutoDismissTimer;
  }, [clearAutoDismissTimer, feedback, scheduleAutoDismiss]);

  useEffect(() => {
    if (!feedback) return;

    // The Navbar is not sticky. On desktop, keep the viewport-pinned notice
    // below it while it is visible; after scrolling past it, return to the top.
    // On narrow screens, use the viewport bottom so the navigation is not covered.
    const navbar = document.querySelector<HTMLElement>("[data-ttl-iis-navbar='true']");
    let frameId: number | null = null;

    const schedulePositionUpdate = () => {
      if (frameId !== null) window.cancelAnimationFrame(frameId);
      frameId = window.requestAnimationFrame(() => {
        frameId = null;
        if (window.matchMedia("(max-width: 639px)").matches) {
          setPosition((current) => current?.edge === "bottom" && current.offset === 12
            ? current
            : { edge: "bottom", offset: 12 });
          return;
        }

        const navbarBottom = navbar?.getBoundingClientRect().bottom ?? 0;
        const topOffset = Math.ceil(Math.max(12, navbarBottom + 12));
        setPosition((current) => current?.edge === "top" && current.offset === topOffset
          ? current
          : { edge: "top", offset: topOffset });
      });
    };

    schedulePositionUpdate();
    window.addEventListener("scroll", schedulePositionUpdate, { passive: true });
    window.addEventListener("resize", schedulePositionUpdate);

    const observer = navbar && typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(schedulePositionUpdate)
      : null;
    if (observer && navbar) observer.observe(navbar);

    return () => {
      if (frameId !== null) window.cancelAnimationFrame(frameId);
      window.removeEventListener("scroll", schedulePositionUpdate);
      window.removeEventListener("resize", schedulePositionUpdate);
      observer?.disconnect();
    };
  }, [feedback]);

  const handleMouseEnter = () => {
    pointerInsideRef.current = true;
    clearAutoDismissTimer();
  };

  const handleMouseLeave = () => {
    pointerInsideRef.current = false;
    if (!focusInsideRef.current) scheduleAutoDismiss();
  };

  const handleFocusCapture = () => {
    focusInsideRef.current = true;
    clearAutoDismissTimer();
  };

  const handleBlurCapture = (event: FocusEvent<HTMLDivElement>) => {
    const nextTarget = event.relatedTarget;
    if (nextTarget instanceof Node && event.currentTarget.contains(nextTarget)) return;
    focusInsideRef.current = false;
    if (!pointerInsideRef.current) scheduleAutoDismiss();
  };

  if (!feedback || !position) return null;

  return (
    <div
      className="pointer-events-none fixed z-[300] mx-auto w-auto"
      style={{
        top: position.edge === "top" ? `calc(env(safe-area-inset-top, 0px) + ${position.offset}px)` : undefined,
        bottom: position.edge === "bottom" ? "calc(env(safe-area-inset-bottom, 0px) + 0.75rem)" : undefined,
        left: "calc(env(safe-area-inset-left, 0px) + 0.75rem)",
        right: "calc(env(safe-area-inset-right, 0px) + 0.75rem)",
        maxWidth: "80rem",
        maxHeight: "min(70dvh, 36rem)",
        overflowY: "auto",
        overscrollBehavior: "contain",
      }}
    >
      <section
        role={success ? "status" : "alert"}
        aria-live={success ? "polite" : "assertive"}
        aria-atomic="true"
        aria-labelledby={titleId}
        aria-describedby={messageId}
        onMouseEnter={handleMouseEnter}
        onMouseLeave={handleMouseLeave}
        onFocusCapture={handleFocusCapture}
        onBlurCapture={handleBlurCapture}
        className={`pointer-events-auto rounded-xl border px-4 py-3 shadow-xl ${success ? "border-emerald-200 bg-emerald-50 text-emerald-950" : "border-rose-200 bg-rose-50 text-rose-950"}`}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`text-[10px] font-bold uppercase tracking-[0.16em] ${success ? "text-emerald-800" : "text-rose-800"}`}>
                {success ? "IIS operation completed" : feedback.status === 403 ? "IIS operation blocked" : "IIS operation failed"}
              </span>
              {feedback.audit_recorded === true ? <span className="rounded-full bg-white/80 px-2 py-0.5 text-[9px] font-semibold">Denial audited</span> : null}
              {feedback.reason_code ? <span className="rounded-full bg-white/80 px-2 py-0.5 text-[9px] font-semibold">Policy: {feedback.reason_code.replaceAll("_", " ")}</span> : null}
            </div>
            <h2 id={titleId} className="mt-1 text-sm font-semibold">{feedback.title}</h2>
            <p id={messageId} className="mt-1 break-words text-xs leading-5">{feedback.message}</p>
            {!success && role ? <p className="mt-2 text-xs leading-5"><strong>Who can complete this:</strong> {role}.</p> : null}
            {!success ? <p className="mt-1 text-xs leading-5"><strong>What to do next:</strong> {next}</p> : null}
            {!success && feedback.changes_applied === false ? <p className="mt-1 text-[10px] font-medium">No operation changes were applied.</p> : null}
          </div>
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss IIS operation notification"
            title="Dismiss notification"
            className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-lg px-2 py-1 text-xs font-semibold underline underline-offset-2 hover:bg-white/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-700 focus-visible:ring-offset-2"
          >
            Dismiss
          </button>
        </div>
      </section>
    </div>
  );
}

export function IISAuthenticationState() {
  return (
    <section role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 p-6">
      <h2 className="text-base font-semibold text-rose-950">Your session is not authenticated</h2>
      <p className="mt-1 text-sm leading-6 text-rose-900">Sign in again to continue. No investigation data has been displayed by this screen.</p>
    </section>
  );
}

export function IISErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void | Promise<void>;
}) {
  const [retrying, setRetrying] = useState(false);
  async function retry() {
    if (!onRetry || retrying) return;
    setRetrying(true);
    try { await onRetry(); } catch { /* The calling view owns and renders its request error state. */ } finally { setRetrying(false); }
  }
  return (
    <section role="alert" className="rounded-2xl border border-rose-200 bg-white p-6 shadow-sm">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-slate-950">Unable to load this IIS view</h2>
          <p className="mt-1 max-w-3xl text-sm leading-6 text-slate-600">{message}</p>
        </div>
        {onRetry ? (
          <IISActionButton type="button" pending={retrying} pendingLabel="Retrying…" onClick={() => void retry()} className="inline-flex min-h-10 items-center justify-center rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50">
            Retry
          </IISActionButton>
        ) : null}
      </div>
    </section>
  );
}

export function IISNotFoundState({ title = "Record not found" }: { title?: string }) {
  return (
    <section role="status" className="rounded-2xl border border-slate-200 bg-white p-6">
      <h2 className="text-base font-semibold text-slate-950">{title}</h2>
      <p className="mt-1 text-sm leading-6 text-slate-600">The record may have been removed, may belong to a different workspace, or may not be visible under your current case assignment and access purpose.</p>
    </section>
  );
}

export function IISEmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center">
      <div className="mx-auto grid h-11 w-11 place-items-center rounded-2xl bg-slate-100 text-lg font-bold text-slate-500" aria-hidden="true">—</div>
      <h2 className="mt-3 text-base font-semibold text-slate-950">{title}</h2>
      <p className="mx-auto mt-1 max-w-2xl text-sm leading-6 text-slate-600">{description}</p>
      {action ? <div className="mt-4 flex justify-center">{action}</div> : null}
    </section>
  );
}

export function IISAccessPurposeRequiredState() {
  return (
    <section className="rounded-2xl border border-blue-200 bg-blue-50 p-5">
      <h2 className="text-sm font-semibold text-blue-950">Case-access purpose required</h2>
      <p className="mt-1 text-sm leading-6 text-blue-900">Enter and apply a specific, auditable reason in the IIS access-purpose panel above. The case portfolio and case details will not be requested until a purpose of at least eight characters is supplied.</p>
    </section>
  );
}
