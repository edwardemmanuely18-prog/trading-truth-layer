"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { useParams } from "next/navigation";
import type { LucideIcon } from "lucide-react";
import {
  Activity,
  ArrowRight,
  Bell,
  Building2,
  CheckCircle2,
  CircleHelp,
  Clock3,
  Database,
  Globe2,
  LockKeyhole,
  Save,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  UserRoundCog,
} from "lucide-react";

import Navbar from "../Navbar";
import { useAuth } from "../AuthProvider";
import { useWorkspaceTime } from "../WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../lib/workspace-time";
import DataGovernancePanel from "./DataGovernancePanel";
import PublicTrustSettingsPanel from "./PublicTrustSettingsPanel";
import WorkspacePublicTrustPreferencesControls from "./WorkspacePublicTrustPreferencesControls";
import WorkspaceLifecyclePanel from "./WorkspaceLifecyclePanel";
import {
  getWorkspaceSettingsV2Overview,
  getWorkspaceSettingsV2Audit,
  updateWorkspaceSettingsV2Identity,
  updateWorkspaceSettingsV2Regional,
  WORKSPACE_LANGUAGE_OPTIONS,
  WORKSPACE_DATE_FORMAT_OPTIONS,
  type WorkspaceSettingsV2Overview,
  type WorkspaceSettingsV2AuditPage,
  getWorkspaceInstitutionalProfile,
  buildWorkspaceInstitutionalProfileUpdate,
  updateWorkspaceInstitutionalProfile,
  type WorkspaceInstitutionalProfileFields,
  type WorkspaceInstitutionalProfileResponse,
  getWorkspaceNotificationPolicy,
  updateWorkspaceNotificationPolicy,
  type WorkspaceNotificationPolicyResponse,
} from "../../lib/workspace-settings-v2-api";

type SectionId =
  | "overview"
  | "identity"
  | "profile"
  | "regional"
  | "public-trust"
  | "notifications"
  | "governance"
  | "lifecycle";

type SettingsDomainKey =
  | "workspace_identity"
  | "institutional_profile"
  | "regional_reporting"
  | "public_trust_preferences"
  | "notifications"
  | "data_governance"
  | "workspace_lifecycle";

type ImplementationStatus = "operational" | "partial" | "planned" | "unknown";

type SectionDefinition = {
  id: SectionId;
  label: string;
  description: string;
  implementationKey?: SettingsDomainKey;
  icon: LucideIcon;
};

const SECTIONS: SectionDefinition[] = [
  {
    id: "overview",
    label: "Settings overview",
    description: "Configuration status and institutional workspace summary",
    icon: Settings2,
  },
  {
    id: "identity",
    label: "Workspace identity",
    description: "Canonical workspace name and description",
    implementationKey: "workspace_identity",
    icon: Building2,
  },
  {
    id: "profile",
    label: "Institutional profile",
    description: "Legal identity, organization details and public brand identity",
    implementationKey: "institutional_profile",
    icon: UserRoundCog,
  },
  {
    id: "regional",
    label: "Regional & reporting",
    description: "Currency, timezone, locale and reporting conventions",
    implementationKey: "regional_reporting",
    icon: Globe2,
  },
  {
    id: "public-trust",
    label: "Public trust & verification",
    description: "External institutional identity and disclosure preferences",
    implementationKey: "public_trust_preferences",
    icon: ShieldCheck,
  },
  {
    id: "notifications",
    label: "Notifications & alerts",
    description: "Workspace notification availability and permitted delivery channels",
    implementationKey: "notifications",
    icon: Bell,
  },
  {
    id: "governance",
    label: "Data governance",
    description: "Retention, preservation and records-management controls",
    implementationKey: "data_governance",
    icon: Database,
  },
  {
    id: "lifecycle",
    label: "Workspace lifecycle",
    description: "State, controlled requests, approvals and logical decommission governance",
    implementationKey: "workspace_lifecycle",
    icon: LockKeyhole,
  },
];

function formatDate(value: string | null | undefined, timezone: string, locale: string, dateFormat: string): string {
  return formatWorkspaceDateTime(value, timezone, { dateStyle: "medium", timeStyle: "short" }, locale, dateFormat);
}

function supportedTimezones(): string[] {
  const intlWithTimezones = Intl as typeof Intl & { supportedValuesOf?: (key: "timeZone") => string[] };
  const values = intlWithTimezones.supportedValuesOf?.("timeZone") ?? [];
  return Array.from(new Set(["UTC", "Etc/GMT", ...values])).sort((a, b) => a.localeCompare(b));
}

const TIMEZONE_OPTIONS = supportedTimezones();

function timezoneOptionLabel(timezone: string): string {
  if (timezone === "UTC") return "UTC — Coordinated Universal Time";
  if (timezone === "Etc/GMT") return "GMT — Greenwich Mean Time (UTC+00:00)";
  return timezone;
}

function initials(value: string): string {
  const words = value.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "WS";
  return words.slice(0, 2).map((word) => word[0]?.toUpperCase() ?? "").join("");
}

function getImplementationStatus(
  overview: WorkspaceSettingsV2Overview | null,
  section: SectionDefinition,
): ImplementationStatus {
  if (!overview) return "unknown";
  if (section.id === "overview") return "operational";
  if (!section.implementationKey) return "unknown";
  return overview.implementation_status[section.implementationKey] ?? "unknown";
}

function implementationStatusLabel(status: ImplementationStatus): string {
  switch (status) {
    case "operational": return "Operational";
    case "partial": return "Partial implementation";
    case "planned": return "Planned implementation";
    default: return "Status unavailable";
  }
}

function implementationStatusTone(status: ImplementationStatus): "success" | "warning" | "neutral" {
  if (status === "operational") return "success";
  if (status === "partial" || status === "planned") return "warning";
  return "neutral";
}

function settingsAuditTitle(eventType: string, configurationGroup: string | null): string {
  if (eventType === "workspace.settings.identity.updated") return "Workspace identity updated";
  if (eventType === "workspace.settings.regional.updated") return "Regional & reporting settings updated";
  if (eventType === "workspace.lifecycle.requested") return "Workspace lifecycle request created";
  if (eventType === "workspace.lifecycle.assessed") return "Workspace lifecycle assessment recorded";
  if (eventType === "workspace.lifecycle.approval_recorded") return "Workspace lifecycle decision recorded";
  if (eventType === "workspace.lifecycle.approval_revalidation_blocked") return "Lifecycle approval withheld after revalidation";
  if (eventType === "workspace.lifecycle.transition_executed") return "Workspace lifecycle transition executed";
  if (eventType === "workspace.lifecycle.decommission_revalidation_blocked") return "Logical decommission withheld after revalidation";
  switch (configurationGroup) {
    case "workspace_identity": return "Workspace identity updated";
    case "regional_reporting": return "Regional & reporting settings updated";
    case "institutional_profile": return "Institutional profile updated";
    case "public_trust_preferences": return "Public trust settings updated";
    case "notifications": return "Notification settings updated";
    case "data_governance": return "Data governance settings updated";
    case "workspace_lifecycle": return "Workspace lifecycle event recorded";
    default: return "Workspace configuration updated";
  }
}

const AUDIT_FIELD_LABELS: Record<string, string> = {
  name: "Workspace name",
  description: "Workspace description",
  timezone: "Display timezone",
  language: "Display language / locale",
  date_format: "Date format",
  legal_entity_name: "Legal entity name",
  legal_entity_type: "Legal entity type",
  registration_jurisdiction: "Registration jurisdiction",
  registration_authority: "Registration authority",
  registration_number: "Registration number",
  incorporation_date: "Incorporation date",
  institution_type: "Institutional category",
  industry_sector: "Industry sector",
  activity_description: "Institutional activity",
  brand_name: "Brand name",
  website_url: "Official website",
  tagline: "Brand tagline",
  primary_brand_color: "Primary brand color",
  notifications_enabled: "Workspace notifications",
  in_app_enabled: "In-app inbox channel",
  email_enabled: "Email delivery channel",
};

function formatAuditValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not set";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return "Updated";
}

function StatusPill({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "success" | "warning" | "neutral";
}) {
  const tones = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-800",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
    neutral: "border-slate-200 bg-slate-100 text-slate-600",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[11px] font-semibold tracking-wide ${tones[tone]}`}>
      {children}
    </span>
  );
}

function OverviewMetric({
  label,
  value,
  hint,
  icon: Icon,
}: {
  label: string;
  value: string;
  hint: string;
  icon: LucideIcon;
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm shadow-slate-950/[0.02]">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</p>
          <p className="mt-3 break-words text-xl font-semibold tracking-tight text-slate-950">{value}</p>
          <p className="mt-2 text-xs leading-5 text-slate-500">{hint}</p>
        </div>
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-700">
          <Icon size={18} strokeWidth={1.8} />
        </span>
      </div>
    </div>
  );
}


const EMPTY_INSTITUTIONAL_PROFILE: WorkspaceInstitutionalProfileFields = {
  legal_entity_name: null,
  legal_entity_type: null,
  registration_jurisdiction: null,
  registration_authority: null,
  registration_number: null,
  incorporation_date: null,
  institution_type: null,
  industry_sector: null,
  activity_description: null,
  brand_name: null,
  website_url: null,
  tagline: null,
  primary_brand_color: null,
};

function ProfileTextField({
  id, label, value, onChange, placeholder, help, maxLength = 200, type = "text", disabled = false,
}: {
  id: string; label: string; value: string | null; onChange: (value: string) => void;
  placeholder?: string; help?: string; maxLength?: number; type?: "text" | "date" | "url"; disabled?: boolean;
}) {
  return (
    <div>
      <label htmlFor={id} className="mb-2 block text-xs font-semibold text-slate-700">{label}</label>
      <input id={id} type={type} value={value ?? ""} onChange={(event) => onChange(event.target.value)} maxLength={type === "date" ? undefined : maxLength} disabled={disabled} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" placeholder={placeholder} />
      {help ? <p className="mt-1.5 text-[11px] leading-5 text-slate-500">{help}</p> : null}
    </div>
  );
}

export default function WorkspaceSettingsV2Page() {
  const params = useParams();
  const { workspaces, loading: authLoading, updateWorkspaceName } = useAuth();
  const {
    timezone: workspaceTimezone,
    locale: workspaceLocale,
    dateFormat: workspaceDateFormat,
    status: workspaceTimeStatus,
    error: workspaceTimeError,
    setWorkspaceRegionalPreferences,
  } = useWorkspaceTime();

  const workspaceId = useMemo(() => {
    const raw = Array.isArray(params?.workspaceId) ? params.workspaceId[0] : params?.workspaceId;
    const parsed = Number(raw);
    return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
  }, [params]);

  const workspaceMembership = useMemo(
    () => workspaces.find((row) => row.workspace_id === workspaceId) ?? null,
    [workspaceId, workspaces],
  );

  const [activeSection, setActiveSection] = useState<SectionId>("overview");
  const [overview, setOverview] = useState<WorkspaceSettingsV2Overview | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [changeReason, setChangeReason] = useState("");
  const [timezoneDraft, setTimezoneDraft] = useState("UTC");
  const [languageDraft, setLanguageDraft] = useState("English");
  const [dateFormatDraft, setDateFormatDraft] = useState("YYYY-MM-DD");
  const [currencyDraftOverride, setCurrencyDraftOverride] = useState<{ workspaceId: number; value: string } | null>(null);
  const [timezoneChangeReason, setTimezoneChangeReason] = useState("");
  const [institutionalProfile, setInstitutionalProfile] = useState<WorkspaceInstitutionalProfileResponse | null>(null);
  const [institutionalProfileDraft, setInstitutionalProfileDraft] = useState<WorkspaceInstitutionalProfileFields>(EMPTY_INSTITUTIONAL_PROFILE);
  const [institutionalProfileReason, setInstitutionalProfileReason] = useState("");
  const [institutionalProfileLoading, setInstitutionalProfileLoading] = useState(false);
  const [institutionalProfileError, setInstitutionalProfileError] = useState<string | null>(null);
  const [institutionalProfileReloadKey, setInstitutionalProfileReloadKey] = useState(0);
  const [auditPage, setAuditPage] = useState<WorkspaceSettingsV2AuditPage | null>(null);
  const [auditPageNumber, setAuditPageNumber] = useState(1);
  const [auditPageSize, setAuditPageSize] = useState(20);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [auditReloadKey, setAuditReloadKey] = useState(0);
  const [notificationPolicy, setNotificationPolicy] = useState<WorkspaceNotificationPolicyResponse | null>(null);
  const [notificationPolicyDraft, setNotificationPolicyDraft] = useState({ notifications_enabled: true, in_app_enabled: true, email_enabled: false });
  const [notificationPolicyLoading, setNotificationPolicyLoading] = useState(false);
  const [notificationPolicyError, setNotificationPolicyError] = useState<string | null>(null);
  const [notificationPolicyReason, setNotificationPolicyReason] = useState("");
  const [notificationPolicyReloadKey, setNotificationPolicyReloadKey] = useState(0);

  const loadOverview = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true);
    setError(null);
    try {
      const result = await getWorkspaceSettingsV2Overview(workspaceId);
      setOverview(result);
      setName(result.workspace.name ?? "");
      setDescription(result.workspace.description ?? "");
      setTimezoneDraft(result.preferences.timezone || "UTC");
      setLanguageDraft(result.preferences.language || "English");
      setDateFormatDraft(result.preferences.date_format || "YYYY-MM-DD");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load institutional settings.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    if (!authLoading && workspaceMembership && workspaceId) void loadOverview();
  }, [authLoading, workspaceId, workspaceMembership, loadOverview]);

  useEffect(() => {
    if (
      !workspaceId
      || activeSection !== "overview"
      || !overview?.permissions.read_settings_audit
    ) {
      setAuditPage(null);
      setAuditError(null);
      setAuditLoading(false);
      return;
    }

    let cancelled = false;
    setAuditLoading(true);
    setAuditError(null);
    getWorkspaceSettingsV2Audit(workspaceId, auditPageNumber, auditPageSize)
      .then((result) => {
        if (cancelled) return;
        setAuditPage(result);
        if (result.pagination.page !== auditPageNumber) {
          setAuditPageNumber(result.pagination.page);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setAuditError(err instanceof Error ? err.message : "Unable to load the settings audit register.");
        }
      })
      .finally(() => {
        if (!cancelled) setAuditLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [
    workspaceId,
    activeSection,
    overview?.permissions.read_settings_audit,
    overview?.activity.last_settings_change_at,
    auditPageNumber,
    auditPageSize,
    auditReloadKey,
  ]);


  useEffect(() => {
    if (!workspaceId || activeSection !== "profile") return;
    if (!overview?.permissions.read_institutional_profile) {
      setInstitutionalProfile(null);
      setInstitutionalProfileLoading(false);
      setInstitutionalProfileError(null);
      return;
    }
    let cancelled = false;
    setInstitutionalProfileLoading(true);
    setInstitutionalProfileError(null);
    getWorkspaceInstitutionalProfile(workspaceId)
      .then((result) => {
        if (cancelled) return;
        setInstitutionalProfile(result);
        setInstitutionalProfileDraft(result.profile);
      })
      .catch((err) => {
        if (!cancelled) {
          setInstitutionalProfileError(err instanceof Error ? err.message : "Unable to load the institutional profile.");
        }
      })
      .finally(() => {
        if (!cancelled) setInstitutionalProfileLoading(false);
      });
    return () => { cancelled = true; };
  }, [workspaceId, activeSection, overview?.permissions.read_institutional_profile, institutionalProfileReloadKey]);

  useEffect(() => {
    if (!workspaceId || activeSection !== "notifications" || !overview) return;

    let cancelled = false;
    void Promise.resolve()
      .then(() => {
        if (cancelled) return null;
        setNotificationPolicyLoading(true);
        setNotificationPolicyError(null);
        return getWorkspaceNotificationPolicy(workspaceId);
      })
      .then((result) => {
        if (cancelled || !result) return;
        setNotificationPolicy(result);
        setNotificationPolicyDraft({
          notifications_enabled: result.notifications_enabled,
          in_app_enabled: result.in_app_enabled,
          email_enabled: result.email_enabled,
        });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setNotificationPolicyError(
            err instanceof Error
              ? err.message
              : "Unable to load the workspace notification policy.",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setNotificationPolicyLoading(false);
      });

    return () => { cancelled = true; };
  }, [workspaceId, activeSection, overview, notificationPolicyReloadKey]);

  const activeDefinition = SECTIONS.find((section) => section.id === activeSection) ?? SECTIONS[0]!;
  const auditTotalItems = auditPage?.pagination.total_items ?? 0;
  const auditTotalPages = auditPage?.pagination.total_pages ?? 0;
  const auditCurrentPage = auditPage?.pagination.page ?? auditPageNumber;
  const auditFirstItem = auditTotalItems > 0 ? (auditCurrentPage - 1) * auditPageSize + 1 : 0;
  const auditLastItem = Math.min(auditCurrentPage * auditPageSize, auditTotalItems);
  const institutionalProfileChanged = institutionalProfile !== null && (
    Object.keys(EMPTY_INSTITUTIONAL_PROFILE) as Array<keyof WorkspaceInstitutionalProfileFields>
  ).some((field) => (institutionalProfileDraft[field] ?? null) !== (institutionalProfile.profile[field] ?? null));
  const identityChanged = overview !== null && (
    name.trim() !== overview.workspace.name ||
    (description.trim() || "") !== (overview.workspace.description ?? "")
  );
  const notificationPolicyChanged = notificationPolicy !== null && (
    notificationPolicy.notifications_enabled !== notificationPolicyDraft.notifications_enabled ||
    notificationPolicy.in_app_enabled !== notificationPolicyDraft.in_app_enabled ||
    notificationPolicy.email_enabled !== notificationPolicyDraft.email_enabled
  );

  async function submitIdentity(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !overview || !overview.workspace.updated_at || !overview.permissions.manage_identity) return;
    if (!identityChanged || !changeReason.trim()) return;

    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const result = await updateWorkspaceSettingsV2Identity(workspaceId, {
        expected_updated_at: overview.workspace.updated_at,
        change_reason: changeReason.trim(),
        name: name.trim(),
        description: description.trim() || null,
      });
      setOverview(result);
      setName(result.workspace.name);
      setDescription(result.workspace.description ?? "");
      updateWorkspaceName(workspaceId, result.workspace.name);
      setChangeReason("");
      setNotice("Workspace identity updated and recorded in the audit trail.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to save workspace identity.");
      if (err instanceof Error && /stale_workspace_settings|409/i.test(err.message)) {
        void loadOverview();
      }
    } finally {
      setSaving(false);
    }
  }

  const timezoneChanged = overview !== null && timezoneDraft !== overview.preferences.timezone;
  const languageChanged = overview !== null && languageDraft !== overview.preferences.language;
  const dateFormatChanged = overview !== null && dateFormatDraft !== overview.preferences.date_format;
  const currencyDraft = currencyDraftOverride?.workspaceId === workspaceId
    ? currencyDraftOverride.value
    : overview?.preferences.currency ?? "USD";
  const currencyChanged = overview !== null && currencyDraft !== overview.preferences.currency;
  const currencyDraftValid = /^[A-Za-z]{3}$/.test(currencyDraft);
  const regionalSettingsChanged = timezoneChanged || languageChanged || dateFormatChanged || currencyChanged;

  async function submitRegionalSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !overview || !overview.permissions.manage_regional_reporting) return;
    if (!regionalSettingsChanged || timezoneChangeReason.trim().length < 5 || (currencyChanged && !currencyDraftValid)) return;

    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const result = await updateWorkspaceSettingsV2Regional(workspaceId, {
        expected_preferences_updated_at: overview.preferences.updated_at,
        change_reason: timezoneChangeReason.trim(),
        ...(timezoneChanged ? { timezone: timezoneDraft } : {}),
        ...(languageChanged ? { language: languageDraft } : {}),
        ...(dateFormatChanged ? { date_format: dateFormatDraft } : {}),
        ...(currencyChanged ? { currency: currencyDraft.trim().toUpperCase() } : {}),
      });
      setOverview(result);
      setTimezoneDraft(result.preferences.timezone);
      setLanguageDraft(result.preferences.language);
      setDateFormatDraft(result.preferences.date_format);
      setCurrencyDraftOverride({ workspaceId, value: result.preferences.currency });
      setWorkspaceRegionalPreferences({
        timezone: result.preferences.timezone,
        currency: result.preferences.currency,
        language: result.preferences.language,
        dateFormat: result.preferences.date_format,
        updatedAt: result.preferences.updated_at,
      });
      setTimezoneChangeReason("");
      setNotice("Regional and reporting preferences updated and recorded in the audit trail.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to save regional display preferences.");
      if (err instanceof Error && /stale_workspace_regional_settings|409/i.test(err.message)) {
        void loadOverview();
      }
    } finally {
      setSaving(false);
    }
  }


  async function submitNotificationPolicy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !notificationPolicy || !overview?.permissions.manage_notifications) return;
    if (!notificationPolicyChanged || notificationPolicyReason.trim().length < 5) return;

    setSaving(true);
    setError(null);
    setNotice(null);
    setNotificationPolicyError(null);
    const payload = {
      expected_version: notificationPolicy.policy_version,
      change_reason: notificationPolicyReason.trim(),
      ...(notificationPolicyDraft.notifications_enabled !== notificationPolicy.notifications_enabled
        ? { notifications_enabled: notificationPolicyDraft.notifications_enabled } : {}),
      ...(notificationPolicyDraft.in_app_enabled !== notificationPolicy.in_app_enabled
        ? { in_app_enabled: notificationPolicyDraft.in_app_enabled } : {}),
      ...(notificationPolicyDraft.email_enabled !== notificationPolicy.email_enabled
        ? { email_enabled: notificationPolicyDraft.email_enabled } : {}),
    };

    try {
      const result = await updateWorkspaceNotificationPolicy(workspaceId, payload);
      setNotificationPolicy(result);
      setNotificationPolicyDraft({
        notifications_enabled: result.notifications_enabled,
        in_app_enabled: result.in_app_enabled,
        email_enabled: result.email_enabled,
      });
      setNotificationPolicyReason("");
      setNotice("Workspace notification policy updated and recorded in the Settings audit trail.");
      void loadOverview();
    } catch (err) {
      setNotificationPolicyError(
        err instanceof Error ? err.message : "Unable to save the workspace notification policy.",
      );
      if (err instanceof Error && /409|notification_policy_conflict/i.test(err.message)) {
        setNotificationPolicyReloadKey((value) => value + 1);
      }
    } finally {
      setSaving(false);
    }
  }

  async function submitInstitutionalProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !institutionalProfile || !overview?.permissions.manage_institutional_profile) return;
    if (!institutionalProfileChanged || institutionalProfileReason.trim().length < 5) return;

    setSaving(true);
    setError(null);
    setNotice(null);
    setInstitutionalProfileError(null);
    try {
      const payload = buildWorkspaceInstitutionalProfileUpdate(
        institutionalProfileDraft,
        institutionalProfile.version,
        institutionalProfileReason.trim(),
      );
      const result = await updateWorkspaceInstitutionalProfile(workspaceId, payload);
      setInstitutionalProfile(result);
      setInstitutionalProfileDraft(result.profile);
      setInstitutionalProfileReason("");
      setNotice("Institutional profile updated and recorded in the audit trail.");
      setAuditReloadKey((value) => value + 1);
      await loadOverview();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Unable to save the institutional profile.";
      setInstitutionalProfileError(message);
      if (/stale_institutional_profile|409/i.test(message)) {
        setInstitutionalProfileReloadKey((value) => value + 1);
      }
    } finally {
      setSaving(false);
    }
  }

  if (authLoading) {
    return (
      <>
        <Navbar workspaceId={workspaceId ?? undefined} />
        <main className="mx-auto max-w-[1480px] px-5 py-10 sm:px-8">
          <div className="animate-pulse rounded-3xl border border-slate-200 bg-white p-8">
            <div className="h-3 w-40 rounded bg-slate-200" />
            <div className="mt-5 h-8 w-80 max-w-full rounded bg-slate-200" />
            <div className="mt-3 h-4 w-[32rem] max-w-full rounded bg-slate-100" />
            <div className="mt-10 grid gap-4 md:grid-cols-3"><div className="h-32 rounded-2xl bg-slate-100" /><div className="h-32 rounded-2xl bg-slate-100" /><div className="h-32 rounded-2xl bg-slate-100" /></div>
          </div>
        </main>
      </>
    );
  }

  if (!workspaceId || !workspaceMembership) {
    return (
      <>
        <Navbar workspaceId={workspaceId ?? undefined} />
        <main className="mx-auto max-w-[960px] px-5 py-12 sm:px-8">
          <section role="alert" className="rounded-2xl border border-amber-200 bg-white p-7 shadow-sm">
            <div className="flex items-start gap-3">
              <LockKeyhole size={20} className="mt-0.5 shrink-0 text-amber-700" />
              <div>
                <h1 className="text-lg font-semibold text-slate-950">Workspace access unavailable</h1>
                <p className="mt-2 text-sm leading-6 text-slate-600">
                  This workspace could not be confirmed in your active workspace memberships. Verify the workspace URL or contact an authorized workspace administrator.
                </p>
              </div>
            </div>
          </section>
        </main>
      </>
    );
  }

  if (loading && !overview) {
    return (
      <>
        <Navbar workspaceId={workspaceId ?? undefined} />
        <main className="mx-auto max-w-[1480px] px-5 py-10 sm:px-8">
          <div className="animate-pulse rounded-3xl border border-slate-200 bg-white p-8">
            <div className="h-3 w-40 rounded bg-slate-200" />
            <div className="mt-5 h-8 w-80 max-w-full rounded bg-slate-200" />
            <div className="mt-3 h-4 w-[32rem] max-w-full rounded bg-slate-100" />
            <div className="mt-10 grid gap-4 md:grid-cols-3"><div className="h-32 rounded-2xl bg-slate-100" /><div className="h-32 rounded-2xl bg-slate-100" /><div className="h-32 rounded-2xl bg-slate-100" /></div>
          </div>
        </main>
      </>
    );
  }

  return (
    <>
      <Navbar workspaceId={workspaceId ?? undefined} />
      <main className="mx-auto max-w-[1480px] px-4 pb-16 pt-7 sm:px-7 lg:px-9">
        <header className="mb-7 flex flex-col gap-4 border-b border-slate-200 pb-6 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">
              <span>Trading Truth Layer</span><span className="text-slate-300">/</span><span>Workspace control plane</span>
            </div>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight text-slate-950 sm:text-[2.1rem]">Institutional Settings</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
              Govern the identity, operating configuration and institutional presentation of this workspace.
            </p>
          </div>
          <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-950 text-sm font-semibold text-white">
              {initials(overview?.workspace.name ?? "Workspace")}
            </span>
            <div className="min-w-0">
              <p className="max-w-[240px] truncate text-sm font-semibold text-slate-900">{overview?.workspace.name ?? "Workspace"}</p>
              <p className="mt-0.5 text-[11px] text-slate-500">Workspace ID · {overview?.workspace.workspace_id ?? workspaceId ?? "—"}</p>
            </div>
          </div>
        </header>

        {error ? (
          <div role="alert" className="mb-5 flex items-start gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
            <CircleHelp size={18} className="mt-0.5 shrink-0" />
            <div className="min-w-0 flex-1">{error}</div>
            <button type="button" onClick={() => void loadOverview()} className="font-semibold underline underline-offset-2">Retry</button>
          </div>
        ) : null}
        {notice ? (
          <div role="status" className="mb-5 flex items-center gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">
            <CheckCircle2 size={17} />{notice}
          </div>
        ) : null}
        {workspaceTimeStatus !== "ready" ? (
          <div role="status" className="mb-5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-900">
            {workspaceTimeStatus === "loading"
              ? "Loading the canonical workspace timezone. Workspace date displays use UTC until the setting is available."
              : `The canonical workspace timezone could not be loaded. Workspace date displays are using UTC as a safe fallback. ${workspaceTimeError ?? ""}`}
          </div>
        ) : null}

        <div className="grid items-start gap-6 lg:grid-cols-[270px_minmax(0,1fr)]">
          <aside className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-200 px-5 py-4">
              <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">Configuration</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">Workspace settings</p>
            </div>
            <nav aria-label="Settings sections" className="space-y-1 p-2">
              {SECTIONS.map((section) => {
                const Icon = section.icon;
                const selected = activeSection === section.id;
                return (
                  <button
                    key={section.id}
                    type="button"
                    onClick={() => { setActiveSection(section.id); setError(null); setNotice(null); }}
                    className={`flex w-full items-start gap-3 rounded-xl px-3 py-3 text-left transition ${selected ? "bg-slate-950 text-white shadow-sm" : "text-slate-700 hover:bg-slate-50"}`}
                    aria-current={selected ? "page" : undefined}
                  >
                    <Icon size={17} className={`mt-0.5 shrink-0 ${selected ? "text-white" : "text-slate-500"}`} />
                    <span className="min-w-0 flex-1">
                      <span className="block text-xs font-semibold leading-5">{section.label}</span>
                      <span className={`mt-0.5 block text-[10px] leading-4 ${selected ? "text-slate-300" : "text-slate-500"}`}>
                        {implementationStatusLabel(getImplementationStatus(overview, section))}
                      </span>
                    </span>
                    {getImplementationStatus(overview, section) !== "unknown" ? (
                      <span className={`mt-1 h-1.5 w-1.5 rounded-full ${
                        getImplementationStatus(overview, section) === "operational"
                          ? (selected ? "bg-emerald-300" : "bg-emerald-500")
                          : (selected ? "bg-amber-300" : "bg-amber-500")
                      }`} />
                    ) : null}
                  </button>
                );
              })}
            </nav>
            <div className="border-t border-slate-200 bg-slate-50 px-4 py-3">
              <p className="text-[10px] leading-5 text-slate-500">Access is governed by workspace membership and workspace permissions. This page does not manage members, roles, account security, billing or entitlements.</p>
            </div>
          </aside>

          <section className="min-w-0 space-y-6">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">{activeDefinition.label}</p>
                  <h2 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">{activeSection === "overview" ? "Workspace configuration" : activeDefinition.label}</h2>
                  <p className="mt-1 text-sm leading-6 text-slate-600">{activeDefinition.description}</p>
                </div>
                {activeSection !== "overview" ? (
                  <StatusPill tone={implementationStatusTone(getImplementationStatus(overview, activeDefinition))}>
                    {implementationStatusLabel(getImplementationStatus(overview, activeDefinition))}
                  </StatusPill>
                ) : null}
              </div>

              {activeSection === "overview" && overview ? (
                <div className="mt-7 space-y-7">
                  <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                    <OverviewMetric label="Workspace identity" value={overview.workspace.name || "Incomplete"} hint="Canonical workspace identity" icon={Building2} />
                    <OverviewMetric label="Regional defaults" value={overview.preferences.currency} hint={`${overview.preferences.timezone} · ${overview.preferences.date_format}`} icon={Globe2} />
                    <OverviewMetric
                      label="Configuration activity"
                      value={overview.permissions.read_settings_audit
                        ? (overview.activity.last_settings_change_at
                          ? formatDate(overview.activity.last_settings_change_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)
                          : "No recorded changes")
                        : "Restricted"}
                      hint={overview.permissions.read_settings_audit
                        ? "Most recent audited settings change"
                        : "Administrative audit access is required to view this activity"}
                      icon={Clock3}
                    />
                  </div>
                  <div>
                    <div className="mb-3 flex items-center justify-between gap-3">
                      <h3 className="text-sm font-semibold text-slate-900">Configuration domains</h3>
                      <span className="text-[11px] text-slate-500">Implementation status</span>
                    </div>
                    <div className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                      {SECTIONS.filter((section) => section.id !== "overview").map((section) => (
                        <button key={section.id} type="button" onClick={() => setActiveSection(section.id)} className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50">
                          <span className="min-w-0 flex-1">
                            <span className="block text-xs font-semibold text-slate-800">{section.label}</span>
                            <span className="mt-0.5 block text-[11px] text-slate-500">{section.description}</span>
                          </span>
                          <StatusPill tone={implementationStatusTone(getImplementationStatus(overview, section))}>
                            {implementationStatusLabel(getImplementationStatus(overview, section))}
                          </StatusPill>
                          <ArrowRight size={15} className="text-slate-400" />
                        </button>
                      ))}
                    </div>
                  </div>
                  {overview.activity.settings_change_history_visible ? (
                    <div className="rounded-xl border border-slate-200 bg-white">
                      <div className="flex flex-col gap-1 border-b border-slate-200 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                          <h3 className="text-sm font-semibold text-slate-900">Workspace configuration change register</h3>
                          <p className="mt-0.5 text-[11px] text-slate-500">Audited configuration changes for this workspace</p>
                        </div>
                        <StatusPill tone="success">Audit access available</StatusPill>
                      </div>
                      {auditError ? (
                        <div role="alert" className="flex items-center justify-between gap-3 border-b border-rose-100 bg-rose-50 px-4 py-3 text-xs text-rose-800">
                          <span>{auditError}</span>
                          <button type="button" onClick={() => setAuditReloadKey((value) => value + 1)} className="font-semibold underline">Retry</button>
                        </div>
                      ) : null}
                      {auditLoading && !auditPage ? (
                        <p role="status" className="px-4 py-5 text-xs text-slate-500">Loading audited configuration changes…</p>
                      ) : null}
                      {auditPage?.items.length ? (
                        <div className="divide-y divide-slate-100">
                          {auditPage.items.map((change) => {
                            const changedFields = Object.keys(AUDIT_FIELD_LABELS).filter((field) =>
                              Object.prototype.hasOwnProperty.call(change.old_state, field)
                              || Object.prototype.hasOwnProperty.call(change.new_state, field)
                            ).filter((field) => change.old_state[field] !== change.new_state[field]);
                            return (
                              <div key={change.event_id} className="grid gap-2 px-4 py-3 md:grid-cols-[minmax(0,1fr)_auto]">
                                <div className="min-w-0">
                                  <p className="text-xs font-semibold text-slate-900">
                                    {settingsAuditTitle(change.event_type, change.configuration_group)}
                                  </p>
                                  {changedFields.length ? changedFields.map((field) => (
                                    <p key={field} className="mt-1 break-words text-[11px] leading-5 text-slate-600">
                                      {AUDIT_FIELD_LABELS[field]}: <span className="text-slate-500">{formatAuditValue(change.old_state[field])}</span>
                                      <span className="px-1 text-slate-400">→</span>
                                      <span className="font-medium text-slate-800">{formatAuditValue(change.new_state[field])}</span>
                                    </p>
                                  )) : (
                                    <p className="mt-1 text-[11px] leading-5 text-slate-500">
                                      Configuration event recorded. Field-level values are not exposed in this register.
                                    </p>
                                  )}
                                  {change.configuration_group ? (
                                    <p className="mt-1 text-[10px] text-slate-400">Configuration group · {change.configuration_group.replace(/_/g, " ")}</p>
                                  ) : null}
                                  {change.change_reason ? <p className="mt-1 text-[11px] leading-5 text-slate-500">Reason: {change.change_reason}</p> : null}
                                </div>
                                <div className="text-left md:text-right">
                                  <p className="text-[11px] font-medium text-slate-700">{formatDate(change.occurred_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</p>
                                  <p className="mt-1 text-[10px] text-slate-500">Actor ID · {change.actor_id ?? "Not recorded"}</p>
                                  <p className="mt-1 font-mono text-[10px] text-slate-400">Event #{change.event_id}</p>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      ) : !auditLoading && !auditError ? (
                        <p className="px-4 py-5 text-xs leading-5 text-slate-500">No configuration changes have been recorded yet.</p>
                      ) : null}
                      {auditPage && auditTotalItems > 0 ? (
                        <div className="flex flex-col gap-3 border-t border-slate-200 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                          <p className="text-[11px] text-slate-500">
                            Showing <span className="font-semibold text-slate-700">{auditFirstItem}–{auditLastItem}</span> of <span className="font-semibold text-slate-700">{auditTotalItems}</span> changes
                          </p>
                          <div className="flex flex-wrap items-center gap-2">
                            <label className="flex items-center gap-2 text-[11px] text-slate-500">
                              Rows per page
                              <select
                                aria-label="Audit rows per page"
                                value={auditPageSize}
                                onChange={(event) => { setAuditPageSize(Number(event.target.value)); setAuditPageNumber(1); }}
                                className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs text-slate-700"
                              >
                                <option value={10}>10</option>
                                <option value={20}>20</option>
                                <option value={50}>50</option>
                              </select>
                            </label>
                            <span className="px-1 text-[11px] text-slate-500">Page {auditCurrentPage} of {Math.max(auditTotalPages, 1)}</span>
                            <button type="button" aria-label="First audit page" title="First page" disabled={!auditPage.pagination.has_previous} onClick={() => setAuditPageNumber(1)} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40">First</button>
                            <button type="button" aria-label="Previous audit page" title="Previous page" disabled={!auditPage.pagination.has_previous} onClick={() => setAuditPageNumber(Math.max(1, auditCurrentPage - 1))} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40">Previous</button>
                            <button type="button" aria-label="Next audit page" title="Next page" disabled={!auditPage.pagination.has_next} onClick={() => setAuditPageNumber(Math.min(auditTotalPages, auditCurrentPage + 1))} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40">Next</button>
                            <button type="button" aria-label="Last audit page" title="Last page" disabled={!auditPage.pagination.has_next} onClick={() => setAuditPageNumber(auditTotalPages)} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40">Last</button>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  ) : (
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <div className="flex items-start gap-3">
                        <Activity size={18} className="mt-0.5 text-slate-600" />
                        <div>
                          <p className="text-xs font-semibold text-slate-900">Institutional configuration record</p>
                          <p className="mt-1 text-xs leading-5 text-slate-600">Workspace configuration changes are audited. Viewing the change register requires administrative audit access.</p>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              ) : null}

              {activeSection === "identity" && overview ? (
                <div className="mt-7">
                  <div className="mb-5 grid gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <p className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">Workspace identifier</p>
                      <p className="mt-2 font-mono text-sm font-semibold text-slate-900">{overview.workspace.workspace_id}</p>
                      <p className="mt-1 text-[11px] text-slate-500">Immutable system identifier</p>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <p className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">Created</p>
                      <p className="mt-2 text-sm font-semibold text-slate-900">{formatDate(overview.workspace.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</p>
                      <p className="mt-1 text-[11px] text-slate-500">Original workspace creation time</p>
                    </div>
                  </div>
                  <form onSubmit={submitIdentity} className="space-y-5">
                    <div>
                      <label htmlFor="settings-workspace-name" className="mb-2 block text-xs font-semibold text-slate-700">Workspace name</label>
                      <input id="settings-workspace-name" value={name} onChange={(event) => setName(event.target.value)} maxLength={200} required disabled={!overview.permissions.manage_identity || saving} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" />
                      <p className="mt-1.5 text-[11px] text-slate-500">The canonical display name used throughout this workspace.</p>
                    </div>
                    <div>
                      <label htmlFor="settings-workspace-description" className="mb-2 block text-xs font-semibold text-slate-700">Workspace description</label>
                      <textarea id="settings-workspace-description" value={description} onChange={(event) => setDescription(event.target.value)} maxLength={1000} rows={4} disabled={!overview.permissions.manage_identity || saving} className="w-full resize-y rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm leading-6 text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" placeholder="Describe the purpose and institutional scope of this workspace." />
                      <p className="mt-1.5 text-[11px] text-slate-500">Maximum 1,000 characters. Leave blank to clear the description.</p>
                    </div>
                    {overview.permissions.manage_identity ? (
                      <div>
                        <label htmlFor="settings-change-reason" className="mb-2 block text-xs font-semibold text-slate-700">Reason for change <span className="font-normal text-slate-500">(required for the audit record)</span></label>
                        <input id="settings-change-reason" value={changeReason} onChange={(event) => setChangeReason(event.target.value)} minLength={5} maxLength={500} required disabled={saving} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" placeholder="Explain why this institutional identity change is required." />
                      </div>
                    ) : (
                      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-900">You have read access to workspace settings but do not have permission to manage workspace identity. Contact an authorized institutional governor to request this change.</div>
                    )}
                    <div className="flex flex-col gap-3 border-t border-slate-200 pt-5 sm:flex-row sm:items-center sm:justify-between">
                      <p className="text-[11px] text-slate-500">Last updated · {formatDate(overview.workspace.updated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</p>
                      {overview.permissions.manage_identity ? (
                        <button type="submit" disabled={!identityChanged || !changeReason.trim() || saving} className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-5 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300">
                          <Save size={15} />{saving ? "Saving changes…" : "Save identity changes"}
                        </button>
                      ) : null}
                    </div>
                  </form>
                </div>
              ) : null}

              {activeSection === "regional" && overview ? (
                <div className="mt-7 space-y-6">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                    <p className="text-xs font-semibold text-slate-900">Workspace regional presentation defaults</p>
                    <p className="mt-1 text-xs leading-5 text-slate-600">Timezone controls how event instants are displayed. Language / locale controls language-aware presentation conventions. Date format controls calendar-date ordering and labels. These preferences do not rewrite source timestamps, evidence timezones, historical observations or stored UTC instants.</p>
                    <p className="mt-2 text-[11px] text-slate-500">Current settings: <span className="font-semibold text-slate-800">{overview.preferences.timezone}</span> · <span className="font-semibold text-slate-800">{overview.preferences.language}</span> · <span className="font-semibold text-slate-800">{overview.preferences.date_format}</span></p>
                  </div>
                  <form onSubmit={submitRegionalSettings} className="space-y-5">
                    <div>
                      <label htmlFor="settings-workspace-timezone" className="mb-2 block text-xs font-semibold text-slate-700">Workspace display timezone</label>
                      <select id="settings-workspace-timezone" value={timezoneDraft} onChange={(event) => setTimezoneDraft(event.target.value)} disabled={!overview.permissions.manage_regional_reporting || saving} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100">
                        {TIMEZONE_OPTIONS.map((zone) => <option key={zone} value={zone}>{timezoneOptionLabel(zone)}</option>)}
                        {timezoneDraft && !TIMEZONE_OPTIONS.includes(timezoneDraft) ? <option value={timezoneDraft}>{timezoneDraft}</option> : null}
                      </select>
                      <p className="mt-1.5 text-[11px] text-slate-500">UTC and GMT both use zero offset. GMT is stored as Etc/GMT; other selections use their IANA timezone identifier, including daylight-saving rules where applicable.</p>
                    </div>
                    <div>
                      <label htmlFor="settings-workspace-reporting-currency" className="mb-2 block text-xs font-semibold text-slate-700">Workspace reporting currency</label>
                      <input id="settings-workspace-reporting-currency" type="text" inputMode="text" autoCapitalize="characters" autoComplete="off" spellCheck={false} maxLength={3} value={currencyDraft} onChange={(event) => { if (workspaceId !== null) setCurrencyDraftOverride({ workspaceId, value: event.target.value.toUpperCase() }); }} disabled={!overview.permissions.manage_regional_reporting || saving} aria-describedby="settings-workspace-reporting-currency-help" className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm uppercase tracking-wider text-slate-900 outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" placeholder="USD" />
                      <p id="settings-workspace-reporting-currency-help" className="mt-1.5 text-[11px] leading-5 text-slate-500">Enter a three-letter ASCII currency code. This selects the workspace reporting denomination; it does not confirm CNS V2 rate availability or trigger normalization.</p>
                    </div>
                    <div className="grid gap-5 md:grid-cols-2">
                      <div>
                        <label htmlFor="settings-workspace-language" className="mb-2 block text-xs font-semibold text-slate-700">Display language / regional locale</label>
                        <select id="settings-workspace-language" value={languageDraft} onChange={(event) => setLanguageDraft(event.target.value)} disabled={!overview.permissions.manage_regional_reporting || saving} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100">
                          {WORKSPACE_LANGUAGE_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                          {!WORKSPACE_LANGUAGE_OPTIONS.some((option) => option.value === languageDraft) ? <option value={languageDraft}>{languageDraft} (existing value)</option> : null}
                        </select>
                        <p className="mt-1.5 text-[11px] text-slate-500">New selections use standard BCP-47 locale identifiers. Existing legacy values remain unchanged until explicitly replaced.</p>
                      </div>
                      <div>
                        <label htmlFor="settings-workspace-date-format" className="mb-2 block text-xs font-semibold text-slate-700">Calendar date format</label>
                        <select id="settings-workspace-date-format" value={dateFormatDraft} onChange={(event) => setDateFormatDraft(event.target.value)} disabled={!overview.permissions.manage_regional_reporting || saving} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100">
                          {WORKSPACE_DATE_FORMAT_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                          {!WORKSPACE_DATE_FORMAT_OPTIONS.some((option) => option.value === dateFormatDraft) ? <option value={dateFormatDraft}>{dateFormatDraft} (existing value)</option> : null}
                        </select>
                        <p className="mt-1.5 text-[11px] text-slate-500">Applies to calendar-date presentation. It does not change the underlying date or timestamp.</p>
                      </div>
                    </div>
                    {overview.permissions.manage_regional_reporting ? (
                      <div>
                        <label htmlFor="settings-timezone-reason" className="mb-2 block text-xs font-semibold text-slate-700">Reason for change <span className="font-normal text-slate-500">(required for the audit record)</span></label>
                        <input id="settings-timezone-reason" value={timezoneChangeReason} onChange={(event) => setTimezoneChangeReason(event.target.value)} minLength={5} maxLength={500} required disabled={saving} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" placeholder="Explain why these workspace regional presentation settings are changing." />
                      </div>
                    ) : (
                      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-900">You can view regional settings but do not have permission to change workspace regional presentation preferences. Contact an Institutional Governor.</div>
                    )}
                    <div className="flex flex-col gap-3 border-t border-slate-200 pt-5 sm:flex-row sm:items-center sm:justify-between">
                      <p className="text-[11px] text-slate-500">Last updated · {formatDate(overview.preferences.updated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</p>
                      {overview.permissions.manage_regional_reporting ? (
                        <button type="submit" disabled={!regionalSettingsChanged || timezoneChangeReason.trim().length < 5 || saving || (currencyChanged && !currencyDraftValid)} className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-5 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300">
                          <Save size={15} />{saving ? "Saving changes…" : "Save regional settings"}
                        </button>
                      ) : null}
                    </div>
                  </form>
                </div>
              ) : null}


              {activeSection === "notifications" && overview ? (
                <div className="mt-7 space-y-6">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                    <p className="text-xs font-semibold text-slate-900">Workspace notification policy</p>
                    <p className="mt-1 text-xs leading-5 text-slate-600">
                      These settings define the maximum channels the workspace permits. A member’s personal preferences may further restrict delivery, but cannot override a workspace restriction. Mandatory account-security communications remain governed by Authentication and are not controlled here.
                    </p>
                    <p className="mt-2 text-[11px] leading-5 text-slate-500">
                      Email delivery requires both workspace permission and the recipient’s explicit opt-in. Enabling email here does not send a message or activate a delivery worker.
                    </p>
                  </div>
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                    <p className="text-xs font-semibold text-amber-950">Workspace email notifications are currently disabled</p>
                    <p className="mt-1 text-xs leading-5 text-amber-900">Workspace-generated email notifications are paused platform-wide. In-app inbox notifications remain available according to the workspace and member settings. This pause does not affect mandatory account-security communications, which are managed separately by Authentication. Existing member email preferences are preserved and will not trigger a backlog when email delivery is re-enabled.</p>
                  </div>

                  {notificationPolicyError ? (
                    <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
                      <span>{notificationPolicyError}</span>
                      <button type="button" onClick={() => setNotificationPolicyReloadKey((value) => value + 1)} className="font-semibold underline">Retry</button>
                    </div>
                  ) : null}

                  {notificationPolicyLoading ? (
                    <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 p-5 text-xs text-slate-500">Loading workspace notification policy…</div>
                  ) : notificationPolicy ? (
                    <form onSubmit={submitNotificationPolicy} className="space-y-5">
                      <div className="space-y-3">
                        <label className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4">
                          <input
                            type="checkbox"
                            checked={notificationPolicyDraft.notifications_enabled}
                            onChange={(event) => setNotificationPolicyDraft((current) => ({ ...current, notifications_enabled: event.target.checked }))}
                            disabled={!overview.permissions.manage_notifications || saving}
                            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-950 focus:ring-slate-500 disabled:opacity-50"
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block text-xs font-semibold text-slate-900">Enable workspace notifications</span>
                            <span className="mt-1 block text-[11px] leading-5 text-slate-500">Master workspace control. When disabled, Notifications V2 suppresses new in-app and email delivery for this workspace.</span>
                          </span>
                          <StatusPill tone={notificationPolicyDraft.notifications_enabled ? "success" : "warning"}>{notificationPolicyDraft.notifications_enabled ? "Enabled" : "Disabled"}</StatusPill>
                        </label>

                        <label className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4">
                          <input
                            type="checkbox"
                            checked={notificationPolicyDraft.in_app_enabled}
                            onChange={(event) => setNotificationPolicyDraft((current) => ({ ...current, in_app_enabled: event.target.checked }))}
                            disabled={!overview.permissions.manage_notifications || saving || !notificationPolicyDraft.notifications_enabled}
                            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-950 focus:ring-slate-500 disabled:opacity-50"
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block text-xs font-semibold text-slate-900">Permit in-app inbox notifications</span>
                            <span className="mt-1 block text-[11px] leading-5 text-slate-500">Allows eligible source events to create recipient-specific items in members’ workspace inboxes.</span>
                          </span>
                          <StatusPill tone={notificationPolicyDraft.in_app_enabled && notificationPolicyDraft.notifications_enabled ? "success" : "warning"}>{notificationPolicyDraft.in_app_enabled && notificationPolicyDraft.notifications_enabled ? "Permitted" : "Restricted"}</StatusPill>
                        </label>

                        <label className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4">
                          <input
                            type="checkbox"
                            checked={notificationPolicyDraft.email_enabled}
                            onChange={(event) => setNotificationPolicyDraft((current) => ({ ...current, email_enabled: event.target.checked }))}
                            disabled={!overview.permissions.manage_notifications || saving || !notificationPolicyDraft.notifications_enabled || !notificationPolicy.email_delivery_available}
                            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-950 focus:ring-slate-500 disabled:opacity-50"
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block text-xs font-semibold text-slate-900">Permit email notification delivery</span>
                            <span className="mt-1 block text-[11px] leading-5 text-slate-500">{notificationPolicy.email_delivery_available ? "Each recipient must separately opt in, be an active workspace member and have a verified email address." : "Disabled platform-wide. Workspaces cannot enable email notifications while this platform pause is active; member preferences are retained."}</span>
                          </span>
                          <StatusPill tone={notificationPolicy.email_delivery_available && notificationPolicyDraft.email_enabled && notificationPolicyDraft.notifications_enabled ? "success" : "warning"}>{notificationPolicy.email_delivery_available && notificationPolicyDraft.email_enabled && notificationPolicyDraft.notifications_enabled ? "Permitted" : "Disabled"}</StatusPill>
                        </label>
                      </div>

                      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                        <p className="text-xs font-semibold text-amber-950">Policy scope still being completed</p>
                        <p className="mt-1 text-xs leading-5 text-amber-900">
                          Category-level subscriptions, role-based recipient eligibility and routing rules are not exposed in this release. They require approved source-domain event categories and a separately validated recipient-routing contract. No unapproved event types or role mappings are created here.
                        </p>
                      </div>

                      {overview.permissions.manage_notifications ? (
                        <div>
                          <label htmlFor="settings-notifications-reason" className="mb-2 block text-xs font-semibold text-slate-700">Reason for change <span className="font-normal text-slate-500">(required for the audit record)</span></label>
                          <input
                            id="settings-notifications-reason"
                            value={notificationPolicyReason}
                            onChange={(event) => setNotificationPolicyReason(event.target.value)}
                            minLength={5}
                            maxLength={500}
                            required
                            disabled={saving}
                            className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100"
                            placeholder="Explain why the workspace notification policy is changing."
                          />
                        </div>
                      ) : (
                        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-900">You can view the workspace notification policy but do not have the WORKSPACE_SETTINGS_MANAGE capability required to change it. Contact an authorized workspace administrator.</div>
                      )}

                      <div className="flex flex-col gap-3 border-t border-slate-200 pt-5 sm:flex-row sm:items-center sm:justify-between">
                        <p className="text-[11px] text-slate-500">Policy version · {notificationPolicy.policy_version} · Last updated · {formatDate(notificationPolicy.updated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</p>
                        {overview.permissions.manage_notifications ? (
                          <button type="submit" disabled={!notificationPolicyChanged || notificationPolicyReason.trim().length < 5 || saving} className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-5 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300">
                            <Save size={15} />{saving ? "Saving changes…" : "Save notification policy"}
                          </button>
                        ) : null}
                      </div>
                    </form>
                  ) : null}
                </div>
              ) : null}

              {activeSection === "governance" && overview ? (
                <DataGovernancePanel workspaceId={overview.workspace.workspace_id} />
              ) : null}

              {activeSection === "public-trust" && workspaceId ? (
                <div className="space-y-6"><WorkspacePublicTrustPreferencesControls workspaceId={workspaceId} canManage={overview?.permissions.manage_public_trust === true} /><PublicTrustSettingsPanel key={workspaceId} workspaceId={workspaceId} /></div>
              ) : null}

              {activeSection === "profile" && overview ? (
                <div className="mt-7 space-y-6">
                  {institutionalProfileError ? (
                    <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
                      <span>{institutionalProfileError}</span>
                      <button type="button" onClick={() => setInstitutionalProfileReloadKey((value) => value + 1)} className="font-semibold underline">Retry</button>
                    </div>
                  ) : null}
                  {institutionalProfileLoading ? (
                    <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 p-5 text-xs text-slate-500">Loading institutional profile…</div>
                  ) : !overview.permissions.read_institutional_profile ? (
                    <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-6 text-amber-900">You do not have the identity.read capability required to view institutional profile details. Contact an Institutional Governor.</div>
                  ) : institutionalProfile ? (
                    <>
                      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                        <p className="text-xs font-semibold text-slate-900">Institutional profile record</p>
                        <p className="mt-1 text-xs leading-5 text-slate-600">Legal, organizational and brand information is maintained separately from the workspace display name. All fields are optional; provide only details that are verified and appropriate for this workspace.</p>
                        <p className="mt-2 text-[11px] text-slate-500">Profile version · <span className="font-semibold text-slate-800">{institutionalProfile.version}</span> · {institutionalProfile.source === "unconfigured" ? "Not yet configured" : "Saved profile"}</p>
                      </div>
                      <form onSubmit={submitInstitutionalProfile} className="space-y-6">
                        <section className="rounded-xl border border-slate-200 p-5">
                          <div className="mb-5">
                            <h3 className="text-sm font-semibold text-slate-900">Legal identity</h3>
                            <p className="mt-1 text-xs leading-5 text-slate-500">Formal legal entity details. Use the jurisdiction and registry shown on the institution&apos;s official registration record. Registration fields may remain empty for unincorporated or internal workspaces.</p>
                          </div>
                          <div className="grid gap-5 md:grid-cols-2">
                            <ProfileTextField id="institutional-legal-name" label="Legal entity name" value={institutionalProfileDraft.legal_entity_name} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, legal_entity_name: value || null }))} placeholder="Registered legal name" disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <ProfileTextField id="institutional-legal-type" label="Legal entity type" value={institutionalProfileDraft.legal_entity_type} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, legal_entity_type: value || null }))} placeholder="e.g. Private limited company" maxLength={80} disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <ProfileTextField id="institutional-jurisdiction" label="Registration jurisdiction" value={institutionalProfileDraft.registration_jurisdiction} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, registration_jurisdiction: value || null }))} placeholder="Country, state, province or territory of incorporation" help="Examples: Singapore; United Kingdom; Delaware (United States); Germany; Tanzania." maxLength={120} disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <ProfileTextField id="institutional-authority" label="Registration authority" value={institutionalProfileDraft.registration_authority} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, registration_authority: value || null }))} placeholder="Official business or company registry" help="Examples: ACRA (Singapore); Companies House (UK); Delaware Division of Corporations (US); Handelsregister (Germany); BRELA (Tanzania)." maxLength={160} disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <ProfileTextField id="institutional-registration-number" label="Registration number" value={institutionalProfileDraft.registration_number} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, registration_number: value || null }))} placeholder="Official registration number" maxLength={120} disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <ProfileTextField id="institutional-incorporation-date" label="Incorporation date" value={institutionalProfileDraft.incorporation_date} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, incorporation_date: value || null }))} type="date" help="Leave blank if not applicable." disabled={!overview.permissions.manage_institutional_profile || saving} />
                          </div>
                        </section>

                        <section className="rounded-xl border border-slate-200 p-5">
                          <div className="mb-5">
                            <h3 className="text-sm font-semibold text-slate-900">Organization details</h3>
                            <p className="mt-1 text-xs leading-5 text-slate-500">Institutional classification and a concise description of the organization&apos;s activities.</p>
                          </div>
                          <div className="grid gap-5 md:grid-cols-2">
                            <ProfileTextField id="institutional-type" label="Institutional category" value={institutionalProfileDraft.institution_type} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, institution_type: value || null }))} placeholder="e.g. Financial technology infrastructure provider" maxLength={100} disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <ProfileTextField id="institutional-sector" label="Industry sector" value={institutionalProfileDraft.industry_sector} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, industry_sector: value || null }))} placeholder="e.g. Financial technology / capital markets infrastructure" maxLength={100} disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <div className="md:col-span-2">
                              <label htmlFor="institutional-activity-description" className="mb-2 block text-xs font-semibold text-slate-700">Institutional activity description</label>
                              <textarea id="institutional-activity-description" value={institutionalProfileDraft.activity_description ?? ""} onChange={(event) => setInstitutionalProfileDraft((current) => ({ ...current, activity_description: event.target.value || null }))} maxLength={2000} rows={4} disabled={!overview.permissions.manage_institutional_profile || saving} className="w-full resize-y rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm leading-6 text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" placeholder="Describe the institution's principal activities and operating scope." />
                              <p className="mt-1.5 text-[11px] text-slate-500">Maximum 2,000 characters.</p>
                            </div>
                          </div>
                        </section>

                        <section className="rounded-xl border border-slate-200 p-5">
                          <div className="mb-5">
                            <h3 className="text-sm font-semibold text-slate-900">Brand identity</h3>
                            <p className="mt-1 text-xs leading-5 text-slate-500">Public-facing institutional name and official web presence, where applicable.</p>
                          </div>
                          <div className="grid gap-5 md:grid-cols-2">
                            <ProfileTextField id="institutional-brand-name" label="Brand name" value={institutionalProfileDraft.brand_name} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, brand_name: value || null }))} placeholder="Public-facing brand name" maxLength={200} disabled={!overview.permissions.manage_institutional_profile || saving} />
                            <ProfileTextField id="institutional-website" label="Official website" value={institutionalProfileDraft.website_url} onChange={(value) => setInstitutionalProfileDraft((current) => ({ ...current, website_url: value || null }))} placeholder="https://example.com" maxLength={320} type="url" help="Use a complete HTTP or HTTPS URL." disabled={!overview.permissions.manage_institutional_profile || saving} />
                          </div>
                        </section>

                        {overview.permissions.manage_institutional_profile ? (
                          <div className="space-y-5 border-t border-slate-200 pt-5">
                            <div>
                              <label htmlFor="institutional-profile-reason" className="mb-2 block text-xs font-semibold text-slate-700">Reason for change <span className="font-normal text-slate-500">(required for the audit record)</span></label>
                              <input id="institutional-profile-reason" value={institutionalProfileReason} onChange={(event) => setInstitutionalProfileReason(event.target.value)} minLength={5} maxLength={500} required disabled={saving} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100" placeholder="Explain why the institutional profile is being created or changed." />
                            </div>
                            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                              <p className="text-[11px] text-slate-500">Last updated · {institutionalProfile.updated_at ? formatDate(institutionalProfile.updated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat) : "Not yet saved"} · Version {institutionalProfile.version}</p>
                              <button type="submit" disabled={!institutionalProfileChanged || institutionalProfileReason.trim().length < 5 || saving} className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-5 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300">
                                <Save size={15} />{saving ? "Saving profile…" : "Save institutional profile"}
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-6 text-amber-900">You can view the institutional profile but do not have the identity.manage capability required to modify it. Contact an Institutional Governor.</div>
                        )}
                      </form>
                    </>
                  ) : null}
                </div>
              ) : null}

              {activeSection === "lifecycle" && workspaceId ? (
                <WorkspaceLifecyclePanel
                  key={workspaceId}
                  workspaceId={workspaceId}
                  formatDate={(value) => formatDate(value, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                />
              ) : null}

              {activeSection !== "lifecycle" && getImplementationStatus(overview, activeDefinition) === "planned" ? (
                <div className="mt-7 rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-5 py-8 text-center">
                  <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-white text-slate-600 shadow-sm"><SlidersHorizontal size={19} /></span>
                  <h3 className="mt-4 text-sm font-semibold text-slate-900">This configuration domain is scheduled for a later implementation batch</h3>
                  <p className="mx-auto mt-2 max-w-xl text-xs leading-6 text-slate-600">No placeholder controls are exposed. This section will become operational only when its persistence, authorization, validation and audit contracts are ready.</p>
                  <div className="mt-5 inline-flex items-center gap-2 text-[11px] font-semibold text-slate-500"><CheckCircle2 size={14} />Implementation planned</div>
                </div>
              ) : null}
            </div>
          </section>
        </div>
      </main>
    </>
  );
}
