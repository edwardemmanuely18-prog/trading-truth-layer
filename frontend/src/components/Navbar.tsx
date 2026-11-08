"use client";
import Image from "next/image";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { getWorkspaceEntitlements } from "../lib/api";
import type { WorkspaceEntitlements } from "../lib/entitlements";
import { useAuth } from "./AuthProvider";
import { Lock } from "lucide-react";
import UpgradeRequired from "./UpgradeRequired";
type Props = {
  workspaceId?: number;
};
type EntitlementAccessMap = Record<string, boolean | undefined>;
type NavbarEntitlements = {
  navigation_items?: EntitlementAccessMap;
  navigation_domains?: EntitlementAccessMap;
  pages?: EntitlementAccessMap;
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
    | "decision-context";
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
export default function Navbar({ workspaceId }: Props) {
  const pathname = usePathname();
  const { user, logout, getWorkspaceRole, loading, workspaces } = useAuth();
  const [
    entitlements,
    setEntitlements,
  ] = useState<NavbarEntitlements | null>(null);
  const [
    upgradeFeature,
      setUpgradeFeature,
  ] = useState<string | null>(null);
  const resolvedWorkspaceId = useMemo(() => {
    if (typeof workspaceId === "number" && !Number.isNaN(workspaceId)) {
      return workspaceId;
    }
    if (Array.isArray(workspaces) && workspaces.length > 0) {
      return workspaces[0].workspace_id;
    }
    return null;
  }, [workspaceId, workspaces]);
  useEffect(() => {
      if (!resolvedWorkspaceId) {
          return;
      }
      let mounted = true;
      async function loadEntitlements() {
          try {
              if (resolvedWorkspaceId == null) {
                  return;
              }
              const result =
                  await getWorkspaceEntitlements(
                      resolvedWorkspaceId,
                  );
              if (mounted) {
                  setEntitlements(
                      result,
                  );
              }
          } catch {
              // Leave navigation visible if
              // entitlements cannot be loaded.
          }
      }
      void loadEntitlements();
      return () => {
          mounted = false;
      };
  }, [
      resolvedWorkspaceId,
  ]);
  // Resolve the workspace route before building Trust Intelligence hrefs.
  const base = resolvedWorkspaceId
    ? `/workspace/${resolvedWorkspaceId}`
    : "";
  const currentPath = normalizePath(pathname);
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
  const canSeeSchema = workspaceRole === "owner" || workspaceRole === "operator";
  const canSeeMembers =
    workspaceRole === "owner" ||
    workspaceRole === "operator" ||
    workspaceRole === "auditor" ||
    workspaceRole === "member";
  const homeHref = "/";
  const howItWorksHref = "/how-it-works";
  const guidebooksHref = "/guidebooks";
  const publicClaimsHref = resolvedWorkspaceId
    ? `${base}/public-records`
    : "/claims";
  const leaderboardHref = resolvedWorkspaceId
    ? `${base}/leaderboard`
    : "/leaderboard";
  const publicProfileHref = resolvedWorkspaceId
    ? `/profile/${resolvedWorkspaceId}`
    : "/profile";
  const dashboardHref = resolvedWorkspaceId
    ? `${base}/dashboard`
    : "/";
  const importHref =
    resolvedWorkspaceId
      ? `${base}/import-center`
      : "/";
  const evidenceExplorerHref =
    resolvedWorkspaceId
      ? `${base}/evidence-explorer`
      : "/";
  const ledgerHref =
    resolvedWorkspaceId
      ? `${base}/ledger`
      : "/";
  const workspaceSchemaHref =
    resolvedWorkspaceId
      ? `${base}/claims`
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
  const claimsHref = resolvedWorkspaceId
    ? `${base}/claims`
    : "/";
  const evidenceHref =
    resolvedWorkspaceId
      ? `${base}/evidence`
      : "/";
  const membersHref = resolvedWorkspaceId ? `${base}/members` : "/";
  const administrationHref = resolvedWorkspaceId ? `${base}/administration` : "/";
  const administrationParticipantsHref = resolvedWorkspaceId
    ? `${base}/administration/participants`
    : "/";
  const administrationEvidenceRequestsHref = resolvedWorkspaceId
    ? `${base}/administration/evidence-requests`
    : "/";
  const settingsHref = resolvedWorkspaceId ? `${base}/settings` : "/";
  const homeActive = currentPath === "/";
  const howItWorksActive =
      currentPath === "/how-it-works";
  const guidebooksActive =
      currentPath === "/guidebooks";
  const publicClaimsActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, publicClaimsHref) || startsWithPath(currentPath, "/claim")
    : currentPath === "/claims" || startsWithPath(currentPath, "/claim");
  const leaderboardActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, leaderboardHref)
    : currentPath === "/leaderboard";
  const schemaBuilderActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, `${base}/claims`)
    : false;
  const publicProfileActive = startsWithPath(currentPath, "/profile");
  const dashboardActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, dashboardHref)
    : false;
  const importActive = resolvedWorkspaceId ? startsWithPath(currentPath, importHref) : false;
  const ledgerActive = resolvedWorkspaceId ? startsWithPath(currentPath, ledgerHref) : false;
  const workspaceSchemaActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, workspaceSchemaHref)
    : false;
  const claimsActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, claimsHref) ||
      startsWithPath(currentPath, `${base}/claim`)
    : false;
  const evidenceActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, `${base}/evidence`) ||
      (startsWithPath(currentPath, `${base}/claim`) && currentPath.endsWith("/evidence"))
    : false;
  const administrationHomeActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, administrationHref)
    : false;
  const administrationParticipantsActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, administrationParticipantsHref)
    : false;
  const administrationEvidenceRequestsActive = resolvedWorkspaceId
    ? startsWithPath(currentPath, administrationEvidenceRequestsHref)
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
                              : administrationActive
                                  ? "admin"
                                  : "dashboard";
  function pageEnabled(page: string): boolean {
    if (!entitlements) {
      return true;
    }
    if (entitlements.navigation_items?.__all__) {
      return true;
    }
    if (entitlements.pages?.__all__) {
      return true;
    }
    return Boolean(
      entitlements.navigation_items?.[page] ??
      entitlements.pages?.[page],
    );
  }
  function domainEnabled(...pages: string[]): boolean {
    if (!entitlements) {
      return true;
    }
    if (entitlements.navigation_domains?.__all__) {
      return true;
    }
    if (entitlements.pages?.__all__) {
      return true;
    }
    return pages.some((page) =>
      Boolean(
        entitlements.navigation_domains?.[page] ??
        entitlements.pages?.[page],
      ),
    );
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
    "Investigation Center": { code: "II", descriptor: "Material Findings & Decision Impact" },
    "Public Trust Layer": { code: "PT", descriptor: "External Verification & Institutional Reliance" },
    Administration: { code: "AD", descriptor: "Workspace & Settings" },
  };
  function domainCode(label: string) {
    return domainMeta[label]?.code ?? label.slice(0, 2).toUpperCase();
  }
  function domainDescriptor(label: string) {
    return domainMeta[label]?.descriptor ?? "Institutional system";
  }
  const workspaceOptions = Array.isArray(workspaces) ? workspaces : [];
  const router = useRouter();
  function handleWorkspaceChange(nextWorkspaceId: number) {
    if (!Number.isInteger(nextWorkspaceId) || nextWorkspaceId < 1) return;
    router.push(`/workspace/${nextWorkspaceId}/dashboard`);
  }
  const dashboardLinks = resolvedWorkspaceId
    ? [
        {
          href: dashboardHref,
          label: "Executive Dashboard",
          active: dashboardActive,
        },
      ]
    : [];
  const acquisitionLinks =
    resolvedWorkspaceId && canSeeImport
        ? [
            {
                href: `${base}/evidence-acquisition`,
                label: "Overview",
                feature: "evidence_acquisition",
                active: startsWithPath(
                    currentPath,
                    `${base}/evidence-acquisition`
                ),
            },
            {
                href: `${base}/institutional-evidence-connectivity`,
                label: "Institutional Connectivity",
                feature: "evidence_acquisition",
                active: startsWithPath(
                    currentPath,
                    `${base}/institutional-evidence-connectivity`,
                ),
            },
            {
                href: `${base}/sources`,
                label: "Sources",
                feature: "sources",
                active: startsWithPath(
                    currentPath,
                    `${base}/sources`
                ),
            },
            {
                href: `${base}/provider-connections`,
                label: "Provider Connections",
                feature: "provider_connections",
                active: startsWithPath(
                    currentPath,
                    `${base}/provider-connections`,
                ),
            },
            {
                href: `${base}/import-center`,
                label: "Import Center",
                feature: "import_center",
                active: startsWithPath(
                    currentPath,
                    `${base}/import-center`
                ),
            },
            {
                href: `${base}/sync-center`,
                label: "Synchronization Center",
                feature: "sync_center",
                active: startsWithPath(
                    currentPath,
                    `${base}/sync-center`
                ),
            },
            {
                href: `${base}/adapter-registry`,
                label: "Adapter Registry",
                feature: "adapter_registry",
                active: startsWithPath(
                    currentPath,
                    `${base}/adapter-registry`
                ),
            },
            {
                href: `${base}/diagnostics`,
                label: "Diagnostics",
                feature: "diagnostics",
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
          feature: "evidence_explorer",
        },
        {
          href: `${base}/trading-records`,
          label: "Trading Records",
          active: startsWithPath(
            currentPath,
            `${base}/trading-records`
          ),
          feature: "trading_records",
        },
        {
          href: `${base}/account-records`,
          label: "Account Records",
          active: startsWithPath(
            currentPath,
            `${base}/account-records`
          ),
          feature: "account_records",
        },
        {
          href: `${base}/document-records`,
          label: "Document Records",
          active: startsWithPath(
            currentPath,
            `${base}/document-records`
          ),
          feature: "document_records",
        },
        {
          href: `${base}/system-records`,
          label: "System Records",
          active: startsWithPath(
            currentPath,
            `${base}/system-records`
          ),
          feature: "system_records",
        },
        {
          href: `${base}/evidence-packages`,
          label: "Evidence Packages",
          active: startsWithPath(
            currentPath,
            `${base}/evidence-packages`
          ),
          feature: "evidence_packages",
        },
        {
          href: `${base}/audit-integrity`,
          label: "Audit & Integrity",
          active: startsWithPath(
            currentPath,
            `${base}/audit-integrity`
          ),
          feature: "audit_integrity",
        },
        // V1 compatibility surface.
        // Retained for historical-trade and entitlement workflows.
        {
          href: `${base}/ledger`,
          label: "Historical Trade Ledger",
          active: startsWithPath(
            currentPath,
            `${base}/ledger`
          ),
          feature: "ledger",
        },
      ]
    : [];
  const claimLinks = resolvedWorkspaceId
    ? [
        {
          href: claimOperationsHref,
          label: "Overview",
          active: currentPath === claimOperationsHref,
        },
        {
          href: claimBuilderHref,
          label: "Claim Builder",
          active: startsWithPath(
            currentPath,
            claimBuilderHref
          ),
          feature: "claim_builder",
        },
        {
          href: claimLibraryHref,
          label: "Claim Library",
          active: startsWithPath(
            currentPath,
            claimLibraryHref
          ),
          feature: "claims",
        },
        {
          href: claimEvidenceReviewHref,
          label: "Evidence Review",
          active: startsWithPath(
            currentPath,
            claimEvidenceReviewHref
          ),
          feature: "claim_review",
        },
        {
          href: claimSchemaRegistryHref,
          label: "Schema Registry",
          active: startsWithPath(
            currentPath,
            claimSchemaRegistryHref
          ),
          feature: "schema_registry",
        },
        {
          href: claimTemplatesHref,
          label: "Templates",
          active: startsWithPath(
            currentPath,
            claimTemplatesHref
          ),
          feature: "templates",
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
          feature: "trust_intelligence_v2",
        };
      })
    : [];
  const visibleTrustLinks = trustLinks;
  const investigationLinks = resolvedWorkspaceId
    ? [
        {
            href: `${base}/investigation-overview`,
            label: "Overview",
            active: startsWithPath(
                currentPath,
                `${base}/investigation-overview`
            ),
            feature: "investigations",
        },
        {
            href: `${base}/investigation-timeline`,
            label: "Timeline",
            active: startsWithPath(
                currentPath,
                `${base}/investigation-timeline`
            ),
            feature: "investigations",
        },
        {
            href: `${base}/investigation-evidence`,
            label: "Evidence",
            active: startsWithPath(
                currentPath,
                `${base}/investigation-evidence`
            ),
            feature: "investigations",
        },
        {
            href: `${base}/investigation-domains`,
            label: "Domains",
            active: startsWithPath(
                currentPath,
                `${base}/investigation-domains`
            ),
            feature: "investigations",
        },
        {
            href: `${base}/investigation-findings`,
            label: "Findings",
            active: startsWithPath(
                currentPath,
                `${base}/investigation-findings`
            ),
            feature: "investigations",
        },
        {
            href: `${base}/investigation-reports`,
            label: "Reports",
            active: startsWithPath(
                currentPath,
                `${base}/investigation-reports`
            ),
            feature: "investigations",
        },
    ]
    : [];
  const publicLinks = resolvedWorkspaceId
    ? [
        {
          href: `${base}/public-records`,
          label: "Public Records",
          active: startsWithPath(currentPath, `${base}/public-records`),
          feature: "public_records",
        },
        {
          href: `${base}/verification-routes`,
          label: "Verification Routes",
          active:
            startsWithPath(
              currentPath,
              `${base}/verification-routes`
            ) ||
            startsWithPath(
              currentPath,
              "/verify"
            ),
          feature: "verification_routes",
        },
        {
          href: `${base}/trust-directory`,
          label: "Trust Directory",
          active: startsWithPath(currentPath, `${base}/trust-directory`),
          feature: "trust_directory",
        },
        {
          href: `${base}/verification-network`,
          label: "Verification Network",
          active: startsWithPath(
            currentPath,
            `${base}/verification-network`
          ),
          feature: "verification_network",
        },
        {
          href: `${base}/external-reviews`,
          label: "External Reviews",
          active: startsWithPath(
            currentPath,
            `${base}/external-reviews`
          ),
          feature: "external_reviews",
        },
        {
          href: `${base}/evidence-graph`,
          label: "Evidence Graph",
          active: startsWithPath(
            currentPath,
            `${base}/evidence-graph`
          ),
          feature: "evidence_graph",
        },
        {
          href: `/profile/${resolvedWorkspaceId}`,
          label: "Public Profiles",
          active:
            startsWithPath(
              currentPath,
              "/profile"
            ) ||
            startsWithPath(
              currentPath,
              `${base}/public-profiles`
            ),
          feature: "public_profiles",
        },
      ]
    : [];
  const adminLinks = resolvedWorkspaceId
    ? [
        {
          href: administrationHref,
          label: "Administration Overview",
          active: administrationHomeActive,
        },
        {
          href: membersHref,
          label: "Members",
          active: membersActive,
          feature: "members",
        },
        {
          href: `${base}/roles`,
          label: "Roles",
          active: startsWithPath(currentPath, `${base}/roles`),
          feature: "roles",
        },
        {
          href: administrationParticipantsHref,
          label: "External Participants",
          active: administrationParticipantsActive,
        },
        {
          href: administrationEvidenceRequestsHref,
          label: "Evidence Requests",
          active: administrationEvidenceRequestsActive,
        },
        {
          href: `${base}/billing`,
          label: "Billing",
          active: startsWithPath(currentPath, `${base}/billing`),
          feature: "billing",
        },
        {
          href: settingsHref,
          label: "Settings",
          active: settingsActive,
          feature: "settings",
        },
      ]
    : [];
  const marketEnvironmentLinks: NavItem[] = resolvedWorkspaceId
    ? [
        { href: `${base}/market-environment`, label: "Overview", active: currentPath === `${base}/market-environment` },
        { href: `${base}/market-environment/sources`, label: "Sources", active: startsWithPath(currentPath, `${base}/market-environment/sources`) },
        { href: `${base}/market-environment/connectors`, label: "Connectors", active: startsWithPath(currentPath, `${base}/market-environment/connectors`) },
        { href: `${base}/market-environment/datasets`, label: "Datasets", active: startsWithPath(currentPath, `${base}/market-environment/datasets`) },
        { href: `${base}/market-environment/series`, label: "Series", active: startsWithPath(currentPath, `${base}/market-environment/series`) },
        { href: `${base}/market-environment/observations`, label: "Observations", active: startsWithPath(currentPath, `${base}/market-environment/observations`) },
        { href: `${base}/market-environment/releases`, label: "Releases", active: startsWithPath(currentPath, `${base}/market-environment/releases`) },
        { href: `${base}/market-environment/analytics`, label: "Analytics", active: startsWithPath(currentPath, `${base}/market-environment/analytics`) },
        { href: `${base}/market-environment/states`, label: "Dimension States", active: startsWithPath(currentPath, `${base}/market-environment/states`) },
        { href: `${base}/market-environment/acquisition`, label: "Acquisition", active: startsWithPath(currentPath, `${base}/market-environment/acquisition`) },
        { href: `${base}/market-environment/claim-context`, label: "Claim Context", active: startsWithPath(currentPath, `${base}/market-environment/claim-context`) },
        { href: `${base}/market-environment/audit`, label: "Audit Events", active: startsWithPath(currentPath, `${base}/market-environment/audit`) },
      ]
    : [];
  const contextualLinks: NavItem[] =
    activeDomain === "market"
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
      label === "Investigation Center" ? <>Investigation<br />Center</> :
      label === "Public Trust Layer" ? <>Public Trust<br />Layer</> :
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
      <header className="border-b border-slate-200 bg-white">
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
                <span className="sr-only">Select workspace</span>
                <select
                  value={resolvedWorkspaceId ?? ""}
                  onChange={(event) => handleWorkspaceChange(Number(event.target.value))}
                  disabled={!workspaceOptions.length}
                  className="min-w-[190px] max-w-[250px] appearance-none rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 pr-9 text-[13px] font-semibold text-slate-800 shadow-sm outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {workspaceOptions.length ? (
                    workspaceOptions.map((workspace) => (
                      <option key={workspace.workspace_id} value={workspace.workspace_id}>
                        {workspace.workspace_name || `Workspace #${workspace.workspace_id}`}
                      </option>
                    ))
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
            <div className="flex items-center justify-start gap-3 xl:justify-end">
              <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 shadow-sm">
                <div className="flex items-center gap-2">
                  <div className="truncate text-[13px] font-semibold text-slate-950">
                    {user?.name || "User"}
                  </div>
                  {!loading && workspaceRole ? (
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">
                      {workspaceRole}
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
              <button
                type="button"
                onClick={() => logout()}
                className="shrink-0 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-[13px] font-semibold text-slate-900 transition hover:border-slate-400 hover:bg-slate-50"
              >
                Logout
              </button>
            </div>
          </div>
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
                                ? "Investigation Center"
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
              className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9"
            >
              {[
                [["dashboard"], dashboardHref, "Dashboard", activeDomain === "dashboard"],
                [
                  [
                    "evidence_acquisition",
                    "broker_connections",
                    "provider_connections",
                    "import_center",
                    "sync_jobs",
                    "adapter_registry",
                  ],
                  importHref,
                  "Evidence Acquisition",
                  activeDomain === "intake",
                ],
                [
                  [
                    "evidence_explorer",
                    "trading_records",
                    "account_records",
                    "document_records",
                    "system_records",
                    "evidence_packages",
                    "audit_integrity",
                    "ledger",
                  ],
                  evidenceExplorerHref,
                  "Evidence Registry",
                  activeDomain === "registry",
                ],
                [
                  ["claims", "claim_builder", "claim_review", "schema_registry", "templates"],
                  claimOperationsHref,
                  "Claim Operations",
                  activeDomain === "claims",
                ],                [
                  ["market_environment_v2"],
                  `${base}/market-environment`,
                  "Market Environment",
                  activeDomain === "market",
                  true,
                ],
                [
                  ["trust_intelligence_v2"],
                  trustIntelligenceCurrentHref,
                  "Trust Intelligence",
                  activeDomain === "trust",
                ],
                [
                  ["investigations"],
                  `${base}/investigation-overview`,
                  "Investigation Center",
                  activeDomain === "investigation",
                ],
                [
                  [
                    "public_records",
                    "verification_routes",
                    "trust_directory",
                    "verification_network",
                    "external_reviews",
                    "evidence_graph",
                    "public_profiles",
                  ],
                  publicClaimsHref,
                  "Public Trust Layer",
                  activeDomain === "public",
                ],
                [
                  [
                    "members",
                    "roles",
                    "billing",
                    "settings",
                    "iean",
                    "iean_participants",
                    "iean_evidence_requests",
                  ],
                  administrationHref,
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
