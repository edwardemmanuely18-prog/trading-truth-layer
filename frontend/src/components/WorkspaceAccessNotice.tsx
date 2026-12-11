import {
  getWorkspaceAccessErrorMessage,
  workspaceAccessLevelLabel,
  type WorkspaceAccessError,
} from "../lib/workspace-access-messaging";

export default function WorkspaceAccessNotice({
  failure,
  title,
  compact = false,
}: {
  failure: WorkspaceAccessError;
  title?: string;
  compact?: boolean;
}) {
  const message = getWorkspaceAccessErrorMessage(failure);
  const spacing = compact ? "px-4 py-3" : "px-5 py-4";

  return (
    <section
      role="alert"
      aria-live="assertive"
      className={`rounded-2xl border border-rose-200 bg-rose-50 ${spacing} text-rose-950 shadow-sm`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full border border-rose-200 bg-white px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-rose-800">
          {failure.kind === "iis_case_access" ? "Case governance" : "Access restricted"}
        </span>
        <h2 className="text-sm font-semibold">{title ?? message.title}</h2>
      </div>

      {failure.kind === "domain_access" ? (
        <>
          <p className="mt-2 text-sm leading-6 text-rose-900">{message.description}</p>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-rose-200 bg-white/80 px-3 py-2.5">
              <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-rose-700">Required access</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{workspaceAccessLevelLabel(failure.requiredLevel)}</div>
            </div>
            <div className="rounded-xl border border-rose-200 bg-white/80 px-3 py-2.5">
              <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-rose-700">Your current access</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{workspaceAccessLevelLabel(failure.actualLevel)}</div>
            </div>
          </div>
        </>
      ) : (
        <p className="mt-2 text-sm leading-6 text-rose-900">{message.description}</p>
      )}

      {failure.kind === "iis_case_access" && failure.requiredActor ? (
        <p className="mt-2 text-xs leading-5 text-rose-900"><span className="font-semibold">Who can complete this:</span> {failure.requiredActor}</p>
      ) : null}
      {failure.kind === "iis_case_access" && failure.changesApplied === false ? (
        <p className="mt-2 text-xs font-semibold text-rose-900">No operation changes were applied.</p>
      ) : null}

      {failure.kind === "iis_case_access" && failure.auditRecorded === true ? (
        <p className="mt-1 text-xs text-rose-900">The restriction was recorded in the case audit trail.</p>
      ) : null}

      {failure.kind === "domain_access" ? (
        <p className="mt-2 text-xs leading-5 text-rose-900">Changing workspace context does not change your permissions.</p>
      ) : null}
      <p className="mt-3 text-xs leading-5 text-rose-900">Next step: {message.nextStep}</p>
    </section>
  );
}
