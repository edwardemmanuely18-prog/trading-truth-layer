"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import Navbar from "@/components/Navbar";
import { getMyWorkspaceAuthorizationV2 } from "@/lib/active-workspace-api";
import {
  getFeedbackCatalogue,
  getFeedback,
  listFeedback,
  replyToFeedback,
  submitFeedback,
  withdrawFeedback,
  getFeedbackSatisfaction,
  submitFeedbackSatisfaction,
  type FeedbackSatisfaction,
  type FeedbackCatalogue,
  type FeedbackField,
  type FeedbackItem,
  type FeedbackOption,
} from "@/lib/feedback-centre-api";

type Mode = "home" | "mine" | "new" | "detail";
type Values = Record<string, string | boolean>;
type Props = { mode: Mode };
const INITIAL: Values = {
  feedback_type_code: "", sentiment_code: "unspecified", product_area_code: "", title: "", description: "",
  expected_outcome: "", actual_outcome: "", reproduction_steps: "", frequency_code: "",
  user_reported_impact: "", user_impact: "", visibility: "PRIVATE", allow_contact: true,
};
const inputClass = "mt-2 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-3 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200";

function dateLabel(value: string | null | undefined) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
function humanize(value: string | null | undefined) {
  return String(value || "Unspecified").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim().replace(/\b\w/g, (letter) => letter.toUpperCase());
}
function statusClass(value: string) {
  const status = value.toLowerCase();
  if (status.includes("resolved") || status.includes("closed") || status.includes("completed")) return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (status.includes("rejected") || status.includes("declined")) return "border-rose-200 bg-rose-50 text-rose-800";
  return "border-slate-200 bg-slate-100 text-slate-700";
}
function Status({ value }: { value: string }) {
  return <span className={"inline-flex rounded-full border px-3 py-1 text-xs font-semibold " + statusClass(value)}>{value || "Received"}</span>;
}
function optionValue(option: string | FeedbackOption) {
  return typeof option === "string" ? { value: option, label: humanize(option) } : { value: option.code, label: option.display_name };
}
function visible(field: FeedbackField, typeCode: string) {
  return !field.visible_for || field.visible_for.includes(typeCode);
}
function Field({ field, value, onChange }: { field: FeedbackField; value: string; onChange: (value: string) => void }) {
  const id = "feedback-" + field.key;
  return (
    <div>
      <label htmlFor={id} className="text-sm font-semibold text-slate-800">{field.label}{field.required ? " *" : ""}</label>
      {field.field_type === "select" ? (
        <select id={id} value={value} required={field.required} onChange={(event) => onChange(event.target.value)} className={inputClass}>
          {(field.options || []).map(optionValue).map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      ) : field.field_type === "textarea" ? (
        <textarea id={id} value={value} required={field.required} maxLength={field.max_length} rows={field.key === "description" ? 6 : 4}
          onChange={(event) => onChange(event.target.value)} className={inputClass + " resize-y"} />
      ) : (
        <input id={id} type="text" value={value} required={field.required} maxLength={field.max_length}
          onChange={(event) => onChange(event.target.value)} className={inputClass} />
      )}
      {field.help_text ? <p className="mt-1.5 text-xs leading-5 text-slate-500">{field.help_text}</p> : null}
    </div>
  );
}
function FeedbackCard({ item, basePath }: { item: FeedbackItem; basePath: string }) {
  return (
    <Link href={basePath + "/" + encodeURIComponent(item.feedback_id)}
      className="block rounded-2xl border border-slate-200 bg-white p-5 transition hover:border-slate-300 hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">{item.public_reference} · {humanize(item.feedback_type_code)}</span>
        <Status value={item.customer_status_label} />
      </div>
      <h3 className="mt-3 text-base font-semibold text-slate-950">{item.title}</h3>
      <p className="mt-2 line-clamp-2 text-sm leading-6 text-slate-600">{item.description}</p>
      {item.customer_status_summary ? <p className="mt-3 rounded-xl bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-600">{item.customer_status_summary}</p> : null}
      <div className="mt-4 flex flex-wrap justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
        <span>Updated {dateLabel(item.updated_at)}</span><span>{item.messages?.length || 0} messages</span>
      </div>
    </Link>
  );
}

export default function FeedbackCentreWorkspace({ mode }: Props) {
  const params = useParams<{ workspaceId?: string | string[]; feedbackId?: string | string[] }>();
  const router = useRouter();
  const rawWorkspace = params?.workspaceId;
  const workspaceId = Number(Array.isArray(rawWorkspace) ? rawWorkspace[0] : rawWorkspace);
  const validWorkspace = Number.isSafeInteger(workspaceId) && workspaceId > 0;
  const rawFeedback = params?.feedbackId;
  const feedbackId = Array.isArray(rawFeedback) ? rawFeedback[0] : rawFeedback;
  const basePath = validWorkspace ? "/workspace/" + workspaceId + "/feedback" : "/";

  const [items, setItems] = useState<FeedbackItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [catalogue, setCatalogue] = useState<FeedbackCatalogue | null>(null);
  const [item, setItem] = useState<FeedbackItem | null>(null);
  const [values, setValues] = useState<Values>(INITIAL);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [canShare, setCanShare] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [saving, setSaving] = useState(false);
  const [reply, setReply] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmWithdrawal, setConfirmWithdrawal] = useState(false);
  const [withdrawalRecorded, setWithdrawalRecorded] = useState(false);
  const [satisfaction, setSatisfaction] = useState<FeedbackSatisfaction | null>(null);
  const [satisfactionRating, setSatisfactionRating] = useState(5);
  const [satisfactionHelpful, setSatisfactionHelpful] = useState("yes");
  const [satisfactionComment, setSatisfactionComment] = useState("");
  const [satisfactionSaving, setSatisfactionSaving] = useState(false);
  const [satisfactionIdempotencyKey, setSatisfactionIdempotencyKey] = useState("");

  const typeCode = String(values.feedback_type_code || "");
  const chosenForm = useMemo(() => catalogue?.forms.find((form) => form.type_code === typeCode) || null, [catalogue, typeCode]);

  const loadList = useCallback(async (nextCursor?: string | null, append = false, limit = 25) => {
    if (!validWorkspace) return;
    if (append) setLoadingMore(true); else setLoading(true);
    setError(null);
    try {
      const result = await listFeedback(workspaceId, nextCursor, limit);
      setItems((current) => append ? [...current, ...result.items] : result.items);
      setCursor(result.next_cursor);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Feedback could not be loaded.");
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, [validWorkspace, workspaceId]);

  const loadDetail = useCallback(async () => {
    if (!validWorkspace || !feedbackId) return;
    setLoading(true);
    setError(null);
    try {
      const [loadedItem, loadedSatisfaction] = await Promise.all([
        getFeedback(workspaceId, feedbackId),
        getFeedbackSatisfaction(workspaceId, feedbackId).catch(() => null),
      ]);
      setItem(loadedItem);
      setSatisfaction(loadedSatisfaction);
      setWithdrawalRecorded((loadedItem.timeline_events || []).some((event) => event.event_code === "WITHDRAWAL_REQUESTED"));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "This feedback item could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [feedbackId, validWorkspace, workspaceId]);

  useEffect(() => {
    if (!validWorkspace) { setLoading(false); return; }
    if (mode === "new") {
      let active = true;
      setLoading(true);
      setError(null);
      Promise.all([
        getFeedbackCatalogue(workspaceId),
        getMyWorkspaceAuthorizationV2(workspaceId).catch(() => null),
      ]).then(([nextCatalogue, authorization]) => {
        if (!active) return;
        setCatalogue(nextCatalogue);
        const types = nextCatalogue.categories?.TYPE || [];
        const sentiments = nextCatalogue.categories?.SENTIMENT || [];
        const products = nextCatalogue.categories?.PRODUCT_AREA || [];
        const frequencies = nextCatalogue.categories?.FREQUENCY || [];
        setValues({
          ...INITIAL,
          feedback_type_code: types[0]?.code || "",
          sentiment_code: sentiments.find((option) => option.code === "unspecified")?.code || sentiments[0]?.code || "unspecified",
          product_area_code: products[0]?.code || "",
          frequency_code: frequencies[0]?.code || "",
        });
        setCanShare(Boolean(authorization?.capabilities?.includes("feedback.shared.read")));
      }).catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : "The feedback form could not be loaded.");
      }).finally(() => { if (active) setLoading(false); });
      return () => { active = false; };
    }
    if (mode === "detail") { void loadDetail(); return; }
    void loadList(null, false, mode === "home" ? 8 : 25);
  }, [loadDetail, loadList, mode, validWorkspace, workspaceId]);

  function setValue(key: string, value: string | boolean) {
    setValues((current) => ({ ...current, [key]: value }));
    if (key === "feedback_type_code") setAnswers({});
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!catalogue || !validWorkspace) return;
    setError(null);
    setNotice(null);
    const required = catalogue.common_fields.filter((field) => visible(field, typeCode) && field.required && field.key !== "visibility");
    const missing = required.find((field) => String(values[field.key] ?? "").trim() === "");
    if (missing) { setError("Complete the required field: " + missing.label + "."); return; }
    if (typeCode === "bug_report") {
      const missingBug = ["expected_outcome", "actual_outcome", "reproduction_steps"].find((key) => !String(values[key] || "").trim());
      if (missingBug) { setError("Bug reports require expected result, observed result and steps to reproduce."); return; }
    }
    const payload = {
      feedback_type_code: String(values.feedback_type_code || ""),
      sentiment_code: String(values.sentiment_code || "unspecified"),
      product_area_code: String(values.product_area_code || ""),
      title: String(values.title || "").trim(),
      description: String(values.description || "").trim(),
      expected_outcome: String(values.expected_outcome || "").trim() || null,
      actual_outcome: String(values.actual_outcome || "").trim() || null,
      reproduction_steps: String(values.reproduction_steps || "").trim() || null,
      frequency_code: String(values.frequency_code || "").trim() || null,
      user_reported_impact: String(values.user_reported_impact || "").trim() || null,
      user_impact: String(values.user_impact || "").trim() || null,
      visibility: canShare && values.visibility === "WORKSPACE_SHARED" ? "WORKSPACE_SHARED" as const : "PRIVATE" as const,
      allow_contact: values.allow_contact !== false,
      contact_channel: "IN_APP" as const,
      route_key: "feedback.centre" as const,
      form_answers: answers,
    };
    const idempotencyKey = typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : "fc-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 18);
    setSaving(true);
    try {
      const result = await submitFeedback(workspaceId, payload, catalogue.version, idempotencyKey);
      router.push(basePath + "/" + encodeURIComponent(result.feedback_id));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The feedback submission could not be confirmed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!validWorkspace || !feedbackId || !reply.trim()) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await replyToFeedback(workspaceId, feedbackId, reply.trim());
      setReply("");
      await loadDetail();
      setNotice("Your message has been added to the conversation.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Your reply could not be submitted.");
    } finally {
      setSaving(false);
    }
  }

  async function handleSatisfaction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!validWorkspace || !feedbackId || satisfactionSaving || !satisfaction?.eligible || satisfaction.submitted) return;
    setSatisfactionSaving(true);
    setError(null);
    setNotice(null);
    const idempotencyKey = satisfactionIdempotencyKey || (typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : "fc-sat-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 18));
    setSatisfactionIdempotencyKey(idempotencyKey);
    try {
      await submitFeedbackSatisfaction(
        workspaceId,
        feedbackId,
        {
          rating: satisfactionRating,
          is_helpful: satisfactionHelpful === "yes" ? true : satisfactionHelpful === "no" ? false : null,
          comment: satisfactionComment.trim() || null,
        },
        idempotencyKey,
      );
      setSatisfactionComment("");
      setSatisfactionIdempotencyKey("");
      await loadDetail();
      setNotice("Thank you. Your resolution feedback has been recorded.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Your satisfaction response could not be saved.");
    } finally {
      setSatisfactionSaving(false);
    }
  }

  async function handleWithdrawal() {
    if (!validWorkspace || !feedbackId) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const result = await withdrawFeedback(workspaceId, feedbackId);
      setWithdrawalRecorded(true);
      setConfirmWithdrawal(false);
      await loadDetail();
      setNotice(result.duplicate_request ? "A withdrawal request was already recorded." : "Your withdrawal request has been recorded for review.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The withdrawal request could not be submitted.");
    } finally {
      setSaving(false);
    }
  }

  function renderField(field: FeedbackField, custom = false) {
    if (field.key === "visibility" && !canShare) return null;
    if (field.field_type === "boolean") {
      return (
        <label key={field.key} className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4">
          <input type="checkbox" checked={values[field.key] !== false} onChange={(event) => setValue(field.key, event.target.checked)} className="mt-0.5 h-4 w-4 rounded border-slate-300" />
          <span><span className="block text-sm font-semibold text-slate-800">{field.label}</span>
            {field.help_text ? <span className="mt-1 block text-xs leading-5 text-slate-500">{field.help_text}</span> : null}</span>
        </label>
      );
    }
    const currentValue = custom ? answers[field.key] || "" : String(values[field.key] ?? field.default ?? "");
    return (
      <div key={field.key} className="min-w-0">
        <Field field={field} value={currentValue} onChange={(next) => custom
          ? setAnswers((previous) => ({ ...previous, [field.key]: next }))
          : setValue(field.key, next)} />
      </div>
    );
  }

  const replyWindowClosed = Boolean(item && !item.customer_reply_allowed);
  const timelineEntries = useMemo(() => {
    if (!item) return [];
    const events = (item.timeline_events || []).map((event) => ({
      id: event.event_id,
      kind: "event" as const,
      label: event.event_code === "SUBMITTED" ? "Feedback submitted" : "Withdrawal requested",
      createdAt: event.occurred_at,
    }));
    const messages = (item.messages || []).map((message) => ({
      id: message.message_id,
      kind: "message" as const,
      label: message.author_kind === "TTL_STAFF" ? "TTL team" : message.author_kind === "SYSTEM" ? "System update" : "You",
      body: message.body_text,
      createdAt: message.created_at,
    }));
    return [...events, ...messages].sort(
      (left, right) => new Date(left.createdAt).getTime() - new Date(right.createdAt).getTime(),
    );
  }, [item]);

  const pageTitle = mode === "new" ? "Submit feedback" : mode === "mine" ? "My Feedback" : mode === "detail" ? "Feedback conversation" : "Feedback Centre";

  return (
    <>
      <Navbar workspaceId={validWorkspace ? workspaceId : undefined} />
      <main className="mx-auto min-h-[calc(100vh-190px)] max-w-[1440px] px-4 py-8 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-6xl">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-500">Workspace services</div>
              <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">{pageTitle}</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">Share product feedback with the TTL team and follow customer-visible updates in one place.</p>
            </div>
            {mode === "home" || mode === "mine" ? <Link href={basePath + "/new"} className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800">Submit feedback</Link> : null}
          </div>
          <nav aria-label="Feedback Centre" className="mb-6 flex flex-wrap gap-2 border-b border-slate-200 pb-3">
            <Link href={basePath} className={"rounded-lg px-3 py-2 text-sm font-medium " + (mode === "home" ? "bg-slate-950 text-white" : "text-slate-600 hover:bg-white")}>Overview</Link>
            <Link href={basePath + "/mine"} className={"rounded-lg px-3 py-2 text-sm font-medium " + (mode === "mine" || mode === "detail" ? "bg-slate-950 text-white" : "text-slate-600 hover:bg-white")}>My Feedback</Link>
            <Link href={basePath + "/new"} className={"rounded-lg px-3 py-2 text-sm font-medium " + (mode === "new" ? "bg-slate-950 text-white" : "text-slate-600 hover:bg-white")}>New submission</Link>
          </nav>

          {!validWorkspace ? <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">A valid workspace could not be resolved. Return to the workspace dashboard and try again.</div> : null}
          {validWorkspace && error ? <div role="alert" className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div> : null}
          {validWorkspace && notice ? <div role="status" className="mb-5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}
          {validWorkspace && loading ? <div className="rounded-2xl border border-slate-200 bg-white px-5 py-10 text-sm text-slate-500">Loading Feedback Centre…</div> : null}

          {validWorkspace && !loading && mode === "home" ? (
            <section className="space-y-6">
              <div className="grid gap-4 md:grid-cols-2">
                <Link href={basePath + "/new"} className="rounded-2xl border border-slate-200 bg-white p-6 hover:border-slate-300 hover:shadow-sm">
                  <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">Start here</div>
                  <h2 className="mt-3 text-lg font-semibold text-slate-950">Share feedback</h2>
                  <p className="mt-2 text-sm leading-6 text-slate-600">Report an issue, request an improvement, suggest a feature or tell us what works well.</p>
                  <span className="mt-5 inline-flex text-sm font-semibold text-slate-900">Create a submission →</span>
                </Link>
                <Link href={basePath + "/mine"} className="rounded-2xl border border-slate-200 bg-white p-6 hover:border-slate-300 hover:shadow-sm">
                  <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">Your activity</div>
                  <h2 className="mt-3 text-lg font-semibold text-slate-950">My Feedback</h2>
                  <p className="mt-2 text-sm leading-6 text-slate-600">Review your submissions, current status and messages from the TTL team.</p>
                  <span className="mt-5 inline-flex text-sm font-semibold text-slate-900">View submissions →</span>
                </Link>
              </div>
              <div>
                <div className="mb-3 flex items-center justify-between gap-3">
                  <div><h2 className="text-lg font-semibold text-slate-950">Recent submissions</h2><p className="mt-1 text-xs text-slate-500">Your latest feedback items in this workspace.</p></div>
                  <Link href={basePath + "/mine"} className="text-sm font-semibold underline underline-offset-4">View all</Link>
                </div>
                {items.length ? <div className="grid gap-3">{items.slice(0, 5).map((entry) => <FeedbackCard key={entry.feedback_id} item={entry} basePath={basePath} />)}</div> : (
                  <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-5 py-10 text-center">
                    <h3 className="font-semibold text-slate-900">No feedback submitted yet</h3><p className="mt-2 text-sm text-slate-600">Your submissions and customer-visible replies will appear here.</p>
                    <Link href={basePath + "/new"} className="mt-4 inline-flex rounded-lg bg-slate-950 px-4 py-2 text-sm font-semibold text-white">Submit your first feedback</Link>
                  </div>
                )}
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">Feedback is private by default. Do not include passwords, API keys, account identifiers, payment credentials, full logs or unrelated customer records.</div>
            </section>
          ) : null}

          {validWorkspace && !loading && mode === "mine" ? (
            <section>
              <h2 className="text-lg font-semibold text-slate-950">Your submissions</h2>
              <p className="mb-4 mt-1 text-sm text-slate-600">Only your submissions are listed. Open an item to view its customer-visible status and conversation.</p>
              {items.length ? <div className="grid gap-3">{items.map((entry) => <FeedbackCard key={entry.feedback_id} item={entry} basePath={basePath} />)}</div> : (
                <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-5 py-12 text-center">
                  <h3 className="font-semibold text-slate-900">Nothing here yet</h3><p className="mt-2 text-sm text-slate-600">Your submissions will appear in this list.</p>
                  <Link href={basePath + "/new"} className="mt-4 inline-flex rounded-lg bg-slate-950 px-4 py-2 text-sm font-semibold text-white">Submit feedback</Link>
                </div>
              )}
              {cursor ? <div className="mt-5 flex justify-center"><button type="button" disabled={loadingMore} onClick={() => void loadList(cursor, true)} className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 disabled:opacity-50">{loadingMore ? "Loading…" : "Load older submissions"}</button></div> : null}
            </section>
          ) : null}

          {validWorkspace && !loading && mode === "new" && catalogue ? (
            <section className="mx-auto max-w-4xl">
              <div className="mb-5 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                <p className="text-sm font-semibold text-slate-800">A safe, structured submission</p>
                <p className="mt-1 text-xs leading-5 text-slate-600">Your submission is private by default. Do not include credentials, payment secrets, full diagnostic logs or unrelated customer records. Security and privacy concerns must use the restricted intake flow.</p>
                {!catalogue.attachments?.enabled ? <p className="mt-2 text-xs leading-5 text-amber-800">File uploads are temporarily unavailable while private storage, malware scanning and retention controls complete acceptance.</p> : null}
              </div>
              <form onSubmit={handleSubmit} className="space-y-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
                <div><h2 className="text-lg font-semibold text-slate-950">Tell us about your experience</h2><p className="mt-1 text-sm text-slate-600">The form adapts to the feedback type you select. Required fields are marked.</p></div>
                <div className="grid gap-5 md:grid-cols-2">
                  {catalogue.common_fields.filter((field) => visible(field, typeCode)).map((field) => <div key={field.key} className={field.field_type === "textarea" || field.field_type === "boolean" ? "md:col-span-2" : ""}>{renderField(field)}</div>)}
                </div>
                {chosenForm ? <div className="space-y-4 border-t border-slate-200 pt-5">
                  <div><h3 className="font-semibold text-slate-950">{chosenForm.display_name}</h3><p className="mt-1 text-sm text-slate-600">{chosenForm.description}</p></div>
                  <div className="grid gap-5 md:grid-cols-2">{chosenForm.fields.map((field) => <div key={field.key} className={field.field_type === "textarea" ? "md:col-span-2" : ""}>{renderField(field, true)}</div>)}</div>
                </div> : null}
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-5">
                  <p className="max-w-xl text-xs leading-5 text-slate-500">Contact preference is in-app only. Form version and idempotency key protect submission integrity.</p>
                  <button type="submit" disabled={saving || !catalogue.forms.length} className="rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">{saving ? "Submitting…" : "Submit feedback"}</button>
                </div>
              </form>
            </section>
          ) : null}

          {validWorkspace && !loading && mode === "detail" && item ? (
            <section className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3"><Link href={basePath + "/mine"} className="text-sm font-semibold text-slate-600 underline underline-offset-4">← Back to My Feedback</Link><Status value={item.customer_status_label} /></div>
              <article className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-7">
                <div className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">{item.public_reference} · {humanize(item.feedback_type_code)} · {humanize(item.product_area_code)}</div>
                <h2 className="mt-3 text-xl font-semibold text-slate-950">{item.title}</h2>
                <p className="mt-3 whitespace-pre-wrap text-sm leading-7 text-slate-700">{item.description}</p>
                <dl className="mt-5 grid gap-3 border-t border-slate-100 pt-4 text-sm sm:grid-cols-2">
                  <div><dt className="text-xs text-slate-500">Submitted</dt><dd className="mt-1 font-medium text-slate-800">{dateLabel(item.created_at)}</dd></div>
                  <div><dt className="text-xs text-slate-500">Last updated</dt><dd className="mt-1 font-medium text-slate-800">{dateLabel(item.updated_at)}</dd></div>
                  <div><dt className="text-xs text-slate-500">Visibility</dt><dd className="mt-1 font-medium text-slate-800">{item.visibility === "WORKSPACE_SHARED" ? "Shared with authorized workspace members" : "Private to you"}</dd></div>
                  <div><dt className="text-xs text-slate-500">Product area</dt><dd className="mt-1 font-medium text-slate-800">{humanize(item.product_area_code)}</dd></div>
                </dl>
                {[
                  ["Expected result", item.expected_outcome],
                  ["Observed result", item.actual_outcome],
                  ["Steps to reproduce", item.reproduction_steps],
                  ["Frequency", item.frequency_code ? humanize(item.frequency_code) : null],
                  ["Impact", item.user_impact],
                ].some(([, value]) => Boolean(value)) || Object.keys(item.form_answers || {}).length > 0 ? (
                  <section className="mt-5 border-t border-slate-100 pt-4">
                    <h3 className="text-sm font-semibold text-slate-900">Submitted details</h3>
                    <dl className="mt-3 grid gap-3 sm:grid-cols-2">
                      {[
                        ["Expected result", item.expected_outcome],
                        ["Observed result", item.actual_outcome],
                        ["Steps to reproduce", item.reproduction_steps],
                        ["Frequency", item.frequency_code ? humanize(item.frequency_code) : null],
                        ["Impact", item.user_impact],
                      ].map(([label, value]) => value ? (
                        <div key={label} className="rounded-xl bg-slate-50 p-3">
                          <dt className="text-xs font-medium text-slate-500">{label}</dt>
                          <dd className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-800">{value}</dd>
                        </div>
                      ) : null)}
                      {Object.entries(item.form_answers || {}).map(([key, value]) => value ? (
                        <div key={key} className="rounded-xl bg-slate-50 p-3">
                          <dt className="text-xs font-medium text-slate-500">{humanize(key)}</dt>
                          <dd className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-800">{value}</dd>
                        </div>
                      ) : null)}
                    </dl>
                  </section>
                ) : null}
                {item.customer_status_summary ? <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">Latest status update</div><p className="mt-2 text-sm leading-6 text-slate-700">{item.customer_status_summary}</p></div> : null}
                {item.customer_decision_code ? <div className="mt-4 rounded-xl border border-slate-200 p-4"><div className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">Customer decision</div><p className="mt-1 text-sm font-semibold text-slate-900">{humanize(item.customer_decision_code)}</p>{item.customer_decision_rationale ? <p className="mt-2 text-sm leading-6 text-slate-600">{item.customer_decision_rationale}</p> : null}</div> : null}
                {item.attachments?.length ? <div className="mt-5 border-t border-slate-100 pt-4"><h3 className="text-sm font-semibold text-slate-900">Available attachments</h3><ul className="mt-2 space-y-2">{item.attachments.map((attachment) => <li key={attachment.attachment_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm"><span className="text-slate-700">{attachment.filename}</span><a href={attachment.download_path} className="font-semibold underline underline-offset-4">Download</a></li>)}</ul></div> : null}
              </article>
              {satisfaction?.eligible ? (
                <section className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-7">
                  <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">Post-resolution feedback</div>
                  <h3 className="mt-2 text-lg font-semibold text-slate-950">How was the outcome?</h3>
                  <p className="mt-1 text-sm leading-6 text-slate-600">Your response helps us evaluate whether the resolution improved the product. One response is accepted per feedback item.</p>
                  {satisfaction.submitted ? (
                    <div className="mt-4 rounded-xl bg-slate-50 p-4">
                      <div className="text-sm font-semibold text-slate-900">Thank you for your feedback</div>
                      <div className="mt-2 text-sm text-slate-700">Your rating: {satisfaction.rating}/5 · {satisfaction.is_helpful === null ? "Helpfulness not specified" : satisfaction.is_helpful ? "Helpful" : "Not helpful"}</div>
                      <div className="mt-1 text-xs text-slate-500">Submitted {dateLabel(satisfaction.submitted_at)}</div>
                    </div>
                  ) : (
                    <form onSubmit={handleSatisfaction} className="mt-4 space-y-4">
                      <fieldset>
                        <legend className="text-sm font-semibold text-slate-800">Rate the resolution</legend>
                        <div className="mt-2 flex flex-wrap gap-2">
                          {[1,2,3,4,5].map((rating) => (
                            <button key={rating} type="button" aria-pressed={satisfactionRating === rating}
                              onClick={() => setSatisfactionRating(rating)}
                              className={"rounded-xl border px-4 py-2.5 text-sm font-semibold " + (satisfactionRating === rating ? "border-slate-950 bg-slate-950 text-white" : "border-slate-300 bg-white text-slate-700")}>
                              {rating}
                            </button>
                          ))}
                        </div>
                        <div className="mt-1 text-xs text-slate-500">1 = very dissatisfied · 5 = very satisfied</div>
                      </fieldset>
                      <label className="block text-sm font-semibold text-slate-800">Did the resolution help?
                        <select value={satisfactionHelpful} onChange={(event) => setSatisfactionHelpful(event.target.value)} className={inputClass}>
                          <option value="yes">Yes</option><option value="no">No</option><option value="unsure">Not sure</option>
                        </select>
                      </label>
                      <label className="block text-sm font-semibold text-slate-800">Additional comment (optional)
                        <textarea value={satisfactionComment} onChange={(event) => setSatisfactionComment(event.target.value)} maxLength={2000} rows={3}
                          placeholder="What worked well, or what could be improved?" className={inputClass + " resize-y"} />
                      </label>
                      <p className="text-xs text-slate-500">Please do not include passwords, API keys, payment credentials, or unrelated personal information.</p>
                      <div className="flex justify-end"><button type="submit" disabled={satisfactionSaving}
                        className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
                        {satisfactionSaving ? "Submitting…" : "Submit satisfaction feedback"}
                      </button></div>
                    </form>
                  )}
                </section>
              ) : null}
              <section className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-7">
                <div className="flex flex-wrap items-center justify-between gap-3"><div><h3 className="text-lg font-semibold text-slate-950">Conversation timeline</h3><p className="mt-1 text-xs text-slate-500">Only customer-visible messages are shown. Internal notes and assignments are not exposed.</p></div><span className="text-xs text-slate-500">{item.messages?.length || 0} messages</span></div>
                <div className="mt-5 space-y-4">
                  {timelineEntries.map((entry) => (
                    <div key={entry.id} className="relative border-l border-slate-200 pl-6">
                      <span className={"absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-white " + (entry.kind === "event" ? "bg-slate-400" : "bg-blue-500")} />
                      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        <span>{entry.label}</span><span>·</span><span>{dateLabel(entry.createdAt)}</span>
                      </div>
                      {entry.kind === "message" ? <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">{entry.body}</p> : null}
                    </div>
                  ))}
                  {!timelineEntries.length ? <p className="text-sm text-slate-500">Customer-visible updates will appear here.</p> : null}
                </div>
              </section>
              <section className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_auto]">
                {replyWindowClosed ? (
                  <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5 text-sm leading-6 text-slate-600">
                    This feedback item is resolved or closed, so its reply window is no longer available.
                  </div>
                ) : (
                                  <form onSubmit={handleReply} className="rounded-2xl border border-slate-200 bg-white p-5">
                                    <label htmlFor="feedback-reply" className="text-sm font-semibold text-slate-900">Add a message</label>
                                    <textarea id="feedback-reply" value={reply} onChange={(event) => setReply(event.target.value)} rows={3} maxLength={10000} placeholder="Write a customer-visible reply…" className={inputClass + " resize-y"} />
                                    <div className="mt-3 flex justify-end"><button type="submit" disabled={saving || !reply.trim()} className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{saving ? "Sending…" : "Send message"}</button></div>
                                  </form>
                )}
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5 lg:w-72">
                  <h3 className="text-sm font-semibold text-slate-900">Withdrawal request</h3>
                  <p className="mt-2 text-xs leading-5 text-slate-600">You can ask TTL to withdraw this submission. The request is recorded for review; it does not immediately delete the feedback record.</p>
                  {withdrawalRecorded ? <p className="mt-3 text-xs font-semibold text-emerald-700">Withdrawal request recorded.</p> : confirmWithdrawal ? <div className="mt-3 flex flex-wrap gap-2"><button type="button" onClick={() => void handleWithdrawal()} disabled={saving} className="rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">Confirm request</button><button type="button" onClick={() => setConfirmWithdrawal(false)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700">Cancel</button></div> : <button type="button" onClick={() => setConfirmWithdrawal(true)} className="mt-3 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700">Request withdrawal</button>}
                </div>
              </section>
            </section>
          ) : null}
          {validWorkspace && !loading && mode === "detail" && !item && !error ? <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">This feedback item is not available in the current workspace context.</div> : null}
          {validWorkspace && !loading && mode === "new" && !catalogue && !error ? <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">The submission form is not available.</div> : null}
        </div>
      </main>
    </>
  );
}
