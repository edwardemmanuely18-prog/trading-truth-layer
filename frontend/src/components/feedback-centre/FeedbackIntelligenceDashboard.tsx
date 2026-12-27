"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { feedbackAssessmentStatusLabel, feedbackSentimentLabel } from "@/lib/feedback-centre-presentation";
import {
  getFeedbackIntelligenceOverview,
  getFeedbackIntelligenceProductAreas,
  getFeedbackIntelligenceRecurring,
  listPendingFeedbackAssessments,
  reviewFeedbackIntelligenceAssessment,
  runFeedbackSentimentAssessments,
  type FeedbackIntelligenceOverview,
  type FeedbackIntelligenceProductAreas,
  type FeedbackIntelligenceRecurring,
  type FeedbackIntelligenceAssessment,
} from "@/lib/platform-feedback-intelligence-api";

const PERIODS = [30, 90, 180] as const;
const SENTIMENTS = ["positive", "negative", "neutral", "mixed", "unspecified"];
const LABELS: Record<string, string> = {
  positive: "Positive",
  negative: "Negative",
  neutral: "Neutral",
  mixed: "Mixed",
  unspecified: "Unspecified",
};

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleDateString();
}

function readable(value: string) {
  return value.replace(/[._-]+/g, " ").replace(/\s+/g, " ").trim().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function getErrorMessage(error: unknown) {
  const message = error instanceof Error ? error.message : "The request could not be completed.";
  return message;
}

function isForbidden(error: unknown) {
  const message = getErrorMessage(error);
  return message.includes("403") || message.includes("FEEDBACK_PLATFORM_GRANT_REQUIRED");
}

function Metric({ label, value, note }: { label: string; value: number | null; note?: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="mt-2 text-2xl font-semibold tabular-nums">{value === null ? "Suppressed" : value.toLocaleString()}</div>
      {note ? <p className="mt-1 text-[11px] leading-5 text-slate-500">{note}</p> : null}
    </div>
  );
}

function Bar({ label, count, max, suffix }: { label: string; count: number; max: number; suffix?: string }) {
  const width = max > 0 ? Math.max(2, (count / max) * 100) : 0;
  return (
    <div className="grid grid-cols-[116px_minmax(0,1fr)_42px] items-center gap-3 text-xs">
      <span className="truncate text-slate-600">{label}</span>
      <div className="h-2 overflow-hidden rounded-full bg-slate-100">
        <div className="h-full rounded-full bg-slate-800" style={{ width: width + "%" }} />
      </div>
      <span className="text-right font-semibold tabular-nums text-slate-700">{count}{suffix || ""}</span>
    </div>
  );
}

export default function FeedbackIntelligenceDashboard() {
  const [period, setPeriod] = useState<number>(90);
  const [overview, setOverview] = useState<FeedbackIntelligenceOverview | null>(null);
  const [areas, setAreas] = useState<FeedbackIntelligenceProductAreas | null>(null);
  const [recurring, setRecurring] = useState<FeedbackIntelligenceRecurring | null>(null);
  const [pending, setPending] = useState<FeedbackIntelligenceAssessment[] | null>(null);
  const [analyticsError, setAnalyticsError] = useState<string | null>(null);
  const [investigatorError, setInvestigatorError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [reviewing, setReviewing] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadAnalytics = useCallback(async () => {
    setAnalyticsError(null);
    const [overviewResult, areaResult] = await Promise.all([
      getFeedbackIntelligenceOverview(period),
      getFeedbackIntelligenceProductAreas(period),
    ]);
    setOverview(overviewResult);
    setAreas(areaResult);
  }, [period]);

  const loadInvestigatorViews = useCallback(async () => {
    setInvestigatorError(null);
    const results = await Promise.allSettled([
      getFeedbackIntelligenceRecurring(period),
      listPendingFeedbackAssessments(50),
    ]);
    const recurringResult = results[0];
    const pendingResult = results[1];
    if (recurringResult.status === "fulfilled") setRecurring(recurringResult.value);
    else setInvestigatorError(isForbidden(recurringResult.reason)
      ? "Recurring detection requires the separate feedback.investigate grant."
      : getErrorMessage(recurringResult.reason));
    if (pendingResult.status === "fulfilled") setPending(pendingResult.value.assessments);
    else {
      setPending(null);
      setInvestigatorError((current) => current || (isForbidden(pendingResult.reason)
        ? "Assessment review requires the separate feedback.investigate grant."
        : getErrorMessage(pendingResult.reason)));
    }
  }, [period]);

  const refresh = useCallback(async () => {
    setLoading(true);
    setNotice(null);
    const analyticsTask = loadAnalytics().catch((error: unknown) => {
      setOverview(null);
      setAreas(null);
      setAnalyticsError(isForbidden(error)
        ? "Aggregate reporting requires the feedback.analytics.read grant."
        : getErrorMessage(error));
    });
    await Promise.all([analyticsTask, loadInvestigatorViews()]);
    setLoading(false);
  }, [loadAnalytics, loadInvestigatorViews]);

  useEffect(() => { void refresh(); }, [refresh]);

  const sentimentBars = useMemo(() => {
    const values = overview?.reported_sentiment || {};
    return SENTIMENTS.map((code) => ({ code, count: values[code] || 0 })).filter((row) => row.count > 0);
  }, [overview]);
  const maxSentiment = Math.max(0, ...sentimentBars.map((row) => row.count));
  const maxArea = Math.max(0, ...(areas?.areas || []).map((row) => row.feedback_count));
  const maxDaily = Math.max(0, ...(overview?.daily_trend || []).map((row) => row.count));

  async function runAssessments() {
    setRunning(true);
    setInvestigatorError(null);
    setNotice(null);
    try {
      const result = await runFeedbackSentimentAssessments(period, 50);
      setNotice(result.created_count + " sentiment suggestion(s) queued for human review.");
      await loadInvestigatorViews();
    } catch (error) {
      setInvestigatorError(isForbidden(error)
        ? "Generating sentiment suggestions requires feedback.investigate."
        : getErrorMessage(error));
    } finally {
      setRunning(false);
    }
  }

  async function reviewAssessment(id: string, state: "CONFIRMED" | "REJECTED") {
    setReviewing(id);
    setInvestigatorError(null);
    setNotice(null);
    try {
      await reviewFeedbackIntelligenceAssessment(id, state);
      setPending((current) => (current || []).filter((entry) => entry.assessment_id !== id));
      setNotice("Assessment " + state.toLowerCase() + ". Customer-reported sentiment was not changed.");
    } catch (error) {
      setInvestigatorError(isForbidden(error)
        ? "Reviewing suggestions requires feedback.investigate and record-management access."
        : getErrorMessage(error));
    } finally {
      setReviewing(null);
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 text-slate-950">
      <div className="mx-auto max-w-[1600px] px-4 py-8 sm:px-7 lg:px-10">
        <header className="flex flex-col gap-4 border-b border-slate-200 pb-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-500">TTL · Internal intelligence</div>
            <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">Feedback Intelligence</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
              Trends, recurring themes and product-area reporting from customer feedback. Machine suggestions remain pending until an authorized person reviews them.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <a href="/internal/feedback-operations" className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800">Feedback Operations</a>
            <label className="text-xs font-semibold text-slate-600">
              Reporting period
              <select aria-label="Reporting period" className="ml-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm" value={period} onChange={(event) => setPeriod(Number(event.target.value))}>
                {PERIODS.map((days) => <option key={days} value={days}>{days} days</option>)}
              </select>
            </label>
            <button type="button" onClick={() => void refresh()} disabled={loading} className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 disabled:opacity-50">
              {loading ? "Refreshing…" : "Refresh"}
            </button>
          </div>
        </header>

        {analyticsError ? <div role="alert" className="mt-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{analyticsError}</div> : null}
        {investigatorError ? <div role="status" className="mt-5 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700">{investigatorError}</div> : null}
        {notice ? <div role="status" className="mt-5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}

        <section className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label="Feedback received" value={overview?.total_feedback ?? null} note="Security/privacy submissions excluded." />
          <Metric label="Unresolved" value={overview?.unresolved_feedback ?? null} note="Small cohorts are suppressed." />
          <Metric label="Recurring themes" value={recurring ? recurring.clusters.length : null} note="Requires investigator access; minimum 3 matching items." />
          <Metric label="Pending human review" value={pending === null ? null : pending.length} note="Machine suggestions never overwrite reported sentiment." />
        </section>

        <div className="mt-6 grid gap-5 xl:grid-cols-2">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-start justify-between gap-3">
              <div><h2 className="text-base font-semibold">Reported sentiment</h2><p className="mt-1 text-xs text-slate-500">Customer-selected values, not model predictions.</p></div>
              <span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-600">Aggregate</span>
            </div>
            <div className="mt-5 space-y-3">
              {sentimentBars.map((row) => <Bar key={row.code} label={LABELS[row.code] || readable(row.code)} count={row.count} max={maxSentiment} />)}
              {!loading && !sentimentBars.length ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-7 text-center text-sm text-slate-500">No reportable sentiment buckets in this period yet.</p> : null}
            </div>
            <p className="mt-4 text-[11px] leading-5 text-slate-500">Buckets below {overview?.minimum_bucket_size || 3} submissions are suppressed to reduce disclosure risk.</p>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-base font-semibold">Daily feedback trend</h2>
            <p className="mt-1 text-xs text-slate-500">Days with fewer than three submissions are omitted.</p>
            <div className="mt-5 space-y-2">
              {(overview?.daily_trend || []).slice(-14).map((row) => <Bar key={row.date} label={formatDate(row.date)} count={row.count} max={maxDaily} />)}
              {!loading && !overview?.daily_trend.length ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-7 text-center text-sm text-slate-500">Trend data will appear when enough feedback has accumulated.</p> : null}
            </div>
          </section>
        </div>

        <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><h2 className="text-base font-semibold">Product-area reporting</h2><p className="mt-1 text-xs text-slate-500">Volume and unresolved items by the existing product taxonomy.</p></div>
            {areas?.small_areas_suppressed ? <span className="text-[11px] text-slate-500">Small areas suppressed</span> : null}
          </div>
          <div className="mt-5 space-y-3">
            {(areas?.areas || []).map((area) => (
              <div key={area.product_area_code} className="grid gap-2 border-b border-slate-100 pb-3 last:border-0 sm:grid-cols-[180px_minmax(0,1fr)_110px] sm:items-center">
                <div><div className="text-sm font-semibold">{area.product_area_label}</div></div>
                <Bar label="Feedback" count={area.feedback_count} max={maxArea} />
                <div className="text-xs text-slate-600">Unresolved: {area.unresolved_count === null ? "Suppressed" : area.unresolved_count}</div>
              </div>
            ))}
            {!loading && !areas?.areas.length ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-7 text-center text-sm text-slate-500">No product-area totals meet the privacy threshold yet.</p> : null}
          </div>
        </section>

        <div className="mt-5 grid gap-5 xl:grid-cols-2">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><h2 className="text-base font-semibold">Recurring themes</h2><p className="mt-1 text-xs text-slate-500">Similarity detection returns aggregate references only, never feedback text or item IDs.</p></div>
              <span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-600">Investigator grant</span>
            </div>
            <div className="mt-4 space-y-3">
              {(recurring?.clusters || []).map((cluster) => (
                <div key={cluster.cluster_reference} className="rounded-xl border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2"><strong className="text-sm">{cluster.cluster_reference}</strong><span className="text-xs font-semibold">{cluster.item_count} related submissions</span></div>
                  <div className="mt-2 text-xs text-slate-600">{readable(cluster.product_area_code)} · {readable(cluster.feedback_type_code)}</div>
                  <div className="mt-1 text-[11px] text-slate-500">{formatDate(cluster.first_seen)} – {formatDate(cluster.last_seen)} · similarity {Math.round(cluster.similarity_score * 100)}%</div>
                </div>
              ))}
              {recurring && !recurring.clusters.length ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-7 text-center text-sm text-slate-500">No recurring theme currently meets the three-item threshold.</p> : null}
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><h2 className="text-base font-semibold">Sentiment suggestions</h2><p className="mt-1 text-xs text-slate-500">Deterministic lexicon suggestions; all suggestions wait for a human decision before they can be used.</p></div>
              <button type="button" onClick={() => void runAssessments()} disabled={running} className="rounded-xl bg-slate-950 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">{running ? "Generating…" : "Generate suggestions"}</button>
            </div>
            <div className="mt-4 space-y-3">
              {(pending || []).map((entry) => (
                <div key={entry.assessment_id} className="rounded-xl border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2"><strong className="text-sm">{entry.public_reference}</strong><span className="rounded-full bg-amber-50 px-2 py-1 text-[10px] font-semibold text-amber-800">Pending human review</span></div>
                  <div className="mt-2 text-xs text-slate-600">{readable(entry.feedback_type_code)} · {readable(entry.product_area_code)}</div>
                  <div className="mt-1 text-sm">Suggested sentiment: <strong>{feedbackSentimentLabel(entry.suggested_sentiment_code)}</strong> · {entry.confidence === null ? "—" : Math.round(entry.confidence * 100) + "% confidence"}</div>
                  <div className="mt-3 flex gap-2">
                    <button type="button" onClick={() => void reviewAssessment(entry.assessment_id, "CONFIRMED")} disabled={reviewing !== null} className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">{reviewing === entry.assessment_id ? "Saving…" : feedbackAssessmentStatusLabel("CONFIRMED")}</button>
                    <button type="button" onClick={() => void reviewAssessment(entry.assessment_id, "REJECTED")} disabled={reviewing !== null} className="rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50">{feedbackAssessmentStatusLabel("REJECTED")}</button>
                  </div>
                </div>
              ))}
              {pending !== null && !pending.length ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-7 text-center text-sm text-slate-500">No pending assessment suggestions.</p> : null}
              {pending === null ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-7 text-center text-sm text-slate-500">Assessment list unavailable without investigator access.</p> : null}
            </div>
            <p className="mt-4 text-[11px] leading-5 text-slate-500">Review actions require the separate investigation and record-management capabilities. No suggestion modifies customer-reported sentiment.</p>
          </section>
        </div>

        <p className="mt-6 text-xs leading-5 text-slate-500">Internal staff analytics only. Security/privacy feedback is excluded. Low-volume buckets are suppressed, similarity detection is bounded to 500 candidates, and attachment uploads remain disabled.</p>
      </div>
    </main>
  );
}
