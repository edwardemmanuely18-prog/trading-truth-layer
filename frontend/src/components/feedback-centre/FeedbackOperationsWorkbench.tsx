"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  feedbackDecisionLabel,
  feedbackPriorityLabel,
  feedbackWorkflowStatusLabel,
} from "@/lib/feedback-centre-presentation";
import {
  addFeedbackOperationsInternalNote,
  assignFeedbackOperationsItem,
  createFeedbackImprovementLink,
  retireFeedbackImprovementLink,
  getFeedbackOperationsItem,
  getFeedbackOperationsOverview,
  listFeedbackOperationsQueue,
  recordFeedbackOperationsDecision,
  sendFeedbackOperationsResponse,
  transitionFeedbackOperationsItem,
  updateFeedbackOperationsTriage,
  type FeedbackOperationsItem,
  type FeedbackOperationsOverview,
  type FeedbackOperationsQueueKey,
  type FeedbackOperationsQueueItem,
} from "@/lib/platform-feedback-operations-api";

const QUEUES: Array<{ key: FeedbackOperationsQueueKey; label: string }> = [
  { key: "new", label: "New" },
  { key: "triage", label: "Triage" },
  { key: "under-review", label: "Under review" },
  { key: "investigation", label: "Investigation" },
  { key: "awaiting-submitter", label: "Awaiting submitter" },
  { key: "action-tracking", label: "Action tracking" },
  { key: "unassigned", label: "Unassigned" },
  { key: "priority", label: "Priority" },
  { key: "resolved", label: "Resolved" },
  { key: "all", label: "All" },
];

const PRIORITIES = ["P0", "P1", "P2", "P3"];
const DECISIONS = ["UNDECIDED", "ACCEPTED", "PLANNED", "DEFERRED", "DECLINED", "CANNOT_REPRODUCE", "OUT_OF_SCOPE", "DUPLICATE"];
const TRANSITIONS: Record<string, string[]> = {
  RECEIVED: ["TRIAGE"],
  TRIAGE: ["UNDER_REVIEW", "INVESTIGATION", "AWAITING_SUBMITTER", "RESOLVED", "DUPLICATE"],
  UNDER_REVIEW: ["INVESTIGATION", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE"],
  INVESTIGATION: ["UNDER_REVIEW", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE"],
  AWAITING_SUBMITTER: ["UNDER_REVIEW", "INVESTIGATION", "ACTION_TRACKING", "RESOLVED"],
  ACTION_TRACKING: ["INVESTIGATION", "AWAITING_SUBMITTER", "RESOLVED"],
  RESOLVED: ["INVESTIGATION", "ACTION_TRACKING", "CLOSED"],
  DUPLICATE: ["CLOSED"],
  CLOSED: [],
};
const INPUT = "w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-950 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200";
const PRIMARY = "rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50";
const SECONDARY = "rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50";

function titleCase(value: string | null | undefined) {
  return String(value || "Unspecified").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim().replace(/\b\w/g, (letter) => letter.toUpperCase());
}
function assignmentLabel(teamCode: string | null | undefined, userId: number | null | undefined) {
  if (teamCode) return titleCase(teamCode);
  return userId ? "Staff member #" + userId : "Unassigned";
}
function dateLabel(value: string | null | undefined) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString();
}
function messageOf(error: unknown) {
  return error instanceof Error ? error.message : "The request could not be completed.";
}

export default function FeedbackOperationsWorkbench() {
  const [queueKey, setQueueKey] = useState<FeedbackOperationsQueueKey>("new");
  const [queue, setQueue] = useState<FeedbackOperationsQueueItem[]>([]);
  const [overview, setOverview] = useState<FeedbackOperationsOverview | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selected, setSelected] = useState<FeedbackOperationsItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [priority, setPriority] = useState("P2");
  const [severity, setSeverity] = useState("P2");
  const [assigneeUser, setAssigneeUser] = useState("");
  const [assigneeTeam, setAssigneeTeam] = useState("");
  const [assignmentReason, setAssignmentReason] = useState("");
  const [internalNote, setInternalNote] = useState("");
  const [response, setResponse] = useState("");
  const [decisionCode, setDecisionCode] = useState("UNDECIDED");
  const [decisionRationale, setDecisionRationale] = useState("");
  const [publishDecision, setPublishDecision] = useState(false);
  const [customerRationale, setCustomerRationale] = useState("");
  const [newStatus, setNewStatus] = useState("");
  const [publishStatus, setPublishStatus] = useState(true);
  const [customerSummary, setCustomerSummary] = useState("");
  const [transitionReason, setTransitionReason] = useState("");
  const [linkKind, setLinkKind] = useState("ENGINEERING");
  const [linkSystem, setLinkSystem] = useState("github");
  const [linkReference, setLinkReference] = useState("");
  const [linkUri, setLinkUri] = useState("");


  const allowedTransitions = useMemo(
    () => selected ? TRANSITIONS[selected.workflow_status] || [] : [],
    [selected],
  );
  const isClosed = Boolean(selected && ["RESOLVED", "DUPLICATE", "CLOSED"].includes(selected.workflow_status));

  const loadOverview = useCallback(async () => {
    const next = await getFeedbackOperationsOverview();
    setOverview(next);
  }, []);

  const loadQueue = useCallback(async () => {
    const next = await listFeedbackOperationsQueue(queueKey);
    setQueue(next);
  }, [queueKey]);

  const loadDetail = useCallback(async (id: string) => {
    setDetailLoading(true);
    try {
      const row = await getFeedbackOperationsItem(id);
      setSelected(row);
      setPriority(row.internal_priority || "P2");
      setSeverity(row.internal_severity || "P2");
      const active = row.assignments.find((entry) => entry.effective_to === null);
      setAssigneeUser(active?.assigned_user_id ? String(active.assigned_user_id) : "");
      setAssigneeTeam(active?.assigned_team_code || "");
      setNewStatus((TRANSITIONS[row.workflow_status] || [])[0] || "");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      await Promise.all([loadOverview(), loadQueue()]);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setLoading(false);
    }
  }, [loadOverview, loadQueue]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (selectedId) void loadDetail(selectedId).catch((cause) => setError(messageOf(cause)));
  }, [selectedId, loadDetail]);

  async function runMutation(label: string, operation: () => Promise<unknown>) {
    if (!selected) return false;
    setSaving(label);
    setError(null);
    setNotice(null);
    try {
      const result = await operation();
      if (result && typeof result === "object" && "feedback_id" in result) {
        const row = result as FeedbackOperationsItem;
        setSelected(row);
        setPriority(row.internal_priority || "P2");
        setSeverity(row.internal_severity || "P2");
        const active = row.assignments.find((entry) => entry.effective_to === null);
        setAssigneeUser(active?.assigned_user_id ? String(active.assigned_user_id) : "");
        setAssigneeTeam(active?.assigned_team_code || "");
        setNewStatus((TRANSITIONS[row.workflow_status] || [])[0] || "");
      } else {
        await loadDetail(selected.feedback_id);
      }
      await Promise.all([loadOverview(), loadQueue()]);
      setNotice(label + " saved.");
      return true;
    } catch (cause) {
      const msg = messageOf(cause);
      setError(msg + (msg.includes("409") ? " The item changed elsewhere; refresh before retrying." : ""));
      return false;
    } finally {
      setSaving(null);
    }
  }

  function submitTriage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    void runMutation("Triage", () => updateFeedbackOperationsTriage(selected.feedback_id, {
      expected_row_version: selected.row_version,
      internal_priority: priority || null,
      internal_severity: severity || null,
    }));
  }
  function submitAssignment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    if (!assigneeUser.trim() && !assigneeTeam.trim()) {
      setError("Enter a staff user ID or team code.");
      return;
    }
    const userId = assigneeUser.trim() ? Number(assigneeUser) : null;
    if (userId !== null && (!Number.isSafeInteger(userId) || userId < 1)) {
      setError("Staff user ID must be a positive whole number.");
      return;
    }
    void runMutation("Assignment", () => assignFeedbackOperationsItem(selected.feedback_id, {
      expected_row_version: selected.row_version,
      assigned_user_id: userId,
      assigned_team_code: assigneeTeam.trim() || null,
      assignment_reason: assignmentReason.trim(),
    }));
  }
  async function submitNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    if (await runMutation("Internal note", () => addFeedbackOperationsInternalNote(selected.feedback_id, {
      expected_row_version: selected.row_version, note: internalNote,
    }))) setInternalNote("");
  }
  async function submitResponse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    if (await runMutation("Customer response", () => sendFeedbackOperationsResponse(selected.feedback_id, {
      expected_row_version: selected.row_version, body_text: response,
    }))) setResponse("");
  }
  async function submitDecision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    if (publishDecision && !customerRationale.trim()) {
      setError("Provide a separate customer-visible rationale before publishing.");
      return;
    }
    if (await runMutation("Decision", () => recordFeedbackOperationsDecision(selected.feedback_id, {
      expected_row_version: selected.row_version,
      decision_code: decisionCode,
      internal_rationale: decisionRationale,
      customer_visible: publishDecision,
      customer_rationale: publishDecision ? customerRationale : null,
    }))) {
      setDecisionRationale("");
      setCustomerRationale("");
      setPublishDecision(false);
    }
  }
  async function submitTransition(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || !newStatus) return;
    if (await runMutation("Workflow transition", () => transitionFeedbackOperationsItem(selected.feedback_id, {
      expected_row_version: selected.row_version,
      to_status: newStatus,
      customer_visible: publishStatus,
      customer_summary: publishStatus ? customerSummary.trim() || null : null,
      internal_reason: transitionReason,
    }))) {
      setCustomerSummary("");
      setTransitionReason("");
    }
  }

  async function submitProductLink(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || !linkReference.trim()) return;
    setSaving("Product link");
    setError(null);
    setNotice(null);
    try {
      await createFeedbackImprovementLink(selected.feedback_id, {
        expected_row_version: selected.row_version,
        link_kind: linkKind,
        target_system: linkSystem,
        target_reference: linkReference.trim(),
        target_uri: linkUri.trim() || null,
      });
      await loadDetail(selected.feedback_id);
      await Promise.all([loadOverview(), loadQueue()]);
      setLinkReference("");
      setLinkUri("");
      setNotice("Product improvement link saved.");
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setSaving(null);
    }
  }

  async function retireProductLink(linkId: string) {
    if (!selected) return;
    setSaving("Retire product link");
    setError(null);
    setNotice(null);
    try {
      await retireFeedbackImprovementLink(selected.feedback_id, linkId, selected.row_version);
      await loadDetail(selected.feedback_id);
      await Promise.all([loadOverview(), loadQueue()]);
      setNotice("Product improvement link retired.");
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setSaving(null);
    }
  }

  const queueTitle = QUEUES.find((entry) => entry.key === queueKey)?.label || queueKey;

  return (
    <main className="min-h-screen bg-slate-50 text-slate-950">
      <div className="mx-auto max-w-[1600px] px-4 py-8 sm:px-7 lg:px-10">
        <header className="flex flex-col gap-3 border-b border-slate-200 pb-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-500">TTL · Internal operations</div>
            <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">Feedback Operations</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">One global workspace for incoming customer feedback, case ownership, investigation, decisions and customer communication. Every action is checked against your approved staff capabilities.</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <a href="/internal/feedback-operations/access" className={SECONDARY}>Staff access</a>
            <a href="/internal/feedback-operations/intelligence" className={SECONDARY}>Feedback Intelligence</a>
            <button type="button" className={SECONDARY} onClick={() => void refresh()} disabled={loading || saving !== null}>{loading ? "Refreshing…" : "Refresh queue"}</button>
          </div>
        </header>

        {error ? <div role="alert" className="mt-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"><strong>Request failed.</strong> {error}<p className="mt-1 text-xs">This workbench requires an active platform feedback grant. Mutations use the current row version.</p></div> : null}
        {notice ? <div role="status" className="mt-5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}

        <section className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[
            ["All feedback", overview?.total ?? "—"],
            ["Unassigned", overview?.unassigned ?? "—"],
            ["Priority open", overview?.priority_open ?? "—"],
            ["Queue", queueTitle],
          ].map(([label, value]) => <div key={label} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"><div className="text-xs font-medium text-slate-500">{label}</div><div className="mt-2 text-2xl font-semibold tabular-nums">{value}</div></div>)}
        </section>

        <div className="mt-6 grid gap-5 xl:grid-cols-[minmax(320px,0.82fr)_minmax(0,1.8fr)]">
          <section className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div><h2 className="text-base font-semibold">Operations queue</h2><p className="mt-1 text-xs text-slate-500">{queue.length} item(s) · most recently updated first</p></div>
              <select aria-label="Queue" className={INPUT + " w-auto"} value={queueKey} onChange={(event) => setQueueKey(event.target.value as FeedbackOperationsQueueKey)}>{QUEUES.map((entry) => <option key={entry.key} value={entry.key}>{entry.label}</option>)}</select>
            </div>
            <div className="mt-4 space-y-2">
              {queue.map((row) => <button key={row.feedback_id} type="button" onClick={() => setSelectedId(row.feedback_id)} className={"w-full rounded-xl border p-3 text-left transition " + (selectedId === row.feedback_id ? "border-slate-900 bg-slate-50" : "border-slate-200 hover:border-slate-400 hover:bg-slate-50")}>
                <div className="flex flex-wrap items-center justify-between gap-2"><span className="text-[11px] font-bold uppercase tracking-[0.1em] text-slate-500">{row.public_reference}</span><span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-700">{feedbackWorkflowStatusLabel(row.workflow_status)}</span></div>
                <div className="mt-2 text-sm font-semibold text-slate-950">{row.title}</div>
                <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500"><span>{titleCase(row.feedback_type_code)}</span><span>{feedbackPriorityLabel(row.internal_priority)}</span><span>{assignmentLabel(row.assigned_team_code, row.assigned_user_id)}</span></div>
              </button>)}
              {!loading && !queue.length ? <div className="rounded-xl border border-dashed border-slate-300 px-4 py-8 text-center text-sm text-slate-500">No feedback items in this queue.</div> : null}
              {loading ? <div className="py-6 text-center text-sm text-slate-500">Loading queue…</div> : null}
            </div>
          </section>

          <section className="min-w-0 space-y-5">
            {!selectedId ? <div className="flex min-h-64 items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">Choose an item to inspect its history and operations.</div> : null}
            {selectedId && detailLoading ? <div className="flex min-h-64 items-center justify-center rounded-2xl border border-slate-200 bg-white text-sm text-slate-500">Loading detail…</div> : null}
            {selected && !detailLoading ? <>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div><div className="text-[11px] font-bold uppercase tracking-[0.13em] text-slate-500">{selected.public_reference} · {titleCase(selected.feedback_type_code)}</div><h2 className="mt-2 text-xl font-semibold">{selected.title}</h2><p className="mt-1 text-xs text-slate-500">Workspace #{selected.workspace_id} · Submitter #{selected.submitter_user_id} · Version {selected.row_version}</p></div>
                  <span className="rounded-full border border-slate-200 bg-slate-100 px-3 py-1.5 text-xs font-semibold">{feedbackWorkflowStatusLabel(selected.workflow_status)}</span>
                </div>
                <p className="mt-4 whitespace-pre-wrap text-sm leading-6 text-slate-700">{selected.description}</p>
                <div className="mt-4 grid gap-3 sm:grid-cols-3">
                  {[
                    ["Severity", feedbackPriorityLabel(selected.internal_severity)],
                    ["Priority", feedbackPriorityLabel(selected.internal_priority)],
                    ["Assignment", assignmentLabel(selected.assigned_team_code, selected.assigned_user_id)],
                  ].map(([label,value]) => <div key={label} className="rounded-xl bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase text-slate-500">{label}</div><div className="mt-1 text-sm font-semibold">{value || "—"}</div></div>)}
                </div>
                {selected.customer_status_summary ? <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50 px-3 py-2.5 text-sm text-blue-900"><strong>Customer status:</strong> {selected.customer_status_label} — {selected.customer_status_summary}</div> : null}
                {selected.customer_decision_code ? <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm text-slate-700"><strong>Published decision:</strong> {feedbackDecisionLabel(selected.customer_decision_code)} — {selected.customer_decision_rationale}</div> : null}
                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  {[
                    ["Expected outcome",selected.expected_outcome],
                    ["Actual outcome",selected.actual_outcome],
                    ["Reproduction steps",selected.reproduction_steps],
                    ["Reported impact",selected.user_reported_impact || selected.user_impact],
                  ].map(([label,value]) => <div key={label} className="rounded-xl border border-slate-100 p-3"><div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{label}</div><p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">{value || "—"}</p></div>)}
                </div>
              </div>

              <div className="grid gap-5 lg:grid-cols-2">
                <form onSubmit={submitTriage} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="font-semibold">Triage</h3><p className="mt-1 text-xs text-slate-500">Internal priority and severity.</p>
                  <div className="mt-3 grid grid-cols-2 gap-3">
                    <label className="text-xs font-semibold text-slate-600">Priority<select className={INPUT + " mt-1"} value={priority} onChange={(event) => setPriority(event.target.value)}>{PRIORITIES.map((value) => <option key={value} value={value}>{feedbackPriorityLabel(value)}</option>)}</select></label>
                    <label className="text-xs font-semibold text-slate-600">Severity<select className={INPUT + " mt-1"} value={severity} onChange={(event) => setSeverity(event.target.value)}>{PRIORITIES.map((value) => <option key={value} value={value}>{feedbackPriorityLabel(value)}</option>)}</select></label>
                  </div>
                  <button className={PRIMARY + " mt-3"} disabled={saving !== null}>Save triage</button>
                </form>

                <form onSubmit={submitAssignment} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="font-semibold">Assignment</h3><p className="mt-1 text-xs text-slate-500">Assign to a staff user, team, or both.</p>
                  <div className="mt-3 grid gap-3 sm:grid-cols-2"><label className="text-xs font-semibold text-slate-600">Staff user ID<input className={INPUT + " mt-1"} inputMode="numeric" value={assigneeUser} onChange={(event) => setAssigneeUser(event.target.value)} /></label><label className="text-xs font-semibold text-slate-600">Team code<input className={INPUT + " mt-1"} value={assigneeTeam} onChange={(event) => setAssigneeTeam(event.target.value)} placeholder="e.g. TRUST_OPS" /></label></div>
                  <label className="mt-3 block text-xs font-semibold text-slate-600">Reason<input required minLength={1} maxLength={1000} className={INPUT + " mt-1"} value={assignmentReason} onChange={(event) => setAssignmentReason(event.target.value)} /></label>
                  <button className={PRIMARY + " mt-3"} disabled={saving !== null}>Save assignment</button>
                </form>

                <form onSubmit={submitNote} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="font-semibold">Internal investigation note</h3><p className="mt-1 text-xs text-slate-500">Private; requires the separate investigation grant.</p>
                  <textarea required minLength={1} maxLength={3000} rows={4} className={INPUT + " mt-3"} value={internalNote} onChange={(event) => setInternalNote(event.target.value)} />
                  <button className={PRIMARY + " mt-3"} disabled={saving !== null}>Add internal note</button>
                </form>

                <form onSubmit={submitResponse} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="font-semibold">Customer response</h3><p className="mt-1 text-xs text-slate-500">Requires the separate feedback.respond grant.</p>
                  <textarea required minLength={1} maxLength={10000} rows={4} className={INPUT + " mt-3"} value={response} onChange={(event) => setResponse(event.target.value)} disabled={isClosed} />
                  <button className={PRIMARY + " mt-3"} disabled={saving !== null || isClosed}>Send customer response</button>
                  {isClosed ? <p className="mt-2 text-xs text-slate-500">The item is closed for further customer replies.</p> : null}
                </form>

                <form onSubmit={submitDecision} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="font-semibold">Versioned decision</h3><p className="mt-1 text-xs text-slate-500">Internal rationale is separate from the optional customer summary.</p>
                  <label className="mt-3 block text-xs font-semibold text-slate-600">Decision<select className={INPUT + " mt-1"} value={decisionCode} onChange={(event) => setDecisionCode(event.target.value)}>{DECISIONS.map((value) => <option key={value} value={value}>{feedbackDecisionLabel(value)}</option>)}</select></label>
                  <label className="mt-3 block text-xs font-semibold text-slate-600">Internal rationale<textarea required minLength={1} maxLength={10000} rows={3} className={INPUT + " mt-1"} value={decisionRationale} onChange={(event) => setDecisionRationale(event.target.value)} /></label>
                  <label className="mt-3 flex items-center gap-2 text-xs font-semibold text-slate-700"><input type="checkbox" checked={publishDecision} onChange={(event) => setPublishDecision(event.target.checked)} /> Publish a customer-visible decision summary</label>
                  {publishDecision ? <label className="mt-2 block text-xs font-semibold text-slate-600">Customer rationale<textarea required maxLength={1000} rows={2} className={INPUT + " mt-1"} value={customerRationale} onChange={(event) => setCustomerRationale(event.target.value)} /></label> : null}
                  <button className={PRIMARY + " mt-3"} disabled={saving !== null}>Record decision</button>
                </form>

                <form onSubmit={submitTransition} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="font-semibold">Workflow transition</h3><p className="mt-1 text-xs text-slate-500">Allowed transitions are constrained by the service state machine.</p>
                  <label className="mt-3 block text-xs font-semibold text-slate-600">New status<select required className={INPUT + " mt-1"} value={newStatus} onChange={(event) => setNewStatus(event.target.value)}><option value="">Select…</option>{allowedTransitions.map((value) => <option key={value} value={value}>{feedbackWorkflowStatusLabel(value)}</option>)}</select></label>
                  <label className="mt-3 flex items-center gap-2 text-xs font-semibold text-slate-700"><input type="checkbox" checked={publishStatus} onChange={(event) => setPublishStatus(event.target.checked)} /> Publish a customer-visible status summary</label>
                  {publishStatus ? <label className="mt-2 block text-xs font-semibold text-slate-600">Customer summary (optional)<textarea maxLength={500} rows={2} className={INPUT + " mt-1"} value={customerSummary} onChange={(event) => setCustomerSummary(event.target.value)} /></label> : null}
                  <label className="mt-3 block text-xs font-semibold text-slate-600">Internal reason<input required minLength={3} maxLength={1000} className={INPUT + " mt-1"} value={transitionReason} onChange={(event) => setTransitionReason(event.target.value)} /></label>
                  <button className={PRIMARY + " mt-3"} disabled={saving !== null || !newStatus}>Apply transition</button>
                </form>
              </div>

              <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                <div>
                  <h3 className="font-semibold">Product improvement integrations</h3>
                  <p className="mt-1 text-xs text-slate-500">Connect this feedback item to engineering work, incident follow-up, roadmap decisions, pull requests, deployments and releases. Link creation and retirement require investigator and management grants.</p>
                </div>
                {selected.can_manage_improvement_links ? <form onSubmit={submitProductLink} className="mt-4 grid gap-3 md:grid-cols-2">
                  <label className="text-xs font-semibold text-slate-600">Relationship
                    <select className={INPUT + " mt-1"} value={linkKind} onChange={(event) => setLinkKind(event.target.value)}>
                      {["ENGINEERING","INCIDENT","ROADMAP","RELEASE","PULL_REQUEST","DEPLOYMENT","DOCUMENTATION"].map((kind) => <option key={kind}>{kind}</option>)}
                    </select>
                  </label>
                  <label className="text-xs font-semibold text-slate-600">Tracking system
                    <select className={INPUT + " mt-1"} value={linkSystem} onChange={(event) => setLinkSystem(event.target.value)}>
                      {["github","linear","jira","azure_devops","internal","other"].map((system) => <option key={system}>{system}</option>)}
                    </select>
                  </label>
                  <label className="text-xs font-semibold text-slate-600">Work item / release reference
                    <input required maxLength={256} className={INPUT + " mt-1"} value={linkReference} onChange={(event) => setLinkReference(event.target.value)} placeholder="e.g. TTL-431 or v2.8.0" />
                  </label>
                  <label className="text-xs font-semibold text-slate-600">HTTPS URL (optional)
                    <input type="url" maxLength={2048} className={INPUT + " mt-1"} value={linkUri} onChange={(event) => setLinkUri(event.target.value)} placeholder="https://…" />
                  </label>
                  <div className="md:col-span-2"><button className={PRIMARY} disabled={saving !== null || !linkReference.trim()}>Add product link</button></div>
                </form> : <p className="mt-3 text-xs text-slate-500">{selected.can_read_improvement_links ? "Your grant allows link review but not link management." : "Viewing and managing these relationships requires separate investigator and manager grants."}</p>}
                <div className="mt-4 space-y-2">
                  {(selected.can_read_improvement_links ? selected.improvement_links || [] : []).map((link) => (
                    <div key={link.link_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <strong>{titleCase(link.link_kind)}</strong>
                          <span className="rounded-full bg-slate-100 px-2 py-0.5">{link.link_status}</span>
                          <span className="text-slate-500">{link.target_system}</span>
                        </div>
                        <div className="mt-1 break-all text-sm text-slate-800">{link.target_reference}</div>
                        {link.target_uri ? <a href={link.target_uri} target="_blank" rel="noopener noreferrer nofollow" className="mt-1 inline-block break-all text-xs font-semibold underline underline-offset-2">{link.target_uri}</a> : null}
                        <div className="mt-1 text-[11px] text-slate-500">Added {dateLabel(link.created_at)}{link.retired_at ? " · Retired " + dateLabel(link.retired_at) : ""}</div>
                      </div>
                      {link.link_status === "ACTIVE" && selected.can_manage_improvement_links ? <button type="button" className={SECONDARY} disabled={saving !== null} onClick={() => void retireProductLink(link.link_id)}>Retire link</button> : null}
                    </div>
                  ))}
                  {selected.can_read_improvement_links && !selected.improvement_links?.length ? <p className="text-sm text-slate-500">No engineering, roadmap or release links have been recorded.</p> : null}
                </div>
              </section>

              <div className="grid gap-5 lg:grid-cols-2">
                <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"><h3 className="font-semibold">Assignment history</h3><div className="mt-3 space-y-2">{selected.assignments.map((entry) => <div key={entry.assignment_id} className="rounded-xl bg-slate-50 p-3 text-sm"><div className="font-semibold">{assignmentLabel(entry.assigned_team_code, entry.assigned_user_id)}</div><div className="mt-1 text-xs text-slate-500">{entry.assignment_reason} · {dateLabel(entry.effective_from)}{entry.effective_to ? " – " + dateLabel(entry.effective_to) : " · Current"}</div></div>)}{!selected.assignments.length ? <p className="text-sm text-slate-500">No assignment history.</p> : null}</div></section>
                <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"><h3 className="font-semibold">Decision history</h3><div className="mt-3 space-y-2">{selected.decisions.map((entry) => <div key={entry.decision_id} className="rounded-xl bg-slate-50 p-3 text-sm"><div className="flex items-center justify-between gap-2"><strong>{feedbackDecisionLabel(entry.decision_code)}</strong><span className="text-xs text-slate-500">v{entry.decision_version}</span></div><p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">{entry.internal_rationale}</p>{entry.customer_visible ? <p className="mt-2 rounded-lg bg-white p-2 text-xs text-slate-600">Customer summary: {entry.customer_rationale}</p> : null}</div>)}{!selected.decisions.length ? <p className="text-sm text-slate-500">No investigator-visible decision history.</p> : null}</div></section>
                <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-2"><h3 className="font-semibold">Activity and customer messages</h3><div className="mt-3 grid gap-3 lg:grid-cols-2"><div className="space-y-2">{selected.events.map((entry) => <div key={entry.event_id} className="rounded-xl bg-slate-50 p-3"><div className="flex items-center justify-between gap-2"><strong className="text-xs">{titleCase(entry.event_code)}</strong><span className="text-[10px] text-slate-500">{dateLabel(entry.occurred_at)}</span></div><div className="mt-1 text-xs text-slate-600">{entry.visibility_class === "INTERNAL_ONLY" ? "Internal only" : "Customer visible"}</div>{entry.safe_metadata?.note || entry.safe_metadata?.reason ? <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{String(entry.safe_metadata.note || entry.safe_metadata.reason)}</p> : null}</div>)}{!selected.events.length ? <p className="text-sm text-slate-500">No activity events.</p> : null}</div><div className="space-y-2">{selected.messages.map((entry) => <div key={entry.message_id} className="rounded-xl border border-slate-200 p-3"><div className="flex items-center justify-between gap-2"><strong className="text-xs">{titleCase(entry.author_kind)}</strong><span className="text-[10px] text-slate-500">{dateLabel(entry.created_at)}</span></div><p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{entry.body_text}</p></div>)}{!selected.messages.length ? <p className="text-sm text-slate-500">No visible messages.</p> : null}</div></div></section>
              </div>
            </> : null}
          </section>
        </div>

        <p className="mt-6 text-xs leading-5 text-slate-500">Internal staff workbench only. Customer Feedback Centre navigation and projections remain separate. Attachment uploads are intentionally not included and remain disabled.</p>
      </div>
    </main>
  );
}
