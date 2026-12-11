"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import Navbar from "../../../../../components/Navbar";
import { useWorkspaceTime } from "../../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateOnly, formatWorkspaceDateTime } from "../../../../../lib/workspace-time";
import {
  institutionalEvidenceConnectivityApi,
  type IECEvent,
  type IECGrant,
  type IECProviderConnection,
  type IECSourceNode,
  type IECCapability,
  type IECProfileTopology,
  type InstitutionalApiCapabilities,
  type InstitutionalFamilyCapability,
  type InstitutionalCapabilityInspectionResponse,
} from "../../../../../lib/api";
import {
  institutionalSystemConnectivityApi,
  type InstitutionalApiAuthMode,
  type InstitutionalSourceRole,
  type InstitutionalSystemConnection,
  type InstitutionalSystemCreatePayload,
  type InstitutionalSystemConfigurationUpdatePayload,
  type InstitutionalParentChildCatalogResponse,
  type InstitutionalParentChildCatalogEntry,
} from "../../../../../lib/institutional-system-connectivity-api";

const panel = "rounded-2xl border border-slate-200 bg-white shadow-sm";
const field = "mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-sky-500 focus:ring-2 focus:ring-sky-100";
const primary = "inline-flex items-center justify-center rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50";
const secondary = "inline-flex items-center justify-center rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50";

function dateTime(value?: string | null, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD") {
  if (!value) return "Not recorded";
  const normalized = value.trim();
  if (/^(not recorded|not reported|not specified|start not reported|end not reported)$/i.test(normalized)) return normalized;

  // Date-only values are calendar dates, not instants; never shift them through a timezone.
  if (/^\d{4}-\d{2}-\d{2}$/.test(normalized)) {
    return `${formatWorkspaceDateOnly(normalized, timezone, locale, dateFormat)} (date only)`;
  }

  // Persisted timestamp strings without an offset are UTC-normalized by the existing API contract.
  const hasExplicitTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized);
  const canonicalInput = /^\d{4}-\d{2}-\d{2}T/i.test(normalized) && !hasExplicitTimezone ? `${normalized}Z` : normalized;
  const date = new Date(canonicalInput);
  if (Number.isNaN(date.getTime())) return label(normalized);
  return formatWorkspaceDateTime(date, timezone, {
    day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
    hourCycle: "h23", timeZoneName: "short",
  }, locale, dateFormat);
}

function grantStoredTimeBound(value: unknown, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD"): string {
  if (typeof value !== "string" || !value.trim()) return "Not recorded";
  return dateTime(value, timezone, locale, dateFormat);
}

function grantTimeBoundDisplay(value?: string | null, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD"): string {
  if (!value) return "Choose a time window";
  // datetime-local fields represent the operator's browser-local time. Convert that instant
  // to the selected workspace timezone; the submit handler continues to send the UTC instant.
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Invalid time — review the selected bound";
  return formatWorkspaceDateTime(parsed, timezone, {
    day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short",
  }, locale, dateFormat);
}

function label(value?: unknown): string {
  if (value === null || value === undefined || value === "") return "Not specified";
  if (typeof value !== "string") return typeof value === "object" ? "Structured value" : String(value);
  if (!value.trim()) return "Not specified";
  const token = value.trim();
  const key = token.toLowerCase();
  const known: Record<string, string> = {
    "https_json_api": "HTTPS JSON API",
    "bearer_env_ref": "Bearer token · server environment reference",
    "risk_snapshot": "Risk snapshot",
    "risk_limit_breach": "Risk limit breach",
    "portfolio_id": "Portfolio ID",
    "observed_at": "Observed at",
    "var_99_1d": "VaR 99% · 1 day",
    "net_exposure": "Net exposure",
    "same_account_family": "Same account family",
    "same_provider": "Same provider",
    "custody_relationship": "Custody relationship",
    "read_evidence": "Read evidence",
    "read_trades": "Read trades",
    "read_orders": "Read orders",
    "read_positions": "Read positions",
    "read_account": "Read account",
    "read_market_data": "Read market data",
    "discover_capabilities": "Discover capabilities",
    "test_connection": "Test connection",
  };
  if (known[key]) return known[key];
  const acronyms: Record<string, string> = { api: "API", pms: "PMS", ibor: "IBOR", oms: "OMS", ems: "EMS", psc: "PSC", ttl: "TTL", var: "VaR", utc: "UTC", http: "HTTP", https: "HTTPS", json: "JSON", url: "URL", id: "ID", nin: "NIN", fx: "FX", sql: "SQL", uea: "UEA", registry: "Registry" };
  if (token.toUpperCase().startsWith("METRIC:")) return `Metric · ${label(token.slice(7))}`;
  return token
    .replace(/[_-]+/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => acronyms[word.toLowerCase()] || (/^\d/.test(word) ? word : word.charAt(0).toUpperCase() + word.slice(1).toLowerCase()))
    .join(" ");
}
function sourceEnvironmentDisplay(value?: unknown): string {
  if (value === null || value === undefined || value === "") return "Not reported";
  const token = String(value).trim().toUpperCase();
  const known: Record<string, string> = {
    PRODUCTION: "Production / Live",
    LIVE: "Production / Live",
    DEMO: "Demo",
    UAT: "UAT",
    TEST: "Test",
    SANDBOX: "Sandbox",
    STAGING: "Staging",
    DEVELOPMENT: "Development",
    SIMULATION: "Simulation",
    UNKNOWN: "Unknown",
    OTHER: "Other / nonstandard",
  };
  return known[token] || label(value);
}

function humanText(value?: string | null) {
  if (value === null || value === undefined || value === "") return "Not reported";
  const normalized = value.replace(/_+/g, " ").replace(/\s+/g, " ").trim();
  return /^[A-Z0-9\s]+$/.test(normalized) ? label(normalized) : normalized;
}

const RELATIONSHIP_EDGE_STYLES: Record<string, { color: string; dash: string; markerId: string }> = {
  SAME_ACCOUNT_FAMILY: { color: "#0284c7", dash: "5 3", markerId: "iec-edge-arrow-same-account-family" },
  CONTROLLED_BY: { color: "#7c3aed", dash: "2 3", markerId: "iec-edge-arrow-controlled-by" },
  REPORTS_TO: { color: "#059669", dash: "8 3", markerId: "iec-edge-arrow-reports-to" },
  OWNED_BY: { color: "#c2410c", dash: "6 2 1 2", markerId: "iec-edge-arrow-owned-by" },
  CUSTODY_RELATIONSHIP: { color: "#db2777", dash: "3 2", markerId: "iec-edge-arrow-custody-relationship" },
  SAME_PROVIDER: { color: "#0d9488", dash: "10 3", markerId: "iec-edge-arrow-same-provider" },
  OTHER_DOCUMENTED: { color: "#64748b", dash: "5 4", markerId: "iec-edge-arrow-other-documented" },
};

function normalizeRelationshipType(value?: string | null): string {
  return (value || "OTHER_DOCUMENTED").trim().toUpperCase().replace(/[\s-]+/g, "_");
}

function relationshipEdgeStyle(value?: string | null) {
  const type = normalizeRelationshipType(value);
  return RELATIONSHIP_EDGE_STYLES[type] || RELATIONSHIP_EDGE_STYLES.OTHER_DOCUMENTED;
}

function initials(value: string) {
  return value.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
}

function Pill({ children, tone = "neutral" }: { children: ReactNode; tone?: "success" | "warning" | "danger" | "neutral" }) {
  const classes = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-700",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
    danger: "border-rose-200 bg-rose-50 text-rose-700",
    neutral: "border-slate-200 bg-slate-100 text-slate-600",
  };
  return <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.1em] ${classes[tone]}`}>{children}</span>;
}

function SectionTitle({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-col gap-4 border-b border-slate-200 pb-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="flex min-w-0 gap-3">
        <div aria-hidden="true" className="mt-1 hidden h-12 w-1 shrink-0 rounded-full bg-gradient-to-b from-cyan-500 via-sky-400 to-transparent sm:block" />
        <div className="min-w-0">
          <div className="inline-flex items-center rounded-md border border-cyan-200 bg-cyan-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.16em] text-cyan-900">{eyebrow}</div>
          <h2 className="mt-2 text-xl font-semibold tracking-tight text-slate-950 sm:text-2xl">{title}</h2>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">{description}</p>
        </div>
      </div>
      {action && <div className="shrink-0 sm:pb-0.5">{action}</div>}
    </div>
  );
}

function ExpandableRegion({
  label: regionLabel,
  defaultOpen = true,
  className = "",
  bodyClassName = "min-w-0",
  children,
}: {
  label: string;
  defaultOpen?: boolean;
  className?: string;
  bodyClassName?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={className}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
        className="flex w-full items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white/90 px-3 py-2 text-left text-[11px] font-semibold text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
      >
        <span>{open ? `Collapse ${regionLabel}` : `Expand ${regionLabel}`}</span>
        <span aria-hidden="true" className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-slate-100 text-sm font-bold text-slate-600">{open ? "−" : "+"}</span>
      </button>
      <div hidden={!open} className={bodyClassName}>{children}</div>
    </div>
  );
}

function TokenList({ values }: { values?: string[] }) {
  if (!values?.length) return <span className="text-sm text-slate-400">None recorded</span>;
  return <div className="flex flex-wrap gap-1.5">{values.map((value, index) => <span key={`${value}-${index}`} title={`Canonical identifier: ${value}`} className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 shadow-sm">{label(value)}</span>)}</div>;
}

function ContractPreview({ value }: { value: string }) {
  const values = value.split(",").map((item) => item.trim()).filter(Boolean);
  if (!values.length) return null;
  return <div className="mt-2 rounded-lg border border-cyan-100 bg-cyan-50/60 px-3 py-2"><div className="mb-1.5 text-[9px] font-bold uppercase tracking-[0.14em] text-cyan-900">Readable preview · native keys preserved</div><TokenList values={values} /></div>;
}

function readableAuditValue(value: unknown, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD"): string {
  if (value === null || value === undefined || value === "") return "Not set";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(trimmed)) return dateTime(trimmed, timezone, locale, dateFormat);
    if (value.includes("_") || /^[A-Z][A-Z0-9_]+$/.test(value)) return label(value);
    return value;
  }
  if (Array.isArray(value)) return value.map((item) => readableAuditValue(item, timezone, locale, dateFormat)).join(" · ");
  if (typeof value === "object") return "Structured value";
  return String(value);
}

function AuditChangeSummary({ state, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD" }: { state: Record<string, unknown>; timezone?: string; locale?: string; dateFormat?: string }) {
  const entries = Object.entries(state);
  if (!entries.length) return <p className="text-xs text-slate-500">No field-level changes are recorded.</p>;
  return <dl className="grid gap-2 sm:grid-cols-2">{entries.map(([key, value]) => <div key={key} className="min-w-0 rounded-lg border border-slate-200 bg-white px-3 py-2.5"><dt className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">{label(key)}</dt><dd title={typeof value === "string" ? `Recorded value: ${value}` : undefined} className="mt-1 break-words text-sm font-semibold text-slate-800">{readableAuditValue(value, timezone, locale, dateFormat)}</dd></div>)}</dl>;
}

function CoverageSummary({ value, depth = 0, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD" }: { value: unknown; depth?: number; timezone?: string; locale?: string; dateFormat?: string }) {
  if (value === null || value === undefined || value === "") return <div className="rounded-lg border border-dashed border-slate-200 bg-white px-3 py-3 text-xs text-slate-500">Historical coverage was not reported.</div>;
  if (typeof value !== "object") return <div className="rounded-lg border border-slate-200 bg-white px-3 py-3 text-sm font-medium text-slate-700">{readableAuditValue(value, timezone, locale, dateFormat)}</div>;
  const entries: [string, unknown][] = Array.isArray(value) ? value.map((item, index) => [`Item ${index + 1}`, item]) : Object.entries(value as Record<string, unknown>);
  return (
    <div className={`rounded-lg border border-slate-200 ${depth === 0 ? "bg-white p-3" : "bg-slate-50/80 p-2"}`}>
      <dl className={`grid gap-2 ${depth === 0 ? "sm:grid-cols-2" : "grid-cols-1"}`}>
        {entries.map(([key, item]) => {
          const itemIsObject = item !== null && typeof item === "object";
          const arrayContainsObjects = Array.isArray(item) && item.some((entry) => entry !== null && typeof entry === "object");
          const expandNested = depth < 2 && (itemIsObject && !Array.isArray(item) || arrayContainsObjects);
          return (
            <div key={key} className="min-w-0 rounded-md bg-slate-50 px-2.5 py-2">
              <dt className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{label(key)}</dt>
              <dd className="mt-1 break-words text-xs font-semibold text-slate-700">
                {expandNested ? <CoverageSummary value={item} depth={depth + 1} timezone={timezone} locale={locale} dateFormat={dateFormat} /> : readableAuditValue(item, timezone, locale, dateFormat)}
              </dd>
            </div>
          );
        })}
      </dl>
      {depth === 0 && <details className="mt-3 border-t border-slate-100 pt-2"><summary className="cursor-pointer text-[11px] font-semibold text-slate-500 hover:text-slate-800">View exact source coverage payload</summary><pre className="mt-2 overflow-auto rounded-md bg-slate-50 p-2 text-[10px] leading-4 text-slate-600">{JSON.stringify(value, null, 2)}</pre></details>}
    </div>
  );
}

function parseCsv(value: string) {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

/** Generate a stable default for the required source key; operators can override it in advanced settings. */
function suggestInstitutionalSystemKey(systemName: string): string {
  const candidate = systemName
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9._:-]+/g, "-")
    .replace(/^[^a-z0-9]+/, "")
    .replace(/[-.:_]+$/g, "")
    .slice(0, 128);
  return candidate.length >= 2 ? candidate : "institutional-api";
}

type InstitutionalSystemFormState = {
  system_key: string;
  system_name: string;
  vendor_name: string;
  source_role: InstitutionalSourceRole | "";
  environment: string;
  base_url: string;
  health_path: string;
  capabilities_path: string;
  acquisition_path: string;
  auth_mode: InstitutionalApiAuthMode | "";
  credential_reference: string;
  expected_schema_version: string;
  evidence_families: string;
  record_types: string;
  fields: string;
  source_metric_keys: string;
};

type InstitutionalSystemEditConfigurationForm = {
  base_url: string;
  health_path: string;
  capabilities_path: string;
  acquisition_path: string;
  auth_mode: InstitutionalApiAuthMode;
  credential_reference: string;
  expected_schema_version: string;
  use_manual_schema_pin: boolean;
};

const initialInstitutionalSystemForm: InstitutionalSystemFormState = {
  system_key: "",
  system_name: "",
  vendor_name: "",
  source_role: "",
  environment: "UNKNOWN",
  base_url: "",
  health_path: "",
  capabilities_path: "",
  acquisition_path: "",
  auth_mode: "",
  credential_reference: "",
  expected_schema_version: "",
  evidence_families: "",
  record_types: "",
  fields: "",
  source_metric_keys: "",
};

const LOCAL_IEC_LAB_BASE_URL = "http://127.0.0.1:8877";
const LOCAL_IEC_LAB_FIXTURE_INFO_URL = `${LOCAL_IEC_LAB_BASE_URL}/fixture-info`;
const LOCAL_IEC_LAB_FIXTURE_MARKER = "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B";
const LOCAL_IEC_LAB_VENDOR = "TTL Synthetic Institutional Systems Lab";

type LabSystemTemplate = {
  system_key: string;
  system_name: string;
  schema_version: string;
  canonical_claim_type: string | null;
  eligible_claim_types: string[];
  record_type_count: number;
  source_metric_key_count: number;
  evidence_families: string[];
};

type LabFixtureInfo = {
  fixture_marker: string;
  network_scope: "LOOPBACK_ONLY";
  persistence: "NONE";
  mapping_status: "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE";
  default_scope: Record<string, string>;
  systems: LabSystemTemplate[];
};

const LOCAL_IEC_LAB_SOURCE_ROLES: Record<string, InstitutionalSourceRole> = {
  "ttl-iec-lab-identity-api": "DILIGENCE",
  "ttl-iec-lab-infrastructure-api": "TECHNOLOGY",
  "ttl-iec-lab-financial-api": "FINANCIAL",
  "ttl-iec-lab-trading-api": "TRADING",
  "ttl-iec-wave16-sample-risk-api": "RISK",
  "ttl-iec-lab-governance-api": "CONTROL",
  "ttl-iec-lab-due-diligence-api": "DILIGENCE",
  "ttl-iec-lab-transparency-api": "REPORTING",
  "ttl-iec-lab-integrity-api": "CONTROL",
  "ttl-iec-lab-compliance-api": "CONTROL",
  "ttl-iec-lab-reputation-api": "REPORTING",
  "ttl-iec-lab-portfolio-api": "PORTFOLIO",
};

const LOCAL_IEC_LAB_SCOPE_DIMENSIONS = [
  { grantKey: "account_ids", fixtureKey: "account_id", title: "Account ID" },
  { grantKey: "entity_ids", fixtureKey: "entity_id", title: "Legal entity ID" },
  { grantKey: "portfolio_ids", fixtureKey: "portfolio_id", title: "Portfolio ID" },
  { grantKey: "jurisdictions", fixtureKey: "jurisdiction", title: "Jurisdiction" },
  { grantKey: "currencies", fixtureKey: "currency", title: "Currency" },
] as const;

const SOURCE_API_SCOPE_DIMENSIONS = [
  { grantKey: "account_ids", title: "Account ID" },
  { grantKey: "entity_ids", title: "Legal entity ID" },
  { grantKey: "portfolio_ids", title: "Portfolio ID" },
  { grantKey: "fund_ids", title: "Fund ID" },
  { grantKey: "vehicle_ids", title: "Vehicle ID" },
  { grantKey: "strategy_ids", title: "Strategy ID" },
  { grantKey: "instrument_ids", title: "Instrument ID" },
  { grantKey: "jurisdictions", title: "Jurisdiction" },
  { grantKey: "currencies", title: "Currency" },
] as const;

function normalizeSourceScopeCatalog(value: unknown): Record<string, string[]> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  const raw = value as Record<string, unknown>;
  const result: Record<string, string[]> = {};
  for (const dimension of SOURCE_API_SCOPE_DIMENSIONS) {
    const candidates = raw[dimension.grantKey];
    if (!Array.isArray(candidates)) continue;
    const normalized = [...new Set(candidates
      .filter((candidate): candidate is string => typeof candidate === "string")
      .map((candidate) => candidate.trim())
      .filter((candidate) => candidate.length > 0 && candidate.length <= 512 && !/[?*]/.test(candidate)))];
    if (normalized.length > 0) result[dimension.grantKey] = normalized;
  }
  return result;
}

function grantSourceScopeCatalogHasCandidates(system: InstitutionalSystemConnection): boolean {
  const catalog = normalizeSourceScopeCatalog(system.discovered_capabilities?.scope_catalog);
  return Object.values(catalog).some((identifiers) => identifiers.length > 0);
}

function grantSourceSystemPriority(system: InstitutionalSystemConnection): number {
  const state = String(system.state || "").trim().toUpperCase();
  if (state === "CAPABILITIES_DISCOVERED" && grantSourceScopeCatalogHasCandidates(system)) return 4;
  if (state === "CAPABILITIES_DISCOVERED") return 3;
  if (system.last_test_at && !["DEGRADED", "DISCOVERY_FAILED"].includes(state)) return 2;
  if (system.last_test_at) return 1;
  return 0;
}

function preferredGrantSourceSystem(systems: InstitutionalSystemConnection[]): InstitutionalSystemConnection | null {
  return [...systems].sort((left, right) => {
    const priorityDifference = grantSourceSystemPriority(right) - grantSourceSystemPriority(left);
    if (priorityDifference !== 0) return priorityDifference;
    const activityTimestamp = (system: InstitutionalSystemConnection): number => {
      const raw = system.last_discovery_at || system.last_test_at || system.updated_at || system.created_at;
      if (!raw) return 0;
      const parsed = Date.parse(raw);
      return Number.isFinite(parsed) ? parsed : 0;
    };
    return activityTimestamp(right) - activityTimestamp(left);
  })[0] ?? null;
}

/**
 * Resolve the selected topology node to its exact institutional-system record.
 * Several internal systems may share a PSC. Therefore exact source_node_id is
 * authoritative; a PSC fallback is allowed only when it identifies one record.
 * Never let an earlier record sharing the PSC shadow the explicitly selected node.
 */
function resolveInstitutionalSystemForSourceNode(
  systems: InstitutionalSystemConnection[],
  sourceNodeId: string,
  selectedNode?: IECSourceNode | null,
): InstitutionalSystemConnection | null {
  if (sourceNodeId) {
    const exactMatch = systems.find((system) => system.source_node_id === sourceNodeId);
    if (exactMatch) return exactMatch;
  }
  if (!selectedNode) return null;
  const pscMatches = systems.filter((system) => system.psc_id === selectedNode.psc_id);
  return pscMatches.length === 1 ? pscMatches[0] : null;
}

function toDateTimeLocal(value?: string | null): string {
  if (!value) return "";
  const parsed = new Date(value);
  if (!Number.isFinite(parsed.getTime())) return "";
  const pad = (number: number) => String(number).padStart(2, "0");
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}T${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`;
}

function isKnownLabSystemKey(value: string): boolean {
  return Object.prototype.hasOwnProperty.call(LOCAL_IEC_LAB_SOURCE_ROLES, value);
}

function isLocalLabConnection(system?: InstitutionalSystemConnection | null): boolean {
  if (!system || !isKnownLabSystemKey(system.system_key)) return false;
  return system.environment.trim().toUpperCase() === "TEST"
    && system.base_url.trim().replace(/\/+$/, "") === LOCAL_IEC_LAB_BASE_URL;
}

function isEligibleParentCatalogConnection(system: InstitutionalSystemConnection): boolean {
  const state = String(system.state || "").trim().toUpperCase();
  return Boolean(
    system.last_test_at
    && ["HEALTHY", "CAPABILITIES_DISCOVERED"].includes(state)
    && String(system.base_url || "").trim().replace(/\/+$/, "") !== LOCAL_IEC_LAB_BASE_URL
    && !system.parent_system_connection_id
  );
}

function preferredParentCatalogConnection(systems: InstitutionalSystemConnection[]): InstitutionalSystemConnection | null {
  return [...systems]
    .filter(isEligibleParentCatalogConnection)
    .sort((left, right) => {
      const timestamp = (system: InstitutionalSystemConnection) => Date.parse(
        system.last_discovery_at || system.last_test_at || system.updated_at || system.created_at || "",
      ) || 0;
      return timestamp(right) - timestamp(left);
    })[0] ?? null;
}

function isLocalRiskSampleConnection(system?: InstitutionalSystemConnection | null): boolean {
  return Boolean(
    system
    && isLocalLabConnection(system)
    && system.system_key.trim().toLowerCase() === "ttl-iec-wave16-sample-risk-api",
  );
}

function displaySystemKey(systemKey: string): string {
  return systemKey.trim().toLowerCase() === "ttl-iec-wave16-sample-risk-api"
    ? "ttl-iec-local-risk-api"
    : systemKey;
}

function preserveCanonicalSystemKeyFromDisplay(value: string, currentValue: string): string {
  return value.trim().toLowerCase() === "ttl-iec-local-risk-api"
    && currentValue.trim().toLowerCase() === "ttl-iec-wave16-sample-risk-api"
    ? currentValue
    : value;
}

export default function InstitutionalEvidenceConnectivityProfilePage() {
  const params = useParams<{ workspaceId: string; profileId: string }>();
  const workspaceId = Number(params.workspaceId);
  const profileId = decodeURIComponent(params.profileId);
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat, status: workspaceTimeStatus, error: workspaceTimeError, refreshWorkspaceTime } = useWorkspaceTime();
  const [topology, setTopology] = useState<IECProfileTopology | null>(null);
  const [connections, setConnections] = useState<IECProviderConnection[]>([]);
  const [grants, setGrants] = useState<IECGrant[]>([]);
  const [events, setEvents] = useState<IECEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [grantAccessError, setGrantAccessError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [savingSource, setSavingSource] = useState(false);
  const [sourceFormOpen, setSourceFormOpen] = useState(false);
  const [selectedConnectionId, setSelectedConnectionId] = useState("");
  const [sourceLabel, setSourceLabel] = useState("");
  const [sourceCategory, setSourceCategory] = useState("");
  const [relationshipOpen, setRelationshipOpen] = useState(false);
  const [selectedTopologyNodeId, setSelectedTopologyNodeId] = useState<string | null>(null);
  const [relationFrom, setRelationFrom] = useState("");
  const [relationTo, setRelationTo] = useState("");
  const [relationType, setRelationType] = useState("REPORTS_TO");
  const [savingRelationship, setSavingRelationship] = useState(false);
  const [grantFormOpen, setGrantFormOpen] = useState(false);
  const [grantSourceNodeId, setGrantSourceNodeId] = useState("");
  const [grantOperations, setGrantOperations] = useState<string[]>(["READ_EVIDENCE"]);
  const [grantFamilies, setGrantFamilies] = useState("");
  const [grantRecordTypes, setGrantRecordTypes] = useState("");
  const [grantFields, setGrantFields] = useState("");
  const [grantSourceMetricKeys, setGrantSourceMetricKeys] = useState("");
  const [grantAuthorizedScopeJson, setGrantAuthorizedScopeJson] = useState("");
  const [grantScopeDimension, setGrantScopeDimension] = useState("account_ids");
  const [grantScopeValue, setGrantScopeValue] = useState("");
  const [grantScopeInputMode, setGrantScopeInputMode] = useState<"SELECTED_FIXTURE_SCOPE" | "SELECTED_SOURCE_SCOPE" | "CUSTOM_JSON">("SELECTED_SOURCE_SCOPE");
  const [grantScopeCatalogBySystemId, setGrantScopeCatalogBySystemId] = useState<Record<string, Record<string, string[]>>>({});
  const [grantScopeCatalogStatus, setGrantScopeCatalogStatus] = useState<"IDLE" | "LOADING" | "AVAILABLE" | "EMPTY" | "ERROR">("IDLE");
  const [grantScopeCatalogError, setGrantScopeCatalogError] = useState<string | null>(null);
  const grantScopeSelectionRef = useRef("");
  const [grantAuthorizedTimeStart, setGrantAuthorizedTimeStart] = useState("");
  const [grantAuthorizedTimeEnd, setGrantAuthorizedTimeEnd] = useState("");
  const [grantTimeWindowPreset, setGrantTimeWindowPreset] = useState<"SOURCE_HISTORY" | "LAST_24_HOURS" | "LAST_7_DAYS" | "LAST_30_DAYS" | "CUSTOM">("SOURCE_HISTORY");
  const [grantScopeRef, setGrantScopeRef] = useState("");
  const [grantCredentialRef, setGrantCredentialRef] = useState("");
  const [grantLicenseRef, setGrantLicenseRef] = useState("");
  const [grantConsentRef, setGrantConsentRef] = useState("");
  const [grantLicenseState, setGrantLicenseState] = useState("UNKNOWN");
  const [grantExpiry, setGrantExpiry] = useState("");
  const [savingGrant, setSavingGrant] = useState(false);
  const [capabilityResults, setCapabilityResults] = useState<Record<string, IECCapability[]>>({});
  const [capabilityNotes, setCapabilityNotes] = useState<Record<string, string>>({});
  const [capabilityOpenId, setCapabilityOpenId] = useState<string | null>(null);
  const [capabilityLoadingId, setCapabilityLoadingId] = useState<string | null>(null);
  const [institutionalSystems, setInstitutionalSystems] = useState<InstitutionalSystemConnection[]>([]);
  const [institutionalSystemFormOpen, setInstitutionalSystemFormOpen] = useState(false);
  const [institutionalSystemFormMode, setInstitutionalSystemFormMode] = useState<"SAMPLE_LAB" | "MANUAL" | "PARENT_API">("SAMPLE_LAB");
  const [selectedLabSystemKey, setSelectedLabSystemKey] = useState("");
  const [labFixtureInfo, setLabFixtureInfo] = useState<LabFixtureInfo | null>(null);
  const [labFixtureInfoLoading, setLabFixtureInfoLoading] = useState(false);
  const [labFixtureInfoError, setLabFixtureInfoError] = useState<string | null>(null);
  const [parentCatalogConnectionId, setParentCatalogConnectionId] = useState("");
  const [parentChildCatalog, setParentChildCatalog] = useState<InstitutionalParentChildCatalogResponse | null>(null);
  const [parentChildCatalogLoading, setParentChildCatalogLoading] = useState(false);
  const [selectedParentChildKey, setSelectedParentChildKey] = useState("");
  const [parentChildCatalogError, setParentChildCatalogError] = useState<string | null>(null);
  const [institutionalSystemForm, setInstitutionalSystemForm] = useState<InstitutionalSystemFormState>(initialInstitutionalSystemForm);
  const [creatingInstitutionalSystem, setCreatingInstitutionalSystem] = useState(false);
  const [busyInstitutionalSystemAction, setBusyInstitutionalSystemAction] = useState<string | null>(null);
  const [editingInstitutionalSystemId, setEditingInstitutionalSystemId] = useState<string | null>(null);
  const [institutionalSystemEditForm, setInstitutionalSystemEditForm] = useState<InstitutionalSystemEditConfigurationForm | null>(null);
  const [savingInstitutionalSystemConfiguration, setSavingInstitutionalSystemConfiguration] = useState(false);
  const [capabilityInspections, setCapabilityInspections] = useState<Record<string, InstitutionalCapabilityInspectionResponse>>({});
  const [capabilityFamilyDrafts, setCapabilityFamilyDrafts] = useState<Record<string, string[]>>({});
  const [capabilitySelectionReasons, setCapabilitySelectionReasons] = useState<Record<string, string>>({});
  const [busyCapabilityInspectionId, setBusyCapabilityInspectionId] = useState<string | null>(null);
  const [busyCapabilitySelectionId, setBusyCapabilitySelectionId] = useState<string | null>(null);

  const load = useCallback(async (quiet = false) => {
    if (!Number.isInteger(workspaceId) || workspaceId <= 0 || !profileId) {
      setError("A valid workspace and institutional profile are required.");
      setLoading(false);
      return;
    }
    if (quiet) setRefreshing(true); else setLoading(true);
    setError(null);
    setNotice(null);
    try {
      const [profileResponse, providerConnections, eventResponse, institutionalSystemResponse] = await Promise.all([
        institutionalEvidenceConnectivityApi.getProfileTopology(workspaceId, profileId),
        institutionalEvidenceConnectivityApi.listProviderConnections(workspaceId),
        institutionalEvidenceConnectivityApi.listEvents(workspaceId, profileId),
        institutionalSystemConnectivityApi.list(workspaceId, profileId),
      ]);
      setTopology(profileResponse);
      setConnections(providerConnections ?? []);
      setEvents(eventResponse.events ?? []);
      setInstitutionalSystems(institutionalSystemResponse.systems ?? []);
      try {
        const grantResponse = await institutionalEvidenceConnectivityApi.listGrants(workspaceId, profileId);
        setGrants(grantResponse.grants ?? []);
        setGrantAccessError(null);
      } catch (grantError) {
        setGrants([]);
        setGrantAccessError(grantError instanceof Error ? grantError.message : "Authorization grants could not be loaded. Your workspace role may not permit grant administration.");
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to load institutional profile details.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [workspaceId, profileId]);

  useEffect(() => { void load(); }, [load]);

  const nodes = topology?.source_nodes ?? [];
  const relationships = topology?.relationships ?? [];
  const selectedTopologyNode = selectedTopologyNodeId ? nodes.find((node) => node.source_node_id === selectedTopologyNodeId) ?? null : null;
  const selectedTopologyConnection = selectedTopologyNode ? connections.find((connection) => connection.id === selectedTopologyNode.connection_id) ?? null : null;
  const attachedPscIds = useMemo(() => new Set(nodes.map((node) => node.psc_id)), [nodes]);
  const attachableConnections = useMemo(
    () => connections.filter((connection) => Boolean(connection.provider_source_context_id) && !attachedPscIds.has(String(connection.provider_source_context_id))),
    [connections, attachedPscIds],
  );
  const nodeById = useMemo(() => new Map(nodes.map((node) => [node.source_node_id, node])), [nodes]);
  const selectedConnection = connections.find((connection) => connection.id === selectedConnectionId);
  const activeGrantCount = grants.filter((grant) => grant.state.toUpperCase() === "ACTIVE" && !grant.revoked_at).length;
  const revokedGrantCount = grants.filter((grant) => grant.state.toUpperCase() === "REVOKED" || Boolean(grant.revoked_at)).length;
  const testedSystemCount = institutionalSystems.filter((system) => Boolean(system.last_test_at)).length;
  const healthySystemCount = institutionalSystems.filter((system) => Boolean(system.last_test_at) && ["HEALTHY", "CAPABILITIES_DISCOVERED"].includes(system.state.toUpperCase())).length;
  const discoveredSystemCount = institutionalSystems.filter((system) => system.state.toUpperCase() === "CAPABILITIES_DISCOVERED" && Boolean(system.last_discovery_at)).length;
  const degradedSystemCount = institutionalSystems.filter((system) => ["DEGRADED", "DISCOVERY_FAILED"].includes(system.state.toUpperCase())).length;
  const selectedLabSystemTemplate = labFixtureInfo?.systems.find((system) => system.system_key === selectedLabSystemKey) ?? null;
  const selectedGrantNode = nodeById.get(grantSourceNodeId);
  const selectedGrantInstitutionalSystem = resolveInstitutionalSystemForSourceNode(
    institutionalSystems,
    grantSourceNodeId,
    selectedGrantNode,
  );
  const selectedGrantCapabilities = (selectedGrantInstitutionalSystem?.discovered_capabilities ?? {}) as Partial<InstitutionalApiCapabilities>;
  const workspaceSelectedGrantFamilies = new Set((selectedGrantInstitutionalSystem?.declared_evidence_families ?? []).map((family) => family.trim().toUpperCase()));
  const grantFamilyOptions = (selectedGrantCapabilities.family_capabilities ?? []).filter((family) =>
    family.evidence_family.trim().toUpperCase() !== "TRUST_INTELLIGENCE"
    && workspaceSelectedGrantFamilies.has(family.evidence_family.trim().toUpperCase()),
  );
  const grantSelectedFamilyNames = parseCsv(grantFamilies).map((item) => item.toUpperCase());
  const grantSelectedFamilyOptions = grantFamilyOptions.filter((family) => grantSelectedFamilyNames.includes(family.evidence_family));
  const grantSelectableRecordTypes = [...new Set(grantSelectedFamilyOptions.flatMap((family) => family.record_types))].sort();
  const grantSelectableFields = [...new Set(grantSelectedFamilyOptions.flatMap((family) => family.fields))].sort();
  const grantSelectableMetricKeys = [...new Set(grantSelectedFamilyOptions.flatMap((family) => family.source_metrics.map((metric) => metric.metric_key)))].sort();
  const grantHasDiscoveredTimeHistory = grantSelectedFamilyOptions.some((family) => Boolean(family.history?.start && family.history?.end));
  const selectedGrantIsLocalLabConnection = isLocalLabConnection(selectedGrantInstitutionalSystem);
  const selectedGrantIsLocalRiskSample = isLocalRiskSampleConnection(selectedGrantInstitutionalSystem);
  const grantUsesSourceNativeCapabilityBinding = Boolean(selectedGrantInstitutionalSystem && !selectedGrantIsLocalRiskSample);
  const grantCanUseLocalLabScope = selectedGrantIsLocalLabConnection && Boolean(labFixtureInfo);
  const grantCanUseLocalRiskAcquisitionPreset = selectedGrantIsLocalRiskSample && Boolean(labFixtureInfo);
  const selectedScopeDimension = LOCAL_IEC_LAB_SCOPE_DIMENSIONS.find((dimension) => dimension.grantKey === grantScopeDimension)
    ?? (selectedGrantIsLocalRiskSample ? LOCAL_IEC_LAB_SCOPE_DIMENSIONS[0] : LOCAL_IEC_LAB_SCOPE_DIMENSIONS[2]);
  const currentScopeChoice = labFixtureInfo?.default_scope[selectedScopeDimension.fixtureKey] ?? "";
  const cachedGrantScopeCatalog = selectedGrantInstitutionalSystem
    ? grantScopeCatalogBySystemId[selectedGrantInstitutionalSystem.system_connection_id]
    : undefined;
  const sourceScopeCatalog = cachedGrantScopeCatalog
    ?? normalizeSourceScopeCatalog(selectedGrantCapabilities.scope_catalog);
  const sourceScopeDimensionOptions = SOURCE_API_SCOPE_DIMENSIONS.filter((dimension) => {
    const values = sourceScopeCatalog[dimension.grantKey];
    return Array.isArray(values) && values.length > 0;
  });
  const currentSourceScopeValues = Array.isArray(sourceScopeCatalog[grantScopeDimension])
    ? sourceScopeCatalog[grantScopeDimension].filter((item): item is string => typeof item === "string" && Boolean(item.trim()))
    : [];

  async function loadLocalLabFixtureInfo(): Promise<LabFixtureInfo | null> {
    setLabFixtureInfoLoading(true);
    setLabFixtureInfoError(null);
    try {
      // This URL is a fixed loopback fixture endpoint. It is never taken from user input or a source declaration.
      const response = await fetch(LOCAL_IEC_LAB_FIXTURE_INFO_URL, {
        method: "GET",
        mode: "cors",
        credentials: "omit",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) throw new Error(`Local sample catalogue returned HTTP ${response.status}.`);
      const raw: unknown = await response.json();
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Local sample catalogue is not a JSON object.");
      const document = raw as Record<string, unknown>;
      if (document.fixture_marker !== LOCAL_IEC_LAB_FIXTURE_MARKER
        || document.network_scope !== "LOOPBACK_ONLY"
        || document.persistence !== "NONE"
        || document.mapping_status !== "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE") {
        throw new Error("Local sample catalogue failed its fixture identity, loopback, persistence, or mapping guard.");
      }
      if (!Array.isArray(document.systems) || !document.default_scope || typeof document.default_scope !== "object" || Array.isArray(document.default_scope)) {
        throw new Error("Local sample catalogue lacks system choices or the dynamic default scope.");
      }
      const systems: LabSystemTemplate[] = [];
      for (const value of document.systems) {
        if (!value || typeof value !== "object" || Array.isArray(value)) continue;
        const item = value as Record<string, unknown>;
        if (typeof item.system_key !== "string" || !isKnownLabSystemKey(item.system_key)) continue;
        if (typeof item.system_name !== "string" || item.system_name.length > 256
          || typeof item.schema_version !== "string" || !/^[A-Za-z0-9._-]{1,128}$/.test(item.schema_version)
          || !Array.isArray(item.evidence_families)
          || item.evidence_families.some((family) => typeof family !== "string" || !/^[A-Z0-9_]{1,96}$/.test(family))) {
          throw new Error(`Local source template ${displaySystemKey(item.system_key)} failed shape validation.`);
        }
        systems.push({
          system_key: item.system_key,
          system_name: item.system_name,
          schema_version: item.schema_version,
          canonical_claim_type: typeof item.canonical_claim_type === "string" ? item.canonical_claim_type : null,
          eligible_claim_types: Array.isArray(item.eligible_claim_types) ? item.eligible_claim_types.filter((claim): claim is string => typeof claim === "string") : [],
          record_type_count: typeof item.record_type_count === "number" && Number.isFinite(item.record_type_count) ? item.record_type_count : 0,
          source_metric_key_count: typeof item.source_metric_key_count === "number" && Number.isFinite(item.source_metric_key_count) ? item.source_metric_key_count : 0,
          evidence_families: [...new Set(item.evidence_families as string[])],
        });
      }
      const approvedKeys = Object.keys(LOCAL_IEC_LAB_SOURCE_ROLES);
      if (approvedKeys.some((key) => !systems.some((system) => system.system_key === key))) {
        throw new Error("Local sample catalogue is incomplete; all allowlisted synthetic profiles must be present.");
      }
      const scopeDocument = document.default_scope as Record<string, unknown>;
      const defaultScope: Record<string, string> = {};
      for (const option of LOCAL_IEC_LAB_SCOPE_DIMENSIONS) {
        const value = scopeDocument[option.fixtureKey];
        if (typeof value !== "string" || !value.trim() || value.length > 256) {
          throw new Error(`Local sample default scope is missing ${option.fixtureKey}.`);
        }
        defaultScope[option.fixtureKey] = value;
      }
      const catalog: LabFixtureInfo = {
        fixture_marker: LOCAL_IEC_LAB_FIXTURE_MARKER,
        network_scope: "LOOPBACK_ONLY",
        persistence: "NONE",
        mapping_status: "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE",
        default_scope: defaultScope,
        systems: systems.sort((left, right) => left.system_name.localeCompare(right.system_name)),
      };
      setLabFixtureInfo(catalog);
      return catalog;
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : "Local sample API is unavailable.";
      setLabFixtureInfoError(`${message} Start the Synthetic Institutional Systems Lab at 127.0.0.1:8877, then reload the catalogue.`);
      setLabFixtureInfo(null);
      return null;
    } finally {
      setLabFixtureInfoLoading(false);
    }
  }

  function openInstitutionalSystemRegistration() {
    if (institutionalSystemFormOpen) {
      setInstitutionalSystemFormOpen(false);
      return;
    }
    setInstitutionalSystemFormOpen(true);
    setSourceFormOpen(false);
    const parent = preferredParentCatalogConnection(institutionalSystems);
    const initialMode = parent ? "PARENT_API" : "SAMPLE_LAB";
    setInstitutionalSystemFormMode(initialMode);
    setSelectedLabSystemKey("");
    setParentCatalogConnectionId(parent?.system_connection_id ?? "");
    setParentChildCatalog(null);
    setParentChildCatalogError(null);
    setSelectedParentChildKey("");
    setInstitutionalSystemForm(initialInstitutionalSystemForm);
    if (initialMode === "SAMPLE_LAB") void loadLocalLabFixtureInfo();
  }

  function selectInstitutionalSystemFormMode(mode: "SAMPLE_LAB" | "MANUAL" | "PARENT_API") {
    setInstitutionalSystemFormMode(mode);
    setSelectedLabSystemKey("");
    setInstitutionalSystemForm(initialInstitutionalSystemForm);
    setParentChildCatalog(null);
    setParentChildCatalogError(null);
    setSelectedParentChildKey("");
    if (mode === "PARENT_API") {
      setParentCatalogConnectionId(preferredParentCatalogConnection(institutionalSystems)?.system_connection_id ?? "");
    } else {
      setParentCatalogConnectionId("");
    }
    if (mode === "SAMPLE_LAB" && !labFixtureInfo) void loadLocalLabFixtureInfo();
  }

  async function discoverParentChildSystems() {
    if (!parentCatalogConnectionId) {
      setParentChildCatalogError("Select a tested institutional parent API first.");
      return;
    }
    setParentChildCatalogLoading(true);
    setParentChildCatalogError(null);
    setParentChildCatalog(null);
    setSelectedParentChildKey("");
    setError(null);
    setNotice(null);
    try {
      const response = await institutionalSystemConnectivityApi.discoverChildSystems(
        workspaceId, profileId, parentCatalogConnectionId,
      );
      setParentChildCatalog(response);
      const firstAvailable = response.systems.find((system) => !system.already_registered);
      setSelectedParentChildKey(firstAvailable?.system_key ?? "");
      setNotice(`Discovered ${response.catalogued_child_count} child API(s) declared by ${response.parent_system_name}; ${response.already_registered_count} already registered. No source was added yet.`);
    } catch (cause) {
      setParentChildCatalogError(cause instanceof Error ? cause.message : "Unable to discover child APIs from the selected parent.");
    } finally {
      setParentChildCatalogLoading(false);
    }
  }

  function applyLocalLabTemplate(systemKey: string) {
    setSelectedLabSystemKey(systemKey);
    const template = labFixtureInfo?.systems.find((system) => system.system_key === systemKey);
    const sourceRole = LOCAL_IEC_LAB_SOURCE_ROLES[systemKey];
    if (!template || !sourceRole) {
      setError("Choose one of the validated local sample-source templates.");
      setInstitutionalSystemForm(initialInstitutionalSystemForm);
      return;
    }
    setError(null);
    setNotice(null);
    setInstitutionalSystemForm({
      system_key: template.system_key,
      system_name: template.system_name,
      vendor_name: LOCAL_IEC_LAB_VENDOR,
      source_role: sourceRole,
      environment: "TEST",
      base_url: LOCAL_IEC_LAB_BASE_URL,
      health_path: "/health",
      capabilities_path: `/api/v1/systems/${template.system_key}/capabilities`,
      acquisition_path: `/api/v1/systems/${template.system_key}/acquisitions`,
      auth_mode: "NONE",
      credential_reference: "",
      expected_schema_version: template.schema_version,
      evidence_families: template.evidence_families.join(", "),
      record_types: "",
      fields: "",
      source_metric_keys: "",
    });
  }

  function applyGrantScopeCatalogSnapshot(sourceNodeId: string, systemConnectionId: string, value: unknown) {
    const catalog = normalizeSourceScopeCatalog(value);
    setGrantScopeCatalogBySystemId((current) => ({ ...current, [systemConnectionId]: catalog }));
    if (grantScopeSelectionRef.current !== sourceNodeId) return;
    const dimensions = SOURCE_API_SCOPE_DIMENSIONS.filter((dimension) => (catalog[dimension.grantKey] ?? []).length > 0);
    const nextDimension = dimensions.find((dimension) => dimension.grantKey === grantScopeDimension)
      ?? dimensions.find((dimension) => dimension.grantKey === "account_ids")
      ?? dimensions[0]
      ?? SOURCE_API_SCOPE_DIMENSIONS[0];
    const candidates = catalog[nextDimension.grantKey] ?? [];
    const selectedValue = candidates.length === 1 ? candidates[0] : "";
    setGrantScopeDimension(nextDimension.grantKey);
    setGrantScopeValue(selectedValue);
    setGrantAuthorizedScopeJson(selectedValue ? JSON.stringify({ [nextDimension.grantKey]: [selectedValue] }, null, 2) : "{}");
    setGrantScopeCatalogError(null);
    setGrantScopeCatalogStatus(Object.keys(catalog).length > 0 ? "AVAILABLE" : "EMPTY");
  }

  async function refreshPersistedGrantScopeCatalog(sourceNodeId: string, system: InstitutionalSystemConnection) {
    setGrantScopeCatalogStatus("LOADING");
    setGrantScopeCatalogError(null);
    try {
      const inspection = await institutionalSystemConnectivityApi.inspectCapabilities(
        workspaceId,
        profileId,
        system.system_connection_id,
      );
      setCapabilityInspections((current) => ({ ...current, [system.system_connection_id]: inspection }));
      // The persisted inspection snapshot is authoritative. Fall back to the list snapshot
      // only for older backends whose inspection response omits optional catalogue metadata.
      const scopeCatalog = inspection.snapshot?.scope_catalog
        ?? system.discovered_capabilities?.scope_catalog
        ?? {};
      applyGrantScopeCatalogSnapshot(sourceNodeId, system.system_connection_id, scopeCatalog);
    } catch (cause) {
      const fallbackCatalog = normalizeSourceScopeCatalog(system.discovered_capabilities?.scope_catalog);
      setGrantScopeCatalogBySystemId((current) => ({ ...current, [system.system_connection_id]: fallbackCatalog }));
      if (grantScopeSelectionRef.current === sourceNodeId) {
        if (Object.keys(fallbackCatalog).length > 0) {
          applyGrantScopeCatalogSnapshot(sourceNodeId, system.system_connection_id, fallbackCatalog);
        } else {
          setGrantScopeCatalogStatus("ERROR");
          setGrantScopeCatalogError(cause instanceof Error ? cause.message : "Persisted capability inspection could not be loaded.");
        }
      }
    }
  }

  function handleGrantSourceSelection(sourceNodeId: string) {
    grantScopeSelectionRef.current = sourceNodeId;
    setGrantScopeCatalogStatus("IDLE");
    setGrantScopeCatalogError(null);
    setGrantSourceNodeId(sourceNodeId);
    setGrantFamilies("");
    setGrantRecordTypes("");
    setGrantFields("");
    setGrantSourceMetricKeys("");
    setGrantAuthorizedTimeStart("");
    setGrantAuthorizedTimeEnd("");
    setGrantTimeWindowPreset("SOURCE_HISTORY");
    const selectedNode = nodeById.get(sourceNodeId);
    const system = resolveInstitutionalSystemForSourceNode(institutionalSystems, sourceNodeId, selectedNode);
    // Source-native grants are generated from the saved workspace selection and
    // full current v1.1 declarations. Do not ask the operator to hand-retype keys.
    if (system && !isLocalRiskSampleConnection(system) && system.state.toUpperCase() === "CAPABILITIES_DISCOVERED") {
      const capabilities = system.discovered_capabilities as Partial<InstitutionalApiCapabilities>;
      const snapshotFamilies = capabilities.family_capabilities ?? [];
      const selectedNames = system.declared_evidence_families
        .map((family) => family.trim().toUpperCase())
        .filter((family) => family && family !== "TRUST_INTELLIGENCE");
      const selectedFamilies = snapshotFamilies.filter((family) => selectedNames.includes(family.evidence_family.trim().toUpperCase()));
      if (selectedFamilies.length && selectedFamilies.length === selectedNames.length) {
        setGrantFamilies(selectedFamilies.map((family) => family.evidence_family).join(", "));
        setGrantRecordTypes([...new Set(selectedFamilies.flatMap((family) => family.record_types))].join(", "));
        setGrantFields([...new Set(selectedFamilies.flatMap((family) => family.fields))].join(", "));
        // Metric identifiers are source-native tokens: preserve exact case.
        setGrantSourceMetricKeys([...new Set(selectedFamilies.flatMap((family) => family.source_metrics.map((metric) => metric.metric_key)))].join(", "));
        const histories = selectedFamilies.map((family) => family.history).filter((history) => history?.start && history?.end);
        const starts = histories.map((history) => new Date(history.start as string)).filter((date) => Number.isFinite(date.getTime()));
        const ends = histories.map((history) => new Date(history.end as string)).filter((date) => Number.isFinite(date.getTime()));
        if (starts.length && ends.length) {
          setGrantAuthorizedTimeStart(toDateTimeLocal(new Date(Math.min(...starts.map((date) => date.getTime()))).toISOString()));
          setGrantAuthorizedTimeEnd(toDateTimeLocal(new Date(Math.max(...ends.map((date) => date.getTime()))).toISOString()));
          setGrantTimeWindowPreset("SOURCE_HISTORY");
        } else {
          setGrantTimeWindowPreset("CUSTOM");
        }
      }
    }
    if (isLocalLabConnection(system)) {
      setGrantScopeInputMode("SELECTED_FIXTURE_SCOPE");
      const catalogPromise = labFixtureInfo ? Promise.resolve(labFixtureInfo) : loadLocalLabFixtureInfo();
      void catalogPromise.then((catalog) => {
        if (!catalog) return;
        const nextDimension = isLocalRiskSampleConnection(system)
          ? LOCAL_IEC_LAB_SCOPE_DIMENSIONS[0]
          : LOCAL_IEC_LAB_SCOPE_DIMENSIONS[2];
        const value = catalog.default_scope[nextDimension.fixtureKey];
        setGrantScopeDimension(nextDimension.grantKey);
        setGrantScopeValue(value);
        setGrantAuthorizedScopeJson(JSON.stringify({ [nextDimension.grantKey]: [value] }, null, 2));
      });
    } else {
      setGrantScopeInputMode("SELECTED_SOURCE_SCOPE");
      const capabilities = system?.discovered_capabilities as Partial<InstitutionalApiCapabilities> | undefined;
      const scopeCatalog = normalizeSourceScopeCatalog(capabilities?.scope_catalog);
      if (system) {
        setGrantScopeCatalogBySystemId((current) => ({ ...current, [system.system_connection_id]: scopeCatalog }));
      }
      const catalogDimensions = SOURCE_API_SCOPE_DIMENSIONS.filter((dimension) => (scopeCatalog[dimension.grantKey] ?? []).length > 0);
      const nextDimension = catalogDimensions.find((dimension) => dimension.grantKey === grantScopeDimension)
        ?? catalogDimensions.find((dimension) => dimension.grantKey === "account_ids")
        ?? catalogDimensions[0]
        ?? SOURCE_API_SCOPE_DIMENSIONS[0];
      const candidates = scopeCatalog[nextDimension.grantKey] ?? [];
      const value = candidates.length === 1 ? candidates[0] : "";
      setGrantScopeDimension(nextDimension.grantKey);
      setGrantScopeValue(value);
      setGrantAuthorizedScopeJson(value ? JSON.stringify({ [nextDimension.grantKey]: [value] }, null, 2) : "{}");
      if (system && system.state.toUpperCase() === "CAPABILITIES_DISCOVERED") {
        void refreshPersistedGrantScopeCatalog(sourceNodeId, system);
      } else {
        setGrantScopeCatalogStatus(Object.keys(scopeCatalog).length > 0 ? "AVAILABLE" : "EMPTY");
      }
    }
  }

  function updateManualGrantScopeDimension(dimensionKey: string) {
    const option = SOURCE_API_SCOPE_DIMENSIONS.find((item) => item.grantKey === dimensionKey);
    if (!option) return;
    const scopeCatalog = sourceScopeCatalog;
    const candidates = Array.isArray(scopeCatalog[option.grantKey])
      ? scopeCatalog[option.grantKey].filter((item): item is string => typeof item === "string" && Boolean(item.trim()))
      : [];
    const value = candidates.length === 1 ? candidates[0] : "";
    setGrantScopeDimension(option.grantKey);
    setGrantScopeInputMode("SELECTED_SOURCE_SCOPE");
    setGrantScopeValue(value);
    setGrantAuthorizedScopeJson(value ? JSON.stringify({ [option.grantKey]: [value] }, null, 2) : "{}");
  }

  function updateGrantScopeDimension(dimensionKey: string) {
    const option = LOCAL_IEC_LAB_SCOPE_DIMENSIONS.find((item) => item.grantKey === dimensionKey);
    if (!option) return;
    const value = labFixtureInfo?.default_scope[option.fixtureKey] ?? "";
    setGrantScopeDimension(option.grantKey);
    setGrantScopeValue(value);
    setGrantAuthorizedScopeJson(value ? JSON.stringify({ [option.grantKey]: [value] }, null, 2) : "{}");
  }

  function updateGrantScopeValue(value: string) {
    setGrantScopeValue(value);
    setGrantAuthorizedScopeJson(value.trim() ? JSON.stringify({ [grantScopeDimension]: [value] }, null, 2) : "{}");
  }

  function applyGrantTimeWindowPreset(preset: "SOURCE_HISTORY" | "LAST_24_HOURS" | "LAST_7_DAYS" | "LAST_30_DAYS" | "CUSTOM") {
    setGrantTimeWindowPreset(preset);
    if (preset === "CUSTOM") return;
    const ranges = grantSelectedFamilyOptions
      .map((family) => ({ start: family.history?.start, end: family.history?.end }))
      .filter((range): range is { start: string; end: string } => Boolean(range.start && range.end))
      .map((range) => ({ start: new Date(range.start).getTime(), end: new Date(range.end).getTime() }))
      .filter((range) => Number.isFinite(range.start) && Number.isFinite(range.end) && range.end >= range.start);
    if (!ranges.length) {
      setGrantAuthorizedTimeStart("");
      setGrantAuthorizedTimeEnd("");
      setError("Discover capabilities and select a family with a declared history window, or choose custom time bounds.");
      return;
    }
    const historyStart = Math.min(...ranges.map((range) => range.start));
    const historyEnd = Math.max(...ranges.map((range) => range.end));
    const duration = preset === "LAST_24_HOURS" ? 24 * 60 * 60 * 1000
      : preset === "LAST_7_DAYS" ? 7 * 24 * 60 * 60 * 1000
        : preset === "LAST_30_DAYS" ? 30 * 24 * 60 * 60 * 1000 : historyEnd - historyStart;
    const start = preset === "SOURCE_HISTORY" ? historyStart : Math.max(historyStart, historyEnd - duration);
    setGrantAuthorizedTimeStart(toDateTimeLocal(new Date(start).toISOString()));
    setGrantAuthorizedTimeEnd(toDateTimeLocal(new Date(historyEnd).toISOString()));
    setError(null);
  }

  function applyGrantFamilySelection(nextNames: string[]) {
    const uniqueNames = [...new Set(nextNames.map((name) => name.trim().toUpperCase()))];
    setGrantFamilies(uniqueNames.join(", "));
    const nextFamilies = grantFamilyOptions.filter((candidate) => uniqueNames.includes(candidate.evidence_family.trim().toUpperCase()));
    const nextRecordTypes = [...new Set(nextFamilies.flatMap((candidate) => candidate.record_types))];
    const nextRecordTypeSet = new Set(nextRecordTypes.map((token) => token.trim().toUpperCase()));
    const declaredMetrics = nextFamilies.flatMap((candidate) => candidate.source_metrics);
    const eligibleMetrics = declaredMetrics.filter((metric) => metricInputRecordTypes(metric).every((inputType) => nextRecordTypeSet.has(inputType)));
    const droppedDependentMetrics = declaredMetrics
      .filter((metric) => !eligibleMetrics.includes(metric))
      .map((metric) => metric.metric_key);
    setGrantRecordTypes(nextRecordTypes.join(", "));
    setGrantFields([...new Set(nextFamilies.flatMap((candidate) => candidate.fields))].join(", "));
    setGrantSourceMetricKeys([...new Set(eligibleMetrics.map((metric) => metric.metric_key))].join(", "));
    if (droppedDependentMetrics.length) {
      setError(`The following metrics were excluded because their declared input record types are outside the selected families: ${droppedDependentMetrics.join(", ")}. Select the required family to include them.`);
    } else {
      setError(null);
    }
    const histories = nextFamilies.map((candidate) => candidate.history).filter((history) => history?.start && history?.end);
    if (histories.length) {
      const starts = histories.map((history) => new Date(history.start as string)).filter((date) => Number.isFinite(date.getTime()));
      const ends = histories.map((history) => new Date(history.end as string)).filter((date) => Number.isFinite(date.getTime()));
      if (starts.length) setGrantAuthorizedTimeStart(toDateTimeLocal(new Date(Math.min(...starts.map((date) => date.getTime()))).toISOString()));
      if (ends.length) setGrantAuthorizedTimeEnd(toDateTimeLocal(new Date(Math.max(...ends.map((date) => date.getTime()))).toISOString()));
      if (starts.length && ends.length) setGrantTimeWindowPreset("SOURCE_HISTORY");
    } else {
      setGrantAuthorizedTimeStart("");
      setGrantAuthorizedTimeEnd("");
      setGrantTimeWindowPreset("CUSTOM");
    }
  }

  function toggleGrantFamily(family: InstitutionalFamilyCapability, checked: boolean) {
    const existing = grantSelectedFamilyNames.map((name) => name.toUpperCase());
    const familyName = family.evidence_family.trim().toUpperCase();
    const nextNames = checked
      ? (existing.includes(familyName) ? existing : [...existing, familyName])
      : existing.filter((name) => name !== familyName);
    applyGrantFamilySelection(nextNames);
  }

  function selectAllCurrentGrantCapabilities() {
    applyGrantFamilySelection(grantFamilyOptions.map((family) => family.evidence_family));
  }

  function toggleGrantToken(currentValue: string, setter: (value: string) => void, token: string, checked: boolean) {
    const existing = parseCsv(currentValue);
    const next = checked
      ? (existing.includes(token) ? existing : [...existing, token])
      : existing.filter((item) => item !== token);
    setter(next.join(", "));
  }

  function metricInputRecordTypes(metric: unknown): string[] {
    if (!metric || typeof metric !== "object") return [];
    const value = metric as Record<string, unknown>;
    const items: string[] = [];
    if (typeof value.input_record_type === "string" && value.input_record_type.trim()) items.push(value.input_record_type.trim().toUpperCase());
    if (Array.isArray(value.input_record_types)) {
      items.push(...value.input_record_types.filter((item): item is string => typeof item === "string" && Boolean(item.trim())).map((item) => item.trim().toUpperCase()));
    }
    return [...new Set(items)];
  }

  function requiredGrantFieldDeclarations(recordTypes: string[]): Array<{ field: string; recordType: string; family: string }> {
    const selectedTypes = new Set(recordTypes.map((value) => value.trim().toUpperCase()));
    const declarations: Array<{ field: string; recordType: string; family: string }> = [];
    for (const family of grantSelectedFamilyOptions) {
      for (const requirement of family.record_requirements ?? []) {
        const recordType = requirement.record_type.trim().toUpperCase();
        if (!selectedTypes.has(recordType)) continue;
        for (const field of requirement.required_fields) {
          declarations.push({ field: field.trim(), recordType, family: family.evidence_family });
        }
      }
    }
    return declarations;
  }

  function isRequiredGrantField(token: string): boolean {
    return requiredGrantFieldDeclarations(parseCsv(grantRecordTypes)).some((item) => item.field === token);
  }

  function toggleGrantField(token: string, checked: boolean) {
    if (!checked) {
      const owners = requiredGrantFieldDeclarations(parseCsv(grantRecordTypes))
        .filter((item) => item.field === token)
        .map((item) => item.recordType);
      if (owners.length) {
        setError(`Cannot remove ${token}: it is required by selected source record type(s) ${[...new Set(owners)].join(", ")}.`);
        return;
      }
    }
    setError(null);
    toggleGrantToken(grantFields, setGrantFields, token, checked);
  }

  function toggleGrantRecordType(token: string, checked: boolean) {
    const normalized = token.trim().toUpperCase();
    const current = parseCsv(grantRecordTypes);
    const next = checked
      ? (current.some((item) => item.trim().toUpperCase() === normalized) ? current : [...current, normalized])
      : current.filter((item) => item.trim().toUpperCase() !== normalized);
    setGrantRecordTypes(next.join(", "));
    if (checked) {
      const requiredFields = requiredGrantFieldDeclarations(next).map((item) => item.field);
      setGrantFields([...new Set([...parseCsv(grantFields), ...requiredFields])].join(", "));
    }
    if (!checked) {
      const dependentMetricKeys = new Set(grantSelectedFamilyOptions.flatMap((family) => family.source_metrics
        .filter((metric) => metricInputRecordTypes(metric).includes(normalized))
        .map((metric) => metric.metric_key)));
      setGrantSourceMetricKeys(parseCsv(grantSourceMetricKeys).filter((key) => !dependentMetricKeys.has(key)).join(", "));
    }
  }

  function toggleGrantSourceMetric(token: string, checked: boolean) {
    const metric = grantSelectedFamilyOptions.flatMap((family) => family.source_metrics).find((item) => item.metric_key === token);
    if (checked && metric) {
      const requiredTypes = metricInputRecordTypes(metric);
      const availableTypes = new Set(grantSelectableRecordTypes.map((item) => item.trim().toUpperCase()));
      const unavailableTypes = requiredTypes.filter((item) => !availableTypes.has(item));
      if (unavailableTypes.length) {
        setError(`Metric ${token} depends on record type(s) outside the currently selected family set: ${unavailableTypes.join(", ")}. Select the corresponding family first.`);
        return;
      }
      let nextTypes = parseCsv(grantRecordTypes).map((item) => item.trim().toUpperCase());
      if (requiredTypes.length) {
        nextTypes = [...new Set([...nextTypes, ...requiredTypes])];
        setGrantRecordTypes(nextTypes.join(", "));
      }
      const requiredFields = requiredGrantFieldDeclarations(nextTypes).map((item) => item.field);
      if (requiredFields.length) {
        setGrantFields([...new Set([...parseCsv(grantFields), ...requiredFields])].join(", "));
      }
    }
    setError(null);
    toggleGrantToken(grantSourceMetricKeys, setGrantSourceMetricKeys, token, checked);
  }

  function applyRecommendedLocalGrantPreset() {
    if (!grantCanUseLocalRiskAcquisitionPreset || !selectedGrantInstitutionalSystem || !grantFamilyOptions.length) {
      setError("Discover the local risk source's family-scoped capabilities before applying its bounded acquisition grant.");
      return;
    }
    const family = grantFamilyOptions.find((item) => item.evidence_family === "RISK_POSITION");
    if (!family) {
      setError("The local risk source has not declared the required risk evidence family. Refresh source discovery before creating this grant.");
      return;
    }
    setGrantOperations(["ACQUIRE_EVIDENCE"]);
    setGrantFamilies(family.evidence_family);
    setGrantRecordTypes(family.record_types.join(", "));
    setGrantFields(family.fields.join(", "));
    setGrantSourceMetricKeys(family.source_metrics.map((metric) => metric.metric_key).join(", "));
    const scopeOption = isLocalRiskSampleConnection(selectedGrantInstitutionalSystem)
      ? LOCAL_IEC_LAB_SCOPE_DIMENSIONS[0]
      : LOCAL_IEC_LAB_SCOPE_DIMENSIONS[2];
    const scopeValue = labFixtureInfo?.default_scope[scopeOption.fixtureKey] ?? "";
    setGrantScopeDimension(scopeOption.grantKey);
    setGrantScopeValue(scopeValue);
    setGrantScopeInputMode("SELECTED_FIXTURE_SCOPE");
    setGrantAuthorizedScopeJson(scopeValue ? JSON.stringify({ [scopeOption.grantKey]: [scopeValue] }, null, 2) : "{}");
    if (family.history?.start) setGrantAuthorizedTimeStart(toDateTimeLocal(family.history.start));
    if (family.history?.end) setGrantAuthorizedTimeEnd(toDateTimeLocal(family.history.end));
    setGrantTimeWindowPreset("SOURCE_HISTORY");
    setGrantScopeRef(`TTL-IEC-LOCAL-TEST:${displaySystemKey(selectedGrantInstitutionalSystem.system_key)}`);
    setGrantLicenseState("NOT_REQUIRED");
    setGrantCredentialRef("");
    setGrantLicenseRef("");
    setGrantConsentRef("");
    setError(null);
    setNotice("Local acquisition grant settings have been populated from the persisted source capabilities and current account scope. Review the selected permissions and allowlist, then explicitly create the grant. This does not approve a production mapping or start acquisition.");
  }

  async function handleAttachSource(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedConnection?.provider_source_context_id) return;
    setSavingSource(true);
    setError(null);
    setNotice(null);
    try {
      const node = await institutionalEvidenceConnectivityApi.attachSource(workspaceId, profileId, {
        psc_id: selectedConnection.provider_source_context_id,
        source_label: sourceLabel.trim() || `${selectedConnection.connection_name} — ${selectedConnection.provider}`,
        source_category: sourceCategory.trim() || selectedConnection.engine.toUpperCase(),
      });
      setNotice(`Source attached to institutional topology: ${node.source_label}.`);
      setSourceFormOpen(false);
      setSelectedConnectionId("");
      setSourceLabel("");
      setSourceCategory("");
      await load(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to attach this source.");
    } finally {
      setSavingSource(false);
    }
  }

  async function handleCreateInstitutionalSystem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (institutionalSystemFormMode === "PARENT_API") {
      const parent = institutionalSystems.find((system) => system.system_connection_id === parentCatalogConnectionId);
      const child = parentChildCatalog?.systems.find((system) => system.system_key === selectedParentChildKey);
      if (!parent || !isEligibleParentCatalogConnection(parent)) {
        setError("Select a parent API with a successful recent connection test before registering one of its child APIs.");
        return;
      }
      if (!parentChildCatalog || parentChildCatalog.parent_system_connection_id !== parent.system_connection_id || !child) {
        setError("Discover the child API catalog from the selected parent, then select a child returned by that catalog.");
        return;
      }
      if (child.already_registered) {
        setError("This child API is already registered under this parent. Select another discovered API.");
        return;
      }
      setCreatingInstitutionalSystem(true);
      setError(null);
      setNotice(null);
      try {
        const payload: InstitutionalSystemCreatePayload = {
          system_key: child.system_key,
          system_name: child.system_name,
          vendor_name: child.institution_name || parent.vendor_name || parent.system_name,
          source_role: child.source_role,
          environment: parent.environment,
          base_url: parent.base_url,
          health_path: parent.health_path,
          capabilities_path: child.capabilities_path,
          acquisition_path: child.acquisition_path,
          auth_mode: parent.auth_mode,
          // Server-side route inherits the credential reference from parent; secrets aren't exposed by list DTOs.
          expected_schema_version: undefined,
          evidence_families: [],
          record_types: [],
          fields: [],
          source_metric_keys: [],
          parent_system_connection_id: parent.system_connection_id,
        };
        const created = await institutionalSystemConnectivityApi.create(workspaceId, profileId, payload);
        await load(true);
        setInstitutionalSystemFormOpen(false);
        setParentChildCatalog(null);
        setSelectedParentChildKey("");
        setNotice(`Registered ${created.system_name} under parent ${parent.system_name}. Test connection and discover capabilities before reviewing source families or creating a scoped grant.`);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Unable to register the selected child API.");
      } finally {
        setCreatingInstitutionalSystem(false);
      }
      return;
    }
    const form = institutionalSystemForm;
    if (institutionalSystemFormMode === "SAMPLE_LAB") {
      if (!selectedLabSystemKey || !isKnownLabSystemKey(selectedLabSystemKey)
        || form.system_key !== selectedLabSystemKey
        || form.base_url.replace(/\/+$/, "") !== LOCAL_IEC_LAB_BASE_URL
        || form.environment.toUpperCase() !== "TEST"
        || form.auth_mode !== "NONE") {
        setError("Select a validated local TEST source template. Sample templates cannot target arbitrary endpoints or non-test environments.");
        return;
      }
    }
    const families = parseCsv(form.evidence_families).map((item) => item.toUpperCase());
    if (institutionalSystemFormMode === "SAMPLE_LAB") {
      if (!form.system_key.trim() || !form.system_name.trim() || !form.vendor_name.trim() || !form.source_role || !form.environment.trim() || !form.base_url.trim() || !form.health_path.trim() || !form.capabilities_path.trim() || !form.acquisition_path.trim() || !form.auth_mode) {
        setError("The validated sample template is incomplete. Reload the sample catalogue and select a validated system.");
        return;
      }
    } else {
      if (!form.system_name.trim() || !form.source_role || !form.environment.trim() || !form.base_url.trim() || !form.auth_mode) {
        setError("Complete the system name, primary classification, environment, base endpoint and authentication method.");
        return;
      }
      if (/^http:\/\//i.test(form.base_url.trim()) && form.auth_mode !== "NONE") {
        setError("Bearer credentials cannot be sent over cleartext HTTP. Use HTTPS or choose no authentication for an explicitly permitted HTTP endpoint.");
        return;
      }
    }
    if (form.auth_mode === "BEARER_ENV_REF" && !form.credential_reference.trim()) {
      setError("Bearer authentication requires a server-side env:// credential reference.");
      return;
    }
    setCreatingInstitutionalSystem(true);
    setError(null);
    setNotice(null);
    try {
      const payload: InstitutionalSystemCreatePayload = {
        system_key: form.system_key.trim() || suggestInstitutionalSystemKey(form.system_name),
        system_name: form.system_name.trim(),
        vendor_name: form.vendor_name.trim() || form.system_name.trim(),
        source_role: form.source_role,
        environment: form.environment.trim(),
        base_url: form.base_url.trim(),
        health_path: form.health_path.trim() || "/health",
        capabilities_path: form.capabilities_path.trim() || "/.well-known/ttl-capabilities",
        acquisition_path: form.acquisition_path.trim() || "/api/v1/ttl/acquire",
        auth_mode: form.auth_mode,
        credential_reference: form.auth_mode === "BEARER_ENV_REF" ? form.credential_reference.trim() : undefined,
        expected_schema_version: form.expected_schema_version.trim() || undefined,
        evidence_families: families,
        record_types: parseCsv(form.record_types).map((item) => item.toUpperCase()),
        fields: parseCsv(form.fields),
        source_metric_keys: parseCsv(form.source_metric_keys),
      };
      const created = await institutionalSystemConnectivityApi.create(workspaceId, profileId, payload);
      await load(true);
      setInstitutionalSystemFormOpen(false);
      setInstitutionalSystemForm(initialInstitutionalSystemForm);
      setNotice(`Institutional system profile created for ${created.system_name}. Connectivity and capability discovery are separate; evidence acquisition remains disabled.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to create the institutional system connection profile.");
    } finally {
      setCreatingInstitutionalSystem(false);
    }
  }

  function startInstitutionalSystemConfigurationEdit(system: InstitutionalSystemConnection) {
    setEditingInstitutionalSystemId(system.system_connection_id);
    setInstitutionalSystemEditForm({
      base_url: system.base_url,
      health_path: system.health_path,
      capabilities_path: system.capabilities_path,
      acquisition_path: system.acquisition_path,
      auth_mode: system.auth_mode,
      credential_reference: "",
      // A reconfiguration should not inherit a schema pin from the previous endpoint.
      // IEC pins the schema returned by the next successful discovery unless the
      // operator explicitly opts into an approved manual schema pin.
      expected_schema_version: "",
      use_manual_schema_pin: false,
    });
    setError(null);
    setNotice(null);
  }

  async function handleUpdateInstitutionalSystemConfiguration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const connectionId = editingInstitutionalSystemId;
    const form = institutionalSystemEditForm;
    if (!connectionId || !form) {
      setError("Select an existing connection before editing its configuration.");
      return;
    }
    if (!form.base_url.trim() || !form.health_path.trim() || !form.capabilities_path.trim() || !form.acquisition_path.trim()) {
      setError("Base endpoint, health path, capability path and acquisition-path metadata are required.");
      return;
    }
    if (/^http:\/\//i.test(form.base_url.trim()) && form.auth_mode !== "NONE") {
      setError("Bearer credentials cannot be sent over cleartext HTTP. Use HTTPS or choose no authentication for an explicitly permitted HTTP endpoint.");
      return;
    }
    if (form.use_manual_schema_pin && !form.expected_schema_version.trim()) {
      setError("Enter the approved schema version, or leave manual schema pinning disabled to let IEC detect it on the next discovery.");
      return;
    }
    if (form.auth_mode === "BEARER_ENV_REF" && !form.credential_reference.trim()) {
      const original = institutionalSystems.find((system) => system.system_connection_id === connectionId);
      if (!original?.has_credential_reference) {
        setError("Bearer authentication needs a server-side env:// reference. Enter one below; secret values must never be pasted here.");
        return;
      }
    }

    setSavingInstitutionalSystemConfiguration(true);
    setError(null);
    setNotice(null);
    try {
      const payload: InstitutionalSystemConfigurationUpdatePayload = {
        base_url: form.base_url.trim(),
        health_path: form.health_path.trim(),
        capabilities_path: form.capabilities_path.trim(),
        acquisition_path: form.acquisition_path.trim(),
        auth_mode: form.auth_mode,
        expected_schema_version: form.use_manual_schema_pin ? form.expected_schema_version.trim() : "",
        retain_schema_pin: form.use_manual_schema_pin,
        ...(form.auth_mode === "BEARER_ENV_REF" && form.credential_reference.trim()
          ? { credential_reference: form.credential_reference.trim() }
          : {}),
      };
      const result = await institutionalSystemConnectivityApi.updateConfiguration(
        workspaceId, profileId, connectionId, payload,
      );
      await load(true);
      setEditingInstitutionalSystemId(null);
      setInstitutionalSystemEditForm(null);
      setNotice(result.configuration_changed
        ? `Connection configuration updated for ${result.system.system_name}. Previous test and capability snapshot were invalidated; run Test connection, then Discover capabilities. Source/PSC identity was preserved. No evidence was acquired.`
        : `No connection configuration changes were detected for ${result.system.system_name}.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to update the institutional connection configuration.");
    } finally {
      setSavingInstitutionalSystemConfiguration(false);
    }
  }

  async function handleInstitutionalSystemAction(system: InstitutionalSystemConnection, action: "test" | "discover") {
    const actionKey = `${system.system_connection_id}:${action}`;
    setBusyInstitutionalSystemAction(actionKey);
    setError(null);
    setNotice(null);
    try {
      if (action === "test") {
        const result = await institutionalSystemConnectivityApi.test(workspaceId, profileId, system.system_connection_id);
        await load(true);
        setNotice(`Connectivity test passed for ${system.system_name} (HTTP ${result.test.http_status}). No evidence was acquired.`);
      } else {
        const result = await institutionalSystemConnectivityApi.discover(workspaceId, profileId, system.system_connection_id);
        await load(true);
        const discoveredFamilies = result.capabilities.family_capabilities ?? [];
        const discoveredRecordTypes = discoveredFamilies.length
          ? [...new Set(discoveredFamilies.flatMap((family) => family.record_types))]
          : (result.capabilities.record_types ?? []);
        const discoveredFields = discoveredFamilies.length
          ? [...new Set(discoveredFamilies.flatMap((family) => family.fields))]
          : (result.capabilities.fields ?? []);
        const discoveredMetricCount = discoveredFamilies.length
          ? discoveredFamilies.reduce((count, family) => count + family.source_metrics.length, 0)
          : (result.capabilities.source_metrics ?? []).length;
        const inspection = await institutionalSystemConnectivityApi.inspectCapabilities(workspaceId, profileId, system.system_connection_id);
        setCapabilityInspections((current) => ({ ...current, [system.system_connection_id]: inspection }));
        const inspectedScopeCatalog = inspection.snapshot?.scope_catalog ?? result.capabilities.scope_catalog ?? {};
        setGrantScopeCatalogBySystemId((current) => ({
          ...current,
          [system.system_connection_id]: normalizeSourceScopeCatalog(inspectedScopeCatalog),
        }));
        if (grantScopeSelectionRef.current === system.source_node_id) {
          applyGrantScopeCatalogSnapshot(system.source_node_id, system.system_connection_id, inspectedScopeCatalog);
        }
        const validFamilies = new Set((inspection.snapshot?.family_capabilities ?? []).map((family) => family.evidence_family));
        setCapabilityFamilyDrafts((current) => ({
          ...current,
          [system.system_connection_id]: (inspection.workspace_declaration.evidence_families ?? []).filter((family) => validFamilies.has(family)),
        }));
        setCapabilitySelectionReasons((current) => ({
          ...current,
          [system.system_connection_id]: current[system.system_connection_id] || "Reviewed latest source-declared capability snapshot in the operator console.",
        }));
        setNotice(`Source-declared capabilities recorded for ${system.system_name}: ${discoveredRecordTypes.length} record types, ${discoveredFields.length} unique fields, and ${discoveredMetricCount} source metric definitions across ${discoveredFamilies.length} family-scoped declarations. Review the persisted snapshot and explicitly save selected families. No evidence was acquired.`);
      }
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : `Unable to ${action} institutional source.`;
      await load(true);
      setError(message);
    } finally {
      setBusyInstitutionalSystemAction(null);
    }
  }

  async function handleInspectInstitutionalCapabilities(system: InstitutionalSystemConnection) {
    setBusyCapabilityInspectionId(system.system_connection_id);
    setError(null);
    setNotice(null);
    try {
      const inspection = await institutionalSystemConnectivityApi.inspectCapabilities(workspaceId, profileId, system.system_connection_id);
      setCapabilityInspections((current) => ({ ...current, [system.system_connection_id]: inspection }));
      const validFamilies = new Set((inspection.snapshot?.family_capabilities ?? []).map((family) => family.evidence_family));
      setCapabilityFamilyDrafts((current) => ({
        ...current,
        [system.system_connection_id]: current[system.system_connection_id]
          ?? (inspection.workspace_declaration.evidence_families ?? []).filter((family) => validFamilies.has(family)),
      }));
      setCapabilitySelectionReasons((current) => ({
        ...current,
        [system.system_connection_id]: current[system.system_connection_id]
          || "Reviewed latest source-declared capability snapshot in the operator console.",
      }));
      setNotice(
        inspection.inspection_status === "NOT_DISCOVERED"
          ? `No persisted capability snapshot exists for ${system.system_name}. Test the connection, then discover capabilities.`
          : `Persisted capability snapshot revalidated for ${system.system_name}. Declarations do not authorize acquisition.`,
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Persisted capability inspection failed.");
    } finally {
      setBusyCapabilityInspectionId(null);
    }
  }

  function toggleCapabilityFamilyDraft(systemConnectionId: string, familyName: string, checked: boolean) {
    setCapabilityFamilyDrafts((current) => {
      const existing = current[systemConnectionId] ?? [];
      const next = checked
        ? (existing.includes(familyName) ? existing : [...existing, familyName])
        : existing.filter((family) => family !== familyName);
      return { ...current, [systemConnectionId]: next };
    });
  }

  async function handleSaveCapabilitySelection(system: InstitutionalSystemConnection) {
    const inspection = capabilityInspections[system.system_connection_id];
    if (!inspection || !inspection.family_selection_allowed) {
      setError("A validated v1.1 family-scoped capability snapshot is required before saving family selection.");
      return;
    }
    const reason = (capabilitySelectionReasons[system.system_connection_id] || "").trim();
    if (reason.length < 3) {
      setError("Provide an audit reason of at least three characters.");
      return;
    }
    setBusyCapabilitySelectionId(system.system_connection_id);
    setError(null);
    setNotice(null);
    try {
      const selected = capabilityFamilyDrafts[system.system_connection_id] ?? [];
      const response = await institutionalSystemConnectivityApi.selectCapabilities(
        workspaceId,
        profileId,
        system.system_connection_id,
        { selected_evidence_families: selected, reason },
      );
      await load(true);
      const refreshed = await institutionalSystemConnectivityApi.inspectCapabilities(workspaceId, profileId, system.system_connection_id);
      setCapabilityInspections((current) => ({ ...current, [system.system_connection_id]: refreshed }));
      setCapabilityFamilyDrafts((current) => ({ ...current, [system.system_connection_id]: response.selected_evidence_families }));
      setNotice(`Workspace source-family selection saved for ${system.system_name}: ${response.selected_evidence_families.length} family/families. This did not grant authorization or enable acquisition.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Workspace source-family selection could not be saved.");
    } finally {
      setBusyCapabilitySelectionId(null);
    }
  }

  async function handleCreateRelationship(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!relationFrom || !relationTo || relationFrom === relationTo) return;
    setSavingRelationship(true);
    setError(null);
    setNotice(null);
    try {
      await institutionalEvidenceConnectivityApi.createRelationship(workspaceId, profileId, {
        source_node_id: relationFrom,
        related_source_node_id: relationTo,
        relationship_type: relationType,
      });
      setNotice("Source relationship recorded.");
      setRelationshipOpen(false);
      await load(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to record the relationship.");
    } finally {
      setSavingRelationship(false);
    }
  }

  async function handleCreateGrant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const source = nodeById.get(grantSourceNodeId);
    if (!source) return;
    const operations = grantOperations;
    const families = parseCsv(grantFamilies).map((item) => item.toUpperCase());
    if (!operations.length || !families.length) {
      setError("Select at least one read-only operation and enter at least one evidence family.");
      return;
    }
    const recordTypes = parseCsv(grantRecordTypes).map((item) => item.trim().toUpperCase());
    const fields = parseCsv(grantFields).map((item) => item.trim());
    const sourceMetricKeys = parseCsv(grantSourceMetricKeys).map((item) => item.trim());
    const usesSourceNativeCapabilityBinding = Boolean(selectedGrantInstitutionalSystem && !selectedGrantIsLocalRiskSample);
    if (usesSourceNativeCapabilityBinding) {
      const availableFamilies = new Set(grantFamilyOptions.map((family) => family.evidence_family.trim().toUpperCase()));
      const selectedFamilies = families.map((family) => family.trim().toUpperCase());
      const selectedFamilySet = new Set(selectedFamilies);
      const selectedFamilyOptions = grantFamilyOptions.filter((family) => selectedFamilySet.has(family.evidence_family.trim().toUpperCase()));
      const availableTypes = new Set(selectedFamilyOptions.flatMap((family) => family.record_types.map((value) => value.trim().toUpperCase())));
      const availableFields = new Set(selectedFamilyOptions.flatMap((family) => family.fields.map((value) => value.trim())));
      const availableMetrics = new Set(selectedFamilyOptions.flatMap((family) => family.source_metrics.map((metric) => metric.metric_key)));
      const selectedTypes = recordTypes.map((value) => value.trim().toUpperCase());
      const selectedFields = fields.map((value) => value.trim());
      const selectedMetrics = sourceMetricKeys.map((value) => value.trim());
      const unique = (values: string[]) => new Set(values).size === values.length;
      if (!grantFamilyOptions.length || !selectedFamilies.length
        || !unique(selectedFamilies) || selectedFamilies.some((family) => !availableFamilies.has(family))) {
        setError("Select one or more evidence families from the current saved source capability snapshot.");
        return;
      }
      if (!unique(selectedTypes) || selectedTypes.some((token) => !availableTypes.has(token))) {
        setError("Record types must be selected from the declared capabilities of the chosen grant families.");
        return;
      }
      if (!unique(selectedFields) || selectedFields.some((token) => !availableFields.has(token))) {
        setError("Fields must be selected from the declared capabilities of the chosen grant families.");
        return;
      }
      if (!unique(selectedMetrics) || selectedMetrics.some((token) => !availableMetrics.has(token))) {
        setError("Source metric keys must be selected exactly as declared by the chosen grant families.");
        return;
      }
      if (!selectedTypes.length && !selectedMetrics.length) {
        setError("Authorize at least one declared raw record type or source metric.");
        return;
      }
      if (selectedTypes.length && !selectedFields.length) {
        setError("Select at least one allowed field when authorizing raw evidence record types.");
        return;
      }
      if (selectedFields.length && !selectedTypes.length) {
        setError("Field allowlists require at least one selected raw evidence record type.");
        return;
      }
      for (const family of selectedFamilyOptions) {
        const familyName = family.evidence_family.trim().toUpperCase();
        const familyTypes = family.record_types.map((value) => value.trim().toUpperCase()).filter((value) => selectedTypes.includes(value));
        const familyMetrics = family.source_metrics.map((metric) => metric.metric_key).filter((value) => selectedMetrics.includes(value));
        if (!familyTypes.length && !familyMetrics.length) {
          setError(`Selected family ${label(familyName)} must contribute at least one selected record type or source metric.`);
          return;
        }
        const familyAllowedFields = new Set(family.fields.map((value) => value.trim()));
        if (familyTypes.length && !selectedFields.some((fieldName) => familyAllowedFields.has(fieldName))) {
          setError(`Selected raw record types in ${label(familyName)} require at least one allowed field from that family's declaration.`);
          return;
        }
        const missingRequired = (family.record_requirements ?? [])
          .filter((item) => familyTypes.includes(item.record_type.trim().toUpperCase()))
          .flatMap((item) => item.required_fields.filter((fieldName) => !selectedFields.includes(fieldName))
            .map((fieldName) => `${item.record_type}:${fieldName}`));
        if (missingRequired.length) {
          setError(`The grant omits source-required fields for selected record types: ${missingRequired.join(", ")}. Restore those fields before creating the grant.`);
          return;
        }
      }
      const sourceMetricInputRecordTypes = (metric: unknown): string[] => {
        if (!metric || typeof metric !== "object") return [];
        const value = metric as Record<string, unknown>;
        const items: string[] = [];
        if (typeof value.input_record_type === "string" && value.input_record_type.trim()) items.push(value.input_record_type.trim().toUpperCase());
        if (Array.isArray(value.input_record_types)) {
          items.push(...value.input_record_types.filter((item): item is string => typeof item === "string" && Boolean(item.trim())).map((item) => item.trim().toUpperCase()));
        }
        return [...new Set(items)];
      };
      for (const family of selectedFamilyOptions) {
        for (const metric of family.source_metrics.filter((item) => selectedMetrics.includes(item.metric_key))) {
          const missingInputs = sourceMetricInputRecordTypes(metric).filter((inputType) => !selectedTypes.includes(inputType));
          if (missingInputs.length) {
            setError(`Metric ${metric.metric_key} requires its declared input record type(s): ${missingInputs.join(", ")}. Select those record types to preserve lineage.`);
            return;
          }
        }
      }
    }
    if (!recordTypes.length && !sourceMetricKeys.length) {
      setError("The grant must authorize at least one raw evidence record type or source metric.");
      return;
    }
    if (recordTypes.length && !fields.length) {
      setError("To keep the grant bounded, specify at least one allowed field for raw evidence acquisition.");
      return;
    }
    let authorizedScope: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(grantAuthorizedScopeJson);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("Authorized scope must be a JSON object.");
      }
      authorizedScope = parsed as Record<string, unknown>;
      const hasBoundDimension = Object.values(authorizedScope).some((value) =>
        Array.isArray(value) && value.length > 0 && value.every((item) => typeof item === "string" && item.trim().length > 0),
      );
      if (!hasBoundDimension) {
        throw new Error("Authorized scope must contain at least one non-empty string-array dimension, such as account_ids.");
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Authorized scope JSON is invalid.");
      return;
    }
    if (!grantAuthorizedTimeStart || !grantAuthorizedTimeEnd) {
      setError("Provide both authorized time-window boundaries. Grant expiry is separate from evidence time scope.");
      return;
    }
    const authorizedTimeStart = new Date(grantAuthorizedTimeStart);
    const authorizedTimeEnd = new Date(grantAuthorizedTimeEnd);
    if (!Number.isFinite(authorizedTimeStart.getTime()) || !Number.isFinite(authorizedTimeEnd.getTime()) || authorizedTimeStart > authorizedTimeEnd) {
      setError("Authorized time scope must have valid start/end values with start no later than end.");
      return;
    }
    setSavingGrant(true);
    setError(null);
    setNotice(null);
    try {
      await institutionalEvidenceConnectivityApi.createGrant(workspaceId, profileId, {
        source_node_ids: [source.source_node_id],
        psc_ids: [source.psc_id],
        operations,
        evidence_families: families,
        record_types: recordTypes,
        fields,
        source_metric_keys: sourceMetricKeys,
        authorized_scope: authorizedScope,
        authorized_time_scope: {
          start: authorizedTimeStart.toISOString(),
          end: authorizedTimeEnd.toISOString(),
        },
        authorization_scope_ref: grantScopeRef.trim() || undefined,
        credential_reference: grantCredentialRef.trim() || undefined,
        license_reference: grantLicenseRef.trim() || undefined,
        license_state: grantLicenseState,
        consent_reference: grantConsentRef.trim() || undefined,
        expires_at: grantExpiry ? new Date(`${grantExpiry}T23:59:59.000Z`).toISOString() : undefined,
      });
      setNotice("Read-only authorization grant created. The grant records permission scope; it does not start acquisition.");
      setGrantFormOpen(false);
      await load(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to create the authorization grant.");
    } finally {
      setSavingGrant(false);
    }
  }

  async function handleRevokeGrant(grant: IECGrant) {
    const reason = window.prompt("Enter the reason for revoking this authorization grant (minimum 3 characters):", "Authorization no longer required");
    if (!reason || reason.trim().length < 3) return;
    setError(null);
    setNotice(null);
    try {
      await institutionalEvidenceConnectivityApi.revokeGrant(workspaceId, profileId, grant.grant_id, reason.trim());
      setNotice(`Authorization grant revoked: ${grant.grant_id}`);
      await load(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to revoke the authorization grant.");
    }
  }

  async function toggleCapabilities(node: IECSourceNode) {
    if (capabilityOpenId === node.source_node_id) {
      setCapabilityOpenId(null);
      return;
    }
    setCapabilityOpenId(node.source_node_id);
    if (capabilityResults[node.source_node_id]) return;
    setCapabilityLoadingId(node.source_node_id);
    setCapabilityNotes((current) => ({ ...current, [node.source_node_id]: "" }));
    try {
      const result = await institutionalEvidenceConnectivityApi.getCapabilities(workspaceId, profileId, node.source_node_id);
      setCapabilityResults((current) => ({ ...current, [node.source_node_id]: result.capabilities ?? [] }));
      setCapabilityNotes((current) => ({ ...current, [node.source_node_id]: result.capability_semantics ?? "Capability declarations do not prove current availability or claim sufficiency." }));
    } catch (cause) {
      setCapabilityNotes((current) => ({ ...current, [node.source_node_id]: cause instanceof Error ? cause.message : "Capabilities could not be loaded." }));
      setCapabilityResults((current) => ({ ...current, [node.source_node_id]: [] }));
    } finally {
      setCapabilityLoadingId(null);
    }
  }

  const graphWidth = Math.max(960, nodes.length * 190);
  const graphX = (index: number) => nodes.length === 1 ? graphWidth / 2 : 80 + index * ((graphWidth - 160) / (nodes.length - 1));

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <Navbar />
      {workspaceTimeStatus === "loading" ? (
        <div role="status" className="mx-auto mt-3 max-w-[1440px] px-4 text-xs text-sky-800 sm:px-6 lg:px-8">
          Loading the authoritative workspace timezone. Timestamp display is temporarily using UTC.
        </div>
      ) : null}
      {workspaceTimeStatus === "error" ? (
        <div role="alert" className="mx-auto mt-3 flex max-w-[1440px] flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-950 sm:mx-6 lg:mx-8">
          <span>Workspace timezone unavailable; timestamps are temporarily shown in UTC. {workspaceTimeError || "Refresh the workspace time context before relying on local display times."}</span>
          <button type="button" onClick={() => void refreshWorkspaceTime()} className="rounded-lg border border-amber-300 bg-white px-3 py-1.5 font-semibold">Retry</button>
        </div>
      ) : null}
      {workspaceTimeStatus === "ready" ? (
        <div className="mx-auto mt-2 max-w-[1440px] px-4 text-[10px] text-slate-500 sm:px-6 lg:px-8">Workspace display timezone: <span className="font-semibold text-slate-700">{workspaceTimezone}</span></div>
      ) : null}
      <main className="mx-auto max-w-[1440px] px-4 py-7 sm:px-6 lg:px-8 lg:py-9">
        <section className="mb-5 overflow-hidden rounded-2xl border border-slate-800 bg-[#0b1220] text-white shadow-lg shadow-slate-900/10" aria-labelledby="institution-profile-title">
          <div className="flex flex-col gap-5 p-5 sm:p-6 xl:flex-row xl:items-center xl:justify-between">
            <div className="min-w-0"><div className="flex flex-wrap items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400"><Link href={`/workspace/${workspaceId}/institutional-evidence-connectivity`} className="transition hover:text-cyan-200">Institution register</Link><span className="text-slate-600">/</span><span>Institution dossier</span></div>
              <div className="mt-4 flex min-w-0 items-center gap-4"><div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl border border-cyan-300/25 bg-cyan-300/10 text-sm font-bold tracking-wide text-cyan-100">{initials(topology?.profile.legal_name ?? "IEC")}</div><div className="min-w-0"><h1 id="institution-profile-title" className="break-words text-2xl font-semibold tracking-tight text-white sm:text-3xl">{loading && !topology ? "Loading institutional profile…" : topology?.profile.legal_name ?? "Institutional profile"}</h1><div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-300"><span className="rounded-md border border-white/10 bg-white/5 px-2 py-1">{label(topology?.profile.institution_type)}</span><span className="text-slate-600">/</span><span>{topology?.profile.jurisdiction || "Jurisdiction not specified"}</span><span className="text-slate-600">/</span><span>Workspace #{workspaceId}</span></div></div></div>
            </div>
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center xl:justify-end"><div className="rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3"><div className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">Route authority</div><div className="mt-1 flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${topology?.acquisition_enabled === true ? "bg-emerald-400" : "bg-amber-400"}`} /><span className="text-xs font-semibold text-white">{topology?.acquisition_enabled === true ? "Profile route enabled" : "General route is separate"}</span></div></div><div className="flex gap-2"><Link href={`/workspace/${workspaceId}/institutional-evidence-connectivity`} className="inline-flex items-center justify-center rounded-lg border border-white/15 px-3.5 py-2.5 text-xs font-semibold text-slate-200 transition hover:bg-white/10">All institutions</Link><button type="button" onClick={() => void load(true)} disabled={loading || refreshing} className="inline-flex items-center justify-center rounded-lg bg-white px-3.5 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-cyan-50 disabled:opacity-50">{refreshing ? "Refreshing…" : "Refresh state"}</button></div></div>
          </div>
          <div className="flex flex-col gap-2 border-t border-white/10 bg-black/10 px-5 py-3 text-[10px] sm:flex-row sm:items-center sm:justify-between sm:px-6"><div className="min-w-0"><span className="mr-2 font-bold uppercase tracking-[0.14em] text-slate-500">Institution profile ID</span><code className="break-all font-mono text-slate-300">{profileId}</code></div><span className="shrink-0 text-slate-500">Persisted profile state · refreshed on request</span></div>
        </section>
        <nav aria-label="Institutional profile sections" className="mb-6 flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1.5 shadow-sm">{[ { href: "#sources", title: "01 / Source topology" }, { href: "#institutional-systems", title: "02 / Internal systems" }, { href: "#relationships", title: "03 / Relationships" }, { href: "#authorization", title: "04 / Authorization" }, { href: "#events", title: "05 / Audit events" } ].map((item) => <a key={item.href} href={item.href} className="shrink-0 rounded-lg px-3 py-2 text-[11px] font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-950">{item.title}</a>)}</nav>

        {error && <div role="alert" className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"><div className="font-semibold">Request could not be completed</div><div className="mt-1 break-words">{error}</div><button type="button" className="mt-2 font-semibold underline underline-offset-2" onClick={() => void load(true)}>Retry loading profile</button></div>}
        {notice && <div role="status" className="mb-5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"><div className="font-semibold">Operation completed</div><div className="mt-1">{notice}</div></div>}

        <section className="mb-5 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm" aria-label="Institutional topology summary"><div className="grid grid-cols-2 divide-x divide-y divide-slate-200 sm:grid-cols-3 sm:divide-y-0 xl:grid-cols-5">
          <div className="p-4 sm:px-5"><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Provider nodes</div><div className="mt-2 text-3xl font-semibold tabular-nums text-slate-950">{loading ? "—" : nodes.length}</div><div className="mt-1 text-[11px] text-slate-500">PSC-backed identities mapped</div></div>
          <div className="p-4 sm:px-5"><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Internal systems</div><div className="mt-2 text-3xl font-semibold tabular-nums text-slate-950">{loading ? "—" : institutionalSystems.length}</div><div className="mt-1 text-[11px] text-slate-500">Institution-owned endpoints</div></div>
          <div className="p-4 sm:px-5"><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Relationships</div><div className="mt-2 text-3xl font-semibold tabular-nums text-slate-950">{loading ? "—" : relationships.length}</div><div className="mt-1 text-[11px] text-slate-500">Declared topology semantics</div></div>
          <div className="p-4 sm:px-5"><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Active grants</div><div className="mt-2 text-3xl font-semibold tabular-nums text-slate-950">{grantAccessError ? "—" : activeGrantCount}</div><div className="mt-1 text-[11px] text-slate-500">Read-only permission records</div></div>
          <div className="p-4 sm:px-5"><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Audit events</div><div className="mt-2 text-3xl font-semibold tabular-nums text-slate-950">{loading ? "—" : events.length}</div><div className="mt-1 text-[11px] text-slate-500">Recorded state changes</div></div>
        </div></section>

        <section className="mb-6 flex flex-col gap-3 rounded-xl border border-amber-200 border-l-4 border-l-amber-500 bg-amber-50/70 px-4 py-3 sm:flex-row sm:items-center sm:justify-between" aria-label="Acquisition policy boundary"><div className="flex min-w-0 items-start gap-3"><span className="inline-flex h-7 shrink-0 items-center rounded-md border border-amber-300 bg-white px-2 text-[9px] font-extrabold uppercase tracking-wider text-amber-800">Policy</span><div><div className="flex flex-wrap items-center gap-2"><h2 className="text-sm font-semibold text-amber-950">General acquisition uses a separate server-governed route</h2><span className="text-[10px] font-bold uppercase tracking-wider text-amber-800">Request-time policy check</span></div><p className="mt-1 text-xs leading-5 text-amber-900/80">This institution page manages source identity, topology, connectivity, capability discovery, and grants. Evidence acquisition runs through the separate General Acquisition Console. The server checks runtime activation, an exact approved mapping, fresh connection-test proof, and a persisted least-privilege grant for each request. This page does not acquire or register evidence.</p></div></div><div className="flex shrink-0 flex-col items-start gap-2 sm:items-end"><Link href={`/workspace/${workspaceId}/institutional-evidence-connectivity/${encodeURIComponent(profileId)}/general-acquisitions`} className="inline-flex items-center justify-center rounded-lg border border-amber-300 bg-white px-3 py-2 text-xs font-semibold text-amber-950 transition hover:bg-amber-100">Open general acquisition console →</Link><span className="text-[10px] font-bold uppercase tracking-wide text-amber-900">Authorization ≠ registration ≠ sufficiency</span></div></section>

        <section className="mb-6 overflow-hidden rounded-2xl border border-slate-800 bg-[#0b1220] text-white shadow-md" aria-label="IEC operational readiness">
          <div className="flex flex-col gap-2 border-b border-white/10 px-5 py-4 sm:flex-row sm:items-end sm:justify-between sm:px-6"><div><div className="text-[10px] font-bold uppercase tracking-[0.18em] text-cyan-200">Operational workflow</div><h2 className="mt-1 text-lg font-semibold tracking-tight text-white">From source identity to governed route</h2></div><div className="text-[10px] text-slate-400">Persisted state indicators · not a sufficiency verdict</div></div>
          <ExpandableRegion label="readiness details" defaultOpen={true} className="p-4 sm:p-6" bodyClassName="min-w-0">
          <div className="grid gap-0 sm:grid-cols-2 xl:grid-cols-5">
            <a href="#sources" className="group border-b border-white/10 p-4 transition hover:bg-white/[0.04] sm:border-r xl:border-b-0"><div className="flex items-center justify-between"><span className="flex h-7 w-7 items-center justify-center rounded-lg border border-cyan-300/25 bg-cyan-300/10 text-[10px] font-bold text-cyan-100">01</span><Pill tone={nodes.length + institutionalSystems.length > 0 ? "success" : "warning"}>{nodes.length + institutionalSystems.length > 0 ? "Mapped" : "Missing"}</Pill></div><h3 className="mt-4 text-sm font-semibold text-white">Source identity</h3><div className="mt-1 text-2xl font-semibold tabular-nums text-white">{nodes.length + institutionalSystems.length}</div><p className="mt-1 text-[11px] leading-5 text-slate-400">{nodes.length} provider node(s) and {institutionalSystems.length} internal system(s).</p></a>
            <a href="#institutional-systems" className="group border-b border-white/10 p-4 transition hover:bg-white/[0.04] xl:border-b-0 xl:border-r"><div className="flex items-center justify-between"><span className="flex h-7 w-7 items-center justify-center rounded-lg border border-white/10 bg-white/5 text-[10px] font-bold text-slate-200">02</span><Pill tone={degradedSystemCount > 0 ? "danger" : testedSystemCount > 0 && healthySystemCount === testedSystemCount ? "success" : "warning"}>{testedSystemCount === 0 ? "Not tested" : `${healthySystemCount}/${testedSystemCount} healthy`}</Pill></div><h3 className="mt-4 text-sm font-semibold text-white">Connectivity test</h3><div className="mt-1 text-2xl font-semibold tabular-nums text-white">{testedSystemCount}</div><p className="mt-1 text-[11px] leading-5 text-slate-400">Recorded institutional API health tests. This is not a live monitor.</p></a>
            <a href="#institutional-systems" className="group border-b border-white/10 p-4 transition hover:bg-white/[0.04] sm:border-r xl:border-b-0"><div className="flex items-center justify-between"><span className="flex h-7 w-7 items-center justify-center rounded-lg border border-white/10 bg-white/5 text-[10px] font-bold text-slate-200">03</span><Pill tone={discoveredSystemCount > 0 ? "success" : "warning"}>{discoveredSystemCount > 0 ? "Recorded" : "Pending"}</Pill></div><h3 className="mt-4 text-sm font-semibold text-white">Capability contract</h3><div className="mt-1 text-2xl font-semibold tabular-nums text-white">{discoveredSystemCount}</div><p className="mt-1 text-[11px] leading-5 text-slate-400">Declared schema, fields and records do not prove historical availability.</p></a>
            <a href="#authorization" className="group border-b border-white/10 p-4 transition hover:bg-white/[0.04] xl:border-b-0 xl:border-r"><div className="flex items-center justify-between"><span className="flex h-7 w-7 items-center justify-center rounded-lg border border-white/10 bg-white/5 text-[10px] font-bold text-slate-200">04</span><Pill tone={grantAccessError ? "neutral" : activeGrantCount > 0 ? "success" : "warning"}>{grantAccessError ? "Unavailable" : activeGrantCount > 0 ? "Granted" : "No active grant"}</Pill></div><h3 className="mt-4 text-sm font-semibold text-white">Read-only authority</h3><div className="mt-1 text-2xl font-semibold tabular-nums text-white">{grantAccessError ? "—" : activeGrantCount}</div><p className="mt-1 text-[11px] leading-5 text-slate-400">{grantAccessError ? "Grant state is unavailable; absence must not be inferred." : `${revokedGrantCount} revoked grant(s) remain in the audit trail.`}</p></a>
            <div className="p-4"><div className="flex items-center justify-between"><span className="flex h-7 w-7 items-center justify-center rounded-lg border border-amber-300/20 bg-amber-300/10 text-[10px] font-bold text-amber-100">05</span><Pill tone="warning">Separate API gate</Pill></div><h3 className="mt-4 text-sm font-semibold text-white">Claim-scoped route</h3><div className="mt-1 text-2xl font-semibold text-white">Request-time check</div><p className="mt-1 text-[11px] leading-5 text-slate-400">The General Acquisition Console uses the separate server route. It rechecks the exact source mapping, environment gate, connection proof, claim version, and grant before reading source data.</p></div>
          </div><div className="border-t border-white/10 bg-black/10 px-5 py-3 text-[10px] leading-5 text-slate-400 sm:px-6">A step reflects the state available from this API response. It does not trigger acquisition or imply evidence registration.</div>
          </ExpandableRegion>
        </section>

        <section className="mb-8 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm" aria-label="Source topology map">
          <div className="flex flex-wrap items-end justify-between gap-3 border-b border-slate-200 px-5 py-4 sm:px-6"><div><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-cyan-800">Topology map</div><h2 className="mt-1 text-lg font-semibold tracking-tight text-slate-950">Canonical source relationships</h2><p className="mt-1 text-xs leading-5 text-slate-500">Edges are drawn only for relationships persisted in this profile. Declared relationships do not prove ownership or source independence.</p></div><div className="flex max-w-full flex-wrap items-center justify-end gap-x-3 gap-y-2 text-[10px] font-semibold text-slate-600"><span className="inline-flex items-center gap-1.5 whitespace-nowrap"><span className="h-2 w-2 rounded-full bg-cyan-600" />PSC-backed node</span>{Array.from(new Set(relationships.map((relationship) => normalizeRelationshipType(relationship.relationship_type)))).map((relationshipType) => { const edgeStyle = relationshipEdgeStyle(relationshipType); return <span key={relationshipType} className="inline-flex items-center gap-1.5 whitespace-nowrap"><svg aria-hidden="true" viewBox="0 0 28 10" width="28" height="10" className="shrink-0"><path d="M1 5 H22" stroke={edgeStyle.color} strokeWidth="2" strokeDasharray={edgeStyle.dash} /><path d="M19 1 L26 5 L19 9 Z" fill={edgeStyle.color} /></svg>{label(relationshipType)}</span>;})}</div></div>
          <ExpandableRegion label="topology map details" defaultOpen={true} className="p-4 sm:p-6" bodyClassName="min-w-0">
          {nodes.length === 0 ? <div className="grid min-h-[170px] place-items-center px-5 py-8 text-center"><div><div className="mx-auto flex h-10 w-10 items-center justify-center rounded-xl border border-dashed border-slate-300 text-sm font-bold text-slate-400">∅</div><h3 className="mt-3 text-sm font-semibold text-slate-800">Topology has no mapped provider nodes</h3><p className="mt-1 text-xs text-slate-500">Attach an existing PSC-backed source to populate the graph.</p></div></div> : <><div className="overflow-x-auto px-4 py-5 sm:px-6"><svg role="img" aria-label="Graph of persisted provider source nodes and declared relationships" viewBox={`0 0 ${graphWidth} 220`} width={graphWidth} height="220" className="max-w-none">
            <defs>{Object.values(RELATIONSHIP_EDGE_STYLES).map((edgeStyle) => <marker key={edgeStyle.markerId} id={edgeStyle.markerId} markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path d="M0,0 L8,4 L0,8 Z" fill={edgeStyle.color} /></marker>)}</defs>
            {relationships.map((relationship, index) => { const from = nodes.findIndex((node) => node.source_node_id === relationship.source_node_id); const to = nodes.findIndex((node) => node.source_node_id === relationship.related_source_node_id); if (from < 0 || to < 0) return null; const x1 = graphX(from); const x2 = graphX(to); const arc = 26 + (index % 3) * 12; const edgeStyle = relationshipEdgeStyle(relationship.relationship_type); return <g key={relationship.relationship_id}><path d={`M ${x1} 92 C ${x1} ${arc}, ${x2} ${arc}, ${x2} 92`} fill="none" stroke={edgeStyle.color} strokeWidth="2.25" strokeDasharray={edgeStyle.dash} markerEnd={`url(#${edgeStyle.markerId})`} /><text x={(x1 + x2) / 2} y={arc - 6} textAnchor="middle" fontSize="10" fontWeight="700" fill={edgeStyle.color} paintOrder="stroke" stroke="#ffffff" strokeWidth="3.5" strokeLinejoin="round">{label(relationship.relationship_type)}</text></g>; })}
            {nodes.map((node, index) => { const x = graphX(index); const connection = connections.find((item) => item.id === node.connection_id); const title = node.source_label.length > 19 ? `${node.source_label.slice(0, 18)}…` : node.source_label; const isSelected = selectedTopologyNodeId === node.source_node_id; const activateNode = () => setSelectedTopologyNodeId(node.source_node_id); return <g key={node.source_node_id} role="button" tabIndex={0} aria-label={`Show full details for ${node.source_label}`} aria-pressed={isSelected} onClick={activateNode} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); activateNode(); } }} style={{ cursor: "pointer", outline: "none" }}><title>{`${node.source_label} · ${node.psc_id}. Click or press Enter to show full source name and identifiers.`}</title><rect x={x - 76} y="92" width="152" height="84" rx="10" fill={isSelected ? "#172554" : "#0b1220"} stroke={isSelected ? "#fbbf24" : node.state.toUpperCase() === "ACTIVE" ? "#0891b2" : "#475569"} strokeWidth={isSelected ? "3" : "1.5"} /><circle cx={x - 57} cy="111" r="4" fill={connection?.connected ? "#34d399" : "#f59e0b"} /><text x={x - 45} y="115" fontSize="9" fontWeight="700" letterSpacing="1" fill="#a5f3fc">{label(node.source_category).toUpperCase().slice(0, 18)}</text><text x={x} y="137" textAnchor="middle" fontSize="11" fontWeight="700" fill="#f8fafc">{title}</text><text x={x} y="154" textAnchor="middle" fontSize="9" fill="#cbd5e1">{node.psc_id.length > 22 ? `${node.psc_id.slice(0, 21)}…` : node.psc_id}</text><text x={x} y="167" textAnchor="middle" fontSize="8" fill="#94a3b8">{connection?.connected ? "CONNECTED" : connection ? "DISCONNECTED" : label(node.state).toUpperCase()}</text></g>; })}
          </svg></div>{selectedTopologyNode && <div className="mx-4 mb-4 rounded-xl border border-amber-200 bg-amber-50/80 p-4 sm:mx-6" role="status" aria-live="polite"><div className="flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><div className="text-[10px] font-bold uppercase tracking-[0.14em] text-amber-800">Selected source node</div><h3 className="mt-1 break-words text-base font-semibold text-slate-950">{selectedTopologyNode.source_label}</h3><p className="mt-1 text-xs text-slate-600">{label(selectedTopologyNode.source_category)} · {selectedTopologyConnection?.connected ? "Connected" : selectedTopologyConnection ? "Disconnected" : label(selectedTopologyNode.state)}</p></div><button type="button" onClick={() => setSelectedTopologyNodeId(null)} className={secondary}>Close node details</button></div><div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3"><div className="min-w-0 rounded-lg border border-amber-200/80 bg-white p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Provider source context</div><div className="mt-1 break-all font-mono text-xs text-slate-800">{selectedTopologyNode.psc_id || "Not recorded"}</div></div><div className="min-w-0 rounded-lg border border-amber-200/80 bg-white p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Source node ID</div><div className="mt-1 break-all font-mono text-xs text-slate-800">{selectedTopologyNode.source_node_id}</div></div><div className="min-w-0 rounded-lg border border-amber-200/80 bg-white p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Provider connection</div><div className="mt-1 break-all font-mono text-xs text-slate-800">{selectedTopologyNode.connection_id || "Not linked"}</div></div></div></div>}<div className="grid gap-3 border-t border-slate-200 bg-slate-50/70 p-4 sm:grid-cols-3 sm:px-6"><div><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Provider nodes</div><div className="mt-1 text-sm font-semibold text-slate-900">{nodes.length} mapped</div></div><div><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Declared relationships</div><div className="mt-1 text-sm font-semibold text-slate-900">{relationships.length} persisted</div></div><div><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Institution-owned interfaces</div><div className="mt-1 text-sm font-semibold text-slate-900">{institutionalSystems.length} registered <span className="font-normal text-slate-500">· separate lane, no edge inferred</span></div></div></div></>}
          </ExpandableRegion>
        </section>

        <section id="sources" className="mb-8 scroll-mt-6 rounded-2xl border border-l-4 border-slate-200 border-l-cyan-500 bg-gradient-to-br from-white via-white to-cyan-50/30 p-4 shadow-sm sm:p-6">
          <SectionTitle eyebrow="01 · Institutional topology" title="Source nodes" description="Attach existing PSC-backed provider sources here. Institution-owned risk, portfolio, OMS/EMS and control systems have a separate onboarding path below; both use the same canonical PSC identity model." action={<div className="flex flex-wrap gap-2"><button type="button" onClick={() => { setSourceFormOpen((open) => !open); setInstitutionalSystemFormOpen(false); }} className={secondary}>{sourceFormOpen ? "Close provider form" : "Attach provider source"}</button><button type="button" onClick={openInstitutionalSystemRegistration} className={primary}>{institutionalSystemFormOpen ? "Close system form" : "Connect institutional system"}</button></div>} />

          <ExpandableRegion label="provider source details" defaultOpen={true} className="mt-4" bodyClassName="min-w-0">
          {sourceFormOpen && <div className={`${panel} mb-4 p-5`}>
            <form onSubmit={handleAttachSource} className="grid gap-4 lg:grid-cols-4">
              <label className="text-xs font-semibold text-slate-700 lg:col-span-2">Existing provider connection<select className={field} value={selectedConnectionId} onChange={(event) => { setSelectedConnectionId(event.target.value); setSourceLabel(""); setSourceCategory(""); }} required><option value="">Select a PSC-backed connection</option>{attachableConnections.map((connection) => <option key={connection.id} value={connection.id}>{connection.connection_name} · {connection.provider} · {connection.provider_source_context_id}</option>)}</select><span className="mt-1 block font-normal text-slate-500">Only persistent connections with an established PSC are listed.</span></label>
              <label className="text-xs font-semibold text-slate-700">Display label<input className={field} value={sourceLabel} onChange={(event) => setSourceLabel(event.target.value)} placeholder={selectedConnection ? `${selectedConnection.connection_name} — ${selectedConnection.provider}` : "Use connection label"} maxLength={512} /></label>
              <label className="text-xs font-semibold text-slate-700">Source category<input className={field} value={sourceCategory} onChange={(event) => setSourceCategory(event.target.value)} placeholder={selectedConnection?.engine.toUpperCase() || "e.g. DESKTOP"} maxLength={128} /></label>
              <div className="flex flex-wrap items-end gap-2 lg:col-span-4"><button type="submit" disabled={savingSource || !selectedConnection?.provider_source_context_id} className={primary}>{savingSource ? "Attaching source…" : "Attach to institution"}</button><button type="button" onClick={() => setSourceFormOpen(false)} className={secondary}>Cancel</button>{attachableConnections.length === 0 && <span className="self-center text-xs text-amber-800">No unattached PSC-backed connections found. Check Provider Connections first.</span>}</div>
            </form>
          </div>}

          {loading && !topology ? <div className={`${panel} p-6`}><div className="h-5 w-1/3 animate-pulse rounded bg-slate-100" /><div className="mt-4 h-24 animate-pulse rounded-xl bg-slate-50" /></div> : nodes.length === 0 ? <div className={`${panel} px-5 py-10 text-center`}><div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-xl text-slate-500">⌁</div><h3 className="mt-3 font-semibold text-slate-950">No sources mapped to this institution</h3><p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">Create and verify a provider connection in Provider Connections first. Once that connection has a PSC identity, attach it here to compose the institution’s topology.</p><Link href={`/workspace/${workspaceId}/provider-connections`} className={`${secondary} mt-4`}>Open Provider Connections</Link></div> : <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/95 px-4 py-3 backdrop-blur"><span className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Mapped provider sources</span><span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] font-bold text-slate-600">{nodes.length} source(s)</span></div>
            <div className="max-h-[72vh] overflow-y-auto overscroll-contain p-3"><div className="grid grid-cols-1 gap-4">
            {nodes.map((node) => {
              const connection = connections.find((item) => item.id === node.connection_id);
              const capabilities = capabilityResults[node.source_node_id];
              const isOpen = capabilityOpenId === node.source_node_id;
              return <article key={node.source_node_id} className="group overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm transition hover:border-slate-300 hover:shadow-md">
                <div className="p-5">
                  <div className="flex items-start justify-between gap-3"><div className="flex min-w-0 gap-3"><div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-slate-950 text-xs font-bold text-white">{initials(node.source_category || "SRC")}</div><div className="min-w-0"><h3 className="break-words text-base font-semibold text-slate-950">{node.source_label}</h3><div className="mt-1 text-xs text-slate-500">{label(node.source_category)}{connection ? ` · ${connection.provider}` : ""}</div></div></div><div className="flex flex-col items-end gap-1.5"><Pill tone={node.state.toUpperCase() === "ACTIVE" ? "success" : "neutral"}>{label(node.state)}</Pill>{connection && <Pill tone={connection.connected ? "success" : "neutral"}>{connection.connected ? "Connected" : "Disconnected"}</Pill>}</div></div>
                  <div className="mt-5 grid gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Provider Source Context</div><div className="mt-1 break-all font-mono text-xs text-slate-700">{node.psc_id}</div></div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Provider connection</div><div className="mt-1 break-all font-mono text-xs text-slate-700">{node.connection_id || "Not linked"}</div>{connection && <div className="mt-1 text-[11px] text-slate-500">Health: {label(connection.health)} · Verification: {connection.verified ? "Reported verified" : "Not verified"}</div>}</div>
                  </div>
                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2"><div className="text-xs text-slate-500">Updated {dateTime(node.updated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div><button type="button" onClick={() => void toggleCapabilities(node)} disabled={capabilityLoadingId === node.source_node_id} className={secondary}>{capabilityLoadingId === node.source_node_id ? "Loading capability…" : isOpen ? "Hide capabilities" : "Inspect capabilities"}</button></div>
                </div>
                {isOpen && <div className="max-h-[58vh] overflow-y-auto overscroll-contain border-t border-slate-200 bg-slate-50/70 p-5">
                  <div className="sticky top-0 z-10 mb-3 flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/95 pb-3 backdrop-blur"><div><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">Source capability declarations</div><h4 className="mt-1 text-sm font-semibold text-slate-900">Available capability metadata</h4></div><Pill>Not a sufficiency verdict</Pill></div>
                  {capabilityNotes[node.source_node_id] && capabilities?.length === 0 ? <p className="text-sm leading-5 text-slate-600">{capabilityNotes[node.source_node_id]}</p> : null}
                  {capabilities?.length ? <div className="space-y-3">{capabilities.map((capability) => <div key={`${capability.capability_key}-${capability.evidence_domain}`} className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex flex-wrap items-start justify-between gap-2"><div><h5 title={`Canonical capability key: ${capability.capability_key}`} className="text-sm font-semibold text-slate-900">Institutional source capability</h5><div className="mt-1 text-xs text-slate-500">{label(capability.evidence_domain)}</div></div><Pill tone={capability.state.toUpperCase() === "AVAILABLE" || capability.state.toUpperCase() === "SUPPORTED" ? "success" : "neutral"}>{label(capability.state)}</Pill></div><div className="mt-3"><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Record types</div><TokenList values={capability.record_types} /></div><div className="mt-3"><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Fields</div><TokenList values={capability.fields} /></div><div className="mt-3"><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Supported operations</div><TokenList values={capability.supported_operations} /></div><div className="mt-3"><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Acquisition engine declarations</div><TokenList values={capability.acquisition_engines} /></div><div className="mt-3 grid gap-3 sm:grid-cols-2"><div><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Evidence basis</div><div className="text-xs text-slate-600">{label(capability.evidence_basis)}</div></div><div><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Discovered at</div><div className="text-xs text-slate-600">{dateTime(capability.discovered_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div></div><div className="mt-3"><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Historical coverage metadata</div><CoverageSummary value={capability.historical_coverage} timezone={workspaceTimezone} locale={workspaceLocale} dateFormat={workspaceDateFormat} /></div>{capability.notes && <p className="mt-3 text-xs leading-5 text-slate-500">{humanText(capability.notes)}</p>}</div>)}</div> : capabilities && capabilities.length === 0 && !capabilityNotes[node.source_node_id] ? <p className="text-sm text-slate-500">No capability records were returned by the source context.</p> : null}
                  {capabilityNotes[node.source_node_id] && capabilities?.length ? <p className="mt-3 text-xs leading-5 text-slate-500">{capabilityNotes[node.source_node_id]}</p> : null}
                </div>}
              </article>;
            })}
          </div></div></div>}
          </ExpandableRegion>
        </section>

        <section id="institutional-systems" className="mb-8 scroll-mt-6 rounded-2xl border border-l-4 border-slate-200 border-l-sky-500 bg-gradient-to-br from-white via-white to-sky-50/30 p-4 shadow-sm sm:p-6">
          <SectionTitle
            eyebrow="02 · Institution-owned systems"
            title="Internal system connectivity"
            description="Connect an institution-owned HTTPS JSON API such as an internal risk, portfolio, OMS/EMS, finance or controls system. This creates one PSC-backed source identity and reads only health/capability metadata in this slice."
            action={<div className="flex flex-wrap gap-2"><Pill tone="warning">Connection metadata only</Pill><button type="button" onClick={openInstitutionalSystemRegistration} className={primary}>{institutionalSystemFormOpen ? "Close form" : "Register internal system"}</button></div>}
          />
          <ExpandableRegion label="internal-system section details" defaultOpen={true} className="mt-4" bodyClassName="min-w-0">
          <div className="mb-5 rounded-xl border border-sky-200 border-l-4 border-l-sky-500 bg-gradient-to-r from-sky-50 via-white to-white p-4 text-sm leading-6 text-sky-950 shadow-sm">
            <div className="font-semibold">What this connection does—and does not do</div>
            <p className="mt-1">IEC stores transport configuration and a secret reference, tests the system health endpoint, and reads a typed capability document. It does not retrieve trading/risk records, source-produced metric values, or write evidence to the Registry. Evidence acquisition requires a separate request-scoped adapter and durable UEA/Registry receipt path.</p>
            <p className="mt-1 text-xs text-sky-800">Security: configure the server-side hostname allowlist <code>TTL_IEC_INSTITUTIONAL_API_ALLOWED_HOSTS</code>. For bearer authentication, the referenced environment variable must contain a JSON object with an <code>access_token</code>, <code>bearer_token</code> or <code>token</code> string. Never paste the token here.</p>
          </div>

          {institutionalSystemFormOpen && <div className={`${panel} mb-4 p-5`}>
            <div className="mb-4 flex flex-wrap items-start justify-between gap-3"><div><h3 className="text-base font-semibold text-slate-950">Register an institution-owned source</h3><p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">Choose a validated local institutional-system template for the sample lab, or switch to manual configuration for a real institution-owned HTTPS JSON API. Selecting a template fills the known test contract; it does not grant authorization, approve a mapping, or enable acquisition.</p></div><Pill>Selection-first onboarding</Pill></div>
            <div className="mb-4 flex flex-col gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:flex-row sm:items-end sm:justify-between">
              <label className="block min-w-0 flex-1 text-xs font-semibold text-slate-700">Connection setup
                <select className={field} value={institutionalSystemFormMode} onChange={(event) => selectInstitutionalSystemFormMode(event.target.value as "SAMPLE_LAB" | "PARENT_API" | "MANUAL")}>
                  <option value="PARENT_API">Discover APIs from a connected institutional parent</option>
                  <option value="SAMPLE_LAB">Synthetic Institutional Systems Lab · isolated sample only</option>
                  <option value="MANUAL">Manual configuration · standalone API</option>
                </select>
                <span className="mt-1 block font-normal text-slate-500">{institutionalSystemFormMode === "PARENT_API" ? "Discover child APIs from the tested parent connection for this institution. IEC uses the parent's live catalog; it does not mix in the separate Wave 17B lab." : institutionalSystemFormMode === "SAMPLE_LAB" ? "The legacy sample catalogue is a separate local API at 127.0.0.1:8877. It is kept only for explicit isolated lab tests." : "Connect a standalone institution-owned API manually. Endpoint paths and schema details are advanced settings."}</span>
              </label>
              {institutionalSystemFormMode === "SAMPLE_LAB" && <button type="button" className={secondary} onClick={() => void loadLocalLabFixtureInfo()} disabled={labFixtureInfoLoading}>{labFixtureInfoLoading ? "Loading sample systems…" : "Reload local sample catalogue"}</button>}
            </div>
            <form onSubmit={handleCreateInstitutionalSystem} className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {institutionalSystemFormMode === "SAMPLE_LAB" ? (
                <section className="space-y-4 rounded-xl border border-cyan-200 bg-cyan-50/40 p-4 md:col-span-2 xl:col-span-3" aria-label="Select synthetic institutional source">
                  <div className="flex flex-wrap items-start justify-between gap-3"><div><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-cyan-900">Synthetic source catalogue</div><h4 className="mt-1 text-sm font-semibold text-slate-950">Select an institutional system</h4><p className="mt-1 text-xs leading-5 text-slate-600">System identity, source role, environment, endpoint paths, schema version, and declared families are filled from the allowlisted local catalogue. Health and capabilities must still be tested and discovered after registration.</p></div><Pill tone="warning">Test-only · no production mappings</Pill></div>
                  {labFixtureInfoError && <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950"><div className="font-semibold">Local sample catalogue is unavailable</div><p className="mt-1">{labFixtureInfoError}</p><p className="mt-2">The frontend on localhost:3001 does not start the source API automatically. In a second PowerShell window, from the repository root, run:</p><pre className="mt-2 overflow-x-auto rounded-md border border-amber-200 bg-white p-2 font-mono text-[11px]">powershell -NoProfile -ExecutionPolicy Bypass -File .\backend\scripts\run_iec_institutional_systems_lab_api.ps1</pre><p className="mt-2">Confirm with <code>RUN_IEC_INSTITUTIONAL_SYSTEMS_LAB_LOCAL_API</code>, keep that terminal open, then select <strong>Reload local sample catalogue</strong>.</p></div>}
                  {!labFixtureInfo && !labFixtureInfoLoading && <p className="rounded-lg border border-dashed border-slate-300 bg-white p-3 text-xs text-slate-600">Start the local lab using its guarded launcher, then select Reload local sample catalogue. No source endpoint is guessed or stored until a validated catalogue response is received.</p>}
                  {labFixtureInfo && <>
                    <label className="block text-xs font-semibold text-slate-700">Institutional source template
                      <select className={field} value={selectedLabSystemKey} onChange={(event) => applyLocalLabTemplate(event.target.value)} required>
                        <option value="">Select a synthetic institutional system</option>
                        {labFixtureInfo.systems.map((system) => <option key={system.system_key} value={system.system_key}>{system.system_name} · {displaySystemKey(system.system_key)}</option>)}
                      </select>
                    </label>
                    {selectedLabSystemTemplate && <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">System role</div><div className="mt-1 text-sm font-semibold text-slate-900">{label(institutionalSystemForm.source_role)}</div><p className="mt-1 break-all text-[10px] text-slate-500">{displaySystemKey(selectedLabSystemTemplate.system_key)}</p></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Schema version</div><div className="mt-1 text-sm font-semibold text-slate-900">{selectedLabSystemTemplate.schema_version}</div><p className="mt-1 text-[10px] text-slate-500">Pinned to the selected local source contract.</p></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Record declarations</div><div className="mt-1 text-sm font-semibold text-slate-900">{selectedLabSystemTemplate.record_type_count}</div><p className="mt-1 text-[10px] text-slate-500">Loaded after server-side capability discovery.</p></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Source metrics</div><div className="mt-1 text-sm font-semibold text-slate-900">{selectedLabSystemTemplate.source_metric_key_count}</div><p className="mt-1 text-[10px] text-slate-500">Definitions only; metric values are not fetched during discovery.</p></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3 sm:col-span-2 xl:col-span-4"><div className="mb-2 text-[9px] font-bold uppercase tracking-wider text-slate-400">Declared source families</div><TokenList values={selectedLabSystemTemplate.evidence_families} /></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3 sm:col-span-2 xl:col-span-4"><div className="mb-1 text-[9px] font-bold uppercase tracking-wider text-slate-400">Auto-filled connection</div><div className="text-xs text-slate-700">{LOCAL_IEC_LAB_BASE_URL} · TEST · no authentication · fixed paths generated from the selected allowlisted system key.</div><p className="mt-1 break-all font-mono text-[10px] text-slate-500">{institutionalSystemForm.capabilities_path}</p></div>
                    </div>}
                    <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">This catalogue is synthetic and loopback-only. Selecting a source does not approve its UCS mapping. Production <code>GENERAL_SOURCE_MAPPING_BINDINGS</code> remains unchanged. After registration, explicitly test the connection and discover capabilities before creating a scoped grant.</div>
                  </>}
                </section>
              ) : institutionalSystemFormMode === "PARENT_API" ? (
                <section className="space-y-4 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4 md:col-span-2 xl:col-span-3" aria-label="Discover child APIs from institutional parent">
                  <div className="flex flex-wrap items-start justify-between gap-3"><div><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-indigo-800">Parent-owned API catalog</div><h4 className="mt-1 text-sm font-semibold text-slate-950">Discover APIs declared by this institution&apos;s connected parent</h4><p className="mt-1 text-xs leading-5 text-slate-600">Choose a tested connection already attached to this institution. IEC asks that API for its own child-system catalog and filters entries to this institutional profile. The old synthetic lab catalog is not used here.</p></div><Pill tone="warning">Metadata only · no acquisition</Pill></div>
                  <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_auto] md:items-start">
                    <label className="text-xs font-semibold text-slate-700">Connected parent API<select className={field} value={parentCatalogConnectionId} onChange={(event) => { setParentCatalogConnectionId(event.target.value); setParentChildCatalog(null); setSelectedParentChildKey(""); setParentChildCatalogError(null); }} required>
                      <option value="">Select a tested parent API connection</option>
                      {institutionalSystems.filter(isEligibleParentCatalogConnection).map((system) => <option key={system.system_connection_id} value={system.system_connection_id}>{system.system_name} · {system.system_key} · {label(system.state)}</option>)}
                    </select><span className="mt-1 block font-normal text-slate-500">Parent API must have a successful connection test. Sources without institution-owned catalog entries will not be shown as children.</span></label>
                    <div className="flex items-start md:pt-5"><button type="button" className={secondary} onClick={() => void discoverParentChildSystems()} disabled={!parentCatalogConnectionId || parentChildCatalogLoading}>{parentChildCatalogLoading ? "Discovering child APIs…" : "Discover child APIs from parent"}</button></div>
                  </div>
                  {parentChildCatalogError && <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-900">{parentChildCatalogError}</div>}
                  {parentChildCatalog && <>
                    <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="flex flex-wrap items-center justify-between gap-2"><div><div className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Catalog source</div><div className="mt-1 text-sm font-semibold text-slate-900">{parentChildCatalog.parent_system_name}</div><div className="mt-1 break-all font-mono text-[10px] text-slate-500">{parentChildCatalog.parent_system_key} · {parentChildCatalog.parent_remote_system_id || "remote identity not declared"}</div></div><Pill>{parentChildCatalog.catalogued_child_count} API(s) found</Pill></div><p className="mt-2 text-xs text-slate-600">Institution owner filter: <strong>{parentChildCatalog.institution_name}</strong>. {parentChildCatalog.already_registered_count} listed API(s) are already registered and cannot be duplicated.</p></div>
                    <label className="block text-xs font-semibold text-slate-700">Discovered child API<select className={field} value={selectedParentChildKey} onChange={(event) => setSelectedParentChildKey(event.target.value)} required>
                      <option value="">Select an unregistered child API</option>
                      {parentChildCatalog.systems.map((child) => <option key={child.system_key} value={child.system_key} disabled={child.already_registered}>{child.system_name} · {child.system_key} · {child.source_role} · {child.schema_version}{child.already_registered ? " · already registered" : ""}</option>)}
                    </select><span className="mt-1 block font-normal text-slate-500">Child paths and source role are revalidated against the live parent catalog again at registration. The schema version is discovered from the child&apos;s own capability document after connection testing.</span></label>
                    {parentChildCatalog.systems.find((child) => child.system_key === selectedParentChildKey) && (() => { const child = parentChildCatalog.systems.find((entry) => entry.system_key === selectedParentChildKey)!; return <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4"><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Source role</div><div className="mt-1 text-sm font-semibold text-slate-900">{child.source_role}</div></div><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Declared schema</div><div className="mt-1 text-sm font-semibold text-slate-900">{child.schema_version}</div><p className="mt-1 text-[10px] text-slate-500">Informational until the child&apos;s own discovery validates it.</p></div><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Declared families</div><div className="mt-1 text-sm font-semibold text-slate-900">{child.evidence_families.length}</div></div><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Existing registration</div><div className="mt-1 text-sm font-semibold text-slate-900">{child.already_registered ? "Already registered" : "Not registered"}</div></div><div className="rounded-lg border border-slate-200 bg-white p-3 sm:col-span-2 xl:col-span-4"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Paths returned by parent catalog</div><div className="mt-1 break-all font-mono text-[10px] text-slate-600">{child.capabilities_path}</div><div className="mt-1 break-all font-mono text-[10px] text-slate-600">{child.acquisition_path}</div></div></div>; })()}
                  </>}
                </section>
              ) : (
                <>
              <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-4 md:col-span-2 xl:col-span-3">
                <h4 className="text-sm font-semibold text-slate-950">Connect an institutional API</h4>
                <p className="mt-1 text-xs leading-5 text-slate-600">Start with the source name, base endpoint, environment, primary classification and authentication. After registration, use the existing Test connection and Discover capabilities actions to inspect all declared domains, families, records, fields and metrics. Registration does not test the connection or acquire evidence.</p>
              </div>
              <label className="text-xs font-semibold text-slate-700">System name<input className={field} value={institutionalSystemForm.system_name} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, system_name: event.target.value }))} placeholder="Meridian Crown API" maxLength={256} required /><span className="mt-1 block font-normal text-slate-500">A readable name for this API connection.</span></label>
              <label className="text-xs font-semibold text-slate-700">Base API endpoint<input className={field} value={institutionalSystemForm.base_url} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, base_url: event.target.value }))} placeholder="https://api.institution.example" type="url" required /><span className="mt-1 block font-normal text-slate-500">Use the API base URL, not a secret-bearing URL. HTTPS is preferred. HTTP works only where server policy explicitly permits the endpoint; cleartext HTTP cannot use bearer credentials.</span></label>
              <label className="text-xs font-semibold text-slate-700">Environment classification<select className={field} value={institutionalSystemForm.environment} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, environment: event.target.value }))} required><option value="" disabled>Select or defer classification</option><option value="UNKNOWN">Auto-detect from source declaration</option><option value="TEST">Test</option><option value="STAGING">Staging</option><option value="DEMO">Demo</option><option value="PRODUCTION">Production / Live</option><option value="UAT">UAT</option><option value="SANDBOX">Sandbox</option><option value="DEVELOPMENT">Development</option><option value="SIMULATION">Simulation</option><option value="OTHER">Other / nonstandard</option></select><span className="mt-1 block font-normal text-slate-500">Choose Auto-detect when you do not know the environment. After capability discovery, IEC displays the source-declared environment when the API publishes it; that declaration does not silently override this operational classification. For explicitly permitted local HTTP test APIs, select Test because local transport policy requires an explicit TEST classification.</span></label>
              <label className="text-xs font-semibold text-slate-700">Primary source classification<select className={field} value={institutionalSystemForm.source_role} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, source_role: event.target.value as InstitutionalSourceRole | "" }))} required><option value="" disabled>Select primary classification</option><option value="RISK">Risk</option><option value="PORTFOLIO">Portfolio / PMS / IBOR</option><option value="TRADING">Trading / OMS / EMS</option><option value="FINANCIAL">Finance / Treasury</option><option value="CUSTODY">Custody</option><option value="REPORTING">Reporting</option><option value="CONTROL">Controls / Governance</option><option value="TECHNOLOGY">Technology</option><option value="DILIGENCE">Diligence</option></select><span className="mt-1 block font-normal text-slate-500">This is a primary catalogue label, not a capability filter. Choose the closest operating purpose; discovery can return multiple domains and capabilities, including native identifiers that do not match this label.</span></label>
              <label className="text-xs font-semibold text-slate-700">Authentication mode<select className={field} value={institutionalSystemForm.auth_mode} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, auth_mode: event.target.value as InstitutionalApiAuthMode | "", credential_reference: event.target.value === "NONE" ? "" : current.credential_reference }))} required><option value="" disabled>Select authentication mode</option><option value="NONE">No authentication</option><option value="BEARER_ENV_REF">Bearer token · server-side environment reference</option></select><span className="mt-1 block font-normal text-slate-500">Credentials are referenced through backend configuration; never paste a token or secret.</span></label>
              {institutionalSystemForm.auth_mode === "BEARER_ENV_REF" && <label className="text-xs font-semibold text-slate-700">Credential reference<input className={field} value={institutionalSystemForm.credential_reference} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, credential_reference: event.target.value }))} placeholder="env://TTL_FUND_API_CREDENTIALS" maxLength={512} required /><span className="mt-1 block font-normal text-slate-500">Reference only; the server environment contains the secret bundle. The reference is not a secret value.</span></label>}
              <details className="rounded-xl border border-slate-200 bg-white md:col-span-2 xl:col-span-3">
                <summary className="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-800 transition hover:bg-slate-50">Advanced connection settings and source metadata <span className="ml-1 text-xs font-normal text-slate-500">(optional)</span></summary>
                <div className="grid gap-4 border-t border-slate-100 p-4 sm:p-5 md:grid-cols-2 xl:grid-cols-3">
                  <label className="text-xs font-semibold text-slate-700">Stable IEC system key (local identifier)<input className={field} value={displaySystemKey(institutionalSystemForm.system_key || suggestInstitutionalSystemKey(institutionalSystemForm.system_name))} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, system_key: preserveCanonicalSystemKeyFromDisplay(event.target.value, current.system_key) }))} placeholder="Generated from system name" minLength={2} maxLength={128} /><span className="mt-1 block font-normal text-slate-500">Optional local IEC identifier, generated from the system name. The API may declare a different system_id; IEC pins that remote ID on first successful discovery and checks it on subsequent discoveries. Override this key only when the API route itself requires a stable identifier.</span></label>
                  <label className="text-xs font-semibold text-slate-700">Owner / vendor label<input className={field} value={institutionalSystemForm.vendor_name} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, vendor_name: event.target.value }))} placeholder={institutionalSystemForm.system_name || "Defaults to system name"} maxLength={256} /><span className="mt-1 block font-normal text-slate-500">Optional. If blank, IEC uses the system name.</span></label>
                  <label className="text-xs font-semibold text-slate-700">Health path<input className={field} value={institutionalSystemForm.health_path} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, health_path: event.target.value }))} placeholder="/health" maxLength={512} /><span className="mt-1 block font-normal text-slate-500">Default: /health</span></label>
                  <label className="text-xs font-semibold text-slate-700">Capability document path<input className={field} value={institutionalSystemForm.capabilities_path} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, capabilities_path: event.target.value }))} placeholder="/.well-known/ttl-capabilities" maxLength={512} /><span className="mt-1 block font-normal text-slate-500">Default: /.well-known/ttl-capabilities</span></label>
                  <label className="text-xs font-semibold text-slate-700">Acquisition path metadata<input className={field} value={institutionalSystemForm.acquisition_path} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, acquisition_path: event.target.value }))} placeholder="/api/v1/ttl/acquire" maxLength={512} /><span className="mt-1 block font-normal text-slate-500">Default retained as contract metadata only. Registration, testing and discovery do not call this path.</span></label>
                  <label className="text-xs font-semibold text-slate-700">Expected schema version<input className={field} value={institutionalSystemForm.expected_schema_version} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, expected_schema_version: event.target.value }))} placeholder="Leave blank to pin from first discovery" maxLength={256} /><span className="mt-1 block font-normal text-slate-500">Optional; discovery supplies the version when exposed.</span></label>
                  <label className="text-xs font-semibold text-slate-700">Predeclared evidence families<input className={field} value={institutionalSystemForm.evidence_families} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, evidence_families: event.target.value }))} placeholder="Usually leave blank until discovery" maxLength={4096} /><span className="mt-1 block font-normal text-slate-500">Optional native family identifiers; discovery remains the source of the declared capability snapshot.</span></label>
                  <label className="text-xs font-semibold text-slate-700">Predeclared record types<input className={field} value={institutionalSystemForm.record_types} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, record_types: event.target.value }))} placeholder="Optional native record identifiers" maxLength={4096} /></label>
                  <label className="text-xs font-semibold text-slate-700">Predeclared native fields<input className={field} value={institutionalSystemForm.fields} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, fields: event.target.value }))} placeholder="Optional exact API field names" maxLength={4096} /></label>
                  <label className="text-xs font-semibold text-slate-700">Predeclared source metric keys<input className={field} value={institutionalSystemForm.source_metric_keys} onChange={(event) => setInstitutionalSystemForm((current) => ({ ...current, source_metric_keys: event.target.value }))} placeholder="Optional metric identifiers" maxLength={4096} /><span className="mt-1 block font-normal text-slate-500">Metric names only, not values. Leave blank until discovery if unsure.</span></label>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 md:col-span-2 xl:col-span-3"><div className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Current manual declarations · metadata only</div><p className="mt-1 text-xs leading-5 text-slate-600">These optional declarations do not limit or replace capability discovery.</p><div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4"><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="mb-2 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Evidence families</div><TokenList values={parseCsv(institutionalSystemForm.evidence_families)} /></div><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="mb-2 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Record types</div><TokenList values={parseCsv(institutionalSystemForm.record_types)} /></div><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="mb-2 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Native fields</div><TokenList values={parseCsv(institutionalSystemForm.fields)} /></div><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="mb-2 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Metric definitions</div><TokenList values={parseCsv(institutionalSystemForm.source_metric_keys)} /></div></div></div>
                </div>
              </details>

                </>
              )}
              <div className="flex flex-wrap items-end gap-2 md:col-span-2 xl:col-span-3"><button type="submit" disabled={creatingInstitutionalSystem || (institutionalSystemFormMode === "SAMPLE_LAB" && !selectedLabSystemKey) || (institutionalSystemFormMode === "PARENT_API" && (!parentChildCatalog || !selectedParentChildKey || parentChildCatalog.systems.find((child) => child.system_key === selectedParentChildKey)?.already_registered !== false))} className={primary}>{creatingInstitutionalSystem ? "Registering source…" : institutionalSystemFormMode === "SAMPLE_LAB" ? "Register selected sample system" : institutionalSystemFormMode === "PARENT_API" ? "Register selected child API" : "Register institutional source"}</button><button type="button" onClick={() => setInstitutionalSystemFormOpen(false)} className={secondary}>Cancel</button></div>
            </form>
          </div>}

          {institutionalSystems.length === 0 ? <div className={`${panel} p-5`}><h3 className="font-semibold text-slate-900">No institution-owned systems registered</h3><p className="mt-1 text-sm leading-6 text-slate-500">Use this path for an internal risk, portfolio, OMS/EMS, finance, reporting or controls system. It is separate from attaching an existing broker/provider connection.</p></div> : <div className="overflow-hidden rounded-xl border border-slate-200 bg-white"><div className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/95 px-4 py-3 backdrop-blur"><span className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Institution-owned systems</span><span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] font-bold text-slate-600">{institutionalSystems.length} system(s)</span></div><div className="max-h-[76vh] overflow-y-auto overscroll-contain p-3"><div className="grid grid-cols-1 gap-4">{institutionalSystems.map((system) => {
            const actionBusy = busyInstitutionalSystemAction?.startsWith(`${system.system_connection_id}:`) ?? false;
            const capabilities = system.discovered_capabilities as Partial<InstitutionalApiCapabilities>;
            const familyCapabilities = capabilities.family_capabilities ?? [];
            const capabilityInspection = capabilityInspections[system.system_connection_id];
            const inspectableFamilies = (capabilityInspection?.snapshot?.family_capabilities ?? []).filter((family) => family.evidence_family.trim().toUpperCase() !== "TRUST_INTELLIGENCE");
            const capabilitySelectionDraft = capabilityFamilyDrafts[system.system_connection_id]
              ?? capabilityInspection?.workspace_declaration.evidence_families
              ?? [];
            const isDiscovered = system.state === "CAPABILITIES_DISCOVERED";
            const isHealthy = system.state === "HEALTHY" || isDiscovered;
            return <article key={system.system_connection_id} className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm transition hover:border-slate-300 hover:shadow-md">
              <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-4"><div className="flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">{label(system.source_role)} · {sourceEnvironmentDisplay(system.environment)}</div><h3 className="mt-1 break-words text-base font-semibold text-slate-950">{system.system_name}</h3><p className="mt-1 break-all text-xs text-slate-500">{system.base_url}</p></div><Pill tone={isDiscovered || (isHealthy && Boolean(system.last_test_at)) ? "success" : system.state === "DEGRADED" || system.state === "DISCOVERY_FAILED" ? "danger" : "warning"}>{label(system.state)}</Pill></div></div>
              <ExpandableRegion label={`${system.system_name} details`} defaultOpen={false} className="p-4 sm:p-5" bodyClassName="mt-3 max-h-[62vh] min-w-0 overflow-y-auto overscroll-contain pr-1"><div className="space-y-4"><div className="grid gap-2 text-xs text-slate-600 sm:grid-cols-2"><div>Vendor: <span className="font-semibold text-slate-800">{system.vendor_name}</span></div><div>API contract: <span className="font-semibold text-slate-800">{label(system.transport_type)}</span></div><div>PSC: <span className="font-mono text-[11px]">{system.psc_id}</span></div><div>Credential: <span className="font-semibold">{system.has_credential_reference ? "Reference stored (redacted)" : "None"}</span></div><div>Last health test: <span className="font-semibold">{dateTime(system.last_test_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</span></div><div>Last capability discovery: <span className="font-semibold">{dateTime(system.last_discovery_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</span></div></div>
              <div className="mt-3 grid gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs sm:grid-cols-2">
                <div>Stable system key: <span className="font-mono font-semibold text-slate-800">{displaySystemKey(system.system_key)}</span></div>
                <div>Last HTTP status: <span className="font-semibold text-slate-800">{system.last_http_status ?? "Not recorded"}</span></div>
                <div>Last error code: <span title={system.last_error_code ? `Canonical error code: ${system.last_error_code}` : undefined} className={`font-semibold ${system.last_error_code ? "text-rose-700" : "text-slate-800"}`}>{label(system.last_error_code || "None reported")}</span></div>
                <div>Expected schema: <span className="font-semibold text-slate-800">{system.expected_schema_version || "Not pinned"}</span></div>
                <div className="sm:col-span-2 break-all">System connection ID: <span className="font-mono text-[11px] text-slate-700">{system.system_connection_id}</span></div>
              </div>
              <div className="mt-4"><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Declared evidence families</div><TokenList values={system.declared_evidence_families} /></div>
              <div className="mt-3"><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Declared record types and metric keys</div><TokenList values={[...system.declared_record_types, ...system.declared_source_metric_keys.map((key) => `METRIC:${key}`)]} /></div>
              <div className="mt-3"><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Declared native fields</div><TokenList values={system.declared_fields} /></div>
              {isDiscovered && (
                <div className="mt-4 space-y-4 rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs font-semibold text-slate-800">Source-declared capabilities</div>
                    <Pill>Declarations only · not an availability verdict</Pill>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Observed schema</div>
                      <div className="text-xs font-semibold text-slate-800">{capabilities.schema_version || system.expected_schema_version || "Not reported"}</div>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Capability contract</div>
                      <div className="text-xs font-semibold text-slate-800">{capabilities.version ? `Version ${capabilities.version}` : "Version not reported"}</div>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Family-scoped declarations</div>
                      <div className="text-xs font-semibold text-slate-800">{familyCapabilities.length || "No family-scoped declarations"}</div>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-3">
                      <div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Source-declared environment</div>
                      <div className="text-xs font-semibold text-slate-800">{capabilities.source_environment ? sourceEnvironmentDisplay(capabilities.source_environment) : "Not reported by API"}</div>
                      <p className="mt-1 text-[11px] leading-4 text-slate-500">{capabilities.source_environment ? `API-declared metadata${capabilities.source_environment_label && capabilities.source_environment_label.toUpperCase() !== capabilities.source_environment ? ` · source label: ${capabilities.source_environment_label}` : ""}. It is not independently verified and does not replace the configured classification (${sourceEnvironmentDisplay(system.environment)}).` : "The capability document did not declare source_environment. IEC does not infer a trusted environment from the URL."}</p>
                    </div>
                  </div>

                  {familyCapabilities.length > 0 ? (
                    <div className="space-y-3">
                      {familyCapabilities.map((family) => (
                        <section key={family.evidence_family} className="overflow-hidden rounded-xl border border-cyan-200 bg-white">
                          <header className="sticky top-0 z-10 flex flex-wrap items-start justify-between gap-3 border-b border-cyan-100 bg-cyan-50/95 px-4 py-3 backdrop-blur">
                            <div>
                              <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-cyan-900">Evidence family</div>
                              <h4 className="mt-1 text-sm font-semibold text-slate-950">{label(family.evidence_family)}</h4>
                            </div>
                            <div className="text-right text-[11px] text-slate-600">
                              <div>{family.record_types.length} record type(s) · {family.fields.length} field(s)</div>
                              <div className="mt-1">Granularity: {family.granularities.map(label).join(" · ") || "Not declared"}</div>
                            </div>
                          </header>
                          <ExpandableRegion label={`${family.evidence_family} declaration details`} defaultOpen={false} className="p-3" bodyClassName="max-h-[48vh] min-w-0 overflow-y-auto overscroll-contain pr-1"><div className="space-y-4">
                            <div>
                              <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">Declared record types</div>
                              <TokenList values={family.record_types} />
                            </div>
                            <div>
                              <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">Native fields · this family only</div>
                              <TokenList values={family.fields} />
                            </div>
                            <div>
                              <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">Declared history coverage</div>
                              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                                <div className="rounded-lg bg-slate-50 p-2.5"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Coverage state</div><div className="mt-1 text-xs font-semibold text-slate-800">{label(family.history.coverage_state || "Not reported")}</div></div>
                                <div className="rounded-lg bg-slate-50 p-2.5"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">History start</div><div className="mt-1 text-xs font-semibold text-slate-800">{dateTime(family.history.start, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div>
                                <div className="rounded-lg bg-slate-50 p-2.5"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">History end</div><div className="mt-1 text-xs font-semibold text-slate-800">{dateTime(family.history.end, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div>
                                <div className="rounded-lg bg-slate-50 p-2.5"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Coverage notes</div><div className="mt-1 break-words text-xs font-semibold text-slate-800">{humanText(family.history.notes || "Not reported")}</div></div>
                              </div>
                            </div>
                            <div>
                              <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">Source metric definitions · not metric values</div>
                              {family.source_metrics.length ? (
                                <div className="grid gap-2 lg:grid-cols-2">
                                  {family.source_metrics.map((metric) => (
                                    <div key={metric.metric_key} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                                      <div title={`Canonical metric key: ${metric.metric_key}`} className="font-semibold text-slate-900">{label(metric.metric_key)}</div>
                                      <div className="mt-1 text-slate-600">{[metric.unit ? `Unit: ${metric.unit}` : null, metric.methodology_name, metric.methodology_version ? `Method ${metric.methodology_version}` : null].filter(Boolean).join(" · ") || "Unit / methodology not declared"}</div>
                                      <div className="mt-1.5 text-slate-500">Input basis: {label(metric.input_basis || "Not reported")} · Granularity: {label(metric.granularity || "Not reported")}</div>
                                      {metric.description && <div className="mt-1.5 text-slate-600">Description: {humanText(metric.description)}</div>}
                                      <div className="mt-2 border-t border-slate-200 pt-2 text-[11px] text-slate-500">Metric history: {label(metric.history_coverage_state || "Not reported")} · {metric.history_start ? dateTime(metric.history_start, workspaceTimezone, workspaceLocale, workspaceDateFormat) : "Start not reported"} → {metric.history_end ? dateTime(metric.history_end, workspaceTimezone, workspaceLocale, workspaceDateFormat) : "End not reported"}</div>
                                    </div>
                                  ))}
                                </div>
                              ) : <p className="text-xs text-slate-400">No source metric definitions declared for this family.</p>}
                            </div>
                          </div></ExpandableRegion>
                        </section>
                      ))}
                    </div>
                  ) : (
                    <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
                      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                        <div><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Historical coverage</div><div className="text-xs text-slate-700">{label(capabilities.history?.coverage_state || "Not reported")}</div></div>
                        <div><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">History start</div><div className="text-xs text-slate-700">{dateTime(capabilities.history?.start, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div>
                        <div><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">History end</div><div className="text-xs text-slate-700">{dateTime(capabilities.history?.end, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div>
                        <div><div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">Coverage notes</div><div className="text-xs text-slate-700">{humanText(capabilities.history?.notes || "Not reported")}</div></div>
                      </div>
                      <div><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Discovered record types</div><TokenList values={capabilities.record_types} /></div>
                      <div><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Discovered fields</div><TokenList values={capabilities.fields} /></div>
                      <div>
                        <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Source metric definitions · not metric values</div>
                        {capabilities.source_metrics?.length ? <div className="grid gap-2 lg:grid-cols-2">{capabilities.source_metrics.map((metric) => <div key={metric.metric_key} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"><div title={`Canonical metric key: ${metric.metric_key}`} className="font-semibold text-slate-900">{label(metric.metric_key)}</div><div className="mt-1 text-slate-600">{[metric.unit ? `Unit: ${metric.unit}` : null, metric.methodology_name, metric.methodology_version ? `Method ${metric.methodology_version}` : null].filter(Boolean).join(" · ") || "Unit / methodology not declared"}</div><div className="mt-1.5 text-slate-500">Input basis: {label(metric.input_basis || "Not reported")} · Granularity: {label(metric.granularity || "Not reported")}</div>{metric.description && <div className="mt-1.5 text-slate-600">Description: {humanText(metric.description)}</div>}</div>)}</div> : <span className="text-xs text-slate-400">No source metric definitions declared.</span>}
                      </div>
                    </div>
                  )}
                  <p className="text-[11px] leading-5 text-slate-500">Family association is preserved from the source&apos;s v1.1 declaration. Capability declarations are not evidence records, availability results or claim-sufficiency findings.</p>
                </div>
              )}
              <section className="mt-4 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4" aria-label="Persisted capability inspection and family selection">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="text-[10px] font-bold uppercase tracking-[0.15em] text-indigo-800">Discovery-driven onboarding</div>
                    <h4 className="mt-1 text-sm font-semibold text-slate-950">Persisted capability inspection</h4>
                    <p className="mt-1 max-w-2xl text-xs leading-5 text-slate-600">Inspect the latest validated source declaration before selecting which evidence families this workspace intends to expose for routing review. This is not an authorization grant.</p>
                  </div>
                  <button type="button" className={secondary} disabled={busyCapabilityInspectionId === system.system_connection_id} onClick={() => void handleInspectInstitutionalCapabilities(system)}>
                    {busyCapabilityInspectionId === system.system_connection_id ? "Inspecting…" : "Inspect saved capabilities"}
                  </button>
                </div>
                {capabilityInspection ? (
                  <div className="mt-4 max-h-[58vh] space-y-3 overflow-y-auto overscroll-contain rounded-lg border border-slate-200 bg-white p-3">
                    <div className="sticky top-0 z-10 -mx-3 -mt-3 flex items-center justify-between border-b border-slate-200 bg-white/95 px-3 py-2.5 backdrop-blur"><span className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Saved capability snapshot</span><span className="text-[10px] text-slate-500">{capabilityInspection.counts.evidence_family_count} family/families</span></div>
                    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Inspection state</div><div className="mt-1 text-xs font-semibold text-slate-800">{label(capabilityInspection.inspection_status)}</div></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Contract version</div><div className="mt-1 text-xs font-semibold text-slate-800">{capabilityInspection.source_identity.capability_contract_version ? `Version ${capabilityInspection.source_identity.capability_contract_version}` : "Not discovered"}</div></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Record type declarations</div><div className="mt-1 text-xs font-semibold text-slate-800">{capabilityInspection.counts.record_type_declaration_count}</div></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Metric definitions</div><div className="mt-1 text-xs font-semibold text-slate-800">{capabilityInspection.counts.source_metric_declaration_count}</div></div>
                    </div>
                    {capabilityInspection.inspection_status === "NOT_DISCOVERED" ? (
                      <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">No persisted capability snapshot is available yet. Test the connection and run discovery before selecting families.</p>
                    ) : !capabilityInspection.family_selection_allowed ? (
                      <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-3 text-xs leading-5 text-amber-900">
                        This source uses aggregate capability contract v1.0. Family-to-record/field/metric associations are not proven by that contract, so family selection is disabled. Upgrade the source contract to v1.1 and rediscover; IEC will not invent a cross-product.
                        <div className="mt-2 text-slate-700">Aggregate declarations: {capabilityInspection.counts.evidence_family_count} families · {capabilityInspection.counts.field_declaration_count} fields · {capabilityInspection.counts.source_metric_declaration_count} metric definitions.</div>
                      </div>
                    ) : (
                      <div className="space-y-3">
                        <div className="text-xs font-semibold text-slate-800">Select workspace source families</div>
                        <div className="grid gap-3 xl:grid-cols-2">
                          {inspectableFamilies.map((family) => (
                            <label key={family.evidence_family} className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-200 bg-white p-3">
                              <input type="checkbox" className="mt-1 h-4 w-4 rounded border-slate-300 text-indigo-700 focus:ring-indigo-500" checked={capabilitySelectionDraft.includes(family.evidence_family)} onChange={(event) => toggleCapabilityFamilyDraft(system.system_connection_id, family.evidence_family, event.target.checked)} />
                              <span className="min-w-0 flex-1">
                                <span className="block text-sm font-semibold text-slate-900">{label(family.evidence_family)}</span>
                                <span className="mt-1 block text-[11px] leading-5 text-slate-500">{family.record_types.length} record types · {family.fields.length} fields · {family.source_metrics.length} source metric definitions</span>
                                <span className="mt-2 block text-[10px] font-bold uppercase tracking-wider text-slate-400">Family record types</span>
                                <span className="mt-1 block break-words text-[11px] leading-5 text-slate-600">{family.record_types.map(label).join(", ") || "None declared"}</span>
                                <span className="mt-2 block text-[10px] font-bold uppercase tracking-wider text-slate-400">Source metric keys · values are not fetched</span>
                                <span className="mt-1 block break-words text-[11px] leading-5 text-slate-600">{family.source_metrics.map((metric) => metric.metric_key).join(", ") || "None declared"}</span>
                              </span>
                            </label>
                          ))}
                        </div>
                        <label className="block text-xs font-semibold text-slate-700">Audit reason for family selection
                          <input className={field} value={capabilitySelectionReasons[system.system_connection_id] ?? ""} onChange={(event) => setCapabilitySelectionReasons((current) => ({ ...current, [system.system_connection_id]: event.target.value }))} minLength={3} maxLength={512} placeholder="Why these source families are needed for this workspace" />
                        </label>
                        <div className="flex flex-wrap items-center gap-2">
                          <button type="button" className={secondary} disabled={busyCapabilitySelectionId === system.system_connection_id || !capabilityInspection.family_selection_allowed} onClick={() => setCapabilityFamilyDrafts((current) => ({ ...current, [system.system_connection_id]: inspectableFamilies.filter((family) => family.evidence_family.trim().toUpperCase() !== "TRUST_INTELLIGENCE").map((family) => family.evidence_family) }))}>Select all current source families</button>
                          <button type="button" className={primary} disabled={busyCapabilitySelectionId === system.system_connection_id || !capabilityInspection.family_selection_allowed} onClick={() => void handleSaveCapabilitySelection(system)}>
                            {busyCapabilitySelectionId === system.system_connection_id ? "Saving selection…" : "Save workspace family selection"}
                          </button>
                          <span className="text-[11px] text-slate-500">Selecting none clears the workspace family projection.</span>
                        </div>
                      </div>
                    )}
                    <div className="rounded-lg border border-amber-200 bg-white px-3 py-2 text-xs leading-5 text-amber-900">A selected capability is not authorization. A separate scoped grant is still required; inspection and selection do not acquire evidence or enable acquisition.</div>
                    {capabilityInspection.limitations.map((limitation) => <div key={limitation} className="text-[10px] leading-4 text-slate-500">{label(limitation)}</div>)}
                  </div>
                ) : (
                  <p className="mt-3 text-xs leading-5 text-slate-500">Inspect after discovery to load the persisted source declaration and review family-scoped record, field and metric definitions. Source metric values are never shown here.</p>
                )}
              </section>
              <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-4"><button type="button" disabled={actionBusy || savingInstitutionalSystemConfiguration} onClick={() => { if (editingInstitutionalSystemId === system.system_connection_id) { setEditingInstitutionalSystemId(null); setInstitutionalSystemEditForm(null); } else { startInstitutionalSystemConfigurationEdit(system); } }} className={secondary}>{editingInstitutionalSystemId === system.system_connection_id ? "Close edit form" : "Edit connection configuration"}</button><button type="button" disabled={actionBusy || savingInstitutionalSystemConfiguration} onClick={() => void handleInstitutionalSystemAction(system, "test")} className={secondary}>{busyInstitutionalSystemAction === `${system.system_connection_id}:test` ? "Testing…" : "Test connection"}</button><button type="button" disabled={actionBusy || !isHealthy || savingInstitutionalSystemConfiguration} onClick={() => void handleInstitutionalSystemAction(system, "discover")} className={primary}>{busyInstitutionalSystemAction === `${system.system_connection_id}:discover` ? "Discovering…" : "Discover capabilities"}</button></div>
              {editingInstitutionalSystemId === system.system_connection_id && institutionalSystemEditForm && (
                <form onSubmit={handleUpdateInstitutionalSystemConfiguration} className="mt-4 rounded-xl border border-sky-200 bg-sky-50/40 p-4">
                  <div className="mb-3"><h4 className="text-sm font-semibold text-slate-950">Edit connection configuration</h4><p className="mt-1 text-xs leading-5 text-slate-600">Edits preserve the source key, PSC, source node, role and configured environment. Saving clears the old test/discovery proof. IEC detects and pins the schema returned by the next successful discovery by default, so you do not need to look up or type a schema version. Changing HTTP↔HTTPS is intentionally blocked to preserve transport provenance.</p></div>
                  <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                    <label className="text-xs font-semibold text-slate-700">Base API endpoint<input className={field} value={institutionalSystemEditForm.base_url} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, base_url: event.target.value }) : current)} maxLength={2048} required /></label>
                    <label className="text-xs font-semibold text-slate-700">Health path<input className={field} value={institutionalSystemEditForm.health_path} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, health_path: event.target.value }) : current)} maxLength={512} required /></label>
                    <label className="text-xs font-semibold text-slate-700">Capability document path<input className={field} value={institutionalSystemEditForm.capabilities_path} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, capabilities_path: event.target.value }) : current)} maxLength={512} required /></label>
                    <label className="text-xs font-semibold text-slate-700">Acquisition path metadata<input className={field} value={institutionalSystemEditForm.acquisition_path} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, acquisition_path: event.target.value }) : current)} maxLength={512} required /><span className="mt-1 block font-normal text-slate-500">Stored metadata only; this edit and discovery do not call it.</span></label>
                    <label className="text-xs font-semibold text-slate-700">Authentication mode<select className={field} value={institutionalSystemEditForm.auth_mode} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, auth_mode: event.target.value as InstitutionalApiAuthMode }) : current)}><option value="NONE">No authentication</option><option value="BEARER_ENV_REF">Bearer · server environment reference</option></select></label>
                    <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs leading-5 md:col-span-2 xl:col-span-3">
                      <label className="flex items-start gap-2 font-semibold text-slate-800">
                        <input type="checkbox" className="mt-1" checked={institutionalSystemEditForm.use_manual_schema_pin} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, use_manual_schema_pin: event.target.checked, expected_schema_version: event.target.checked ? current.expected_schema_version : "" }) : current)} />
                        <span>Pin a specific approved schema version (advanced)
                          <span className="mt-1 block font-normal text-slate-500">Recommended: leave unchecked. IEC will clear the previous schema pin on save and automatically pin the version reported by the next successful capability discovery. Enable this only when your institution requires a specific approved schema.</span>
                        </span>
                      </label>
                      {institutionalSystemEditForm.use_manual_schema_pin && <label className="mt-3 block font-semibold text-slate-700">Approved expected schema version<input className={field} value={institutionalSystemEditForm.expected_schema_version} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, expected_schema_version: event.target.value }) : current)} maxLength={256} placeholder="e.g. mcc-trading-v1" required /><span className="mt-1 block font-normal text-slate-500">This value must match the source declaration exactly.</span></label>}
                    </div>
                    {institutionalSystemEditForm.auth_mode === "BEARER_ENV_REF" && <label className="text-xs font-semibold text-slate-700 md:col-span-2">New credential reference (optional if preserving existing)<input className={field} value={institutionalSystemEditForm.credential_reference} onChange={(event) => setInstitutionalSystemEditForm((current) => current ? ({ ...current, credential_reference: event.target.value }) : current)} maxLength={512} placeholder="env://SERVICE_TOKEN (reference only, never secret value)" /><span className="mt-1 block font-normal text-slate-500">Leave blank to retain the existing server-side reference. Enter a new env:// reference only to rotate it.</span></label>}
                  </div>
                  <div className="mt-4 flex flex-wrap gap-2"><button type="submit" className={primary} disabled={savingInstitutionalSystemConfiguration}>{savingInstitutionalSystemConfiguration ? "Saving configuration…" : "Save configuration and reset discovery"}</button><button type="button" className={secondary} disabled={savingInstitutionalSystemConfiguration} onClick={() => { setEditingInstitutionalSystemId(null); setInstitutionalSystemEditForm(null); }}>Cancel</button></div>
                </form>
              )}
              <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">Connectivity and capability discovery have not acquired evidence. The configured acquisition path is metadata only and is not called in this build.</p></div></ExpandableRegion>
            </article>;
          })}</div></div></div>}
          </ExpandableRegion>
        </section>

        <section id="relationships" className="mb-8 scroll-mt-6 rounded-2xl border border-l-4 border-slate-200 border-l-indigo-500 bg-gradient-to-br from-white via-white to-indigo-50/25 p-4 shadow-sm sm:p-6">
          <SectionTitle eyebrow="03 · Topology semantics" title="Source relationships" description="Explicitly describe how sources relate. Relationships are declared metadata and do not independently prove ownership, control or source independence." action={<button type="button" onClick={() => setRelationshipOpen((open) => !open)} disabled={nodes.length < 2} className={secondary}>{relationshipOpen ? "Close form" : "Add relationship"}</button>} />
          <ExpandableRegion label="relationship details" defaultOpen={true} className="mt-4" bodyClassName="min-w-0">
          {relationshipOpen && <div className={`${panel} mb-4 p-5`}><form onSubmit={handleCreateRelationship} className="grid gap-4 md:grid-cols-4"><label className="text-xs font-semibold text-slate-700">Source node<select className={field} value={relationFrom} onChange={(event) => setRelationFrom(event.target.value)} required><option value="">Select source</option>{nodes.map((node) => <option key={node.source_node_id} value={node.source_node_id}>{node.source_label}</option>)}</select></label><label className="text-xs font-semibold text-slate-700">Related source node<select className={field} value={relationTo} onChange={(event) => setRelationTo(event.target.value)} required><option value="">Select related source</option>{nodes.filter((node) => node.source_node_id !== relationFrom).map((node) => <option key={node.source_node_id} value={node.source_node_id}>{node.source_label}</option>)}</select></label><label className="text-xs font-semibold text-slate-700">Relationship type<select className={field} value={relationType} onChange={(event) => setRelationType(event.target.value)}><option value="REPORTS_TO">Reports to</option><option value="CONTROLLED_BY">Controlled by</option><option value="OWNED_BY">Owned by</option><option value="CUSTODY_RELATIONSHIP">Custody relationship</option><option value="SAME_ACCOUNT_FAMILY">Same account family</option><option value="SAME_PROVIDER">Same provider</option><option value="OTHER">Other / documented</option></select></label><div className="flex items-end gap-2"><button type="submit" disabled={savingRelationship || !relationFrom || !relationTo || relationFrom === relationTo} className={primary}>{savingRelationship ? "Saving…" : "Record relationship"}</button></div></form></div>}
          {relationships.length === 0 ? <div className={`${panel} p-5 text-sm text-slate-500`}>No relationships have been declared for this topology.</div> : <div className={`${panel} overflow-hidden`}><div className="max-h-[60vh] overflow-y-auto overscroll-contain"><div className="hidden sticky top-0 z-10 gap-4 border-b border-slate-200 bg-slate-50/95 px-4 py-3 text-[9px] font-bold uppercase tracking-wider text-slate-500 backdrop-blur lg:sticky lg:top-0 lg:grid lg:grid-cols-[minmax(0,1.1fr)_minmax(12rem,0.85fr)_minmax(0,1.2fr)_minmax(10rem,auto)]"><div>Source</div><div className="lg:text-center">Relationship type</div><div>Related source</div><div>Effective from</div></div><div className="divide-y divide-slate-100">{relationships.map((relationship) => <div key={relationship.relationship_id} className="grid gap-4 p-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(12rem,0.85fr)_minmax(0,1.2fr)_minmax(10rem,auto)] lg:items-center"><div className="min-w-0"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 lg:hidden">Source</div><div title={nodeById.get(relationship.source_node_id)?.source_label || relationship.source_node_id} className="mt-1 truncate text-sm font-semibold text-slate-800">{nodeById.get(relationship.source_node_id)?.source_label || relationship.source_node_id}</div></div><div className="min-w-0 rounded-lg border border-sky-100 bg-sky-50 px-3 py-2 text-xs font-bold uppercase tracking-wider text-sky-800 break-words whitespace-normal lg:text-center"><div className="mb-1 text-[10px] font-bold tracking-wider text-slate-500 lg:hidden">Relationship type</div>{label(relationship.relationship_type)}</div><div className="min-w-0"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 lg:hidden">Related source</div><div title={nodeById.get(relationship.related_source_node_id)?.source_label || relationship.related_source_node_id} className="mt-1 truncate text-sm font-semibold text-slate-800">{nodeById.get(relationship.related_source_node_id)?.source_label || relationship.related_source_node_id}</div></div><div className="min-w-0 text-xs text-slate-500"> <div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400 lg:hidden">Effective from</div>{dateTime(relationship.effective_from, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div>)}</div></div></div>}
          </ExpandableRegion>
        </section>

        <section id="authorization" className="mb-8 scroll-mt-6 rounded-2xl border border-l-4 border-slate-200 border-l-violet-500 bg-gradient-to-br from-white via-white to-violet-50/25 p-4 shadow-sm sm:p-6">
          <SectionTitle eyebrow="04 · Access control" title="Authorization grants" description="Grant source-scoped, read-only operations. Use server-side secret references only; never enter passwords, API keys or private keys in IEC metadata." action={<button type="button" onClick={() => { if (grantFormOpen) { setGrantFormOpen(false); return; } const preferredSystem = preferredGrantSourceSystem(institutionalSystems); const preferredNode = preferredSystem ? nodes.find((node) => node.source_node_id === preferredSystem.source_node_id) ?? nodes.find((node) => node.psc_id === preferredSystem.psc_id) : undefined; const initialNode = preferredNode ?? nodes.find((node) => institutionalSystems.some((system) => system.source_node_id === node.source_node_id || system.psc_id === node.psc_id)) ?? nodes[0]; handleGrantSourceSelection(initialNode?.source_node_id ?? ""); setGrantOperations(["READ_EVIDENCE"]); setGrantFormOpen(true); }} disabled={nodes.length === 0 || Boolean(grantAccessError)} className={primary}>{grantFormOpen ? "Close form" : "Create read-only grant"}</button>} />
          <ExpandableRegion label="authorization details" defaultOpen={true} className="mt-4" bodyClassName="min-w-0">
          {grantAccessError && <div role="status" className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"><div className="font-semibold">Grant administration is unavailable for this session</div><p className="mt-1">{grantAccessError} The grant list and mutation actions require workspace owner/operator permission.</p></div>}
          {grantFormOpen && !grantAccessError && <div className={`${panel} mb-4 max-h-[78vh] overflow-y-auto overscroll-contain p-5`}>
            <div className="sticky top-0 z-20 mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 bg-white/95 pb-3 backdrop-blur"><div><h3 className="font-semibold text-slate-950">New scoped grant</h3><p className="mt-1 text-xs leading-5 text-slate-500">Grant applies only to the selected source node and PSC. Operations and evidence families are stored in canonical uppercase tokens.</p></div><Pill tone="warning">Read-only only</Pill></div>
            <form onSubmit={handleCreateGrant} className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              <label className="text-xs font-semibold text-slate-700">Source node<select className={field} value={grantSourceNodeId} onChange={(event) => handleGrantSourceSelection(event.target.value)} required><option value="">Select source</option>{nodes.map((node) => { const institutionalSystem = institutionalSystems.find((system) => system.source_node_id === node.source_node_id); const sourceIdentity = institutionalSystem ? `${institutionalSystem.system_key} · ${institutionalSystem.state.toUpperCase()}` : node.psc_id; return <option key={node.source_node_id} value={node.source_node_id}>{node.source_label} · {sourceIdentity}</option>; })}</select><span className="mt-1 block font-normal text-slate-500">Defaults to the most recently discovered source with exact scope candidates when available. Options include the stable system key and current state so duplicate display names can be distinguished.</span></label>
              <fieldset className="text-xs font-semibold text-slate-700"><legend>Allowed operations</legend><div className="mt-2 flex flex-wrap gap-2">{["ACQUIRE_EVIDENCE", "READ_EVIDENCE", "READ_TRADES", "READ_ORDERS", "READ_POSITIONS", "READ_ACCOUNT", "READ_MARKET_DATA", "DISCOVER_CAPABILITIES", "TEST_CONNECTION"].map((operation) => <label key={operation} className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 font-medium text-slate-700"><input type="checkbox" checked={grantOperations.includes(operation)} onChange={(event) => setGrantOperations((current) => event.target.checked ? [...current, operation] : current.filter((item) => item !== operation))} />{label(operation)}</label>)}</div><span className="mt-1 block font-normal text-slate-500">ACQUIRE_EVIDENCE authorizes bounded, read-only source acquisition into the Evidence Registry. Creating the grant does not start acquisition.</span></fieldset>
              {grantFamilyOptions.length > 0 ? (
                <div className="space-y-4 md:col-span-2 xl:col-span-3">
                  <section className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-4" aria-label="Select evidence families from discovered capability declarations">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <h4 className="text-sm font-semibold text-slate-950">1. Select evidence families</h4>
                        <p className="mt-1 text-xs leading-5 text-slate-600">Choose the family or families this read-only grant will authorize from the current persisted v1.1 capability snapshot. You can then narrow the record types, fields and source metric keys in the next section. The grant remains bound to this exact snapshot; rediscover and review new capabilities before authorizing them.</p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {grantFamilyOptions.length > 0 && <button type="button" className={secondary} onClick={selectAllCurrentGrantCapabilities}>Select all current capabilities</button>}
                        {grantCanUseLocalRiskAcquisitionPreset && <button type="button" className={secondary} onClick={applyRecommendedLocalGrantPreset}>Apply recommended local acquisition grant</button>}
                      </div>
                    </div>
                    <div className="mt-3 grid gap-2 sm:grid-cols-2" role="list" aria-label="Evidence families available to this grant">
                      {grantFamilyOptions.map((family) => (
                        <label key={family.evidence_family} className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-200 bg-white p-3 hover:border-indigo-300 hover:bg-indigo-50/30">
                          <input className="mt-1" type="checkbox" checked={grantSelectedFamilyNames.includes(family.evidence_family.toUpperCase())} onChange={(event) => toggleGrantFamily(family, event.target.checked)} />
                          <span className="min-w-0 flex-1"><span className="block text-xs font-semibold text-slate-900">{label(family.evidence_family)}</span><span className="mt-1 block text-[10px] text-slate-500">{family.record_types.length} record types · {family.fields.length} fields · {family.source_metrics.length} metric definitions</span></span>
                        </label>
                      ))}
                    </div>
                  </section>
                  <section className="rounded-xl border border-slate-200 bg-white p-4" aria-label="Select declared grant record types, fields and metrics">
                    <h4 className="text-sm font-semibold text-slate-950">2. Review the selected capability set</h4>
                    <p className="mt-1 text-xs leading-5 text-slate-600">Choose the exact record types, fields and source-reported metric keys this grant may access. The selection must remain within the chosen families&apos; current declarations. Source-declared required fields are marked Required and cannot be omitted while their record type is selected. Metrics with declared input record types require those record types and their required fields to be selected too, so acquisition can preserve input lineage.</p>
                    {grantSelectedFamilyOptions.length === 0 ? <p className="mt-2 text-xs text-slate-500">Select at least one family above to load the native record, field and metric options.</p> : <div className="mt-3 grid gap-4 xl:grid-cols-3">
                      <fieldset className="min-w-0"><legend className="text-xs font-semibold text-slate-700">Allowed record types ({grantSelectableRecordTypes.length})</legend><div className="mt-2 max-h-56 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2">{grantSelectableRecordTypes.map((token) => (
                        <label key={token} className="flex cursor-pointer items-start gap-2 rounded px-1.5 py-1 text-xs text-slate-700 hover:bg-white"><input className="mt-0.5" type="checkbox" checked={parseCsv(grantRecordTypes).map((item) => item.toUpperCase()).includes(token.toUpperCase())} onChange={(event) => toggleGrantRecordType(token, event.target.checked)} /><span><span className="block font-medium">{label(token)}</span><code className="text-[9px] text-slate-500">{token}</code></span></label>
                      ))}</div></fieldset>
                      <fieldset className="min-w-0"><legend className="text-xs font-semibold text-slate-700">Field allowlist ({grantSelectableFields.length})</legend><div className="mt-2 max-h-56 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2">{grantSelectableFields.map((token) => (
                        <label key={token} className="flex cursor-pointer items-start gap-2 rounded px-1.5 py-1 text-xs text-slate-700 hover:bg-white"><input className="mt-0.5" type="checkbox" checked={parseCsv(grantFields).includes(token)} onChange={(event) => toggleGrantField(token, event.target.checked)} /><span className="min-w-0"><span className="block break-words font-medium">{label(token)}{isRequiredGrantField(token) && <span className="ml-1 text-[9px] font-semibold uppercase tracking-wide text-amber-700">Required</span>}</span><code className="break-all text-[9px] text-slate-500">{token}</code></span></label>
                      ))}</div></fieldset>
                      <fieldset className="min-w-0"><legend className="text-xs font-semibold text-slate-700">Source metric keys ({grantSelectableMetricKeys.length})</legend><div className="mt-2 max-h-56 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2">{grantSelectableMetricKeys.length ? grantSelectableMetricKeys.map((token) => (
                        <label key={token} className="flex cursor-pointer items-start gap-2 rounded px-1.5 py-1 text-xs text-slate-700 hover:bg-white"><input className="mt-0.5" type="checkbox" checked={parseCsv(grantSourceMetricKeys).includes(token)} onChange={(event) => toggleGrantSourceMetric(token, event.target.checked)} /><span><span className="block font-medium">{label(token)}</span><code className="text-[9px] text-slate-500">{token}</code></span></label>
                      )) : <p className="text-xs text-slate-500">No source metric keys declared by the selected family.</p>}</div></fieldset>
                    </div>}
                    <p className="mt-3 text-[10px] leading-5 text-slate-500">This inventory defines the grant allowlist only. It does not establish canonical semantic mapping, evidence sufficiency or verification, and it does not initiate acquisition.</p>
                  </section>
                </div>
              ) : (
                <details className="rounded-xl border border-amber-200 bg-amber-50/50 p-4 md:col-span-2 xl:col-span-3">
                  <summary className="cursor-pointer text-xs font-semibold text-amber-950">Advanced manual grant tokens · no family-scoped capability snapshot</summary>
                  <p className="mt-2 text-xs leading-5 text-amber-900">For sources without a persisted v1.1 capability snapshot, type exact source identifiers only. Prefer testing and discovering capabilities first; do not invent a family/type/field cross-product.</p>
                  <div className="mt-3 grid gap-3 sm:grid-cols-2">
                    <label className="text-xs font-semibold text-slate-700">Evidence families<input className={field} value={grantFamilies} onChange={(event) => setGrantFamilies(event.target.value)} required placeholder="Exact source family token(s)" /></label>
                    <label className="text-xs font-semibold text-slate-700">Record types<input className={field} value={grantRecordTypes} onChange={(event) => setGrantRecordTypes(event.target.value)} required placeholder="Exact native record type(s)" /></label>
                    <label className="text-xs font-semibold text-slate-700">Field allowlist<input className={field} value={grantFields} onChange={(event) => setGrantFields(event.target.value)} required placeholder="Exact native fields; no wildcard" /></label>
                    <label className="text-xs font-semibold text-slate-700">Source metric keys<input className={field} value={grantSourceMetricKeys} onChange={(event) => setGrantSourceMetricKeys(event.target.value)} placeholder="Exact native metric keys" /></label>
                  </div>
                </details>
              )}
              {grantCanUseLocalLabScope ? (
                <section className="space-y-3 rounded-xl border border-cyan-200 bg-cyan-50/40 p-4 md:col-span-2 xl:col-span-3" aria-label="Select synthetic authorized scope">
                  <div><h4 className="text-sm font-semibold text-slate-950">3. Select the synthetic authorized scope</h4><p className="mt-1 text-xs leading-5 text-slate-600">The values are fetched from the current local fixture run. Choose an exact current identifier returned by the API; it is not guessed or stored in production.</p></div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="text-xs font-semibold text-slate-700">Scope dimension<select className={field} value={grantScopeDimension} onChange={(event) => updateGrantScopeDimension(event.target.value)}>{(selectedGrantIsLocalRiskSample ? LOCAL_IEC_LAB_SCOPE_DIMENSIONS.filter((dimension) => dimension.grantKey === "account_ids") : LOCAL_IEC_LAB_SCOPE_DIMENSIONS).map((dimension) => <option key={dimension.grantKey} value={dimension.grantKey}>{dimension.title}</option>)}</select></label>
                    <label className="text-xs font-semibold text-slate-700">Current fixture value<select className={field} value={grantScopeValue} onChange={(event) => updateGrantScopeValue(event.target.value)} required><option value="">Select a current fixture value</option>{currentScopeChoice && <option value={currentScopeChoice}>{currentScopeChoice}</option>}</select></label>
                  </div>
                  <div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="flex flex-wrap items-center justify-between gap-2"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Bound scope preview</div><Pill>{grantScopeInputMode === "CUSTOM_JSON" ? "Advanced custom scope" : "Selected fixture scope"}</Pill></div><pre className="mt-1 overflow-x-auto text-xs text-slate-700">{grantAuthorizedScopeJson || "Select a scope dimension and fixture value."}</pre></div>
                  {!selectedGrantIsLocalRiskSample && <details><summary className="cursor-pointer text-xs font-semibold text-slate-600">Advanced: edit custom scope JSON</summary><textarea className={field} rows={3} value={grantAuthorizedScopeJson} onChange={(event) => { setGrantAuthorizedScopeJson(event.target.value); setGrantScopeInputMode("CUSTOM_JSON"); }} required placeholder={'{"portfolio_ids":["value-from-current-fixture-info"]}'} /><span className="mt-1 block text-[10px] text-slate-500">Use only identifiers returned by the authorized source context. Server authorization remains authoritative.</span></details>}
                </section>
              ) : selectedGrantIsLocalLabConnection ? (
                <section className="space-y-2 rounded-xl border border-amber-200 bg-amber-50 p-4 md:col-span-2 xl:col-span-3" aria-label="Synthetic scope unavailable until the lab is running">
                  <h4 className="text-sm font-semibold text-amber-950">3. Synthetic scope selector is waiting for the local lab</h4>
                  <p className="text-xs leading-5 text-amber-900">This connection belongs to the Synthetic Institutional Systems Lab, but its live fixture catalogue is not loaded. Start <code>backend/scripts/run_iec_institutional_systems_lab_api.ps1</code> in a separate PowerShell window, confirm <code>RUN_IEC_INSTITUTIONAL_SYSTEMS_LAB_LOCAL_API</code>, keep it open, then reload the catalogue. The manual JSON editor is intentionally not shown here.</p>
                  <button type="button" className={secondary} onClick={() => void loadLocalLabFixtureInfo()} disabled={labFixtureInfoLoading}>{labFixtureInfoLoading ? "Loading scope options…" : "Reload local sample catalogue"}</button>
                </section>
              ) : (
                <section className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 md:col-span-2 xl:col-span-3" aria-label="Build authorized source scope">
                  <div><h4 className="text-sm font-semibold text-slate-950">3. Set the authorized source scope</h4><p className="mt-1 text-xs leading-5 text-slate-600">When the last validated capability declaration includes exact scope identifiers, IEC offers them here and preselects the value only when exactly one candidate exists. Otherwise enter an exact identifier from authorized source context. A source declaration is not an authorization grant; do not guess account, entity, or portfolio IDs.</p></div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="text-xs font-semibold text-slate-700">Scope dimension<select className={field} value={grantScopeDimension} onChange={(event) => updateManualGrantScopeDimension(event.target.value)}>{(sourceScopeDimensionOptions.length ? sourceScopeDimensionOptions : SOURCE_API_SCOPE_DIMENSIONS).map((dimension) => <option key={dimension.grantKey} value={dimension.grantKey}>{dimension.title}</option>)}</select></label>
                    <label className="text-xs font-semibold text-slate-700">Exact source identifier{currentSourceScopeValues.length > 0 ? <select className={field} value={grantScopeValue} onChange={(event) => updateGrantScopeValue(event.target.value)} required><option value="">Select an exact identifier declared by the source</option>{currentSourceScopeValues.map((identifier) => <option key={identifier} value={identifier}>{identifier}</option>)}</select> : <input className={field} value={grantScopeValue} onChange={(event) => updateGrantScopeValue(event.target.value)} required maxLength={512} placeholder="Enter an identifier from authorized source context" />}<span className="mt-1 block font-normal text-slate-500">{currentSourceScopeValues.length > 0 ? "Options come from the last validated source capability declaration; they are not independently verified and do not grant access." : "Required; use an exact identifier established by authorized source context. No wildcard or guessed identifier."}</span></label>
                  </div>
                  {grantScopeCatalogStatus === "LOADING" && <p role="status" className="text-xs text-sky-800">Loading exact identifiers from the latest persisted capability snapshot…</p>}
                  {grantScopeCatalogStatus === "EMPTY" && <p role="status" className="text-xs text-amber-800">The persisted capability snapshot contains no scope identifiers for this source. Enter an exact identifier from authorized source context or rediscover capabilities after confirming the API declares its scope catalogue.</p>}
                  {grantScopeCatalogStatus === "ERROR" && <p role="alert" className="text-xs text-rose-800">IEC could not read the persisted scope catalogue. Manual entry remains available, but confirm the source snapshot before creating a grant. {grantScopeCatalogError}</p>}
                  <div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="flex flex-wrap items-center justify-between gap-2"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Generated scope preview</div><Pill>{grantScopeInputMode === "CUSTOM_JSON" ? "Advanced custom scope" : "Structured source scope"}</Pill></div><pre className="mt-1 overflow-x-auto text-xs text-slate-700">{grantAuthorizedScopeJson || "Enter the exact source identifier to generate a bounded scope."}</pre></div>
                  <details><summary className="cursor-pointer text-xs font-semibold text-slate-600">Advanced: edit multi-dimension scope JSON</summary><textarea className={field} rows={3} value={grantAuthorizedScopeJson} onChange={(event) => { setGrantAuthorizedScopeJson(event.target.value); setGrantScopeInputMode("CUSTOM_JSON"); }} required placeholder={'{"account_ids":["exact-source-account-id"]}'} /><span className="mt-1 block text-[10px] text-slate-500">Only use source identifiers established by the authorized source context. The backend remains responsible for enforcing scope.</span></details>
                </section>
              )}
              {grantFamilyOptions.length > 0 ? (
                <section className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 md:col-span-2 xl:col-span-3" aria-label="Select authorized time window">
                  <div><h4 className="text-sm font-semibold text-slate-950">4. Select the authorized time window</h4><p className="mt-1 text-xs leading-5 text-slate-600">Presets are bounded by the selected families&apos; declared source history. Times are previewed in the selected workspace timezone ({workspaceTimezone}); the exact bounds are submitted as UTC ISO-8601. Custom dates remain available when an operator must narrow the window.</p></div>
                  <label className="block max-w-xl text-xs font-semibold text-slate-700">Time window preset<select className={field} value={grantTimeWindowPreset} disabled={!grantHasDiscoveredTimeHistory} onChange={(event) => applyGrantTimeWindowPreset(event.target.value as "SOURCE_HISTORY" | "LAST_24_HOURS" | "LAST_7_DAYS" | "LAST_30_DAYS" | "CUSTOM")}><option value="SOURCE_HISTORY">Full declared source history</option><option value="LAST_24_HOURS">Last 24 hours</option><option value="LAST_7_DAYS">Last 7 days</option><option value="LAST_30_DAYS">Last 30 days</option><option value="CUSTOM">Custom time bounds</option></select><span className="mt-1 block font-normal text-slate-500">{grantHasDiscoveredTimeHistory ? "Selecting a preset fills both bounds; shorter windows are clamped to declared source history." : "Select an evidence family with discovered source history, or supply custom bounds below."}</span></label>
                  {grantTimeWindowPreset === "CUSTOM" ? <div className="grid gap-3 sm:grid-cols-2"><label className="text-xs font-semibold text-slate-700">Authorized time start<input className={field} type="datetime-local" value={grantAuthorizedTimeStart} onChange={(event) => setGrantAuthorizedTimeStart(event.target.value)} required /><span className="mt-1 block font-normal text-slate-500">Converted to UTC on submit.</span></label><label className="text-xs font-semibold text-slate-700">Authorized time end<input className={field} type="datetime-local" value={grantAuthorizedTimeEnd} onChange={(event) => setGrantAuthorizedTimeEnd(event.target.value)} required /><span className="mt-1 block font-normal text-slate-500">Must not exceed the declared source-history end.</span></label></div> : grantHasDiscoveredTimeHistory ? <div className="grid gap-3 sm:grid-cols-2"><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Selected start</div><div className="mt-1 text-sm font-semibold text-slate-800">{grantTimeBoundDisplay(grantAuthorizedTimeStart, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div><div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Selected end</div><div className="mt-1 text-sm font-semibold text-slate-800">{grantTimeBoundDisplay(grantAuthorizedTimeEnd, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div></div> : grantSelectedFamilyOptions.length === 0 ? <p className="rounded-lg border border-dashed border-slate-300 bg-white p-3 text-xs text-slate-600">Select a family above to load its declared source-history window before choosing a time preset.</p> : <div className="grid gap-3 sm:grid-cols-2"><label className="text-xs font-semibold text-slate-700">Authorized time start<input className={field} type="datetime-local" value={grantAuthorizedTimeStart} onChange={(event) => setGrantAuthorizedTimeStart(event.target.value)} required /><span className="mt-1 block font-normal text-slate-500">This family did not declare usable history; supply a precise start.</span></label><label className="text-xs font-semibold text-slate-700">Authorized time end<input className={field} type="datetime-local" value={grantAuthorizedTimeEnd} onChange={(event) => setGrantAuthorizedTimeEnd(event.target.value)} required /><span className="mt-1 block font-normal text-slate-500">This family did not declare usable history; supply a precise end.</span></label></div>}
                </section>
              ) : (
                <><label className="text-xs font-semibold text-slate-700">Authorized time start<input className={field} type="datetime-local" value={grantAuthorizedTimeStart} onChange={(event) => setGrantAuthorizedTimeStart(event.target.value)} required /><span className="mt-1 block font-normal text-slate-500">Evidence time bound; converted to UTC on submit.</span></label><label className="text-xs font-semibold text-slate-700">Authorized time end<input className={field} type="datetime-local" value={grantAuthorizedTimeEnd} onChange={(event) => setGrantAuthorizedTimeEnd(event.target.value)} required /><span className="mt-1 block font-normal text-slate-500">Must cover the discovered source history and requested evidence window.</span></label></>
              )}
              <label className="text-xs font-semibold text-slate-700">Grant expiry (UTC date)<input className={field} type="date" value={grantExpiry} onChange={(event) => setGrantExpiry(event.target.value)} /></label>
              <label className="text-xs font-semibold text-slate-700">Authorization scope reference<input className={field} value={grantScopeRef} onChange={(event) => setGrantScopeRef(event.target.value)} placeholder="TTL-IEC-LOCAL-SOURCE-TEST" maxLength={255} /></label>
              <label className="text-xs font-semibold text-slate-700">Credential reference (optional)<input className={field} value={grantCredentialRef} onChange={(event) => setGrantCredentialRef(event.target.value)} placeholder="provider-connection:… or vault://…" maxLength={512} /><span className="mt-1 block font-normal text-slate-500">Reference only. Do not paste secret material.</span></label>
              <label className="text-xs font-semibold text-slate-700">License state<select className={field} value={grantLicenseState} onChange={(event) => setGrantLicenseState(event.target.value)}><option value="UNKNOWN">Unknown</option><option value="AUTHORIZED">Authorized</option><option value="NOT_REQUIRED">Not required</option><option value="RESTRICTED">Restricted</option><option value="EXPIRED">Expired</option></select></label>
              <label className="text-xs font-semibold text-slate-700">License reference<input className={field} value={grantLicenseRef} onChange={(event) => setGrantLicenseRef(event.target.value)} placeholder="Contract / license ID" maxLength={512} /></label>
              <label className="text-xs font-semibold text-slate-700">Consent reference<input className={field} value={grantConsentRef} onChange={(event) => setGrantConsentRef(event.target.value)} placeholder="Consent / mandate ID" maxLength={512} /></label>
              <div className="flex flex-wrap items-end gap-2"><button type="submit" disabled={savingGrant || !grantSourceNodeId} className={primary}>{savingGrant ? "Creating grant…" : "Create scoped grant"}</button><button type="button" onClick={() => setGrantFormOpen(false)} className={secondary}>Cancel</button></div>
            </form>
          </div>}

          {!grantAccessError && (grants.length === 0 ? <div className={`${panel} p-5`}><div className="flex flex-wrap items-center justify-between gap-3"><div><h3 className="font-semibold text-slate-900">No authorization grants recorded</h3><p className="mt-1 text-sm text-slate-500">Create a least-privilege grant only after confirming the approved purpose and applicable licence/consent.</p></div><div className="text-xs text-slate-500">Revoked records remain part of the audit trail.</div></div></div> : <div className="mb-4 overflow-hidden rounded-xl border border-slate-200 bg-white"><div className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/95 px-4 py-3 backdrop-blur"><span className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">Authorization grant register</span><span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] font-bold text-slate-600">{grants.length} grant(s)</span></div><div className="max-h-[74vh] overflow-y-auto overscroll-contain p-3"><div className="grid gap-4 xl:grid-cols-2">{grants.map((grant) => {
            const revoked = grant.state.toUpperCase() === "REVOKED" || Boolean(grant.revoked_at);
            const sourceNames = grant.source_node_ids.map((id) => nodeById.get(id)?.source_label || id);
            return <article key={grant.grant_id} className={`${panel} p-4`}><div className="flex flex-wrap items-start justify-between gap-3"><div><div className="font-mono text-xs text-slate-400">{grant.grant_id}</div><h3 className="mt-2 text-base font-semibold text-slate-950">{sourceNames.join(", ") || grant.psc_ids.join(", ") || "Source scope not resolved"}</h3></div><Pill tone={revoked ? "danger" : "success"}>{revoked ? "Revoked" : label(grant.state)}</Pill></div><ExpandableRegion label="grant permissions, fields and scope" defaultOpen={false} className="mt-3" bodyClassName="mt-3 max-h-[52vh] min-w-0 overflow-y-auto overscroll-contain border-t border-slate-100 pt-3"><div className="grid gap-4 sm:grid-cols-2"><div><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Operations</div><TokenList values={grant.operations} /></div><div><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Evidence families</div><TokenList values={grant.evidence_families} /></div><div><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Record types</div><TokenList values={grant.record_types} /></div><div><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Field allowlist</div><TokenList values={grant.fields} /></div><div><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Source metric keys</div><TokenList values={grant.source_metric_keys ?? []} /></div><div className="sm:col-span-2"><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Authorized scope</div><pre className="overflow-x-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">{JSON.stringify(grant.authorized_scope ?? {}, null, 2)}</pre></div><div className="sm:col-span-2"><div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Authorized time window</div><div className="grid gap-2 sm:grid-cols-2"><div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">Start · stored UTC instant</div><div className="mt-1 text-xs font-semibold text-slate-700">{grantStoredTimeBound(grant.authorized_time_scope?.start, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div><div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wider text-slate-400">End · stored UTC instant</div><div className="mt-1 text-xs font-semibold text-slate-700">{grantStoredTimeBound(grant.authorized_time_scope?.end, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div></div><details className="mt-2"><summary className="cursor-pointer text-[10px] font-semibold text-slate-500">View exact UTC time-scope JSON</summary><pre className="mt-2 overflow-x-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">{JSON.stringify(grant.authorized_time_scope ?? {}, null, 2)}</pre></details></div></div><div className="mt-4 grid gap-2 border-t border-slate-100 pt-4 text-xs text-slate-500 sm:grid-cols-2"><div>License: <span className="font-semibold text-slate-700">{label(grant.license_state)}</span></div><div>Expires: <span className="font-semibold text-slate-700">{dateTime(grant.expires_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</span></div><div>Credential reference: <span className="font-semibold text-slate-700">{grant.has_credential_reference ? "Present (redacted)" : "Not attached"}</span></div><div>Secret reference: <span className="font-semibold text-slate-700">{grant.has_secret_reference ? "Present (redacted)" : "Not attached"}</span></div></div>{!revoked && <div className="mt-4 flex justify-end"><button type="button" onClick={() => void handleRevokeGrant(grant)} className="rounded-xl border border-rose-200 bg-white px-3.5 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50">Revoke grant</button></div>}</ExpandableRegion></article>;
          })}</div></div></div>)}
          {!grantAccessError && <div className="mt-3 text-xs text-slate-500">{activeGrantCount} active · {revokedGrantCount} revoked. Grant state does not establish that a source was available, that evidence was registered, or that a claim is sufficiently supported.</div>}
          </ExpandableRegion>
        </section>

        <section id="events" className="mb-8 scroll-mt-6 rounded-2xl border border-l-4 border-slate-200 border-l-amber-500 bg-gradient-to-br from-white via-white to-amber-50/25 p-4 shadow-sm sm:p-6">
          <SectionTitle eyebrow="05 · Audit trail" title="Connection and governance events" description="The event history records topology and authorization changes. It is not a fabricated live health feed or a record of evidence acquisition unless an event explicitly states that." />
          <ExpandableRegion label="audit event details" defaultOpen={true} className="mt-4" bodyClassName="min-w-0">
          {events.length === 0 ? (
            <div className={`${panel} p-5 text-sm text-slate-500`}>No events are recorded for this institutional profile yet.</div>
          ) : (
            <div className={`${panel} overflow-hidden`}>
              <div className="max-h-[min(80vh,920px)] overflow-y-auto overscroll-contain">
                <div className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/95 px-4 py-3 backdrop-blur sm:px-5">
                  <div><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-amber-900">Persisted event log</div><div className="mt-0.5 text-xs text-slate-600">Institutional state changes · audit trail</div></div>
                  <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] font-bold text-slate-600">{events.length} recorded events</span>
                </div>
                <div className="divide-y divide-slate-100">
                  {events.map((event) => (
                    <article key={event.event_id} className="flex gap-3 border-l-2 border-l-amber-500 p-4 transition-colors hover:bg-amber-50/30 sm:gap-4 sm:p-5">
                      <div className="mt-1 flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-slate-50 text-xs font-bold text-slate-600">{event.actor_type === "SYSTEM" ? "S" : "U"}</div>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center justify-between gap-2"><div className="break-words text-sm font-semibold text-slate-900">{label(event.event_type)}</div><time className="text-xs text-slate-500" dateTime={event.occurred_at || undefined}>{dateTime(event.occurred_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</time></div>
                        {event.reason && <p className="mt-1 text-sm leading-5 text-slate-600">{humanText(event.reason)}</p>}
                        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500"><span>Actor: {label(event.actor_type || "Unknown")} {event.actor_ref ? `· ${event.actor_ref}` : ""}</span>{event.source_node_id && <span>Source: <code className="break-all">{event.source_node_id}</code></span>}{event.psc_id && <span>PSC: <code className="break-all">{event.psc_id}</code></span>}{event.authorization_grant_ref && <span>Grant: <code className="break-all">{event.authorization_grant_ref}</code></span>}</div>
                        {event.after_state && Object.keys(event.after_state).length > 0 && <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50/80 p-3"><div className="mb-2 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">Recorded change · readable view</div><AuditChangeSummary state={event.after_state} timezone={workspaceTimezone} locale={workspaceLocale} dateFormat={workspaceDateFormat} /><details className="mt-3 border-t border-slate-200 pt-3"><summary className="cursor-pointer text-xs font-semibold text-slate-600 hover:text-slate-900">View exact raw payload (JSON)</summary><pre className="mt-2 overflow-auto rounded-lg border border-slate-200 bg-white p-3 text-[11px] leading-5 text-slate-600">{JSON.stringify(event.after_state, null, 2)}</pre></details></div>}
                      </div>
                    </article>
                  ))}
                </div>
              </div>
            </div>
          )}
          </ExpandableRegion>
        </section>

        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-5 text-xs text-slate-500"><span>Institutional Evidence Connectivity · Workspace-scoped control plane</span><Link href={`/workspace/${workspaceId}/provider-connections`} className="font-semibold text-sky-700 hover:text-sky-900">Manage existing connections →</Link></footer>
      </main>
    </div>
  );
}
