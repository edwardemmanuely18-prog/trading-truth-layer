import WorkspaceAccessNotice from "./WorkspaceAccessNotice";
import WorkspacePageStateBanner from "./WorkspacePageStateBanner";
import {
  getUserFacingWorkspaceError,
  resolveWorkspaceAccessError,
} from "../lib/workspace-access-messaging";

type Props = {
  error: unknown;
  areaLabel: string;
  fallbackMessage?: string;
  onRetry?: () => void;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function errorRecords(error: unknown): Record<string, unknown>[] {
  if (!isRecord(error)) return [];
  const payload = isRecord(error.payload) ? error.payload : {};
  const detail = isRecord(payload.detail) ? payload.detail : {};
  return [error, payload, detail];
}

function isPlanUnavailable(error: unknown): boolean {
  const records = errorRecords(error);
  return records.some((record) =>
    String(record.code ?? "").toLowerCase() === "page_locked" || record.upgrade_required === true
  );
}

function isNetworkOrServiceFailure(error: unknown): boolean {
  const records = errorRecords(error);
  for (const record of records) {
    const statusValue = record.status ?? record.status_code ?? record.statusCode;
    const status = typeof statusValue === "number" ? statusValue : Number(statusValue);
    if (Number.isInteger(status) && status >= 500 && status <= 599) return true;

    const code = String(record.code ?? "").toLowerCase();
    if ([
      "service_unavailable",
      "upstream_service_error",
      "gateway_timeout",
      "bad_gateway",
      "internal_server_error",
    ].includes(code)) return true;
  }

  if (!isRecord(error)) return false;
  const name = typeof error.name === "string" ? error.name : "";
  const message = typeof error.message === "string" ? error.message : "";
  return name === "TypeError" && /failed to fetch|network request failed|fetch failed|load failed/i.test(message);
}

/**
 * Presents request failures consistently across legacy workspace pages.
 * This component is presentation-only: server-side access and commercial
 * enforcement, tenant isolation and RLS remain authoritative.
 */
export default function WorkspaceRequestFailureNotice({
  error,
  areaLabel,
  fallbackMessage,
  onRetry,
}: Props) {
  if (isPlanUnavailable(error)) {
    return (
      <WorkspacePageStateBanner
        state={{ state: "plan_unavailable" }}
        context={`${areaLabel} is not available under the current workspace plan.`}
      />
    );
  }

  const accessFailure = resolveWorkspaceAccessError(error);
  if (accessFailure) {
    return <WorkspaceAccessNotice failure={accessFailure} />;
  }

  const detail = getUserFacingWorkspaceError(
    error,
    fallbackMessage ?? `TTL could not retrieve ${areaLabel}. Refresh the page or contact your workspace administrator.`,
  );

  if (isNetworkOrServiceFailure(error)) {
    return (
      <WorkspacePageStateBanner
        state={{
          state: "service_unavailable",
          nextStep: onRetry ? "Retry the request." : "Refresh this page or contact your workspace administrator.",
          onRetry,
        }}
        context={detail}
      />
    );
  }

  return (
    <section role="alert" aria-live="assertive" className="rounded-2xl border border-slate-200 bg-white px-5 py-4 text-slate-900 shadow-sm">
      <h2 className="text-sm font-semibold">Request could not be completed</h2>
      <p className="mt-2 text-sm leading-6 text-slate-700">{detail}</p>
      <div className="mt-3 flex flex-wrap items-center gap-3 text-xs leading-5 text-slate-600">
        <p>Next step: Review the request and refresh the page. Contact your workspace administrator if the issue continues.</p>
        {onRetry ? (
          <button type="button" onClick={onRetry} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100">
            Retry request
          </button>
        ) : null}
      </div>
    </section>
  );
}
