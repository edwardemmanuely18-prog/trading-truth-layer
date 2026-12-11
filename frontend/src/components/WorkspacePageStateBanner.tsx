"use client";

import type { ReactNode } from "react";

type MetricValue = string | number | null | undefined;

type AuthorizationRestrictedState = {
  state: "authorization_restricted";
};

type PlanUnavailableState = {
  state: "plan_unavailable";
  currentPlan?: string | null;
  requiredPlan?: string | null;
};

type UsageLimitReachedState = {
  state: "usage_limit_reached";
  used?: MetricValue;
  reserved?: MetricValue;
  limit?: MetricValue;
  remaining?: MetricValue;
  unitLabel?: string | null;
  windowStart?: string | null;
  windowEnd?: string | null;
};

type ServiceUnavailableState = {
  state: "service_unavailable";
  onRetry?: () => void;
  nextStep?: string;
};

export type WorkspacePageState =
  | AuthorizationRestrictedState
  | PlanUnavailableState
  | UsageLimitReachedState
  | ServiceUnavailableState;

type Props = {
  state: WorkspacePageState;
  context?: string;
};

type Tone = {
  container: string;
  heading: string;
  body: string;
  detail: string;
  action: string;
  button: string;
};

const TONES: Record<WorkspacePageState["state"], Tone> = {
  authorization_restricted: {
    container: "border-rose-200 bg-rose-50 text-rose-950",
    heading: "text-rose-950",
    body: "text-rose-900",
    detail: "border-rose-200 bg-white/80 text-rose-950",
    action: "text-rose-900",
    button: "border-rose-300 bg-white text-rose-900 hover:bg-rose-100 focus-visible:outline-rose-600",
  },
  plan_unavailable: {
    container: "border-amber-200 bg-amber-50 text-amber-950",
    heading: "text-amber-950",
    body: "text-amber-900",
    detail: "border-amber-200 bg-white/80 text-amber-950",
    action: "text-amber-900",
    button: "border-amber-300 bg-white text-amber-950 hover:bg-amber-100 focus-visible:outline-amber-700",
  },
  usage_limit_reached: {
    container: "border-amber-200 bg-amber-50 text-amber-950",
    heading: "text-amber-950",
    body: "text-amber-900",
    detail: "border-amber-200 bg-white/80 text-amber-950",
    action: "text-amber-900",
    button: "border-amber-300 bg-white text-amber-950 hover:bg-amber-100 focus-visible:outline-amber-700",
  },
  service_unavailable: {
    container: "border-slate-200 bg-slate-50 text-slate-950",
    heading: "text-slate-950",
    body: "text-slate-700",
    detail: "border-slate-200 bg-white/80 text-slate-900",
    action: "text-slate-700",
    button: "border-slate-300 bg-white text-slate-900 hover:bg-slate-100 focus-visible:outline-slate-600",
  },
};

function cleanText(value: string | null | undefined): string | null {
  if (typeof value !== "string") return null;
  const normalized = value.trim();
  return normalized.length > 0 ? normalized : null;
}

function cleanMetric(value: MetricValue): string | null {
  if (value === null || value === undefined) return null;
  const normalized = String(value).trim();
  if (!normalized || !Number.isFinite(Number(normalized))) return null;
  return normalized;
}

function MetricDetail({ label, value, unitLabel, detailClassName }: {
  label: string;
  value: string;
  unitLabel: string | null;
  detailClassName: string;
}) {
  return (
    <div className={`rounded-xl border px-3 py-2.5 ${detailClassName}`}>
      <dt className="text-[10px] font-bold uppercase tracking-[0.12em] opacity-70">{label}</dt>
      <dd className="mt-1 text-sm font-semibold tabular-nums">
        {value}{unitLabel ? ` ${unitLabel}` : ""}
      </dd>
    </div>
  );
}

function DetailGrid({ children }: { children: ReactNode }) {
  return <dl className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{children}</dl>;
}

export default function WorkspacePageStateBanner({ state, context }: Props) {
  const tone = TONES[state.state];
  const contextualDetail = cleanText(context);
  const isServiceFailure = state.state === "service_unavailable";

  let title = "";
  let content: ReactNode = null;
  let nextStep = "";

  switch (state.state) {
    case "authorization_restricted":
      title = "Access restricted";
      content = (
        <>
          <p className={`mt-2 text-sm leading-6 ${tone.body}`}>
            You do not have permission to access this operation.
          </p>
          <p className={`mt-2 text-sm leading-6 ${tone.body}`}>
            Your assigned workspace permissions do not include the required authority.
          </p>
        </>
      );
      nextStep = "Contact your workspace administrator.";
      break;

    case "plan_unavailable": {
      title = "Plan unavailable";
      const currentPlan = cleanText(state.currentPlan);
      const requiredPlan = cleanText(state.requiredPlan);
      content = (
        <>
          <p className={`mt-2 text-sm leading-6 ${tone.body}`}>
            This functionality is not included in your current workspace plan.
          </p>
          {(currentPlan || requiredPlan) ? (
            <DetailGrid>
              {currentPlan ? <MetricDetail label="Current plan" value={currentPlan} unitLabel={null} detailClassName={tone.detail} /> : null}
              {requiredPlan ? <MetricDetail label="Required plan" value={requiredPlan} unitLabel={null} detailClassName={tone.detail} /> : null}
            </DetailGrid>
          ) : null}
        </>
      );
      nextStep = "Contact your workspace billing administrator.";
      break;
    }

    case "usage_limit_reached": {
      title = "Limit reached";
      const used = cleanMetric(state.used);
      const reserved = cleanMetric(state.reserved);
      const limit = cleanMetric(state.limit);
      const remaining = cleanMetric(state.remaining);
      const unitLabel = cleanText(state.unitLabel);
      const windowStart = cleanText(state.windowStart);
      const windowEnd = cleanText(state.windowEnd);
      const hasPeriod = Boolean(windowStart && windowEnd);
      content = (
        <>
          <p className={`mt-2 text-sm leading-6 ${tone.body}`}>
            Your workspace has reached its available usage capacity.
          </p>
          {(used !== null || reserved !== null || limit !== null || remaining !== null || hasPeriod) ? (
            <DetailGrid>
              {used !== null ? <MetricDetail label="Used" value={used} unitLabel={unitLabel} detailClassName={tone.detail} /> : null}
              {reserved !== null ? <MetricDetail label="Reserved" value={reserved} unitLabel={unitLabel} detailClassName={tone.detail} /> : null}
              {limit !== null ? <MetricDetail label="Applicable limit" value={limit} unitLabel={unitLabel} detailClassName={tone.detail} /> : null}
              {remaining !== null ? <MetricDetail label="Remaining" value={remaining} unitLabel={unitLabel} detailClassName={tone.detail} /> : null}
              {hasPeriod ? (
                <div className={`rounded-xl border px-3 py-2.5 sm:col-span-2 lg:col-span-4 ${tone.detail}`}>
                  <dt className="text-[10px] font-bold uppercase tracking-[0.12em] opacity-70">Usage window</dt>
                  <dd className="mt-1 text-sm font-semibold tabular-nums">
                    {windowStart} – {windowEnd}
                  </dd>
                </div>
              ) : null}
            </DetailGrid>
          ) : null}
        </>
      );
      nextStep = "Review workspace usage or eligible capacity options.";
      break;
    }

    case "service_unavailable":
      title = "Service unavailable";
      content = (
        <>
          <p className={`mt-2 text-sm font-medium leading-6 ${tone.body}`}>
            This service is temporarily unavailable.
          </p>
          <p className={`mt-1 text-sm leading-6 ${tone.body}`}>
            TTL could not retrieve the requested information because of a network or service problem.
          </p>
        </>
      );
      nextStep = cleanText(state.nextStep) ?? "Retry the request.";
      break;
  }

  return (
    <section
      role={isServiceFailure ? "status" : "alert"}
      aria-live={isServiceFailure ? "polite" : "assertive"}
      data-workspace-page-state={state.state}
      className={`rounded-2xl border px-5 py-4 shadow-sm ${tone.container}`}
    >
      <h2 className={`text-sm font-semibold ${tone.heading}`}>{title}</h2>
      {content}
      {contextualDetail ? (
        <p className={`mt-3 text-sm leading-6 ${tone.body}`}>
          <span className="font-semibold">Additional context:</span> {contextualDetail}
        </p>
      ) : null}
      <div className={`mt-3 flex flex-wrap items-center gap-3 text-sm ${tone.action}`}>
        <p><span className="font-semibold">Next step:</span> {nextStep}</p>
        {state.state === "service_unavailable" && state.onRetry ? (
          <button
            type="button"
            onClick={state.onRetry}
            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 ${tone.button}`}
          >
            Retry request
          </button>
        ) : null}
      </div>
    </section>
  );
}
