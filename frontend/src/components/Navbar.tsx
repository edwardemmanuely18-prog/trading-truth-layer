"use client";
import Image from "next/image";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  getStoredActiveWorkspaceId,
  setStoredActiveWorkspaceId,
} from "../lib/api";
import { formatWorkspaceRelationship } from "../lib/active-workspace-context";
import { getWorkspaceNavigationEntitlementsV2 } from "@/lib/billing-v2-api";
import { getWorkspaceLandingPath } from "../lib/active-workspace-api";
import { useAuth } from "./AuthProvider";
import { getPlatformOwnerAccess } from "@/lib/platform-owner-control-api";
import LogoutButton from "./LogoutButton";
import { Bell, Fingerprint, Lock, MonitorSmartphone } from "lucide-react";
import UpgradeRequired from "./UpgradeRequired";
import { useNotificationRuntime } from "./notifications-v2/NotificationRuntimeProvider";
type Props = {
  workspaceId?: number;
};
type EntitlementAccessMap = Record<string, boolean | undefined>;
type NavbarEntitlements = {
  enabled: boolean;
  pages?: EntitlementAccessMap;
  page_reasons?: Record<string, string | null>;
  operations?: EntitlementAccessMap;
  quota_limits?: Record<string, { limit: number | string; unit_label?: string | null; window_type?: string | null }>;
};
function normalizePath(value?: string | null) {
  return String(value || "").replace(/\/+$/, "");
}
function startsWithPath(currentPath: string, basePath: string) {
  const current = normalizePath(currentPath);
  const base = normalizePath(basePath);
  return current === base || current.startsWith(`${base}/`);
}
function isPublicTrustPath(currentPath: string) {
  return (
    currentPath === "/claims" ||
    currentPath === "/leaderboard" ||
    currentPath === "/how-it-works" ||
    currentPath === "/guidebooks" ||
    startsWithPath(currentPath, "/claim") ||
    startsWithPath(currentPath, "/verify") ||
    startsWithPath(currentPath, "/profile") ||
    /^\/workspace\/\d+\/public-trust-layer(?:\/|$)/.test(currentPath) ||
    /^\/workspace\/\d+\/public-records(?:\/|$)/.test(currentPath) ||
    /^\/workspace\/\d+\/leaderboard(?:\/|$)/.test(currentPath)
  );
}
type NavItem = {
  href: string;
  label: string;
  active: boolean;
  feature?: string;
};
type TrustIntelligenceRoute = {
  slug:
    | "overview"
    | "cross-pillar-state"
    | "institutional-state"
    | "composition-drivers"
    | "coverage-confidence-readiness"
    | "stability-trend"
    | "material-change"
    | "revalidation"
    | "decision-context"
;
  label: string;
  path?: string;
};
const TRUST_INTELLIGENCE_ROUTES: readonly TrustIntelligenceRoute[] = [
  { slug: "overview", label: "Trust Intelligence Overview" },
  {
    slug: "cross-pillar-state",
    label: "Cross-Pillar State",
    path: "cross-pillar-state",
  },
  {
    slug: "institutional-state",
    label: "Institutional Trust State",
    path: "institutional-state",
  },
  {
    slug: "composition-drivers",
    label: "Composition & Drivers",
    path: "composition-drivers",
  },
  {
    slug: "coverage-confidence-readiness",
    label: "Coverage, Confidence & Readiness",
    path: "coverage-confidence-readiness",
  },
  {
    slug: "stability-trend",
    label: "Stability & Trend",
    path: "stability-trend",
  },
  {
    slug: "material-change",
    label: "Material Change & Trust Events",
    path: "material-change",
  },
  {
    slug: "revalidation",
    label: "Revalidation",
    path: "revalidation",
  },
  {
    slug: "decision-context",
    label: "Decision Context",
    path: "decision-context",
  },
];
type IISCaseWorkspaceRoute = {
  slug: "overview" | "scope-plan" | "governance-access" | "evidence-coordination" | "temporal-reconstruction" | "investigative-analysis" | "findings-conclusions" | "recommendations-actions" | "reporting-closure";
  label: string;
};

const IIS_CASE_WORKSPACE_ROUTES: readonly IISCaseWorkspaceRoute[] = [
  { slug: "overview", label: "Overview" },
  { slug: "scope-plan", label: "Authority & Scope" },
  { slug: "governance-access", label: "Governance" },
  { slug: "evidence-coordination", label: "Evidence & Preservation" },
  { slug: "temporal-reconstruction", label: "Temporal Reconstruction" },
  { slug: "investigative-analysis", label: "Investigative Analysis" },
  { slug: "findings-conclusions", label: "Findings & Conclusions" },
  { slug: "recommendations-actions", label: "Recommendations" },
  { slug: "reporting-closure", label: "Reporting & Closure" },
];

type DashboardRoute = { slug: string; label: string; path?: string };
const DASHBOARD_V2_ROUTES: readonly DashboardRoute[] = [
  { slug: "overview", label: "Institutional Overview" },
  { slug: "evidence-source-coverage", label: "Evidence & Source Coverage", path: "evidence-source-coverage" },
  { slug: "claims-verification-oversight", label: "Claims & Verification Oversight", path: "claims-verification-oversight" },
  { slug: "trust-intelligence-assessment", label: "Trust Intelligence & Assessment", path: "trust-intelligence-assessment" },
  { slug: "investigation-action-oversight", label: "Investigation & Action Oversight", path: "investigation-action-oversight" },
  { slug: "market-environment-context", label: "Market Environment Context", path: "market-environment-context" },
  { slug: "operational-health-control-posture", label: "Operational Health & Control Posture", path: "operational-health-control-posture" },
];

type PublicTrustRoute = { slug: string; label: string; path?: string };
const PUBLIC_TRUST_V2_ROUTES: readonly PublicTrustRoute[] = [
  { slug: "overview", label: "Overview" },
  { slug: "fund-institution-strategy-profile", label: "Fund / Institution & Strategy Profile", path: "fund-institution-strategy-profile" },
  { slug: "public-claims-verification-records", label: "Public Claims & Verification Records", path: "public-claims-verification-records" },
  { slug: "evidence-transparency-provenance", label: "Evidence Transparency & Provenance", path: "evidence-transparency-provenance" },
  { slug: "trust-intelligence-disclosure", label: "Trust Intelligence Disclosure", path: "trust-intelligence-disclosure" },
  { slug: "institutional-reports-certificates-evidence-packages", label: "Institutional Reports, Certificates & Evidence Packages", path: "institutional-reports-certificates-evidence-packages" },
  { slug: "publication-sharing-disclosure-governance", label: "Publication, Sharing & Disclosure Governance", path: "publication-sharing-disclosure-governance" },
];

export default function Navbar({ workspaceId }: Props) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, getWorkspaceRole, loading, workspaces } = useAuth();
  const { unreadCount } = useNotificationRuntime();
  const currentPath = normalizePath(pathname);
  const [storedWorkspaceId, setStoredWorkspaceId] = useState<number | null>(null);
  const [workspaceSwitchingTo, setWorkspaceSwitchingTo] = useState<number | null>(null);
  const [workspaceSwitchError, setWorkspaceSwitchError] = useState<string | null>(null);
  const [platformOwnerNavAuthorized, setPlatformOwnerNavAuthorized] = useState(false);
  useEffect(() => {
    setStoredWorkspaceId(getStoredActiveWorkspaceId());
  }, []);
  const [entitlements, setEntitlements] = useState<NavbarEntitlements | null>(null);
  const [entitlementsState, setEntitlementsState] = useState<"loading" | "ready" | "disabled" | "error">("loading");
  const [entitlementsWorkspaceId, setEntitlementsWorkspaceId] = useState<number | null>(null);
  const [
    upgradeFeature,
      setUpgradeFeature,
  ] = useState<string | null>(null);
  const resolvedWorkspaceId = useMemo(() => {
    const routeMatch = currentPath.match(/^\/workspace\/(\d+)(?:\/|$)/);
    if (routeMatch) {
      const routeWorkspaceId = Number(routeMatch[1]);
      return workspaces.some((item) => item.workspace_id === routeWorkspaceId)
        ? routeWorkspaceId
        : null;
    }
    if (typeof workspaceId === "number" && Number.isSafeInteger(workspaceId) && workspaceId > 0) {
      return workspaces.some((item) => item.workspace_id === workspaceId) ? workspaceId : null;
    }
    if (storedWorkspaceId !== null && workspaces.some((item) => item.workspace_id === storedWorkspaceId)) {
      return storedWorkspaceId;
    }
    return workspaces.length === 1 ? workspaces[0].workspace_id : null;
  }, [workspaceId, workspaces, currentPath, storedWorkspaceId]);

  useEffect(() => {
    const routeMatch = currentPath.match(/^\/workspace\/(\d+)(?:\/|$)/);
    if (!routeMatch) return;
    const routeWorkspaceId = Number(routeMatch[1]);
    if (workspaces.some((item) => item.workspace_id === routeWorkspaceId)) {
      setStoredActiveWorkspaceId(routeWorkspaceId);
      setStoredWorkspaceId(routeWorkspaceId);
    }
  }, [currentPath, workspaces]);
  useEffect(() => {
    let mounted = true;
    setPlatformOwnerNavAuthorized(false);

    // Workspace selection alone never grants this link. The same backend
    // owner/MFA handshake used by the protected control centre is authoritative.
    if (loading || !user || resolvedWorkspaceId !== 1) {
      return () => { mounted = false; };
    }

    void getPlatformOwnerAccess()
      .then((access) => {
        if (mounted) setPlatformOwnerNavAuthorized(access.authorized === true);
      })
      .catch(() => {
        if (mounted) setPlatformOwnerNavAuthorized(false);
      });

    return () => { mounted = false; };
  }, [loading, user, resolvedWorkspaceId]);

  useEffect(() => {
    let mounted = true;
    if (!resolvedWorkspaceId) {
      setEntitlements(null);
      setEntitlementsWorkspaceId(null);
      setEntitlementsState("error");
      return () => { mounted = false; };
    }

    // Do not reuse the previous workspace's permissions while the new
    // workspace projection is loading.
    setEntitlements(null);
    setEntitlementsWorkspaceId(resolvedWorkspaceId);
    setEntitlementsState("loading");

    void getWorkspaceNavigationEntitlementsV2(resolvedWorkspaceId)
      .then((result) => {
        if (!mounted) return;
        setEntitlements(result);
        setEntitlementsState(result.enabled === true ? "ready" : "disabled");
      })
      .catch(() => {
        if (!mounted) return;
        setEntitlements(null);
        setEntitlementsState("error");
      });

    return () => { mounted = false; };
  }, [resolvedWorkspaceId]);
  // Resolve the workspace route before building Trust Intelligence hrefs.
  const base = resolvedWorkspaceId
    ? `/workspace/${resolvedWorkspaceId}`
    : "";
  const caseRouteMatch = currentPath.match(/^\/workspace\/(\d+)\/institutional-investigation-v2\/cases\/([^/]+)(?:\/|$)/);
  const caseWorkspaceBaseHref = caseRouteMatch && Number(caseRouteMatch[1]) === resolvedWorkspaceId
    ? `/workspace/${caseRouteMatch[1]}/institutional-investigation-v2/cases/${caseRouteMatch[2]}`
    : null;
  const isIISCaseWorkspaceRoute = caseWorkspaceBaseHref !== null;
  const trustIntelligenceCurrentHref = `${base}/trust-intelligence`;
  const publicTrustActive = isPublicTrustPath(currentPath);
  // TTL_INSTITUTIONAL_NAVBAR_COMPACT_UPPERCASE_LABELS_V1
  // TTL_INSTITUTIONAL_NAVBAR_UPPERCASE_BOLD_V1
  // TTL_INSTITUTIONAL_NAVBAR_TYPE_SCALE_V1
  // TTL_INSTITUTIONAL_NAVBAR_LABEL_FIX_V1
  // TTL_INSTITUTIONAL_NAVIGATION_V1
  // MARKET_ENVIRONMENT_V2_NAVIGATION
  const marketEnvironmentActive = Boolean(resolvedWorkspaceId) &&
    startsWithPath(currentPath, `${base}/market-environment`);
  const workspaceRole = useMemo(() => {
    if (resolvedWorkspaceId == null) return null;
    return getWorkspaceRole(resolvedWorkspaceId);
  }, [getWorkspaceRole, resolvedWorkspaceId]);
  if (!publicTrustActive && !resolvedWorkspaceId) {
    return null;
  }
  const canSeeImport =
    workspaceRole === "owner" ||
    workspaceRole === "operator" ||
    workspaceRole === "auditor";
  const homeHref = "/";
  const howItWorksHref = "/how-it-works";
  const guidebooksHref = "/guidebooks";
  const publicClaimsHref = resolvedWorkspaceId
    ? `${base}/public-trust-layer`
    : "/claims";
  const dashboardHref = resolvedWorkspaceId
    ? `${base}/dashboard`
    : "/";
  const importHref = resolvedWorkspaceId
    ? `${base}/evidence-acquisition`
    : "/";
  const evidenceExplorerHref =
    resolvedWorkspaceId
      ? `${base}/evidence-explorer`
      : "/";
  const claimOperationsHref =
    resolvedWorkspaceId
      ? `${base}/claim-operations`
      : "/";
  const claimBuilderHref =
    resolvedWorkspaceId
      ? `${base}/claim-operations/builder`
      : "/";
  const claimLibraryHref =
    resolvedWorkspaceId
      ? `${base}/claim-operations/library`
      : "/";
  const claimEvidenceReviewHref =
    resolvedWorkspaceId
      ? `${base}/claim-operations/evidence-review`
      : "/";
  const claimSchemaRegistryHref =
    resolvedWorkspaceId
      ? `${base}/claim-operations/schema-registry`
      : "/";
  const claimTemplatesHref =
    resolvedWorkspaceId
      ? `${base}/claim-operations/templates`
      : "/";
  /*
  * V1 compatibility surfaces remain available during migration.
  */
  const membersHref = resolvedWorkspaceId ? `${base}/members` : "/";
  // IEAN is one Administration module; its Control Center, Participants and
  // Evidence Requests remain tabs within the protected IEAN V2 experience.
  const administrationHref = resolvedWorkspaceId ? `${base}/administration` : "/";
  const settingsHref = resolvedWorkspaceId ? `${base}/settings` : "/";
  const homeActive = currentPath === "/";
  const howItWorksActive =
      currentPath === "/how-it-works";
  const guidebooksActive =
      currentPath === "/guidebooks";
  const dashboardActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, dashboardHref)
    : false;
  const ieanActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, administrationHref)
    : false;
  const membersActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, membersHref)
    : false;
  const settingsActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, settingsHref)
    : false;
  const intakeActive =
    startsWithPath(currentPath, `${base}/evidence-acquisition`) ||
    startsWithPath(currentPath, `${base}/sources`) ||
    startsWithPath(currentPath, `${base}/broker-connections`) ||
    startsWithPath(currentPath, `${base}/provider-connections`) ||
    startsWithPath(
      currentPath,
      `${base}/institutional-evidence-connectivity`,
    ) ||
    startsWithPath(currentPath, `${base}/gateway`) ||
    startsWithPath(currentPath, `${base}/desktop`) ||
    startsWithPath(currentPath, `${base}/documents`) ||
    startsWithPath(currentPath, `${base}/import-center`) ||
    startsWithPath(currentPath, `${base}/sync-jobs`) ||
    startsWithPath(currentPath, `${base}/sync-center`) ||
    startsWithPath(currentPath, `${base}/adapter-registry`) ||
    startsWithPath(currentPath, `${base}/diagnostics`);
  const registryActive =
    startsWithPath(currentPath, `${base}/evidence-explorer`) ||
    startsWithPath(currentPath, `${base}/trading-records`) ||
    startsWithPath(currentPath, `${base}/account-records`) ||
    startsWithPath(currentPath, `${base}/document-records`) ||
    startsWithPath(currentPath, `${base}/system-records`) ||
    startsWithPath(currentPath, `${base}/evidence-packages`) ||
    startsWithPath(currentPath, `${base}/audit-integrity`) ||
    startsWithPath(currentPath, `${base}/artifact-integrity-assurance`) ||
    // V1 compatibility surfaces
    startsWithPath(currentPath, `${base}/ledger`) ||
    startsWithPath(currentPath, `${base}/evidence-records`) ||
    startsWithPath(currentPath, `${base}/import-batches`) ||
    startsWithPath(currentPath, `${base}/audit-timeline`) ||
    startsWithPath(currentPath, `${base}/integrity-registry`);
  const claimOperationsActive =
    currentPath === `${base}/claim-operations` ||
    startsWithPath(
      currentPath,
      `${base}/claim-operations/`
    ) ||
    /*
    * V1 compatibility surfaces.
    * These remain visually under Claim Operations until
    * their replacement pages are fully migrated.
    */
    currentPath === "/schema" ||
    startsWithPath(currentPath, `${base}/claims`) ||
    startsWithPath(currentPath, `${base}/evidence`) ||
    startsWithPath(currentPath, `${base}/schema`) ||
    startsWithPath(
      currentPath,
      `${base}/claim-templates`
    );
  const ucsClaimActive =
    /^\/workspace\/\d+\/ucs\/\d+(?:\/|$)/.test(currentPath);
  const trustActive = startsWithPath(
    currentPath,
    `${base}/trust-intelligence`,
  );
  const investigationActive =
    startsWithPath(
        currentPath,
        `${base}/institutional-investigation-v2`,
    ) ||
    startsWithPath(
        currentPath,
        `${base}/investigation-overview`,
    ) ||
    startsWithPath(
        currentPath,
        `${base}/investigation-timeline`,
    ) ||
    startsWithPath(
        currentPath,
        `${base}/investigation-evidence`,
    ) ||
    startsWithPath(
        currentPath,
        `${base}/investigation-domains`,
    ) ||
    startsWithPath(
        currentPath,
        `${base}/investigation-findings`,
    ) ||
    startsWithPath(
        currentPath,
        `${base}/investigation-reports`,
    ) ||
    startsWithPath(
        currentPath,
        `${base}/investigations`,
    );
  const publicActive =
    startsWithPath(
      currentPath,
      `${base}/public-trust-layer`
    ) ||
    startsWithPath(
      currentPath,
      `${base}/public-records`
    ) ||
    startsWithPath(
      currentPath,
      `${base}/verification-routes`
    ) ||
    startsWithPath(
      currentPath,
      `${base}/trust-directory`
    ) ||
    startsWithPath(
      currentPath,
      `${base}/verification-network`
    ) ||
    startsWithPath(
      currentPath,
      `${base}/external-reviews`
    ) ||
    startsWithPath(
      currentPath,
      `${base}/evidence-graph`
    ) ||
    startsWithPath(
      currentPath,
      `${base}/public-profiles`
    ) ||
    startsWithPath(
      currentPath,
      "/verify"
    ) ||
    startsWithPath(
      currentPath,
      "/profile"
    );
  const feedbackCentreActive = resolvedWorkspaceId != null && startsWithPath(currentPath, `${base}/feedback`);
  const administrationActive =
    startsWithPath(currentPath, `${base}/administration`) ||
    startsWithPath(currentPath, `${base}/members`) ||
    startsWithPath(currentPath, `${base}/roles`) ||
    startsWithPath(currentPath, `${base}/billing`) ||
    startsWithPath(currentPath, `${base}/settings`);
  const activeDomain =
    marketEnvironmentActive
      ? "market"
      : dashboardActive
      ? "dashboard"
      : intakeActive
          ? "intake"
          : registryActive
              ? "registry"
              : claimOperationsActive || ucsClaimActive
                  ? "claims"
                  : trustActive
                      ? "trust"
                      : investigationActive
                          ? "investigation"
                          : publicActive
                              ? "public"
                              : feedbackCentreActive
                                   ? "feedback"
                                   : administrationActive
                                       ? "admin"
                                       : "dashboard";

  function pageEnabled(entitlementKey: string): boolean {
    if (entitlementsWorkspaceId !== resolvedWorkspaceId) return false;
    if (entitlementsState === "disabled") return true;
    if (entitlementsState !== "ready" || entitlements?.enabled !== true) return false;
    return entitlements.pages?.[entitlementKey] === true;
  }
  function domainEnabled(...entitlementKeys: string[]): boolean {
    if (entitlementsWorkspaceId !== resolvedWorkspaceId) return false;
    if (entitlementsState === "disabled") return true;
    if (entitlementsState !== "ready" || entitlements?.enabled !== true) return false;
    return entitlementKeys.some((key) => entitlements.pages?.[key] === true);
  }
  function navClass(active: boolean) {
    return active
      ? "group relative flex min-h-[66px] w-full items-center rounded-xl border border-slate-900 bg-slate-950 px-2.5 py-2 text-left text-white shadow-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
      : "group relative flex min-h-[66px] w-full items-center rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-left text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2";
  }
  function disabledNavClass() {
    return "group relative flex min-h-[66px] w-full cursor-not-allowed items-center rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-left text-slate-400";
  }
  function utilityNavClass(active: boolean) {
    return active
      ? "inline-flex min-w-max items-center rounded-full border border-slate-300 bg-slate-950 px-3 py-1.5 text-[11px] font-semibold text-white"
      : "inline-flex min-w-max items-center rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-950";
  }
  const domainMeta: Record<string, { code: string; descriptor: string }> = {
    Dashboard: { code: "OV", descriptor: "Dashboard & Insights" },
    "Evidence Acquisition": { code: "EA", descriptor: "External & Internal Data" },
    "Market Environment": { code: "ME", descriptor: "Macro & Market Conditions" },
    "Evidence Registry": { code: "ER", descriptor: "Canonical Records" },
    "Claim Operations": { code: "CO", descriptor: "Build, Verify & Govern" },
    "Trust Intelligence": { code: "TI", descriptor: "Institutional trust synthesis and observation" },
    "Investigation Centre": { code: "II", descriptor: "Material Findings & Decision Impact" },
    "Public Trust Layer": { code: "PT", descriptor: "External Verification & Institutional Reliance" },
    Administration: { code: "AD", descriptor: "Workspace & Settings" },
    "Feedback Centre": { code: "FC", descriptor: "Customer feedback and product communication" },
  };
  function domainCode(label: string) {
    return domainMeta[label]?.code ?? label.slice(0, 2).toUpperCase();
  }
  function domainDescriptor(label: string) {
    return domainMeta[label]?.descriptor ?? "Institutional system";
  }
  const workspaceOptions = Array.isArray(workspaces) ? workspaces : [];
  async function handleWorkspaceChange(nextWorkspaceId: number) {
    if (!Number.isSafeInteger(nextWorkspaceId) || nextWorkspaceId < 1 || workspaceSwitchingTo !== null) return;
    if (nextWorkspaceId === resolvedWorkspaceId) return;
    if (!workspaceOptions.some((item) => item.workspace_id === nextWorkspaceId)) return;
    setWorkspaceSwitchError(null);
    setWorkspaceSwitchingTo(nextWorkspaceId);
    try {
      // Resolve the destination from the selected workspace's effective
      // domain, capability and current page-entitlement decisions.
      const landingPath = await getWorkspaceLandingPath(nextWorkspaceId);
      setStoredActiveWorkspaceId(nextWorkspaceId);
      setStoredWorkspaceId(nextWorkspaceId);
      router.push(landingPath);
    } catch {
      setWorkspaceSwitchError("We could not confirm your access to that workspace, so no switch was made. You remain in your current workspace. Ask the workspace administrator to review your membership and access.");
    } finally {
      setWorkspaceSwitchingTo(null);
    }
  }
  const dashboardLinks: NavItem[] = resolvedWorkspaceId
    ? DASHBOARD_V2_ROUTES.map((route) => {
        const href = route.path ? `${dashboardHref}/${route.path}` : dashboardHref;
        return {
          href,
          label: route.label,
          active: route.path ? currentPath === href : currentPath === dashboardHref,
          feature: route.slug === "claims-verification-oversight" ? "feature.dashboard.analytics.advanced" : "feature.dashboard.analytics.core",
        };
      })
    : [];
  const acquisitionLinks =
    resolvedWorkspaceId && canSeeImport
        ? [
            {
                href: `${base}/evidence-acquisition`,
                label: "Overview",
                feature: "feature.evidence.acquisition.access",
                active: startsWithPath(
                    currentPath,
                    `${base}/evidence-acquisition`
                ),
            },
            {
                href: `${base}/institutional-evidence-connectivity`,
                label: "Institutional Connectivity",
                feature: "feature.evidence.acquisition.institutional_connectivity.access",
                active: startsWithPath(
                    currentPath,
                    `${base}/institutional-evidence-connectivity`,
                ),
            },
            {
                href: `${base}/sources`,
                label: "Sources",
                feature: "feature.evidence.acquisition.sources.read",
                active: startsWithPath(
                    currentPath,
                    `${base}/sources`
                ),
            },
            {
                href: `${base}/provider-connections`,
                label: "Provider Connections",
                feature: "feature.evidence.acquisition.provider_connections.access",
                active: startsWithPath(
                    currentPath,
                    `${base}/provider-connections`,
                ),
            },
            {
                href: `${base}/adapter-registry`,
                label: "Adapter Registry",
                feature: "feature.evidence.acquisition.adapter_registry.read",
                active: startsWithPath(
                    currentPath,
                    `${base}/adapter-registry`
                ),
            },
            {
                href: `${base}/diagnostics`,
                label: "Diagnostics",
                feature: "feature.evidence.acquisition.diagnostics.read",
                active: startsWithPath(
                    currentPath,
                    `${base}/diagnostics`
                ),
            },
        ]
        : [];
  const registryLinks = resolvedWorkspaceId
    ? [
        {
          href: `${base}/evidence-explorer`,
          label: "Evidence Explorer",
          active: startsWithPath(
            currentPath,
            `${base}/evidence-explorer`
          ),
          feature: "feature.evidence.registry.page.evidence_explorer.access",
        },
        {
          href: `${base}/trading-records`,
          label: "Trading Records",
          active: startsWithPath(
            currentPath,
            `${base}/trading-records`
          ),
          feature: "feature.evidence.registry.page.trading_records.access",
        },
        {
          href: `${base}/account-records`,
          label: "Account Records",
          active: startsWithPath(
            currentPath,
            `${base}/account-records`
          ),
          feature: "feature.evidence.registry.page.account_records.access",
        },
        {
          href: `${base}/document-records`,
          label: "Document Records",
          active: startsWithPath(
            currentPath,
            `${base}/document-records`
          ),
          feature: "feature.evidence.registry.page.document_records.access",
        },
        {
          href: `${base}/system-records`,
          label: "System Records",
          active: startsWithPath(
            currentPath,
            `${base}/system-records`
          ),
          feature: "feature.evidence.registry.page.system_records.access",
        },
        {
          href: `${base}/evidence-packages`,
          label: "Evidence Packages",
          active: startsWithPath(
            currentPath,
            `${base}/evidence-packages`
          ),
          feature: "feature.evidence.registry.page.evidence_package.access",
        },
        {
          href: `${base}/audit-integrity`,
          label: "Audit & Integrity",
          active: startsWithPath(
            currentPath,
            `${base}/audit-integrity`
          ),
          feature: "feature.evidence.registry.page.audit_integrity.access",
        },
        {
          href: `${base}/artifact-integrity-assurance`,
          label: "Institutional Assurance",
          active: startsWithPath(
            currentPath,
            `${base}/artifact-integrity-assurance`
          ),
          feature: "feature.evidence.registry.page.audit_integrity.access",
        },
      ]
    : [];
  const claimLinks = resolvedWorkspaceId
    ? [
        {
          href: claimOperationsHref,
          label: "Overview",
          active: currentPath === claimOperationsHref,
          feature: "feature.claim_operations.page.overview.access",
        },
        {
          href: claimBuilderHref,
          label: "Claim Builder",
          active: startsWithPath(
            currentPath,
            claimBuilderHref
          ),
          feature: "feature.claim_operations.page.claim_builder.access",
        },
        {
          href: claimLibraryHref,
          label: "Claim Library",
          active: startsWithPath(
            currentPath,
            claimLibraryHref
          ),
          feature: "feature.claim_operations.page.claim_library.access",
        },
        {
          href: claimEvidenceReviewHref,
          label: "Evidence Review",
          active: startsWithPath(
            currentPath,
            claimEvidenceReviewHref
          ),
          feature: "feature.claim_operations.page.evidence_review.access",
        },
        {
          href: claimSchemaRegistryHref,
          label: "Schema Registry",
          active: startsWithPath(
            currentPath,
            claimSchemaRegistryHref
          ),
          feature: "feature.claim_operations.page.schema_registry.access",
        },
        {
          href: claimTemplatesHref,
          label: "Templates",
          active: startsWithPath(
            currentPath,
            claimTemplatesHref
          ),
          feature: "feature.claim_operations.page.templates.access",
        },
      ]
    : [];
  const trustLinks: NavItem[] = resolvedWorkspaceId
    ? TRUST_INTELLIGENCE_ROUTES.map((route) => {
        const href =
          route.slug === "overview"
            ? trustIntelligenceCurrentHref
            : `${trustIntelligenceCurrentHref}/${route.path}`;
        const active =
          route.slug === "overview"
            ? currentPath === trustIntelligenceCurrentHref
            : startsWithPath(currentPath, href);
        return {
          href,
          label: route.label,
          active,
          feature: route.slug === "overview" ? "feature.trust_intelligence.page.overview.access" :
            route.slug === "cross-pillar-state" ? "feature.trust_intelligence.page.cross_pillar_state.access" :
            route.slug === "institutional-state" ? "feature.trust_intelligence.page.institutional_trust_state.access" :
            route.slug === "composition-drivers" ? "feature.trust_intelligence.page.composition_readiness.access" :
            route.slug === "coverage-confidence-readiness" ? "feature.trust_intelligence.advanced" :
            route.slug === "stability-trend" ? "feature.trust_intelligence.page.stability_trend.access" :
            route.slug === "material-change" ? "feature.trust_intelligence.page.material_change.access" :
            route.slug === "revalidation" ? "feature.trust_intelligence.page.revalidation.access" :
            "feature.trust_intelligence.page.decision_context.access",
        };
      })
    : [];
  const visibleTrustLinks = trustLinks;
  const investigationLinks = resolvedWorkspaceId
    ? [
        {
          href: `${base}/institutional-investigation-v2`,
          label: "Case portfolio",
          active: currentPath === `${base}/institutional-investigation-v2`,
          feature: "feature.iis.page.case_portfolio.access",
        },
        {
          href: `${base}/institutional-investigation-v2/intake`,
          label: "Intake & Triage",
          active: startsWithPath(currentPath, `${base}/institutional-investigation-v2/intake`),
          feature: "feature.iis.page.activity_scope.access",
        },
      ]
    : [];
  const caseWorkspaceLinks: NavItem[] = caseWorkspaceBaseHref
    ? IIS_CASE_WORKSPACE_ROUTES.map((route) => {
        const href = route.slug === "overview"
          ? caseWorkspaceBaseHref
          : `${caseWorkspaceBaseHref}/${route.slug}`;
        const routeEntitlement: Record<string, string> = {
          overview: "feature.iis.page.overview.access",
          "scope-plan": "feature.iis.page.activity_scope.access",
          "governance-access": "feature.iis.page.governance_access.access",
          "evidence-coordination": "feature.iis.page.evidence_coordination.access",
          "temporal-reconstruction": "feature.iis.page.temporal_reconstruction.access",
          "investigative-analysis": "feature.iis.page.investigative_analysis.access",
          "findings-conclusions": "feature.iis.page.findings_conclusion.access",
          "recommendations-actions": "feature.iis.page.recommendation.access",
          "reporting-closure": "feature.iis.access",
        };
        return {
          href,
          label: route.label,
          active: currentPath === href || (route.slug !== "overview" && startsWithPath(currentPath, href)),
          feature: routeEntitlement[route.slug] ?? "feature.iis.access",
        };
      })
    : [];
  const publicLinks: NavItem[] = resolvedWorkspaceId
    ? PUBLIC_TRUST_V2_ROUTES.map((route) => {
        const href = route.path
          ? `${publicClaimsHref}/${route.path}`
          : publicClaimsHref;
        const publicTrustEntitlement: Record<string, string> = {
          overview: "feature.public_trust.page.fund_institution_strategy_profile.access",
          "fund-institution-strategy-profile": "feature.public_trust.page.fund_institution_strategy_profile.access",
          "public-claims-verification-records": "feature.public_trust.page.public_claims_verification_records.access",
          "evidence-transparency-provenance": "feature.public_trust.page.evidence_transparency_provenance.access",
          "trust-intelligence-disclosure": "feature.public_trust.page.trust_intelligence_disclosure.access",
          "institutional-reports-certificates-evidence-packages": "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access",
          "publication-sharing-disclosure-governance": "feature.public_trust.page.publication_sharing_disclosure_governance.access",
        };
        return {
          href,
          label: route.label,
          active: route.path ? currentPath === href : currentPath === publicClaimsHref,
          feature: publicTrustEntitlement[route.slug],
        };
      })
    : [];
  const adminLinks = resolvedWorkspaceId
    ? [
        {
          href: administrationHref,
          label: "IEAN",
          active: ieanActive,
          feature: "feature.administration.iean.access",
        },
        {
          href: membersHref,
          label: "Members",
          active: membersActive,
          feature: "feature.administration.page.members.access",
        },
        {
          href: `${base}/roles`,
          label: "Roles & Permissions",
          active: startsWithPath(currentPath, `${base}/roles`),
          feature: "feature.administration.page.roles_permissions.access",
        },
        {
          href: `${base}/billing`,
          label: "Billing",
          active: startsWithPath(currentPath, `${base}/billing`),
          feature: "feature.administration.page.billings.access",
        },
        {
          href: settingsHref,
          label: "Settings",
          active: settingsActive,
          feature: "feature.administration.page.settings.access",
        },
      ]
    : [];
  // Billing is the default Administration landing page. IEAN, Members,
  // Roles and Settings remain secondary modules in the same domain.
  const administrationLandingHref = pageEnabled("feature.administration.page.billings.access")
    ? `${base}/billing`
    : pageEnabled("feature.administration.iean.access")
      ? administrationHref
      : pageEnabled("feature.administration.page.settings.access")
        ? settingsHref
        : administrationHref;
  const feedbackLinks: NavItem[] = resolvedWorkspaceId
    ? [
        { href: `${base}/feedback`, label: "Overview", active: currentPath === `${base}/feedback` },
        { href: `${base}/feedback/mine`, label: "My Feedback", active: startsWithPath(currentPath, `${base}/feedback/mine`) || (startsWithPath(currentPath, `${base}/feedback/`) && !startsWithPath(currentPath, `${base}/feedback/new`)) },
        { href: `${base}/feedback/new`, label: "Submit feedback", active: startsWithPath(currentPath, `${base}/feedback/new`) },
      ]
    : [];
  const marketEnvironmentLinks: NavItem[] = resolvedWorkspaceId
    ? [
        { href: `${base}/market-environment`, label: "Overview", active: currentPath === `${base}/market-environment`, feature: "feature.market_environment.page.overview.access" },
        { href: `${base}/market-environment/sources`, label: "Sources", active: startsWithPath(currentPath, `${base}/market-environment/sources`), feature: "feature.market_environment.page.sources.access" },
        { href: `${base}/market-environment/connectors`, label: "Connectors", active: startsWithPath(currentPath, `${base}/market-environment/connectors`), feature: "feature.market_environment.page.connectors.access" },
        { href: `${base}/market-environment/datasets`, label: "Datasets", active: startsWithPath(currentPath, `${base}/market-environment/datasets`), feature: "feature.market_environment.page.datasets.access" },
        { href: `${base}/market-environment/series`, label: "Series", active: startsWithPath(currentPath, `${base}/market-environment/series`), feature: "feature.market_environment.page.series.access" },
        { href: `${base}/market-environment/observations`, label: "Observations", active: startsWithPath(currentPath, `${base}/market-environment/observations`), feature: "feature.market_environment.page.observation.access" },
        { href: `${base}/market-environment/releases`, label: "Releases", active: startsWithPath(currentPath, `${base}/market-environment/releases`), feature: "feature.market_environment.page.releases.access" },
        { href: `${base}/market-environment/analytics`, label: "Analytics", active: startsWithPath(currentPath, `${base}/market-environment/analytics`), feature: "feature.market_environment.page.analytics.access" },
        { href: `${base}/market-environment/states`, label: "Dimension States", active: startsWithPath(currentPath, `${base}/market-environment/states`), feature: "feature.market_environment.page.dimension_states.access" },
        { href: `${base}/market-environment/acquisition`, label: "Acquisition", active: startsWithPath(currentPath, `${base}/market-environment/acquisition`), feature: "feature.market_environment.page.acquisition.access" },
        { href: `${base}/market-environment/claim-context`, label: "Claim Context", active: startsWithPath(currentPath, `${base}/market-environment/claim-context`), feature: "feature.market_environment.page.claim_context.access" },
        { href: `${base}/market-environment/audit`, label: "Audit Events", active: startsWithPath(currentPath, `${base}/market-environment/audit`), feature: "feature.market_environment.page.audit_events.access" },
      ]
    : [];
  const contextualLinks: NavItem[] =
    activeDomain === "feedback"
        ? feedbackLinks
        : activeDomain === "market"
        ? marketEnvironmentLinks
        : activeDomain === "dashboard"
        ? dashboardLinks
        : activeDomain === "intake"
            ? acquisitionLinks
            : activeDomain === "registry"
                ? registryLinks
                : activeDomain === "claims"
                    ? claimLinks
                    : activeDomain === "trust"
                        ? visibleTrustLinks
                        : activeDomain === "investigation"
                            ? investigationLinks
                            : activeDomain === "public"
                                ? publicLinks
                                : adminLinks;
  // One shared visual standard governs module tabs across every institutional domain.
  const moduleItemBaseClass =
    "flex items-center justify-center rounded-lg px-3 py-1.5 text-center text-[11px] leading-tight transition";
  const moduleItemClass =
    `${moduleItemBaseClass} min-h-9 min-w-[108px] max-w-[220px] flex-[1_1_108px] whitespace-normal break-words`;
  // Market Environment: single row, equal-width tabs, with the same tall framed
  // selected tab that Trust Intelligence gets from its 3-line label.
  const marketModuleItemClass =
    `${moduleItemBaseClass} min-h-[56px] min-w-0 flex-1 basis-0 whitespace-normal break-words`;
  const currentModuleItemClass =
    activeDomain === "market" ? marketModuleItemClass : moduleItemClass;
  const activeModuleItemClass =
    activeDomain === "market"
      ? "bg-white font-semibold text-slate-950 shadow-sm ring-1 ring-slate-300"
      : "bg-white font-semibold text-slate-950 shadow-sm ring-1 ring-slate-200";
  const currentModuleNavClass =
    activeDomain === "market"
      ? "flex min-w-0 flex-1 flex-nowrap items-stretch gap-1 overflow-x-auto p-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      : "flex min-w-0 flex-1 flex-wrap items-stretch gap-1";
  function renderTopButton(
    pages: string[],
    href: string,
    label: string,
    active: boolean,
    alwaysVisible = false,
  ) {
    const enabled = alwaysVisible || domainEnabled(...pages);
    const code = domainCode(label);
    const descriptor = domainDescriptor(label);
    const labelSizingClass = label === "Administration" ? "whitespace-nowrap" : "";
    const renderedLabel =
      label === "Evidence Acquisition" ? <>Evidence<br />Acquisition</> :
      label === "Evidence Registry" ? <>Evidence<br />Registry</> :
      label === "Claim Operations" ? <>Claim<br />Operations</> :
      label === "Market Environment" ? <>Market<br /><span className="whitespace-nowrap">Environment</span></> :
      label === "Trust Intelligence" ? <>Trust<br />Intelligence</> :
      label === "Investigation Centre" ? <>Investigation<br />Center</> :
      label === "Public Trust Layer" ? <>Public Trust<br />Layer</> :
      label === "Feedback Centre" ? <>Feedback<br />Centre</> :
      label === "Administration" ? (
        <span
          className="inline-block w-[114%] origin-left whitespace-nowrap"
          style={{ transform: "scaleX(0.88)" }}
        >
          {label}
        </span>
      ) : label;
    if (enabled) {
      return (
        <Link
          key={`system-${label}`}
          href={href}
          className={navClass(active)}
          aria-current={active ? "page" : undefined}
          title={descriptor}
          aria-label={`${label}. ${descriptor}`}
        >
          <div className="flex min-w-0 w-full items-center gap-1.5">
            <span
              className={
                active
                  ? "grid h-6 w-6 shrink-0 place-items-center rounded-lg border border-white/15 bg-white/10 text-[9px] font-bold tracking-[0.08em] text-white"
                  : "grid h-6 w-6 shrink-0 place-items-center rounded-lg border border-slate-200 bg-slate-50 text-[9px] font-bold tracking-[0.08em] text-slate-600"
              }
            >
              {code}
            </span>
            <span className="min-w-0 flex-1">
              <span className={`block max-w-full font-sans text-[10px] font-bold uppercase leading-[1.1] tracking-[0.015em] ${labelSizingClass} ${active ? "text-white" : "text-slate-900"}`}>
                {renderedLabel}
              </span>
            </span>
            {active ? (
              <span className="absolute right-2.5 top-2.5 h-1.5 w-1.5 rounded-full bg-blue-400" aria-hidden="true" />
            ) : null}
          </div>
        </Link>
      );
    }
    return (
      <button
        key={`system-locked-${label}`}
        type="button"
        onClick={() => setUpgradeFeature(label)}
        className={disabledNavClass()}
        aria-label={`${label} requires access`}
        title={`${descriptor} â€” access required`}
      >
        <div className="flex min-w-0 w-full items-center gap-1.5">
          <span className="grid h-6 w-6 shrink-0 place-items-center rounded-lg border border-slate-200 bg-white text-[9px] font-bold tracking-[0.08em] text-slate-400">
            {code}
          </span>
          <span className="min-w-0 flex-1">
            <span className={`block max-w-full font-sans text-[10px] font-bold uppercase leading-[1.1] tracking-[0.015em] ${labelSizingClass} text-slate-500`}>
              {renderedLabel}
            </span>
          </span>
          <Lock className="absolute right-2.5 top-2.5 h-3 w-3 text-slate-400" />
        </div>
      </button>
    );
  }
  return (
    <>
      <header data-ttl-iis-navbar="true" data-iis-case-shell-aware="true" className="border-b border-slate-200 bg-white">
        <div className="mx-auto w-full max-w-[1500px] px-4 py-4 sm:px-6 lg:px-8">
          <div className="grid gap-4 xl:grid-cols-[minmax(320px,1.15fr)_minmax(360px,auto)_minmax(340px,auto)] xl:items-center">
            {/* Brand and utility navigation */}
            <div className="flex min-w-0 items-center gap-3">
              <Link
                href={homeHref}
                className="flex min-w-0 items-center gap-3"
                aria-label="Trading Truth Layer home"
              >
                <span className="grid h-11 w-[74px] shrink-0 place-items-center">
                  <Image
                    src="/ttl-brand-mark.png"
                    alt="TTL"
                    width={74}
                    height={42}
                    className="h-auto w-[74px] object-contain"
                    priority
                  />
                </span>
                <span className="min-w-0">
                  <span className="block truncate text-[15px] font-bold tracking-tight text-slate-950">
                    Trading Truth Layer
                  </span>
                  <span className="mt-0.5 block truncate text-[9px] font-semibold uppercase tracking-[0.22em] text-slate-500">
                    Institutional Trading Trust Infrastructure
                  </span>
                </span>
              </Link>
            </div>
            {/* Workspace context — role is displayed independently in the operator block */}
            <div className="flex min-w-0 flex-wrap items-center gap-2 lg:justify-center">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">
                Workspace
              </div>
              <label className="relative min-w-0">
                <span className="sr-only">Select active workspace context</span>
                <select
                  aria-label="Select active workspace context"
                  value={resolvedWorkspaceId ?? ""}
                  onChange={(event) => void handleWorkspaceChange(Number(event.target.value))}
                  disabled={!workspaceOptions.length || workspaceSwitchingTo !== null}
                  className="min-w-[190px] max-w-[250px] appearance-none rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 pr-9 text-[13px] font-semibold text-slate-800 shadow-sm outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {workspaceOptions.length ? (
                    <>
                      {resolvedWorkspaceId === null ? <option value="" disabled>Select workspace</option> : null}
                      {workspaceOptions.map((workspace) => (
                        <option key={workspace.workspace_id} value={workspace.workspace_id}>
                          {workspace.workspace_name || `Workspace #${workspace.workspace_id}`} | {formatWorkspaceRelationship(workspace.workspace_role)}
                        </option>
                      ))}
                    </>
                  ) : (
                    <option value="">Workspace unavailable</option>
                  )}
                </select>
                <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-[10px] text-slate-500">
                  ▾
                </span>
              </label>
              <div className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
                <span className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                  Context
                </span>
                <span className="text-[12px] font-semibold text-slate-800">
                  {resolvedWorkspaceId ? `Workspace #${resolvedWorkspaceId}` : "Workspace"}
                </span>
              </div>
            </div>
            {/* Operator identity */}
            <div className="flex flex-wrap items-center justify-start gap-3 xl:justify-end">
              {resolvedWorkspaceId ? (
                <Link
                  href={`${base}/notifications`}
                  aria-current={startsWithPath(currentPath, `${base}/notifications`) ? "page" : undefined}
                  className={[
                    "inline-flex min-h-[44px] shrink-0 items-center gap-2 rounded-xl border px-3 py-2.5 text-[11px] font-semibold transition",
                    startsWithPath(currentPath, `${base}/notifications`)
                      ? "border-slate-900 bg-slate-950 text-white"
                      : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50",
                  ].join(" ")}
                  aria-label={unreadCount > 0 ? `Open personal Notification Center, ${unreadCount} unread` : "Open personal Notification Center"}
                >
                  <span className="relative inline-flex">
                    <Bell size={15} aria-hidden="true" />
                    {unreadCount > 0 ? (
                      <span
                        aria-live="polite"
                        aria-atomic="true"
                        className="absolute -right-3 -top-2 inline-flex h-[17px] min-w-[17px] items-center justify-center rounded-full border border-white bg-rose-600 px-1 text-[9px] font-bold leading-none text-white shadow-sm"
                      >
                        {unreadCount > 99 ? "99+" : unreadCount}
                      </span>
                    ) : null}
                  </span>
                  <span>Notifications</span>
                </Link>
              ) : null}
              <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 shadow-sm">
                <div className="flex items-center gap-2">
                  <div className="truncate text-[13px] font-semibold text-slate-950">
                    {user?.name || "User"}
                  </div>
                  {!loading && workspaceRole ? (
                    <span
                      title="Workspace relationship only. Workspace permissions are checked separately; IIS independently enforces case-specific assignments."
                      className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500"
                    >
                      {formatWorkspaceRelationship(workspaceRole)}
                    </span>
                  ) : null}
                </div>
                <div className="mt-1 flex items-center gap-2 text-[10px] text-slate-500">
                  <span className="max-w-[180px] truncate">{user?.email || "—"}</span>
                  <span
                    className={
                      user?.email_verified
                        ? "inline-flex items-center gap-1 font-semibold uppercase tracking-[0.1em] text-emerald-700"
                        : "inline-flex items-center gap-1 font-semibold uppercase tracking-[0.1em] text-amber-700"
                    }
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        user?.email_verified ? "bg-emerald-500" : "bg-amber-500"
                      }`}
                    />
                    {user?.email_verified ? "Verified" : "Unverified"}
                  </span>
                </div>
              </div>
              <LogoutButton
                label="Logout"
                className="shrink-0 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-[13px] font-semibold text-slate-900 transition hover:border-slate-400 hover:bg-slate-50"
              />
            </div>
          </div>
          {workspaceSwitchError ? (
            <div role="alert" aria-live="assertive" className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-950 shadow-sm">
              <div className="font-semibold">Workspace switch not completed</div>
              <p className="mt-1">{workspaceSwitchError}</p>
            </div>
          ) : workspaceSwitchingTo !== null ? (
            <div role="status" aria-live="polite" aria-atomic="true" className="mt-3 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-xs leading-5 text-blue-950 shadow-sm">
              <div className="font-semibold">Checking workspace access</div>
              <p className="mt-1">We are confirming that your account can open the selected workspace before switching. This check does not change your workspace relationship or grant new permissions.</p>
            </div>
          ) : null}
          {/* Personal account controls are user-scoped, not workspace-scoped. */}
          {user ? (
            <div className="mt-3">
              <div className="mb-2 px-1 text-[9px] font-bold uppercase tracking-[0.2em] text-slate-400">
                Account Security
              </div>
              <nav
                aria-label="Account security"
                className="grid grid-cols-2 gap-2"
              >
                <Link
                  href="/security/sessions"
                  aria-current={startsWithPath(currentPath, "/security/sessions") ? "page" : undefined}
                  className={[
                    "flex min-h-[54px] min-w-0 items-center gap-2 rounded-xl border px-3 py-2.5 text-left text-[11px] font-semibold leading-tight transition",
                    startsWithPath(currentPath, "/security/sessions")
                      ? "border-slate-900 bg-slate-950 text-white shadow-sm"
                      : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-950",
                  ].join(" ")}
                >
                  <MonitorSmartphone className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span className="min-w-0">Sessions &amp; Devices</span>
                </Link>
                <Link
                  href="/security/passkeys"
                  aria-current={startsWithPath(currentPath, "/security/passkeys") ? "page" : undefined}
                  className={[
                    "flex min-h-[54px] min-w-0 items-center gap-2 rounded-xl border px-3 py-2.5 text-left text-[11px] font-semibold leading-tight transition",
                    startsWithPath(currentPath, "/security/passkeys")
                      ? "border-slate-900 bg-slate-950 text-white shadow-sm"
                      : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-950",
                  ].join(" ")}
                >
                  <Fingerprint className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span className="min-w-0">Passkeys</span>
                </Link>
              </nav>
            </div>
          ) : null}
          {!isIISCaseWorkspaceRoute ? (
            <>
          {/* Current system context — intentionally non-sticky */}
          <div className="mt-4 border-t border-slate-200 pt-4">
            <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
              <div className="flex min-w-0 items-center gap-3">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-slate-200 bg-slate-50 text-[10px] font-bold tracking-[0.12em] text-slate-500">
                  {domainCode(
                    activeDomain === "market"
                      ? "Market Environment"
                      : activeDomain === "dashboard"
                      ? "Dashboard"
                      : activeDomain === "intake"
                        ? "Evidence Acquisition"
                        : activeDomain === "registry"
                          ? "Evidence Registry"
                          : activeDomain === "claims"
                            ? "Claim Operations"
                            : activeDomain === "trust"
                              ? "Trust Intelligence"
                              : activeDomain === "investigation"
                                ? "Investigation Centre"
                                : activeDomain === "public"
                                  ? "Public Trust Layer"
                                  : "Administration",
                  )}
                </span>
                <div className="min-w-0">
                  <div className="truncate text-[9px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                    {publicTrustActive ? "Public Trust Surface" : "Internal Control Plane"}
                  </div>
                  <div className="truncate text-[14px] font-semibold text-slate-950">
                    {activeDomain === "market"
                      ? "Macroeconomic, monetary, rates and market-condition evidence"
                      : activeDomain === "dashboard"
                      ? "Workspace overview and operating state"
                      : activeDomain === "intake"
                        ? "Evidence Acquisition"
                        : activeDomain === "registry"
                          ? "Canonical evidence inventory and integrity"
                          : activeDomain === "claims"
                            ? "Define, materialize, verify and govern claims"
                            : activeDomain === "trust"
                              ? "Canonical institutional trust state, change and reliance context"
                              : activeDomain === "investigation"
                                ? "Institutional investigation and findings"
                                : activeDomain === "public"
                                  ? "External verification and public trust"
                                  : "Workspace governance and administration"}
                  </div>
                </div>
              </div>
              <nav
                aria-label="TTL public and reference navigation"
                className="hidden min-w-0 items-center gap-1.5 lg:flex"
              >
                <Link href={homeHref} className={utilityNavClass(homeActive)}>
                  Home
                </Link>
                <Link href={howItWorksHref} className={utilityNavClass(howItWorksActive)}>
                  How It Works
                </Link>
                <Link href={guidebooksHref} className={utilityNavClass(guidebooksActive)}>
                  Guidebooks
                </Link>
                {user?.email_verified === true ? (
                  <Link
                    href="/internal/feedback-operations"
                    aria-current={startsWithPath(currentPath, "/internal/feedback-operations") ? "page" : undefined}
                    className={utilityNavClass(startsWithPath(currentPath, "/internal/feedback-operations"))}
                  >
                    TTL Staff Workspace
                  </Link>
                ) : null}
                {resolvedWorkspaceId ? (
                  <Link
                    href={base + "/feedback"}
                    aria-current={feedbackCentreActive ? "page" : undefined}
                    className={utilityNavClass(feedbackCentreActive)}
                  >
                    Feedback Centre
                  </Link>
                ) : null}
                {resolvedWorkspaceId === 1 && platformOwnerNavAuthorized ? (
                  <Link
                    href="/internal/owner"
                    aria-current={startsWithPath(currentPath, "/internal/owner") ? "page" : undefined}
                    className={utilityNavClass(startsWithPath(currentPath, "/internal/owner"))}
                  >
                    Platform Control Centre
                  </Link>
                ) : null}
              </nav>
              <div className="hidden items-center gap-2 sm:flex">
                <span className="inline-flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-700">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  {publicTrustActive ? "Public Surface" : "Internal Control Plane"}
                </span>
                <span className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">
                  {resolvedWorkspaceId ? `WS #${resolvedWorkspaceId}` : "Workspace"}
                </span>
              </div>
            </div>
          </div>
            </>
          ) : null}
          {/* Primary institutional domain navigation */}
          <div className="mt-3 border-y border-slate-200 py-3">
            <div className="mb-2 flex items-center justify-between px-1">
              <span className="text-[9px] font-bold uppercase tracking-[0.2em] text-slate-400">
                Institutional domains
              </span>
              <span className="hidden text-[9px] font-medium tracking-[0.08em] text-slate-400 sm:block">
                Workspace navigation
              </span>
            </div>
            <nav
              aria-label="Primary institutional domains"
              className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9 2xl:grid-cols-10"
            >
              {[
                [["feature.dashboard.access"], dashboardHref, "Dashboard", activeDomain === "dashboard"],
                [
                  [
                    "feature.evidence.acquisition.access",
                    "feature.evidence.acquisition.sources.read",
                    "feature.evidence.acquisition.provider_connections.access",
                    "feature.evidence.acquisition.institutional_connectivity.access",
                    "feature.evidence.acquisition.adapter_registry.read",
                    "feature.evidence.acquisition.diagnostics.read",
                  ],
                  importHref,
                  "Evidence Acquisition",
                  activeDomain === "intake",
                ],
                [
                  [
                    "feature.evidence.registry.core",
                    "feature.evidence.registry.page.evidence_explorer.access",
                    "feature.evidence.registry.page.trading_records.access",
                    "feature.evidence.registry.page.account_records.access",
                    "feature.evidence.registry.page.document_records.access",
                    "feature.evidence.registry.page.system_records.access",
                    "feature.evidence.registry.page.evidence_package.access",
                    "feature.evidence.registry.page.audit_integrity.access",
                  ],
                  evidenceExplorerHref,
                  "Evidence Registry",
                  activeDomain === "registry",
                ],
                [
                  ["feature.claim_operations.access", "feature.claim_operations.page.overview.access", "feature.claim_operations.page.claim_builder.access", "feature.claim_operations.page.claim_library.access", "feature.claim_operations.page.evidence_review.access", "feature.claim_operations.page.schema_registry.access", "feature.claim_operations.page.templates.access"],
                  claimOperationsHref,
                  "Claim Operations",
                  activeDomain === "claims",
                ],                [
                  ["feature.market_environment.access", "feature.market_environment.page.overview.access", "feature.market_environment.page.sources.access", "feature.market_environment.page.connectors.access", "feature.market_environment.page.datasets.access", "feature.market_environment.page.series.access", "feature.market_environment.page.observation.access", "feature.market_environment.page.releases.access", "feature.market_environment.page.analytics.access", "feature.market_environment.page.dimension_states.access", "feature.market_environment.page.acquisition.access", "feature.market_environment.page.claim_context.access", "feature.market_environment.page.audit_events.access"],
                  `${base}/market-environment`,
                  "Market Environment",
                  activeDomain === "market",
                ],
                [
                  ["feature.trust_intelligence.page.overview.access", "feature.trust_intelligence.page.cross_pillar_state.access", "feature.trust_intelligence.page.institutional_trust_state.access", "feature.trust_intelligence.page.composition_readiness.access", "feature.trust_intelligence.advanced", "feature.trust_intelligence.page.stability_trend.access", "feature.trust_intelligence.page.material_change.access", "feature.trust_intelligence.page.revalidation.access", "feature.trust_intelligence.page.decision_context.access"],
                  trustIntelligenceCurrentHref,
                  "Trust Intelligence",
                  activeDomain === "trust",
                ],
                [
                  ["feature.iis.access", "feature.iis.page.case_portfolio.access", "feature.iis.page.overview.access", "feature.iis.page.activity_scope.access", "feature.iis.page.governance_access.access", "feature.iis.page.evidence_coordination.access", "feature.iis.page.temporal_reconstruction.access", "feature.iis.page.investigative_analysis.access", "feature.iis.page.findings_conclusion.access", "feature.iis.page.recommendation.access"],
                  `${base}/institutional-investigation-v2`,
                  "Investigation Centre",
                  activeDomain === "investigation",
                ],
                [
                  ["feature.public_trust.page.fund_institution_strategy_profile.access", "feature.public_trust.page.public_claims_verification_records.access", "feature.public_trust.page.evidence_transparency_provenance.access", "feature.public_trust.page.trust_intelligence_disclosure.access", "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access", "feature.public_trust.page.publication_sharing_disclosure_governance.access"],
                  publicClaimsHref,
                  "Public Trust Layer",
                  activeDomain === "public",
                ],

                [
                  [
                    "feature.administration.page.members.access",
                    "feature.administration.page.roles_permissions.access",
                    "feature.administration.page.billings.access",
                    "feature.administration.page.settings.access",
                    "feature.administration.iean.access",
                  ],
                  administrationLandingHref,
                  "Administration",
                  activeDomain === "admin",
                ],
              ].map(([pages, href, label, active, alwaysVisible]) =>
                renderTopButton(
                  pages as string[],
                  href as string,
                  label as string,
                  Boolean(active),
                  Boolean(alwaysVisible),
                ),
              )}

            </nav>
          </div>
          {/* Secondary module navigation: one authoritative subdomain navigation row. */}
          <div className="border-b border-slate-200 bg-slate-50/60 px-1 py-2">
            <div className="flex min-w-0 flex-col gap-2 lg:flex-row lg:items-center">
              <div className="flex shrink-0 items-center gap-2 pl-1">
                <span className="text-[9px] font-bold uppercase tracking-[0.2em] text-slate-400">
                  Current Module
                </span>
                <span className="hidden h-4 w-px bg-slate-200 lg:block" />
              </div>
              <nav
                aria-label="Current system modules"
                className={currentModuleNavClass}
              >
                {contextualLinks.map((item, index) => {
                  const enabled = !item.feature || pageEnabled(item.feature);
                  if (enabled) {
                    return (
                      <Link
                        key={`${item.href}-${index}`}
                        href={item.href}
                        aria-current={item.active ? "page" : undefined}
                        title={item.label}
                        className={
                          item.active
                            ? `${currentModuleItemClass} ${activeModuleItemClass}`
                            : `${currentModuleItemClass} font-medium text-slate-500 hover:bg-white hover:text-slate-950`
                        }
                      >
                        {item.label}
                      </Link>
                    );
                  }
                  return (
                    <button
                      key={`${item.label}-${index}`}
                      type="button"
                      onClick={() => setUpgradeFeature(item.label)}
                      title={`${item.label} requires access`}
                      className={`${currentModuleItemClass} border border-slate-200 bg-white font-medium text-slate-400`}
                    >
                      <span className="inline-flex min-w-0 items-center justify-center gap-1.5 text-center">
                        <Lock className="h-3 w-3 shrink-0" />
                        {item.label}
                      </span>
                    </button>
                  );
                })}
              </nav>
            </div>
          </div>
          {caseWorkspaceLinks.length > 0 && (
            <div data-iis-case-navigation="compact" className="border-b border-slate-200 bg-white px-2 py-1">
              <div className="flex min-w-0 items-center gap-2">
                <div className="flex shrink-0 items-center gap-2 pl-1">
                  <span className="text-[9px] font-bold uppercase tracking-[0.2em] text-slate-400">
                    Case Workspace
                  </span>
                  <span className="hidden h-4 w-px bg-slate-200 lg:block" />
                </div>
                <nav
                  aria-label="IIS case workspace views"
                  className="flex min-w-0 flex-1 flex-nowrap items-stretch gap-1 overflow-x-auto p-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
                >
                  {caseWorkspaceLinks.map((item, index) => {
                    const enabled = !item.feature || pageEnabled(item.feature);
                    const itemClass = "inline-flex min-h-9 min-w-max shrink-0 items-center justify-center rounded-lg border px-3 py-1.5 text-center text-[11px] leading-tight whitespace-nowrap transition";
                    if (enabled) {
                      return (
                        <Link
                          key={`${item.href}-${index}`}
                          href={item.href}
                          aria-current={item.active ? "page" : undefined}
                          title={item.label}
                          className={item.active
                            ? `${itemClass} border-slate-900 bg-slate-950 font-semibold text-white shadow-sm`
                            : `${itemClass} border-slate-200 bg-white font-medium text-slate-600 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-950`}
                        >
                          {item.label}
                        </Link>
                      );
                    }
                    return (
                      <button
                        key={`${item.label}-${index}`}
                        type="button"
                        onClick={() => setUpgradeFeature(item.label)}
                        title={`${item.label} requires access`}
                        className={`${itemClass} border-slate-200 bg-slate-50 font-medium text-slate-400`}
                      >
                        <span className="inline-flex items-center gap-1.5">
                          <Lock className="h-3 w-3 shrink-0" />
                          {item.label}
                        </span>
                      </button>
                    );
                  })}
                </nav>
              </div>
            </div>
          )}
        </div>
      </header>
      <UpgradeRequired
        open={Boolean(upgradeFeature)}
        feature={upgradeFeature || "Feature"}
        onClose={() => setUpgradeFeature(null)}
      />
    </>
  );
}
