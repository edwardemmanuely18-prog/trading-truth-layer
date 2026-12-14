"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import Navbar from "@/components/Navbar";
import { useAuth } from "@/components/AuthProvider";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "@/lib/workspace-time";
import {
  buildIISAccessPurposeStorageKey,
  readIISAccessPurposeRecordWithWorkspaceSharing,
  pruneIISAccessPurposeRecordsForUser,
  type IISAccessPurposeScope,
  type IISSessionStorageLike,
} from "@/lib/iis-access-purpose-session";
import {
  getInvestigationActionOversight,
  type InvestigationActionOversightData,
  type InvestigationActionOversightResponse,
  type InvestigationModuleSummary,
} from "@/lib/investigation-action-oversight-api";
import { ArrowUpRight, RefreshCw, ShieldCheck } from "lucide-react";

const WORKSPACE_SCOPE: IISAccessPurposeScope = { kind: "workspace", id: "workspace" };

function humanize(value: string): string {
  return value
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .toLowerCase()
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function countLabel(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString()
    : "Not reported";
}

function dateLabel(value: string | null | undefined, timezone: string, locale: string, dateFormat: string): string {
  if (!value) return "Not reported";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not reported";
  return formatWorkspaceDateTime(date, timezone, {
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    second: "2-digit", hour12: false, timeZoneName: "short",
  }, locale, dateFormat);
}

function SectionHeading({ eyebrow, title, detail }: { eyebrow: string; title: string; detail: string }) {
  return (
    <div className="mb-3">
      <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">{eyebrow}</p>
      <h2 className="text-base font-semibold tracking-tight text-slate-950">{title}</h2>
      <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{detail}</p>
    </div>
  );
}

function DistributionCard({
  title,
  detail,
  counts,
  empty,
}: {
  title: string;
  detail: string;
  counts: Record<string, number>;
  empty: string;
}) {
  const entries = Object.entries(counts).sort((left, right) => right[1] - left[1]);
  const total = entries.reduce((sum, [, value]) => sum + value, 0);
  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <h3 className="text-sm font-semibold text-slate-950">{title}</h3>
      <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
      {entries.length ? (
        <dl className="mt-4 space-y-3">
          {entries.map(([status, value]) => {
            const width = total > 0 ? Math.max(3, (value / total) * 100) : 0;
            return (
              <div key={status} className="min-w-0">
                <div className="flex items-center justify-between gap-3 text-xs">
                  <dt className="min-w-0 break-words text-slate-600">{humanize(status)}</dt>
                  <dd className="shrink-0 font-semibold tabular-nums text-slate-900">{countLabel(value)}</dd>
                </div>
                <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100">
                  <div className="h-full rounded-full bg-blue-600" style={{ width: `${width}%` }} />
                </div>
              </div>
            );
          })}
        </dl>
      ) : (
        <p className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-xs leading-5 text-slate-500">{empty}</p>
      )}
    </article>
  );
}

type ModuleMetric = { key: string; label: string };
type ModuleDimension = { key: string; label: string };

function ModuleSummaryCard({
  title,
  detail,
  summary,
  metrics,
  dimensions,
  emptyMessage,
}: {
  title: string;
  detail: string;
  summary: InvestigationModuleSummary;
  metrics: ModuleMetric[];
  dimensions: ModuleDimension[];
  emptyMessage: string;
}) {
  const reportedMetrics = metrics.filter((metric) => typeof summary[metric.key as keyof InvestigationModuleSummary] === "number");
  const reportedDimensions = dimensions
    .map((dimension) => ({ ...dimension, counts: summary.dimensions[dimension.key] ?? {} }))
    .filter((dimension) => Object.keys(dimension.counts).length > 0);
  const hasReportedData = reportedMetrics.length > 0 || reportedDimensions.length > 0;

  return (
    <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-950">{title}</h3>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
        </div>
        <span className={`shrink-0 rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-wide ${summary.access_status === "available" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
          {summary.access_status === "available" ? "Available" : "Restricted"}
        </span>
      </div>
      {summary.access_status === "restricted" ? (
        <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-900">
          This specialist summary is not available under the current workspace capability or commercial access. The owning IIS page continues to enforce its own authorization.
        </p>
      ) : (
        <>
          {summary.authorized_case_count === 0 ? (
            <p className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-3 text-[10px] leading-4 text-slate-600">
              No case in the current authorized portfolio grants this module&apos;s specific case-level read action. Register counts are not inferred from general case access.
            </p>
          ) : null}
          {reportedMetrics.length ? (
            <dl className="mt-4 grid grid-cols-2 gap-2">
              {reportedMetrics.map((metric) => (
                <div key={metric.key} className="min-w-0 rounded-lg bg-slate-50 p-3">
                  <dt className="text-[8px] font-bold uppercase tracking-wide text-slate-400">{metric.label}</dt>
                  <dd className="mt-1 text-lg font-semibold tabular-nums text-slate-950">
                    {countLabel(summary[metric.key as keyof InvestigationModuleSummary] as number)}
                  </dd>
                </div>
              ))}
            </dl>
          ) : null}
          {reportedDimensions.length ? (
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {reportedDimensions.map((dimension) => {
                const entries = Object.entries(dimension.counts).sort((a, b) => b[1] - a[1]);
                const total = entries.reduce((sum, [, count]) => sum + count, 0);
                const totalOnly = entries.length === 1 && entries[0][0] === "TOTAL";
                return (
                  <div key={dimension.key} className="min-w-0 rounded-lg border border-slate-100 bg-slate-50/80 p-3">
                    <p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">{dimension.label}</p>
                    {totalOnly ? (
                      <p className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{countLabel(entries[0][1])}</p>
                    ) : (
                      <dl className="mt-2 space-y-2">
                        {entries.map(([status, count]) => (
                          <div key={status} className="min-w-0">
                            <div className="flex items-start justify-between gap-2 text-[10px]">
                              <dt className="min-w-0 break-words text-slate-600">{humanize(status)}</dt>
                              <dd className="shrink-0 font-semibold tabular-nums text-slate-900">{countLabel(count)}</dd>
                            </div>
                            <div className="mt-1 h-1 overflow-hidden rounded-full bg-slate-200">
                              <div className="h-full rounded-full bg-blue-600" style={{ width: `${total > 0 ? Math.max(3, (count / total) * 100) : 0}%` }} />
                            </div>
                          </div>
                        ))}
                      </dl>
                    )}
                  </div>
                );
              })}
            </div>
          ) : null}
          {!hasReportedData ? (
            <p className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-xs leading-5 text-slate-500">{emptyMessage}</p>
          ) : null}
        </>
      )}
    </article>
  );
}


function RestrictedRegisterNotice({ label }: { label: string }) {
  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-4 py-4" role="status">
      <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-amber-800">Restricted module</p>
      <p className="mt-1 text-xs leading-5 text-amber-950">
        {label} is not reported because the current principal does not hold the required IIS capability or commercial entitlement. This is not a zero-record result.
      </p>
    </div>
  );
}

function SummaryPanel({ data, timezone, locale, dateFormat }: { data: InvestigationActionOversightData; timezone: string; locale: string; dateFormat: string }) {
  return (
    <div className="mt-5 space-y-6" aria-live="polite">
      <section>
        <SectionHeading
          eyebrow="Authorized investigation portfolio"
          title="Investigation lifecycle and materiality"
          detail="Counts cover only cases returned by the current principal's active case assignments and successful purpose-bound access checks. They are not workspace-wide case totals."
        />
        <div className="grid items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
          <DistributionCard title="Investigation lifecycle" detail="Current lifecycle state of authorized cases." counts={data.investigations.status_counts} empty="No authorized investigations were returned for this purpose." />
          <DistributionCard title="Case materiality" detail="Source-reported preliminary materiality; no Dashboard reclassification." counts={data.investigations.materiality_counts} empty="No materiality determinations were returned." />
          <DistributionCard title="Investigation type" detail="Case types represented in the authorized case set." counts={data.investigations.case_type_counts} empty="No investigation type values were returned." />
        </div>
      </section>

      <section>
        <SectionHeading
          eyebrow="Investigation Centre module coverage"
          title="Specialist investigation summaries"
          detail="These summaries follow the Investigation Centre module boundaries. Case registers are filtered by the same case-scoped read action used by their owning module; intake and referral totals are workspace-level and require the intake-read capability. Restricted modules are not queried or treated as empty."
        />
        <div className="grid items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
          <ModuleSummaryCard
            title="Intake & Triage"
            detail="Workspace referrals, intake progression, subject resolution and preliminary materiality."
            summary={data.intake}
            metrics={[{ key: "referrals_total", label: "Referrals" }, { key: "intakes_total", label: "Intakes" }]}
            dimensions={[
              { key: "referral_status", label: "Referral status" },
              { key: "intake_status", label: "Intake status" },
              { key: "subject_resolution", label: "Subject resolution" },
              { key: "preliminary_materiality", label: "Preliminary materiality" },
            ]}
            emptyMessage="No referral or intake records were reported for this workspace."
          />
          <ModuleSummaryCard
            title="Authority & Scope"
            detail="Mandate status, approved scope versions, jurisdiction assessments and authority decisions."
            summary={data.authority_scope}
            metrics={[
              { key: "mandates_total", label: "Mandates" },
              { key: "scope_versions_total", label: "Scope versions" },
              { key: "jurisdiction_assessments_total", label: "Jurisdiction assessments" },
              { key: "authority_decisions_total", label: "Authority decisions" },
            ]}
            dimensions={[{ key: "mandate_status", label: "Mandate status" }, { key: "scope_status", label: "Scope status" }]}
            emptyMessage="No authority or scope records were reported in the authorized case set."
          />
          <ModuleSummaryCard
            title="Governance"
            detail="Case assignments, conflicts, investigative questions, hypotheses, workplans and criteria decisions."
            summary={data.governance}
            metrics={[
              { key: "assignments_total", label: "Assignments" },
              { key: "conflicts_total", label: "Conflicts" },
              { key: "questions_total", label: "Questions" },
              { key: "hypotheses_total", label: "Hypotheses" },
              { key: "workplans_total", label: "Workplans" },
            ]}
            dimensions={[
              { key: "assignment_lifecycle", label: "Assignment lifecycle" },
              { key: "conflict_status", label: "Conflict status" },
              { key: "question_status", label: "Question status" },
              { key: "hypothesis_state", label: "Hypothesis state" },
              { key: "workplan_status", label: "Workplan status" },
              { key: "criteria_revision_status", label: "Criteria revision" },
              { key: "criteria_review_decision", label: "Criteria review" },
              { key: "criteria_final_decision", label: "Criteria decision" },
            ]}
            emptyMessage="No governance records were reported in the authorized case set."
          />
          <ModuleSummaryCard
            title="Evidence & Preservation"
            detail="Evidence requirements, acquisition requests, linked evidence, preservation and derived-artifact coordination."
            summary={data.evidence_preservation}
            metrics={[
              { key: "evidence_links_total", label: "Evidence links" },
              { key: "preservation_records_total", label: "Preservation records" },
              { key: "derived_artifact_requests_total", label: "Derived-artifact requests" },
            ]}
            dimensions={[
              { key: "requirement_coordination", label: "Requirement coordination" },
              { key: "requirement_assessment", label: "Requirement assessment" },
              { key: "acquisition_status", label: "Acquisition status" },
            ]}
            emptyMessage="No evidence or preservation records were reported in the authorized case set."
          />
          <ModuleSummaryCard
            title="Temporal Reconstruction"
            detail="Temporal records and windows, reconstruction types, replay states and strategy lifecycle segments."
            summary={data.temporal_reconstruction}
            metrics={[
              { key: "authorized_case_count", label: "Cases with temporal read access" },
              { key: "strategy_lifecycle_segments_total", label: "Strategy lifecycle segments" },
            ]}
            dimensions={[
              { key: "record_type", label: "Temporal record type" },
              { key: "window_type", label: "Temporal window type" },
              { key: "reconstruction_type", label: "Reconstruction type" },
              { key: "historical_replay_status", label: "Historical replay status" },
            ]}
            emptyMessage="No temporal reconstruction records were reported in the authorized case set."
          />
          <ModuleSummaryCard
            title="Investigative Analysis"
            detail="Analysis workpapers, analytical reviews, discrepancies, hypothesis examinations and canonical outputs."
            summary={data.investigative_analysis}
            metrics={[
              { key: "authorized_case_count", label: "Cases with analysis read access" },
              { key: "discrepancies_total", label: "Discrepancies" },
              { key: "hypothesis_examinations_total", label: "Hypothesis examinations" },
              { key: "canonical_outputs_total", label: "Canonical outputs" },
            ]}
            dimensions={[{ key: "workpaper_status", label: "Workpaper status" }, { key: "review_decision", label: "Analysis review decision" }]}
            emptyMessage="No investigative analysis records were reported in the authorized case set."
          />
          <ModuleSummaryCard
            title="Reporting & Closure"
            detail="Current report versions, report reviews and approvals, distribution events, final snapshots and closure lifecycle."
            summary={data.reporting_closure}
            metrics={[
              { key: "authorized_case_count", label: "Cases with report read access" },
              { key: "recipient_grants_total", label: "Report recipient grants" },
            ]}
            dimensions={[
              { key: "report_workflow_status", label: "Report workflow" },
              { key: "report_review_decision", label: "Report review" },
              { key: "report_approval_decision", label: "Report approval" },
              { key: "distribution_event_type", label: "Distribution events" },
              { key: "final_snapshot_disposition", label: "Final snapshot disposition" },
              { key: "closure_lifecycle_event", label: "Closure lifecycle events" },
            ]}
            emptyMessage="No reporting or closure records were reported in the authorized case set."
          />
        </div>
      </section>

      <section>
        <SectionHeading
          eyebrow="Findings and conclusions"
          title="Investigative analysis oversight"
          detail="Only the latest immutable version of each finding and conclusion is counted. Individual findings, evidence relationships, reviews and workpapers remain in the Investigation Centre."
        />
        <div className="grid items-stretch gap-3 xl:grid-cols-2">
          <article className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div><p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Current register</p><h3 className="mt-1 text-sm font-semibold text-slate-950">Findings</h3></div>
              {data.findings.access_status === "available" ? <p className="text-2xl font-semibold tabular-nums text-slate-950">{data.findings.authorized_analysis_case_count > 0 ? countLabel(data.findings.current_total) : "Not reported"}</p> : null}
            </div>
            <div className="mt-4">
              {data.findings.access_status === "restricted" ? <RestrictedRegisterNotice label="Findings" /> : data.findings.authorized_analysis_case_count === 0 ? <p className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-900">Findings are not reported because no case in the current authorized portfolio grants the case-scoped investigative-analysis read action.</p> : <DistributionCard title="Finding workflow" detail="Latest finding version by workflow state." counts={data.findings.workflow_status_counts} empty="No current findings were returned in the analysis-authorized case set." />}
            </div>
          </article>
          <article className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div><p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Current register</p><h3 className="mt-1 text-sm font-semibold text-slate-950">Conclusions</h3></div>
              {data.conclusions.access_status === "available" ? <p className="text-2xl font-semibold tabular-nums text-slate-950">{data.conclusions.authorized_analysis_case_count > 0 ? countLabel(data.conclusions.current_total) : "Not reported"}</p> : null}
            </div>
            <div className="mt-4">
              {data.conclusions.access_status === "restricted" ? <RestrictedRegisterNotice label="Conclusions" /> : data.conclusions.authorized_analysis_case_count === 0 ? <p className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-900">Conclusions are not reported because no case in the current authorized portfolio grants the case-scoped investigative-analysis read action.</p> : <DistributionCard title="Conclusion workflow" detail="Latest conclusion version by workflow state." counts={data.conclusions.workflow_status_counts} empty="No current conclusions were returned in the analysis-authorized case set." />}
            </div>
          </article>
        </div>
      </section>

      <section>
        <SectionHeading
          eyebrow="Recommendations and corrective actions"
          title="Action governance and resolution progress"
          detail="Recommendation and action aggregates are limited to cases with formal authority and a lifecycle that permits those register reads. The Dashboard does not create, assign, approve or close actions."
        />
        <div className="grid items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
          <article className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Current register</p>
            <h3 className="mt-1 text-sm font-semibold text-slate-950">Recommendations</h3>
            {data.recommendations.access_status === "restricted" ? (
              <div className="mt-4"><RestrictedRegisterNotice label="Recommendations" /></div>
            ) : (
              <>
                <p className="mt-3 text-2xl font-semibold tabular-nums text-slate-950">{countLabel(data.recommendations.current_total)}</p>
                <div className="mt-4"><DistributionCard title="Recommendation status" detail="Current recommendation status." counts={data.recommendations.status_counts} empty="No recommendations are available in the authorized action scope." /></div>
              </>
            )}
          </article>
          <article className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Current register</p>
            <h3 className="mt-1 text-sm font-semibold text-slate-950">Corrective actions</h3>
            {data.actions.access_status === "restricted" ? (
              <div className="mt-4"><RestrictedRegisterNotice label="Corrective actions" /></div>
            ) : (
              <>
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Total</p><p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{countLabel(data.actions.current_total)}</p></div>
                  <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Outstanding</p><p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{countLabel(data.actions.outstanding)}</p></div>
                  <div className="col-span-2 rounded-lg bg-amber-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-amber-700">Reported overdue</p><p className="mt-1 text-xl font-semibold tabular-nums text-amber-950">{countLabel(data.actions.overdue)}</p><p className="mt-1 text-[9px] leading-4 text-amber-800">Counted only where the canonical action status is OVERDUE.</p></div>
                </div>
                <div className="mt-4"><DistributionCard title="Action status" detail="Current corrective-action lifecycle." counts={data.actions.status_counts} empty="No actions are available in the authorized action scope." /></div>
              </>
            )}
          </article>
          {data.actions.access_status === "restricted" ? (
            <RestrictedRegisterNotice label="Completion validation and issue resolution" />
          ) : (
            <div className="space-y-3">
              <DistributionCard title="Completion validation" detail="Source-reported completion evidence validation states." counts={data.actions.completion_validation_counts} empty="No completion validation states were returned." />
              <DistributionCard title="Issue resolution" detail="Source-reported issue-resolution assessment states." counts={data.actions.issue_resolution_counts} empty="No issue-resolution states were returned." />
            </div>
          )}
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <SectionHeading
          eyebrow="Source attribution"
          title="Investigation Centre source context"
          detail="This oversight view is derived from currently authorized case assignments and the latest current register versions. It does not reproduce case workpapers or record-level details."
        />
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Access scope</p><p className="mt-1 text-xs font-semibold text-slate-800">Principal-authorized case assignments</p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Verified cases</p><p className="mt-1 text-xs font-semibold tabular-nums text-slate-800">{countLabel(data.investigations.total_authorized)}</p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Action-eligible cases</p><p className="mt-1 text-xs font-semibold tabular-nums text-slate-800">{countLabel(data.actions.authorized_action_case_count)}</p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Source updated</p><p className="mt-1 text-xs font-semibold text-slate-800">{dateLabel(data.investigations.latest_case_activity_at, timezone, locale, dateFormat)}</p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Candidate retrieval cap</p><p className="mt-1 text-xs font-semibold tabular-nums text-slate-800">{countLabel(data.case_scope.candidate_limit)}</p></div>
          <div className="rounded-lg bg-slate-50 p-3"><p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Portfolio coverage</p><p className="mt-1 text-xs font-semibold text-slate-800">{data.case_scope.capped ? "Bounded sample" : "Returned case set"}</p></div>
        </div>
        {data.limitations.length ? <ul className="mt-4 list-disc space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 pl-8 text-[10px] leading-5 text-amber-900">{data.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul> : null}
      </section>

      <section className="rounded-xl border border-blue-100 bg-blue-50/60 p-5">
        <div className="flex items-start gap-3">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-blue-800" aria-hidden="true" />
          <div>
            <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-950">Interpretation and ownership boundary</h2>
            <p className="mt-2 text-[11px] leading-5 text-blue-950/80">Investigation Centre remains the authoritative owner of case access, findings, conclusions, recommendations, corrective actions and their governance. This Dashboard is read-only and reports only the cases authorized for the current principal and access purpose.</p>
            <p className="mt-2 text-[11px] leading-5 text-blue-950/80">Case assignment, clearance, subject and claim boundaries, conflict controls, purpose-bound access, capability checks and commercial entitlements continue to be enforced by the owning services. Dashboard counts are not workspace-wide totals where the principal has only a restricted case portfolio.</p>
          </div>
        </div>
      </section>

      <section>
        <SectionHeading eyebrow="Domain drill-down" title="Continue to Investigation Centre" detail="Open the owning domain for case registers, evidence workpapers, findings, conclusions, recommendations, action workflows and specialist governance decisions." />
        <Link href={`/workspace/${data.workspace_id}/institutional-investigation-v2`} className="group flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 text-sm font-semibold text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition hover:border-blue-300 hover:bg-blue-50/30">
          <span>Open Investigation Centre</span><ArrowUpRight className="h-4 w-4 text-slate-400 group-hover:text-blue-700" aria-hidden="true" />
        </Link>
      </section>
    </div>
  );
}

function AccessPurposePanel({
  hydrated,
  applied,
  workspaceId,
}: {
  hydrated: boolean;
  applied: string;
  workspaceId: number;
}) {
  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-5" aria-label="Investigation access purpose">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-4xl">
          <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">Required access context</p>
          <h2 className="mt-1 text-sm font-semibold text-slate-950">Access purpose / need-to-know justification</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">This page reuses the workspace purpose already applied in the Investigation Centre. It is displayed for context only; this Dashboard cannot edit or apply an access purpose.</p>
        </div>
        <span className={`rounded-md px-2.5 py-1.5 text-[9px] font-bold uppercase tracking-wide ${!hydrated ? "bg-blue-50 text-blue-700" : applied ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-800"}`}>
          {!hydrated ? "Restoring purpose" : applied ? "Purpose active" : "Purpose not applied"}
        </span>
      </div>
      {applied ? (
        <div className="mt-3 rounded-lg border border-emerald-100 bg-emerald-50/60 px-3 py-3">
          <p className="text-[8px] font-bold uppercase tracking-wide text-emerald-800">Current purpose from Investigation Centre</p>
          <p className="mt-1 text-xs leading-5 text-emerald-950">{applied}</p>
        </div>
      ) : hydrated ? (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-3">
          <p className="text-xs leading-5 text-amber-950">No applied workspace purpose was found in the current IIS session. Open the Investigation Centre to review and apply the purpose there; return here after it has been applied.</p>
          <Link href={`/workspace/${workspaceId}/institutional-investigation-v2`} className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-blue-800 hover:text-blue-950">
            Open Investigation Centre <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
          </Link>
        </div>
      ) : (
        <p className="mt-3 text-xs text-slate-500">Restoring the currently applied Investigation Centre purpose from the authenticated workspace session.</p>
      )}
    </section>
  );
}

export default function InvestigationActionOversightClient({ workspaceId }: { workspaceId: number }) {
  const { user, loading: authLoading, sessionRevalidating, sessionRevalidationRequired } = useAuth();
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const userId = Number.isSafeInteger(user?.id) && (user?.id ?? 0) > 0 ? user!.id : null;
  const [purposeHydrated, setPurposeHydrated] = useState(false);
  const [purposeHydrationKey, setPurposeHydrationKey] = useState("");
  const [appliedPurpose, setAppliedPurpose] = useState("");
  const [response, setResponse] = useState<InvestigationActionOversightResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadSequence, setReloadSequence] = useState(0);
  const requestSequence = useRef(0);
  const purposeKey = useMemo(
    () => userId && Number.isSafeInteger(workspaceId) && workspaceId > 0
      ? buildIISAccessPurposeStorageKey(userId, workspaceId, WORKSPACE_SCOPE)
      : null,
    [userId, workspaceId],
  );
  const purposeStateKey = purposeKey ?? `anonymous:${workspaceId}`;
  const [responseScopeKey, setResponseScopeKey] = useState("");
  const activeResponse = responseScopeKey === purposeStateKey ? response : null;
  const responseRef = useRef<InvestigationActionOversightResponse | null>(null);
  responseRef.current = activeResponse;

  useEffect(() => {
    setPurposeHydrated(false);
    setPurposeHydrationKey("");
    setAppliedPurpose("");
    setResponse(null);
    setResponseScopeKey("");
    setError(null);
    if (authLoading || sessionRevalidating || sessionRevalidationRequired) return;
    let cancelled = false;
    const frame = window.requestAnimationFrame(() => {
      if (cancelled) return;
      try {
        if (!userId || !purposeKey) {
          setAppliedPurpose("");
        } else {
          const sessionStore = window.sessionStorage as unknown as IISSessionStorageLike;
          const sharedStore = window.localStorage as unknown as IISSessionStorageLike;
          // Keep only this authenticated user's IIS purpose context in each store.
          // The purpose remains audit context; the server reauthorizes every request.
          pruneIISAccessPurposeRecordsForUser(sessionStore, userId);
          pruneIISAccessPurposeRecordsForUser(sharedStore, userId);
          const record = readIISAccessPurposeRecordWithWorkspaceSharing(
            sessionStore,
            sharedStore,
            purposeKey,
            { userId, workspaceId, scope: WORKSPACE_SCOPE },
          );
          setAppliedPurpose(record?.applied ?? "");
        }
      } catch {
        setAppliedPurpose("");
      }
      setPurposeHydrationKey(purposeStateKey);
      setPurposeHydrated(true);
    });
    return () => {
      cancelled = true;
      window.cancelAnimationFrame(frame);
    };
  }, [authLoading, sessionRevalidating, sessionRevalidationRequired, userId, workspaceId, purposeKey, purposeStateKey]);


  const load = useCallback(async (requestId: number, requestGeneration: number) => {
    setLoading(!responseRef.current);
    setRefreshing(Boolean(responseRef.current));
    setError(null);
    try {
      if (!userId) throw new Error("An authenticated IIS principal is required.");
      const result = await getInvestigationActionOversight(
        workspaceId,
        userId,
        appliedPurpose,
        requestGeneration,
      );
      if (requestId !== requestSequence.current) return;
      if (result.data.workspace_id !== workspaceId) {
        throw new Error("The Investigation Centre summary returned a different workspace scope.");
      }
      setResponse(result);
      setResponseScopeKey(purposeStateKey);
    } catch (cause) {
      if (requestId !== requestSequence.current) return;
      setError(cause instanceof Error ? cause.message : "The authorized investigation oversight summary could not be retrieved.");
    } finally {
      if (requestId === requestSequence.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [workspaceId, userId, appliedPurpose, purposeStateKey]);

  useEffect(() => {
    if (!purposeHydrated || purposeHydrationKey !== purposeStateKey || appliedPurpose.trim().length < 8 || !userId || authLoading || sessionRevalidating || sessionRevalidationRequired) return;
    const requestId = ++requestSequence.current;
    // Defer the first task so the development Strict Mode setup/cleanup probe
    // does not start work that it immediately invalidates. The API helper also
    // coalesces identical in-flight requests by principal, workspace, purpose
    // and refresh generation; no caller-specific AbortSignal is shared.
    const startTimer = window.setTimeout(() => { void load(requestId, reloadSequence); }, 0);
    return () => {
      window.clearTimeout(startTimer);
      requestSequence.current += 1;
    };
  }, [purposeHydrated, purposeHydrationKey, purposeStateKey, appliedPurpose, userId, authLoading, sessionRevalidating, sessionRevalidationRequired, reloadSequence, load]);

  const source = activeResponse?.source;
  const data = activeResponse?.data;
  const retrievedAt = dateLabel(source?.retrieved_at ?? null, timezone, locale, dateFormat);

  return (
    <>
      <Navbar workspaceId={workspaceId} />
      <main className="min-h-screen bg-slate-50">
        <div className="mx-auto w-full max-w-[1680px] px-4 py-6 sm:px-6 lg:px-8">
          <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
            <div className="grid gap-6 px-5 py-6 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-8">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                  <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Institutional investigations</span>
                  {source ? <span className={`rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-[0.12em] ${source.status === "available" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-amber-200 bg-amber-50 text-amber-900"}`}>{humanize(source.status)} source</span> : null}
                </div>
                <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Investigation &amp; Action Oversight</h1>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">Read-only oversight of the investigations, findings, conclusions, recommendations and corrective actions the current principal is authorized to review.</p>
                <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[10px] font-medium uppercase tracking-[0.13em] text-slate-400">
                  <span>Workspace / {workspaceId}</span><span>Read-only oversight</span><span>Retrieved / {retrievedAt}</span>
                </div>
              </div>
              <div className="flex items-center gap-3 lg:pb-1">
                <div className="rounded-lg border border-white/15 bg-white/[0.04] px-3 py-2.5"><p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">Access mode</p><p className="mt-1 text-xs font-semibold text-slate-100">Read only</p></div>
                <button type="button" onClick={() => setReloadSequence((current) => current + 1)} disabled={!appliedPurpose || loading || refreshing} className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-blue-600 px-4 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-60"><RefreshCw className={`h-3.5 w-3.5 ${loading || refreshing ? "animate-spin" : ""}`} aria-hidden="true" />{refreshing ? "Refreshing…" : loading ? "Loading…" : "Refresh oversight"}</button>
              </div>
            </div>
            <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.03] sm:grid-cols-4">
              <div className="border-r border-white/10 px-5 py-3 sm:px-7"><p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Authorized investigations</p><p className="mt-1 text-sm font-semibold text-white">{data ? countLabel(data.investigations.total_authorized) : "—"}</p><p className="mt-1 text-[9px] text-slate-400">Assigned and purpose-verified cases</p></div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7"><p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Active investigations</p><p className="mt-1 text-sm font-semibold text-white">{data ? countLabel(data.investigations.active) : "—"}</p><p className="mt-1 text-[9px] text-slate-400">Current non-terminal lifecycle states</p></div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7"><p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Current findings</p><p className="mt-1 text-sm font-semibold text-white">{data ? countLabel(data.findings.current_total) : "—"}</p><p className="mt-1 text-[9px] text-slate-400">Latest immutable finding versions</p></div>
              <div className="px-5 py-3 sm:px-7"><p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Outstanding actions</p><p className="mt-1 text-sm font-semibold text-white">{data ? countLabel(data.actions.outstanding) : "—"}</p><p className="mt-1 text-[9px] text-slate-400">Source-reported action states</p></div>
            </div>
          </header>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3">
            <div className="flex flex-wrap items-center gap-3 text-[10px]"><Link href={`/workspace/${workspaceId}/dashboard`} className="font-semibold text-blue-700 hover:text-blue-900">Institutional Overview</Link><span className="text-slate-300">/</span><span className="font-medium text-slate-700">Investigation &amp; Action Oversight</span></div>
            <span className="text-[9px] text-slate-400">Authorized case scope ≠ complete workspace register</span>
          </div>

          <AccessPurposePanel
            hydrated={purposeHydrated && purposeHydrationKey === purposeStateKey && !authLoading && !sessionRevalidating && !sessionRevalidationRequired}
            applied={purposeHydrationKey === purposeStateKey ? appliedPurpose : ""}
            workspaceId={workspaceId}
          />

          {error ? <section className="mt-4 flex flex-wrap items-start justify-between gap-4 rounded-xl border border-rose-200 bg-white p-5" role="alert"><div><p className="text-[9px] font-bold uppercase tracking-[0.16em] text-rose-700">Data retrieval issue</p><h2 className="mt-1 text-sm font-semibold text-slate-950">Investigation oversight could not be refreshed</h2><p className="mt-2 max-w-4xl text-xs leading-5 text-slate-600">{error}</p></div><button type="button" onClick={() => setReloadSequence((current) => current + 1)} disabled={loading || refreshing || !appliedPurpose} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Retry request</button></section> : null}

          {!appliedPurpose && purposeHydrated ? <section className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-5"><h2 className="text-sm font-semibold text-amber-950">An applied IIS purpose is required</h2><p className="mt-1 text-xs leading-5 text-amber-900">This Dashboard does not create or change access purposes. Open the Investigation Centre, apply the workspace purpose there, then return to this read-only oversight page.</p><Link href={`/workspace/${workspaceId}/institutional-investigation-v2`} className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-blue-800 hover:text-blue-950">Open Investigation Centre <ArrowUpRight className="h-3 w-3" aria-hidden="true" /></Link></section> : null}
          {loading && !data ? <section className="mt-4 rounded-xl border border-slate-200 bg-white p-6" role="status" aria-live="polite"><p className="text-sm font-semibold text-slate-900">Retrieving authorized investigation oversight</p><p className="mt-1 text-xs text-slate-500">Checking case assignments and loading bounded register aggregates.</p><div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}</div></section> : null}
          {data ? <SummaryPanel data={data} timezone={timezone} locale={locale} dateFormat={dateFormat} /> : null}
          {data && data.investigations.total_authorized === 0 ? <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4 text-xs leading-5 text-slate-600">No investigations were returned for this principal under the applied access purpose. This does not establish that the workspace has no investigation records.</section> : null}

          <footer className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3 text-[9px] text-slate-400"><span>Read-only institutional investigation and action oversight</span><span>Workspace / {workspaceId} · Investigation Centre remains authoritative</span></footer>
        </div>
      </main>
    </>
  );
}
