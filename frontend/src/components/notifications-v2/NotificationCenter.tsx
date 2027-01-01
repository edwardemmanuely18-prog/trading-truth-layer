"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  Bell,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  Inbox,
  Mail,
  RefreshCw,
  Settings2,
  ShieldCheck,
} from "lucide-react";
import {
  getNotificationPreferences,
  getNotificationsInbox,
  publishNotificationUnreadCount,
  updateNotificationPreferences,
  updateNotificationsInboxItem,
} from "../../lib/notifications-v2-api";
import type {
  NotificationInboxFilter,
  NotificationInboxItem,
  NotificationPreference,
  NotificationRecipientState,
  NotificationSeverity,
} from "../../lib/notifications-v2-api";
import { ApiError } from "../../lib/api";
import { formatNotificationUtcTimestamp } from "../../lib/notifications-v2-time";
import { getNotificationEventPresentation } from "../../lib/notifications-v2-presentation";
import { useWorkspaceTime } from "../WorkspaceTimeProvider";

type Props = { workspaceId: number };
type ActiveTab = "inbox" | "preferences";

const FILTERS: Array<{ value: NotificationInboxFilter; label: string }> = [
  { value: "ALL", label: "All" },
  { value: "UNREAD", label: "Unread" },
  { value: "READ", label: "Read" },
  { value: "ARCHIVED", label: "Archived" },
];

const SEVERITIES: Array<{ value: NotificationSeverity | ""; label: string }> = [
  { value: "", label: "All severities" },
  { value: "INFO", label: "Informational" },
  { value: "LOW", label: "Low" },
  { value: "MEDIUM", label: "Medium" },
  { value: "HIGH", label: "High" },
  { value: "CRITICAL", label: "Critical" },
];

function friendlyToken(value: string): string {
  return value.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function severityClass(value: NotificationSeverity | null): string {
  switch (value) {
    case "CRITICAL": return "border-rose-200 bg-rose-50 text-rose-800";
    case "HIGH": return "border-orange-200 bg-orange-50 text-orange-800";
    case "MEDIUM": return "border-amber-200 bg-amber-50 text-amber-800";
    case "LOW": return "border-sky-200 bg-sky-50 text-sky-800";
    case "INFO": return "border-slate-200 bg-slate-100 text-slate-700";
    default: return "border-slate-200 bg-white text-slate-500";
  }
}

function formatTimestamp(value: string, locale: string, dateFormat: string): string {
  return formatNotificationUtcTimestamp(value, locale, dateFormat);
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "The notification operation could not be completed.";
}

export default function NotificationCenter({ workspaceId }: Props) {
  const { locale, dateFormat } = useWorkspaceTime();
  const [activeTab, setActiveTab] = useState<ActiveTab>("inbox");
  const [filterState, setFilterState] = useState<NotificationInboxFilter>("ALL");
  const [sourceDomainDraft, setSourceDomainDraft] = useState("");
  const [sourceDomain, setSourceDomain] = useState("");
  const [severity, setSeverity] = useState<NotificationSeverity | "">("");
  const [items, setItems] = useState<NotificationInboxItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [mutatingId, setMutatingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloadVersion, setReloadVersion] = useState(0);
  const requestVersion = useRef(0);

  const [preferences, setPreferences] = useState<NotificationPreference | null>(null);
  const [preferenceDraft, setPreferenceDraft] = useState({ in_app_enabled: true, email_enabled: false });
  const [preferencesLoading, setPreferencesLoading] = useState(false);
  const [preferencesSaving, setPreferencesSaving] = useState(false);
  const [preferencesError, setPreferencesError] = useState<string | null>(null);
  const [preferencesNotice, setPreferencesNotice] = useState<string | null>(null);

  const sourceDomainInvalid = useMemo(
    () => Boolean(sourceDomainDraft.trim()) && !/^[a-z][a-z0-9_]{0,63}$/.test(sourceDomainDraft.trim().toLowerCase()),
    [sourceDomainDraft],
  );

  const loadInbox = useCallback(async (cursor: string | null, append: boolean) => {
    const requestId = ++requestVersion.current;
    if (append) setLoadingMore(true);
    else setLoading(true);
    setError(null);
    try {
      const result = await getNotificationsInbox(workspaceId, {
        state: filterState,
        source_domain: sourceDomain || undefined,
        severity: severity || undefined,
        limit: 25,
        cursor,
      });
      if (requestId !== requestVersion.current) return;
      setItems((current) => {
        if (!append) return result.items;
        const existing = new Set(current.map((item) => item.notification_id));
        return [...current, ...result.items.filter((item) => !existing.has(item.notification_id))];
      });
      setUnreadCount(result.unread_count);
      publishNotificationUnreadCount(workspaceId, result.unread_count);
      setNextCursor(result.next_cursor);
    } catch (reason: unknown) {
      if (requestId === requestVersion.current) setError(errorMessage(reason));
    } finally {
      if (requestId === requestVersion.current) {
        setLoading(false);
        setLoadingMore(false);
      }
    }
  }, [workspaceId, filterState, sourceDomain, severity]);

  useEffect(() => {
    void loadInbox(null, false);
    return () => { requestVersion.current += 1; };
  }, [loadInbox, reloadVersion]);

  const loadPreferences = useCallback(async () => {
    setPreferencesLoading(true);
    setPreferencesError(null);
    try {
      const result = await getNotificationPreferences(workspaceId);
      setPreferences(result);
      setPreferenceDraft({
        in_app_enabled: result.in_app_enabled,
        email_enabled: result.email_enabled,
      });
    } catch (reason: unknown) {
      setPreferencesError(errorMessage(reason));
    } finally {
      setPreferencesLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    if (activeTab === "preferences") void loadPreferences();
  }, [activeTab, loadPreferences]);

  const applyFilters = () => {
    if (sourceDomainInvalid) return;
    setSourceDomain(sourceDomainDraft.trim().toLowerCase());
    setNotice(null);
  };

  const resetFilters = () => {
    setSourceDomainDraft("");
    setSourceDomain("");
    setSeverity("");
    setNotice(null);
  };

  const changeItemState = async (item: NotificationInboxItem, nextState: NotificationRecipientState) => {
    setMutatingId(item.notification_id);
    setError(null);
    setNotice(null);
    try {
      await updateNotificationsInboxItem(workspaceId, item.notification_id, {
        expected_updated_at: item.updated_at,
        recipient_state: nextState,
      });
      setNotice(nextState === "ARCHIVED" ? "Notification archived." : nextState === "READ" ? "Notification marked as read." : "Notification marked as unread.");
      setReloadVersion((value) => value + 1);
    } catch (reason: unknown) {
      const message = errorMessage(reason);
      setError(message);
      if ((reason instanceof ApiError && reason.status === 409) || message.toLowerCase().includes("changed after it was loaded")) {
        setNotice("This notification changed in another session. The inbox is being refreshed.");
        setReloadVersion((value) => value + 1);
      }
    } finally {
      setMutatingId(null);
    }
  };

  const savePreferences = async () => {
    if (!preferences) return;
    const changedInApp = preferenceDraft.in_app_enabled !== preferences.in_app_enabled;
    const changedEmail = preferenceDraft.email_enabled !== preferences.email_enabled;
    if (!changedInApp && !changedEmail) return;
    setPreferencesSaving(true);
    setPreferencesError(null);
    setPreferencesNotice(null);
    try {
      const result = await updateNotificationPreferences(workspaceId, {
        expected_version: preferences.preference_version,
        ...(changedInApp ? { in_app_enabled: preferenceDraft.in_app_enabled } : {}),
        ...(changedEmail ? { email_enabled: preferenceDraft.email_enabled } : {}),
      });
      setPreferences(result);
      setPreferenceDraft({ in_app_enabled: result.in_app_enabled, email_enabled: result.email_enabled });
      setPreferencesNotice("Your notification preferences have been saved.");
    } catch (reason: unknown) {
      setPreferencesError(errorMessage(reason));
    } finally {
      setPreferencesSaving(false);
    }
  };

  const hasPreferenceChanges = Boolean(preferences) && (
    preferenceDraft.in_app_enabled !== preferences?.in_app_enabled ||
    preferenceDraft.email_enabled !== preferences?.email_enabled
  );

  return (
    <div className="mx-auto w-full max-w-[1320px] space-y-6">
      <header className="flex flex-col gap-4 border-b border-slate-200 pb-6 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500">
            <Bell size={14} /> Workspace communications
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">Notification Center</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
            Review notifications addressed to your account in this workspace. Notification actions change only your personal inbox copy, not the underlying source record.
          </p>
        </div>
        <div className="flex items-center gap-2 rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
          <span className="grid h-9 w-9 place-items-center rounded-xl bg-slate-950 text-white"><Inbox size={17} /></span>
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Unread</p>
            <p className="text-xl font-semibold tabular-nums text-slate-950">{unreadCount.toLocaleString()}</p>
          </div>
        </div>
      </header>

      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3" role="tablist" aria-label="Notification Center sections">
        <button type="button" role="tab" aria-selected={activeTab === "inbox"} onClick={() => setActiveTab("inbox")} className={`inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition ${activeTab === "inbox" ? "bg-slate-950 text-white" : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
          <Inbox size={15} /> Inbox
          <span className={`rounded-full px-2 py-0.5 text-[10px] tabular-nums ${activeTab === "inbox" ? "bg-white/15 text-white" : "bg-slate-100 text-slate-600"}`}>{unreadCount}</span>
        </button>
        <button type="button" role="tab" aria-selected={activeTab === "preferences"} onClick={() => setActiveTab("preferences")} className={`inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold transition ${activeTab === "preferences" ? "bg-slate-950 text-white" : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
          <Settings2 size={15} /> Your preferences
        </button>
      </div>

      {activeTab === "inbox" ? (
        <section className="space-y-4" aria-label="Personal notification inbox">
          <div className="flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm xl:flex-row xl:items-center xl:justify-between">
            <div className="flex flex-wrap gap-1.5" aria-label="Inbox state filters">
              {FILTERS.map((filter) => (
                <button key={filter.value} type="button" onClick={() => setFilterState(filter.value)} aria-pressed={filterState === filter.value} className={`rounded-lg px-3 py-2 text-[11px] font-semibold transition ${filterState === filter.value ? "bg-slate-950 text-white" : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
                  {filter.label}
                </button>
              ))}
            </div>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
              <label className="min-w-[190px] flex-1">
                <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Source domain</span>
                <input value={sourceDomainDraft} onChange={(event) => setSourceDomainDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") applyFilters(); }} placeholder="e.g. trust_intelligence" maxLength={64} aria-invalid={sourceDomainInvalid} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" />
                {sourceDomainInvalid ? <span className="mt-1 block text-[10px] text-rose-700">Use a lowercase domain key with letters, numbers and underscores.</span> : null}
              </label>
              <label className="min-w-[155px]">
                <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Severity</span>
                <select value={severity} onChange={(event) => setSeverity(event.target.value as NotificationSeverity | "")} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200">
                  {SEVERITIES.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                </select>
              </label>
              <button type="button" onClick={applyFilters} disabled={sourceDomainInvalid} className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300">Apply</button>
              <button type="button" onClick={resetFilters} className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-600 hover:bg-slate-50">Reset</button>
            </div>
          </div>

          {error ? <div role="alert" className="flex flex-col gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800 sm:flex-row sm:items-center sm:justify-between"><span>{error}</span><button type="button" onClick={() => setReloadVersion((value) => value + 1)} className="inline-flex items-center gap-2 font-semibold underline underline-offset-2"><RefreshCw size={13} /> Retry</button></div> : null}
          {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800">{notice}</div> : null}

          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-col gap-2 border-b border-slate-200 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-950">Your inbox</h2>
                <p className="mt-1 text-[11px] text-slate-500">Sorted newest first · Workspace #{workspaceId}</p>
              </div>
              <button type="button" onClick={() => setReloadVersion((value) => value + 1)} disabled={loading} className="inline-flex items-center gap-2 self-start rounded-lg border border-slate-200 px-3 py-2 text-[11px] font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50 sm:self-auto"><RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh</button>
            </div>

            {loading ? (
              <div className="space-y-3 p-5" aria-live="polite"><div className="h-4 w-40 animate-pulse rounded bg-slate-100" /><div className="h-20 animate-pulse rounded-xl bg-slate-50" /><div className="h-20 animate-pulse rounded-xl bg-slate-50" /></div>
            ) : items.length === 0 ? (
              <div className="px-5 py-14 text-center">
                <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl border border-slate-200 bg-slate-50 text-slate-500"><Inbox size={20} /></span>
                <h3 className="mt-4 text-sm font-semibold text-slate-900">No notifications in this view</h3>
                <p className="mx-auto mt-2 max-w-md text-xs leading-5 text-slate-500">There are no matching notifications for the selected state and filters. New notices will appear here when an approved source domain publishes an eligible event.</p>
              </div>
            ) : (
              <div className="divide-y divide-slate-100">
                {items.map((item) => (
                  <article key={item.notification_id} className={`px-5 py-5 transition ${item.recipient_state === "UNREAD" ? "bg-slate-50/70" : "bg-white"}`}>
                    <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                      <div className="flex min-w-0 flex-1 gap-3">
                        {(() => {
                          const presentation = getNotificationEventPresentation(
                            item.source_domain,
                            item.source_event_type,
                            item.severity,
                          );
                          const EventIcon = presentation.Icon;
                          return (
                            <span
                              role="img"
                              aria-label={presentation.accessibleLabel}
                              className={`mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-xl border ${presentation.containerClass} ${item.recipient_state === "UNREAD" ? "ring-1 ring-blue-200" : ""}`}
                            >
                              <EventIcon size={17} aria-hidden="true" />
                            </span>
                          );
                        })()}
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className={`text-sm leading-5 ${item.recipient_state === "UNREAD" ? "font-bold text-slate-950" : "font-semibold text-slate-800"}`}>{item.title_text}</h3>
                            {item.severity ? <span className={`rounded-full border px-2 py-0.5 text-[9px] font-bold uppercase tracking-[0.1em] ${severityClass(item.severity)}`}>{item.severity}</span> : null}
                            {item.recipient_state === "UNREAD" ? <span className="h-1.5 w-1.5 rounded-full bg-blue-600" aria-label="Unread" /> : null}
                          </div>
                          <p className="mt-2 max-w-4xl whitespace-pre-wrap break-words text-xs leading-6 text-slate-600">{item.summary_text}</p>
                          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-[10px] text-slate-500">
                            <span>{friendlyToken(item.source_domain)} · {friendlyToken(item.source_event_type)}</span>
                            <span>Related record type · {friendlyToken(item.source_entity_type)}</span>
                            <span>Occurred · {formatTimestamp(item.occurred_at, locale, dateFormat)}</span>
                            <span>Received · {formatTimestamp(item.created_at, locale, dateFormat)}</span>
                          </div>
                        </div>
                      </div>
                      <div className="flex shrink-0 flex-wrap items-center gap-2 pl-12 lg:max-w-[250px] lg:justify-end lg:pl-0">
                        {item.recipient_state !== "READ" ? <button type="button" disabled={mutatingId === item.notification_id} onClick={() => void changeItemState(item, "READ")} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"><Check size={13} /> Mark read</button> : <button type="button" disabled={mutatingId === item.notification_id} onClick={() => void changeItemState(item, "UNREAD")} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"><Mail size={13} /> Mark unread</button>}
                        {item.recipient_state !== "ARCHIVED" ? <button type="button" disabled={mutatingId === item.notification_id} onClick={() => void changeItemState(item, "ARCHIVED")} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"><Archive size={13} /> Archive</button> : <button type="button" disabled={mutatingId === item.notification_id} onClick={() => void changeItemState(item, "UNREAD")} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"><ChevronRight size={13} /> Restore</button>}
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}
            {nextCursor && !loading ? <div className="border-t border-slate-200 px-5 py-4 text-center"><button type="button" onClick={() => void loadInbox(nextCursor, true)} disabled={loadingMore} className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">{loadingMore ? "Loading…" : "Load more"}<ChevronDown size={14} /></button></div> : null}
          </div>
        </section>
      ) : (
        <section className="max-w-3xl space-y-5" aria-label="Personal notification preferences">
          {preferencesError ? <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">{preferencesError}<button type="button" onClick={() => void loadPreferences()} className="ml-3 font-semibold underline">Retry</button></div> : null}
          {preferencesNotice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-xs text-emerald-800">{preferencesNotice}</div> : null}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
            <div className="flex items-start gap-3">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-slate-100 text-slate-700"><Settings2 size={18} /></span>
              <div><h2 className="text-sm font-semibold text-slate-950">Personal channel preferences</h2><p className="mt-1 text-xs leading-5 text-slate-500">These preferences can restrict your own notification channels. They cannot override workspace policy or source-domain eligibility.</p></div>
            </div>
            {preferencesLoading ? <div className="mt-6 space-y-3"><div className="h-16 animate-pulse rounded-xl bg-slate-50" /><div className="h-16 animate-pulse rounded-xl bg-slate-50" /></div> : preferences ? (
              <div className="mt-6 space-y-3">
                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-200 p-4 hover:bg-slate-50">
                  <input type="checkbox" checked={preferenceDraft.in_app_enabled} onChange={(event) => setPreferenceDraft((current) => ({ ...current, in_app_enabled: event.target.checked }))} disabled={preferencesSaving} className="mt-1 h-4 w-4 rounded border-slate-300 text-slate-950 focus:ring-slate-500" />
                  <span className="min-w-0 flex-1"><span className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Inbox size={14} /> In-app notifications</span><span className="mt-1 block text-[11px] leading-5 text-slate-500">Allow eligible workspace notifications to appear in your personal inbox.</span></span>
                  <span className="text-[10px] font-semibold text-slate-500">{preferenceDraft.in_app_enabled ? "Enabled" : "Disabled"}</span>
                </label>
                <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-200 p-4 hover:bg-slate-50">
                  <input type="checkbox" checked={preferenceDraft.email_enabled} onChange={(event) => setPreferenceDraft((current) => ({ ...current, email_enabled: event.target.checked }))} disabled={preferencesSaving} className="mt-1 h-4 w-4 rounded border-slate-300 text-slate-950 focus:ring-slate-500" />
                  <span className="min-w-0 flex-1"><span className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Mail size={14} /> Email notifications</span><span className="mt-1 block text-[11px] leading-5 text-slate-500">Allow eligible workspace notifications to use the verified account email address when workspace policy permits.</span></span>
                  <span className="text-[10px] font-semibold text-slate-500">{preferenceDraft.email_enabled ? "Enabled" : "Disabled"}</span>
                </label>
                <div className="flex flex-col gap-3 border-t border-slate-200 pt-5 sm:flex-row sm:items-center sm:justify-between">
                  <p className="text-[10px] leading-5 text-slate-500">Preference version {preferences.preference_version} · Last updated {preferences.updated_at ? formatTimestamp(preferences.updated_at, locale, dateFormat) : "Not yet customized"}</p>
                  <button type="button" onClick={() => void savePreferences()} disabled={!hasPreferenceChanges || preferencesSaving} className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"><CheckCheck size={14} />{preferencesSaving ? "Saving…" : "Save preferences"}</button>
                </div>
              </div>
            ) : <p className="mt-6 text-xs text-slate-500">Personal notification preferences are unavailable.</p>}
          </div>
          <div className="flex items-start gap-3 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600"><ShieldCheck size={16} className="mt-0.5 shrink-0 text-slate-500" /><p>Mandatory account-security communications, including verification and password-recovery messages, remain governed by Authentication and are not controlled by these workspace notification preferences.</p></div>
        </section>
      )}
    </div>
  );
}
