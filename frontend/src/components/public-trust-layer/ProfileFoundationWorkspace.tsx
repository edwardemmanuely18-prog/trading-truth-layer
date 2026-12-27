"use client";

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Building2,
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  CircleAlert,
  FileClock,
  GitBranch,
  Landmark,
  LoaderCircle,
  Plus,
  RefreshCw,
  Save,
  ShieldCheck,
  Target,
  Database,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import PTLEntityDiscoveryReviewWorkspace from "@/components/public-trust-layer/PTLEntityDiscoveryReviewWorkspace";
import PTLOwnershipStructureWorkspace from "@/components/public-trust-layer/PTLOwnershipStructureWorkspace";
import PTLOperationPendingGate from "@/components/entitlement/PTLOperationPendingGate";
import EntitlementActionGate from "@/components/entitlement/EntitlementActionGate";
import { formatPtlDisplayLabel } from "@/lib/public-trust-layer-presentation";
import { institutionalEvidenceConnectivityApi, type InstitutionalProfile } from "@/lib/api";
import {
  activatePTLSubject,
  createPTLDraftSnapshot,
  createPTLPublicationDraft,
  createPTLRelationship,
  createPTLSubject,
  createPTLAccountSubject,
  createPTLLinkedInstitutionSubject,
  endPTLRelationship,
  getPTLProfileConfiguration,
  listPTLPublicationDrafts,
  listPTLRelationships,
  listPTLSubjects,
  listPTLAccountSubjectCandidates,
  listPTLEntityDiscoveryCandidates,
  listPTLEntityDiscoveryRuns,
  dispatchPTLEntityDiscoveryRun,
  getPTLEntityDiscoveryCandidate,
  getPTLEntityDiscoveryRun,
  startPTLEntityDiscoveryRun,
  savePTLProfileConfiguration,
  updatePTLSubject,
  type PTLEntityDiscoveryCandidate,
  type PTLEntityDiscoveryCandidateDetail,
  type PTLEntityDiscoveryRun,
  type PTLProfileConfiguration,
  type PTLPublicationDraft,
  type PTLRelationship,
  type PTLSubject,
  type PTLSubjectType,
  type PTLAccountSubjectCandidate,
} from "@/lib/public-trust-layer-api";

type PTLCreateSubjectType = PTLSubjectType;

const SUBJECT_LABELS: Record<PTLCreateSubjectType, string> = {
  INSTITUTION: "Institution",
  FUND: "Fund",
  STRATEGY: "Strategy",
  ACCOUNT: "Account",
};

const SECTION_LABELS: Record<string, string> = {
  institutional_identity: "Institutional identity",
  ownership_and_structure: "Ownership and structure",
  leadership_and_personnel: "Leadership and personnel",
  governance: "Governance",
  operational_arrangements: "Operational arrangements",
  investment_operations: "Investment operations",
  claims_and_representations: "Claims and representations",
  institutional_assessment: "Institutional assessment",
  historical_development: "Historical development",
  strategy_identity: "Strategy identity",
  investment_mandate: "Investment mandate",
  investment_thesis: "Investment thesis",
  investment_process: "Investment process",
  team_and_authority: "Team and authority",
  risk_framework: "Risk framework",
  strategy_characteristics: "Strategy characteristics",
  performance_history: "Performance history",
  track_record_context: "Track-record context",
  market_context: "Market context",
  stress_period_analysis: "Stress-period analysis",
  evidence_assessment: "Evidence assessment",
  verification_context: "Verification context",
  historical_assessment: "Historical assessment",
  account_identity: "Account identity and classification",
  account_provider: "Provider, custodian and issuer",
  account_association: "Account holder and associated institution",
  account_ownership: "Ownership and authorised parties",
  account_mandate: "Account configuration and mandate",
  account_connections: "Linked systems and source connections",
  account_documents: "Account agreements and documentation",
  account_access_disclosure: "Access, administration and disclosure",
};

const RELATIONSHIP_OPTIONS: Record<string, string[]> = {
  "INSTITUTION:FUND": ["INSTITUTION_MANAGES_FUND"],
  "INSTITUTION:STRATEGY": ["INSTITUTION_MANAGES_STRATEGY"],
  "FUND:STRATEGY": ["FUND_HAS_STRATEGY"],
};

function todayLocal(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function subjectTypeLabel(value: string): string {
  if (value === "ACCOUNT") return "Account";
  return SUBJECT_LABELS[value as PTLCreateSubjectType] ?? formatPtlDisplayLabel(value);
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

function relationshipLabel(value: string): string {
  return formatPtlDisplayLabel(value);
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function SectionCard({ title, description, children, className }: {
  title: string;
  description?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-5 shadow-sm ${className ?? ""}`}>
      <div className="mb-4">
        <h2 className="text-sm font-semibold text-slate-950">{title}</h2>
        {description ? <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p> : null}
      </div>
      {children}
    </section>
  );
}

export default function ProfileFoundationWorkspace({ workspaceId }: { workspaceId: number }) {
  const [subjects, setSubjects] = useState<PTLSubject[]>([]);
  const [accountCandidates, setAccountCandidates] = useState<PTLAccountSubjectCandidate[]>([]);
  const [accountCandidateTotal, setAccountCandidateTotal] = useState(0);
  const [accountCandidatesHasMore, setAccountCandidatesHasMore] = useState(false);
  const [accountCandidatesLoading, setAccountCandidatesLoading] = useState(true);
  const [accountCandidatesLoadingMore, setAccountCandidatesLoadingMore] = useState(false);
  const [accountInventoryExpanded, setAccountInventoryExpanded] = useState(false);
  const [selectedWorkspaceAccountId, setSelectedWorkspaceAccountId] = useState("");
  const [accountCandidatesError, setAccountCandidatesError] = useState<string | null>(null);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string | null>(null);
  const [relationships, setRelationships] = useState<PTLRelationship[]>([]);
  const [configuration, setConfiguration] = useState<PTLProfileConfiguration | null>(null);
  const [drafts, setDrafts] = useState<PTLPublicationDraft[]>([]);
  const [loading, setLoading] = useState(true);
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [activationReason, setActivationReason] = useState("");

  const [newSubjectOpen, setNewSubjectOpen] = useState(false);
  const newSubjectFormRef = useRef<HTMLDivElement | null>(null);
  const discoveryScopeRef = useRef<string | null>(null);
  const [iecProfiles, setIecProfiles] = useState<InstitutionalProfile[]>([]);
  const [iecProfilesLoading, setIecProfilesLoading] = useState(false);
  const [iecProfilesError, setIecProfilesError] = useState<string | null>(null);
  const [selectedIecInstitutionalProfileId, setSelectedIecInstitutionalProfileId] = useState("");
  const [newSubject, setNewSubject] = useState({
    subject_type: "INSTITUTION" as PTLCreateSubjectType,
    subject_code: "",
    display_name: "",
    legal_name: "",
    jurisdiction: "",
    website_url: "",
    description: "",
  });
  const [editSubject, setEditSubject] = useState({
    display_name: "",
    legal_name: "",
    jurisdiction: "",
    website_url: "",
    description: "",
  });
  const [targetSubjectId, setTargetSubjectId] = useState("");
  const [relationshipType, setRelationshipType] = useState("");
  const [relationshipEffectiveFrom, setRelationshipEffectiveFrom] = useState(todayLocal());
  const [includedSections, setIncludedSections] = useState<string[]>([]);
  const [sectionOrder, setSectionOrder] = useState<string[]>([]);
  const [discoveryRuns, setDiscoveryRuns] = useState<PTLEntityDiscoveryRun[]>([]);
  const [discoveryCandidates, setDiscoveryCandidates] = useState<PTLEntityDiscoveryCandidate[]>([]);
  const [discoveryCandidateTotal, setDiscoveryCandidateTotal] = useState(0);
  const [discoveryLoading, setDiscoveryLoading] = useState(false);
  const [discoveryBusy, setDiscoveryBusy] = useState(false);
  const [discoveryError, setDiscoveryError] = useState<unknown>(null);
  const [selectedDiscoveryCandidateId, setSelectedDiscoveryCandidateId] = useState<string | null>(null);
  const [discoveryCandidateDetail, setDiscoveryCandidateDetail] = useState<PTLEntityDiscoveryCandidateDetail | null>(null);
  const [candidateDetailLoading, setCandidateDetailLoading] = useState(false);

  const selectedSubject = useMemo(
    () => subjects.find((subject) => subject.subject_id === selectedSubjectId) ?? null,
    [subjects, selectedSubjectId],
  );

  const availableTargets = useMemo(
    () => subjects.filter((subject) => subject.subject_id !== selectedSubjectId),
    [subjects, selectedSubjectId],
  );

  const linkedIecProfileIds = useMemo(
    () => new Set(subjects.flatMap((subject) => subject.iec_institutional_profile_id ? [subject.iec_institutional_profile_id] : [])),
    [subjects],
  );

  const selectedIecProfile = useMemo(
    () => iecProfiles.find((profile) => profile.institutional_profile_id === selectedIecInstitutionalProfileId) ?? null,
    [iecProfiles, selectedIecInstitutionalProfileId],
  );

  const selectedSubjectIecProfile = useMemo(
    () => selectedSubject?.iec_institutional_profile_id
      ? iecProfiles.find((profile) => profile.institutional_profile_id === selectedSubject.iec_institutional_profile_id) ?? null
      : null,
    [iecProfiles, selectedSubject],
  );

  const relationshipOptions = useMemo(() => {
    const target = subjects.find((subject) => subject.subject_id === targetSubjectId);
    if (!selectedSubject || !target) return [];
    return RELATIONSHIP_OPTIONS[`${selectedSubject.subject_type}:${target.subject_type}`] ?? [];
  }, [selectedSubject, subjects, targetSubjectId]);

  const refreshSubjects = useCallback(async (preferredSubjectId?: string | null) => {
    setLoading(true);
    setError(null);
    try {
      const result = await listPTLSubjects(workspaceId);
      setSubjects(result.items);
      setAccountCandidatesLoading(true);
      setAccountCandidatesError(null);
      try {
        const candidateResult = await listPTLAccountSubjectCandidates(workspaceId, 1, 100);
        if (candidateResult.workspace_id !== workspaceId) {
          throw new Error("Institutional Source Topology returned a different workspace.");
        }
        setAccountCandidates(candidateResult.items);
        setAccountCandidateTotal(candidateResult.total);
        setAccountCandidatesHasMore(candidateResult.has_more);
      } catch {
        setAccountCandidates([]);
        setAccountCandidateTotal(0);
        setAccountCandidatesHasMore(false);
        setAccountCandidatesError("Canonical account candidates are unavailable. No account identities were inferred or created.");
      } finally {
        setAccountCandidatesLoading(false);
      }
      const nextId = preferredSubjectId && result.items.some((item) => item.subject_id === preferredSubjectId)
        ? preferredSubjectId
        : (result.items[0]?.subject_id ?? null);
      setSelectedSubjectId(nextId);
    } catch (failure) {
      setError(failure);
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void refreshSubjects(null);
  }, [refreshSubjects]);

  useEffect(() => {
    if (!newSubjectOpen) return;
    newSubjectFormRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [newSubjectOpen]);

  const loadMoreAccountCandidates = useCallback(async () => {
    if (accountCandidatesLoadingMore || accountCandidatesLoading || !accountCandidatesHasMore) return;
    setAccountCandidatesLoadingMore(true);
    setAccountCandidatesError(null);
    try {
      const nextPage = Math.floor(accountCandidates.length / 100) + 1;
      const result = await listPTLAccountSubjectCandidates(workspaceId, nextPage, 100);
      if (result.workspace_id !== workspaceId) {
        throw new Error("Institutional Account Registry returned a different workspace.");
      }
      setAccountCandidates((current) => {
        const existing = new Set(current.map((item) => item.workspace_account_id));
        return [...current, ...result.items.filter((item) => !existing.has(item.workspace_account_id))];
      });
      setAccountCandidateTotal(result.total);
      setAccountCandidatesHasMore(result.has_more);
    } catch {
      setAccountCandidatesError("Additional canonical account candidates could not be loaded.");
    } finally {
      setAccountCandidatesLoadingMore(false);
    }
  }, [accountCandidates, accountCandidatesHasMore, accountCandidatesLoading, accountCandidatesLoadingMore, workspaceId]);

  const refreshIecProfiles = useCallback(async () => {
    setIecProfilesLoading(true);
    setIecProfilesError(null);
    try {
      const result = await institutionalEvidenceConnectivityApi.listProfiles(workspaceId);
      if (result.workspace_id !== workspaceId) {
        throw new Error("IEC returned institutional profiles for a different workspace.");
      }
      setIecProfiles(result.profiles.filter((profile) => profile.workspace_id === workspaceId));
    } catch {
      setIecProfiles([]);
      setIecProfilesError("The IEC institutional identity register is unavailable or this workspace does not have IEC read access. You can still create an unlinked PTL institution profile.");
    } finally {
      setIecProfilesLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void refreshIecProfiles();
  }, [refreshIecProfiles]);

  const refreshSelected = useCallback(async () => {
    if (!selectedSubjectId) {
      setRelationships([]);
      setConfiguration(null);
      setDrafts([]);
      return;
    }
    setDetailsLoading(true);
    setActionError(null);
    try {
      const [relationResult, configResult, draftResult] = await Promise.all([
        listPTLRelationships(workspaceId, selectedSubjectId),
        getPTLProfileConfiguration(workspaceId, selectedSubjectId),
        listPTLPublicationDrafts(workspaceId, selectedSubjectId),
      ]);
      setRelationships(relationResult.items);
      setConfiguration(configResult);
      setIncludedSections(configResult.included_sections);
      setSectionOrder(configResult.section_order);
      setDrafts(draftResult.items);
      const current = subjects.find((subject) => subject.subject_id === selectedSubjectId);
      if (current) {
        setEditSubject({
          display_name: current.display_name,
          legal_name: current.legal_name ?? "",
          jurisdiction: current.jurisdiction ?? "",
          website_url: current.website_url ?? "",
          description: current.description ?? "",
        });
      }
    } catch (failure) {
      setActionError(failure);
    } finally {
      setDetailsLoading(false);
    }
  }, [workspaceId, selectedSubjectId, subjects]);

  useEffect(() => {
    void refreshSelected();
  }, [refreshSelected]);

  const refreshDiscovery = useCallback(async () => {
    const eligibleSubject = selectedSubject?.subject_type === "INSTITUTION"
      && Boolean(selectedSubject.iec_institutional_profile_id);
    if (!selectedSubject || !eligibleSubject) {
      discoveryScopeRef.current = null;
      setDiscoveryRuns([]);
      setDiscoveryCandidates([]);
      setDiscoveryCandidateTotal(0);
      setSelectedDiscoveryCandidateId(null);
      setDiscoveryCandidateDetail(null);
      setDiscoveryError(null);
      setDiscoveryLoading(false);
      return;
    }

    const nextScope = `${workspaceId}:${selectedSubject.subject_id}`;
    if (discoveryScopeRef.current !== nextScope) {
      discoveryScopeRef.current = nextScope;
      setDiscoveryRuns([]);
      setDiscoveryCandidates([]);
      setDiscoveryCandidateTotal(0);
      setSelectedDiscoveryCandidateId(null);
      setDiscoveryCandidateDetail(null);
    }

    setDiscoveryLoading(true);
    setDiscoveryError(null);
    try {
      const [runResult, candidateResult] = await Promise.all([
        listPTLEntityDiscoveryRuns(workspaceId, selectedSubject.subject_id, 1, 10),
        listPTLEntityDiscoveryCandidates(workspaceId, selectedSubject.subject_id, { page: 1, page_size: 100 }),
      ]);
      setDiscoveryRuns(runResult.items);
      setDiscoveryCandidates(candidateResult.items);
      setDiscoveryCandidateTotal(candidateResult.total);
      if (
        selectedDiscoveryCandidateId
        && !candidateResult.items.some((candidate) => candidate.candidate_id === selectedDiscoveryCandidateId)
      ) {
        setSelectedDiscoveryCandidateId(null);
        setDiscoveryCandidateDetail(null);
      }
    } catch (failure) {
      setDiscoveryError(failure);
    } finally {
      setDiscoveryLoading(false);
    }
  }, [workspaceId, selectedSubject, selectedDiscoveryCandidateId]);

  useEffect(() => {
    void refreshDiscovery();
  }, [refreshDiscovery]);

  useEffect(() => {
    const activeRuns = discoveryRuns.filter((run) => (
      run.run_status === "QUEUED" || run.run_status === "RUNNING"
    ));
    if (!selectedSubject || selectedSubject.subject_type !== "INSTITUTION" || activeRuns.length === 0) {
      return;
    }

    let cancelled = false;
    let polling = false;
    const activeIds = activeRuns.map((run) => run.discovery_run_id);
    const timer = window.setInterval(async () => {
      if (polling || cancelled) return;
      polling = true;
      try {
        const updates = await Promise.all(
          activeIds.map((runId) => getPTLEntityDiscoveryRun(
            workspaceId,
            selectedSubject.subject_id,
            runId,
          )),
        );
        if (cancelled) return;
        setDiscoveryRuns((current) => current.map((item) => (
          updates.find((updated) => updated.discovery_run_id === item.discovery_run_id) || item
        )));
        if (updates.some((run) => !["QUEUED", "RUNNING"].includes(run.run_status))) {
          await refreshDiscovery();
        }
      } catch {
        // A transient polling failure must not turn a valid background run into
        // a user-visible scan failure. The next interval retries the read.
      } finally {
        polling = false;
      }
    }, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [discoveryRuns, workspaceId, selectedSubject, refreshDiscovery]);

  const runEntityDiscovery = async () => {
    if (
      !selectedSubject
      || selectedSubject.subject_type !== "INSTITUTION"
      || !selectedSubject.iec_institutional_profile_id
    ) return;

    setDiscoveryBusy(true);
    setDiscoveryError(null);
    setNotice(null);
    try {
      const run = await startPTLEntityDiscoveryRun(workspaceId, selectedSubject.subject_id, {
        max_registry_records: 500,
      });
      setNotice(
        `Registry discovery was queued (${run.discovery_run_id}). Processing continues in the background; the run history and candidate register will refresh automatically.`,
      );
      await refreshDiscovery();
    } catch (failure) {
      // The backend persists a QUEUED record before worker dispatch. Refresh the
      // register after an uncertain response; do not automatically create a second run.
      await refreshDiscovery();
      setDiscoveryError(failure);
    } finally {
      setDiscoveryBusy(false);
    }
  };

  const dispatchDiscoveryRun = async (discoveryRunId: string) => {
    if (!selectedSubject || selectedSubject.subject_type !== "INSTITUTION") return;
    setDiscoveryBusy(true);
    setDiscoveryError(null);
    try {
      const run = await dispatchPTLEntityDiscoveryRun(
        workspaceId,
        selectedSubject.subject_id,
        discoveryRunId,
      );
      setDiscoveryRuns((current) => current.map((item) => (
        item.discovery_run_id === run.discovery_run_id ? run : item
      )));
      setNotice(`Discovery run ${run.discovery_run_id} was submitted for dispatch or recovery.`);
      await refreshDiscovery();
    } catch (failure) {
      setDiscoveryError(failure);
      await refreshDiscovery();
    } finally {
      setDiscoveryBusy(false);
    }
  };

  const inspectDiscoveryCandidate = async (candidateId: string) => {
    if (!selectedSubject || selectedSubject.subject_type !== "INSTITUTION") return;
    if (selectedDiscoveryCandidateId === candidateId) {
      setSelectedDiscoveryCandidateId(null);
      setDiscoveryCandidateDetail(null);
      return;
    }
    setSelectedDiscoveryCandidateId(candidateId);
    setDiscoveryCandidateDetail(null);
    setCandidateDetailLoading(true);
    setDiscoveryError(null);
    try {
      const detail = await getPTLEntityDiscoveryCandidate(workspaceId, selectedSubject.subject_id, candidateId);
      setDiscoveryCandidateDetail(detail);
    } catch (failure) {
      setDiscoveryError(failure);
    } finally {
      setCandidateDetailLoading(false);
    }
  };

  const refreshDiscoveryCandidate = useCallback(async (candidateId: string) => {
    if (!selectedSubject || selectedSubject.subject_type !== "INSTITUTION") return;
    const [candidateResult, detail] = await Promise.all([
      listPTLEntityDiscoveryCandidates(workspaceId, selectedSubject.subject_id, { page: 1, page_size: 100 }),
      getPTLEntityDiscoveryCandidate(workspaceId, selectedSubject.subject_id, candidateId),
    ]);
    setDiscoveryCandidates(candidateResult.items);
    setDiscoveryCandidateTotal(candidateResult.total);
    setSelectedDiscoveryCandidateId(candidateId);
    setDiscoveryCandidateDetail(detail);
  }, [workspaceId, selectedSubject]);

  const refreshDiscoveryRun = async (discoveryRunId: string) => {
    if (!selectedSubject || selectedSubject.subject_type !== "INSTITUTION") return;
    setDiscoveryError(null);
    try {
      const run = await getPTLEntityDiscoveryRun(workspaceId, selectedSubject.subject_id, discoveryRunId);
      setDiscoveryRuns((current) => current.map((item) => item.discovery_run_id === run.discovery_run_id ? run : item));
    } catch (failure) {
      setDiscoveryError(failure);
    }
  };

  const runAction = async (key: string, action: () => Promise<void>) => {
    setBusyAction(key);
    setActionError(null);
    setNotice(null);
    try {
      await action();
    } catch (failure) {
      setActionError(failure);
    } finally {
      setBusyAction(null);
    }
  };

  const submitNewSubject = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (newSubject.subject_type === "ACCOUNT") {
      const candidate = accountCandidates.find((item) =>
        item.workspace_account_id === selectedWorkspaceAccountId
        && item.available_for_profile
        && !item.already_linked
      );
      if (!candidate) {
        setActionError(new Error("Select an eligible canonical account with a VERIFIED identity and an active authoritative source binding."));
        return;
      }
      await runAction("link-account-subject", async () => {
        const created = await createPTLAccountSubject(workspaceId, {
          workspace_account_id: candidate.workspace_account_id,
        });
        let activated: Awaited<ReturnType<typeof activatePTLSubject>> | null = null;
        let activationIssue: string | null = null;
        try {
          activated = await activatePTLSubject(workspaceId, created.subject_id, {
            expected_version: created.version,
            reason: "Activate the PTL Account subject after rechecking the VERIFIED canonical workspace identity and its active authoritative provider binding.",
          });
        } catch (reason) {
          activationIssue = reason instanceof Error ? reason.message : "The account identity could not be revalidated for activation.";
        }
        setSelectedWorkspaceAccountId("");
        setNewSubjectOpen(false);
        setNotice(
          activated
            ? `${activated.display_name} is now an ACTIVE PTL Account subject. Its canonical provider connection and source grants were not changed; broker-account reconciliation remains separate.`
            : `${created.display_name} was linked as a PTL Account draft, but activation was not completed: ${activationIssue}. The draft remains available for review.`,
        );
        await refreshSubjects(created.subject_id);
      });
      return;
    }
    await runAction("create-subject", async () => {
      const subjectPayload = {
        subject_type: newSubject.subject_type,
        subject_code: newSubject.subject_code,
        display_name: newSubject.display_name,
        legal_name: newSubject.legal_name || null,
        jurisdiction: newSubject.jurisdiction || null,
        website_url: newSubject.website_url || null,
        description: newSubject.description || null,
      };
      const created = newSubject.subject_type === "INSTITUTION" && selectedIecInstitutionalProfileId
        ? await createPTLLinkedInstitutionSubject(workspaceId, {
            ...subjectPayload,
            subject_type: "INSTITUTION",
            iec_institutional_profile_id: selectedIecInstitutionalProfileId,
          })
        : await createPTLSubject(workspaceId, subjectPayload);
      setNewSubject({ subject_type: "INSTITUTION", subject_code: "", display_name: "", legal_name: "", jurisdiction: "", website_url: "", description: "" });
      setSelectedIecInstitutionalProfileId("");
      setNewSubjectOpen(false);
      setNotice(created.iec_institutional_profile_id
        ? "Institution profile subject created as an internal draft and linked to the existing IEC institutional identity. IEC connections and grants were not changed."
        : `${subjectTypeLabel(created.subject_type)} profile subject created as an internal draft.`);
      await refreshSubjects(created.subject_id);
    });
  };

  const linkAllEligibleAccountSubjects = async () => {
    if (accountCandidatesHasMore) {
      setActionError(new Error("Load the remaining canonical account candidates before linking all eligible accounts."));
      return;
    }
    const candidates = accountCandidates.filter((candidate) =>
      candidate.available_for_profile && !candidate.already_linked
    );
    if (candidates.length === 0) return;
    await runAction("link-all-account-subjects", async () => {
      let linked = 0;
      let activated = 0;
      const leftInDraft: string[] = [];
      const failed: string[] = [];
      for (const candidate of candidates) {
        const label = candidate.account_name || `${candidate.provider_name} account ${candidate.provider_account_id_masked}`;
        try {
          const created = await createPTLAccountSubject(workspaceId, {
            workspace_account_id: candidate.workspace_account_id,
          });
          linked += 1;
          try {
            await activatePTLSubject(workspaceId, created.subject_id, {
              expected_version: created.version,
              reason: "Activate the PTL Account subject after rechecking the VERIFIED canonical workspace identity and its active authoritative provider binding.",
            });
            activated += 1;
          } catch (reason) {
            const detail = reason instanceof Error ? reason.message : "Activation was not completed.";
            leftInDraft.push(`${label}: ${detail}`);
          }
        } catch (reason) {
          const detail = reason instanceof Error ? reason.message : "Account linking was not completed.";
          failed.push(`${label}: ${detail}`);
        }
      }
      await refreshSubjects(null);
      const summary = [
        `Linked ${linked} canonical account(s); activated ${activated}.`,
        leftInDraft.length ? `${leftInDraft.length} remain DRAFT: ${leftInDraft.join("; ")}.` : "",
        failed.length ? `${failed.length} could not be linked: ${failed.join("; ")}.` : "",
        "Provider connections, source grants and broker-account reconciliation were not changed.",
      ].filter(Boolean).join(" ");
      setNotice(summary);
    });
  };

  const saveSubject = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedSubject) return;
    await runAction("save-subject", async () => {
      await updatePTLSubject(workspaceId, selectedSubject.subject_id, {
        expected_version: selectedSubject.version,
        display_name: editSubject.display_name,
        legal_name: editSubject.legal_name || null,
        jurisdiction: editSubject.jurisdiction || null,
        website_url: editSubject.website_url || null,
        description: editSubject.description || null,
      });
      setNotice("Profile subject details saved. Existing draft snapshots remain unchanged.");
      await refreshSubjects(selectedSubject.subject_id);
    });
  };

  const activateSelectedSubject = async () => {
    if (!selectedSubject || selectedSubject.profile_status !== "DRAFT") return;
    const reason = activationReason.trim();
    if (!reason) return;
    await runAction("activate-subject", async () => {
      const activated = await activatePTLSubject(workspaceId, selectedSubject.subject_id, {
        expected_version: selectedSubject.version,
        reason,
      });
      setActivationReason("");
      setNotice(
        `${activated.display_name} is ACTIVE and now eligible for internal allocator report subject selection. Publication status, recipient grants and external access were not changed.`,
      );
      await refreshSubjects(activated.subject_id);
    });
  };


  const addRelationship = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedSubject || !targetSubjectId || !relationshipType) return;
    await runAction("create-relationship", async () => {
      await createPTLRelationship(workspaceId, selectedSubject.subject_id, {
        target_subject_id: targetSubjectId,
        relationship_type: relationshipType,
        effective_from: relationshipEffectiveFrom,
      });
      setTargetSubjectId("");
      setRelationshipType("");
      setNotice("Effective-dated subject relationship created.");
      await refreshSelected();
    });
  };

  const closeRelationship = async (relationshipId: string) => {
    await runAction(`end-${relationshipId}`, async () => {
      await endPTLRelationship(workspaceId, relationshipId, todayLocal());
      setNotice("Relationship end date recorded. Historical relationship information was retained.");
      await refreshSelected();
    });
  };

  const saveConfiguration = async () => {
    if (!selectedSubject || !configuration) return;
    await runAction("save-configuration", async () => {
      const order = sectionOrder.filter((section) => includedSections.includes(section));
      const missing = includedSections.filter((section) => !order.includes(section));
      const next = await savePTLProfileConfiguration(workspaceId, selectedSubject.subject_id, {
        expected_version: configuration.version,
        included_sections: includedSections,
        section_order: [...order, ...missing],
      });
      setConfiguration(next);
      setSectionOrder(next.section_order);
      setNotice("Profile section selection saved. This configures the draft structure only; it does not grant audience access.");
    });
  };

  const createDraft = async () => {
    if (!selectedSubject) return;
    await runAction("create-draft", async () => {
      await createPTLPublicationDraft(workspaceId, selectedSubject.subject_id);
      setNotice("Internal publication draft created. It is not approved, published or externally accessible.");
      await refreshSelected();
    });
  };

  const createSnapshot = async (publicationId: string) => {
    await runAction("create-snapshot", async () => {
      const snapshot = await createPTLDraftSnapshot(workspaceId, publicationId);
      setNotice(`Immutable draft preview captured (version ${snapshot.publication_version}; SHA-256 ${snapshot.snapshot_sha256.slice(0, 12)}…). It is not a public publication.`);
      await refreshSelected();
    });
  };

  const subjectCounts = useMemo(() => ({
    institution: subjects.filter((subject) => subject.subject_type === "INSTITUTION").length,
    fund: subjects.filter((subject) => subject.subject_type === "FUND").length,
    strategy: subjects.filter((subject) => subject.subject_type === "STRATEGY").length,
    account: subjects.filter((subject) => subject.subject_type === "ACCOUNT").length,
  }), [subjects]);

  const accountCandidateCounts = useMemo(() => ({
    loaded: accountCandidates.length,
    available: accountCandidates.filter((candidate) => candidate.available_for_profile).length,
    linked: accountCandidates.filter((candidate) => candidate.already_linked).length,
    blocked: accountCandidates.filter((candidate) => !candidate.available_for_profile && !candidate.already_linked).length,
  }), [accountCandidates]);

  const eligibleAccountCandidates = useMemo(
    () => accountCandidates.filter((candidate) => candidate.available_for_profile && !candidate.already_linked),
    [accountCandidates],
  );

  const selectedAccountCandidate = useMemo(
    () => eligibleAccountCandidates.find((candidate) => candidate.workspace_account_id === selectedWorkspaceAccountId) ?? null,
    [eligibleAccountCandidates, selectedWorkspaceAccountId],
  );

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-4 border-b border-slate-200 pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div className="max-w-4xl">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            <Building2 className="h-4 w-4" aria-hidden="true" />
            Public Trust Layer · Profile foundation
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Fund / Institution &amp; Strategy Profile</h1>
          <p className="mt-2 text-sm leading-6 text-slate-600">
            Define institution, fund, strategy and account subjects, inspect canonical workspace accounts and prepare internal profile drafts.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => void refreshSubjects(selectedSubjectId)} disabled={loading} className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
          <button
            type="button"
            aria-expanded={newSubjectOpen}
            aria-controls="ptl-new-subject-form"
            onClick={() => setNewSubjectOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" /> New subject
          </button>
        </div>
      </header>

      <div className="rounded-2xl border border-blue-200 bg-blue-50/70 px-4 py-3 text-sm text-blue-950">
        <div className="flex items-start gap-3">
          <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0" />
          <div>
            <p className="font-semibold">Workspace-internal preparation only</p>
            <p className="mt-1 text-xs leading-5 text-blue-900">
              Subject profiles and draft snapshots are not TVS verification, institutional endorsement, disclosure approval or public publication. External audience selection and sharing are not available in this stage.
            </p>
          </div>
        </div>
      </div>

      {error ? <WorkspaceRequestFailureNotice error={error} areaLabel="PTL profile subjects" onRetry={() => void refreshSubjects(selectedSubjectId)} /> : null}
      {actionError ? <WorkspaceRequestFailureNotice error={actionError} areaLabel="PTL profile operation" onRetry={() => void refreshSelected()} /> : null}
      {notice ? (
        <div role="status" className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs leading-5 text-emerald-950">
          <Check className="mt-0.5 h-4 w-4 shrink-0" /> {notice}
        </div>
      ) : null}

      <section aria-labelledby="ptl-subject-model-heading" className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 id="ptl-subject-model-heading" className="text-sm font-semibold text-slate-950">Four distinct subjects. Shared governed infrastructure.</h2>
            <p className="mt-1 text-xs leading-5 text-slate-500">Institution, fund, strategy and account remain separate PTL subjects. Account identity is anchored to the canonical workspace account registry.</p>
          </div>
          <span className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">Workspace profile register</span>
        </div>
        <div className="grid gap-3 md:grid-cols-4">
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-teal-600 bg-white p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Landmark className="h-4 w-4 text-teal-700" /> Institution</div>
              <span className="text-xl font-semibold tabular-nums text-slate-950">{subjectCounts.institution}</span>
            </div>
            <p className="mt-2 text-[11px] leading-5 text-slate-500">Identity, ownership, leadership and governance context.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-blue-600 bg-white p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Building2 className="h-4 w-4 text-blue-700" /> Fund</div>
              <span className="text-xl font-semibold tabular-nums text-slate-950">{subjectCounts.fund}</span>
            </div>
            <p className="mt-2 text-[11px] leading-5 text-slate-500">Vehicle structure, investment operations and fund context.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-violet-600 bg-white p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Database className="h-4 w-4 text-violet-700" /> Account</div>
              <span className="text-xl font-semibold tabular-nums text-slate-950">{subjectCounts.account}</span>
            </div>
            <p className="mt-2 text-[11px] leading-5 text-slate-500">Workspace account identity and provider source-binding context.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-l-4 border-l-amber-500 bg-white p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Target className="h-4 w-4 text-amber-700" /> Strategy</div>
              <span className="text-xl font-semibold tabular-nums text-slate-950">{subjectCounts.strategy}</span>
            </div>
            <p className="mt-2 text-[11px] leading-5 text-slate-500">Mandate, investment thesis, process and risk framework.</p>
          </article>
        </div>
        <div className="mt-3 rounded-xl bg-slate-950 px-4 py-3 text-white">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs font-semibold">Shared governed evidence and claim infrastructure</p>
              <p className="mt-1 text-[11px] leading-5 text-slate-300">Canonical claims, evidence, trust assessments and market context remain owned by their respective TTL domains.</p>
            </div>
            <ShieldCheck className="h-5 w-5 shrink-0 text-slate-300" aria-hidden="true" />
          </div>
        </div>
      </section>

      <SectionCard
        title="Canonical workspace account inventory"
        description="Accounts are sourced from Institutional Source Topology. PTL does not create provider identities, reconcile broker records automatically, or expose credentials."
      >
        <div className="grid gap-3 sm:grid-cols-4">
          {[
            ["Registry accounts", accountCandidatesLoading ? "—" : String(accountCandidateTotal), "Total canonical workspace account records"],
            ["Eligible identities", accountCandidatesLoading ? "—" : String(accountCandidateCounts.available), "Eligible in the loaded rows"],
            ["Already profiled", accountCandidatesLoading ? "—" : String(accountCandidateCounts.linked), "Linked in the loaded rows"],
            ["Not yet eligible", accountCandidatesLoading ? "—" : String(accountCandidateCounts.blocked), "Blocked in the loaded rows"],
          ].map(([label, value, detail]) => (
            <article key={label} className="rounded-xl border border-slate-200 bg-white p-3">
              <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
              <div className="mt-2 text-xl font-semibold tabular-nums text-slate-950">{value}</div>
              <p className="mt-1 text-[11px] leading-5 text-slate-500">{detail}</p>
            </article>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-[11px] leading-5 text-slate-500">
            {accountInventoryExpanded
              ? `Showing the account-level detail for ${accountCandidates.length} of ${accountCandidateTotal} canonical records.`
              : `Summary remains visible. ${accountCandidateTotal} canonical account records are available in this workspace.`}
          </p>
          <div className="flex flex-wrap gap-2">
            {eligibleAccountCandidates.length > 0 ? (
              <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.account_subject.manage">
                <button
                  type="button"
                  onClick={() => void linkAllEligibleAccountSubjects()}
                  disabled={busyAction !== null || accountCandidatesLoading || accountCandidatesHasMore}
                  title={accountCandidatesHasMore ? "Load all canonical candidates before linking the full eligible set" : "Link all VERIFIED accounts with active authoritative bindings"}
                  className="inline-flex items-center gap-2 rounded-lg bg-violet-700 px-3 py-2 text-[11px] font-semibold text-white hover:bg-violet-800 disabled:opacity-50"
                >
                  {busyAction === "link-all-account-subjects" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Database className="h-3.5 w-3.5" aria-hidden="true" />}
                  Link all eligible ({eligibleAccountCandidates.length})
                </button>
              </EntitlementActionGate>
            ) : null}
            <button
              type="button"
              aria-expanded={accountInventoryExpanded}
              aria-controls="ptl-canonical-account-inventory-details"
              onClick={() => setAccountInventoryExpanded((expanded) => !expanded)}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
            >
              {accountInventoryExpanded ? <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" /> : <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />}
              {accountInventoryExpanded ? "Collapse account inventory" : "Expand account inventory"}
            </button>
          </div>
        </div>
        <div id="ptl-canonical-account-inventory-details" hidden={!accountInventoryExpanded}>
          {accountCandidatesLoading ? (
            <p className="mt-3 flex items-center gap-2 text-xs text-slate-500"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Reading workspace-scoped account identities…</p>
          ) : accountCandidatesError ? (
            <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{accountCandidatesError}</p>
          ) : accountCandidates.length === 0 ? (
            <p className="mt-3 text-xs text-slate-500">No canonical workspace account records were returned for this workspace.</p>
          ) : (
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full min-w-[760px] text-left text-xs">
                <thead className="bg-slate-50 text-[10px] uppercase tracking-[0.1em] text-slate-500">
                  <tr>
                    <th className="px-3 py-2.5 font-semibold">Account</th>
                    <th className="px-3 py-2.5 font-semibold">Provider / platform</th>
                    <th className="px-3 py-2.5 font-semibold">Environment</th>
                    <th className="px-3 py-2.5 font-semibold">Identity</th>
                    <th className="px-3 py-2.5 font-semibold">Source bindings</th>
                    <th className="px-3 py-2.5 font-semibold">PTL profile eligibility</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {accountCandidates.map((candidate) => (
                    <tr key={candidate.workspace_account_id}>
                      <td className="px-3 py-3">
                        <div className="font-semibold text-slate-900">{candidate.account_name || (candidate.provider_name + " account")}</div>
                        <div className="mt-1 font-mono text-[10px] text-slate-500">{candidate.provider_account_id_masked}</div>
                      </td>
                      <td className="px-3 py-3 text-slate-700">
                        <div>{candidate.provider_name}</div>
                        <div className="mt-1 text-[10px] text-slate-500">{candidate.platform || "Platform not declared"}</div>
                      </td>
                      <td className="px-3 py-3 text-slate-700">{formatPtlDisplayLabel(candidate.environment)}</td>
                      <td className="px-3 py-3">
                        <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold text-slate-700">{formatPtlDisplayLabel(candidate.identity_state)}</span>
                      </td>
                      <td className="px-3 py-3 text-slate-700">
                        <div>{candidate.active_authoritative_binding_count} active authoritative</div>
                        <div className="mt-1 text-[10px] text-slate-500">{candidate.active_source_count} active of {candidate.source_count} total</div>
                      </td>
                      <td className="px-3 py-3">
                        <span className={candidate.available_for_profile ? "rounded-full border border-emerald-200 bg-emerald-50 px-2 py-1 text-[10px] font-semibold text-emerald-800" : candidate.already_linked ? "rounded-full border border-blue-200 bg-blue-50 px-2 py-1 text-[10px] font-semibold text-blue-800" : "rounded-full border border-amber-200 bg-amber-50 px-2 py-1 text-[10px] font-semibold text-amber-800"}>
                          {candidate.eligibility_state === "AVAILABLE" ? "Eligible — awaiting commercial operation" : candidate.eligibility_state === "ALREADY_LINKED" ? "Profile already exists" : candidate.eligibility_state === "IDENTITY_NOT_VERIFIED" ? "Identity not verified" : "Authoritative binding required"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-3 py-2 text-[10px] leading-5 text-slate-500">
                <span>Showing {accountCandidates.length} of {accountCandidateTotal} · Source: Institutional Source Topology. Evidence Registry backfill alone is insufficient. BrokerAccount reconciliation: not established.</span>
                {accountCandidatesHasMore ? (
                  <button type="button" onClick={() => void loadMoreAccountCandidates()} disabled={accountCandidatesLoadingMore} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                    {accountCandidatesLoadingMore ? <LoaderCircle className="h-3 w-3 animate-spin" /> : null}
                    Load more accounts
                  </button>
                ) : null}
              </div>
            </div>
          )}
          <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[11px] leading-5 text-slate-600">
            Account profiles are linked from VERIFIED Institutional Source Topology identities with an active authoritative provider binding. This action never reconnects a provider, changes source grants, exposes credentials or establishes BrokerAccount reconciliation.
          </p>
        </div>
      </SectionCard>

      <SectionCard title="Profile review depth" description="Three complementary inspection lenses can inform a profile. They are not completion states, scores or verification outcomes.">
        <div className="grid gap-3 md:grid-cols-3">
          <article className="rounded-xl border border-slate-200 border-t-4 border-t-teal-600 bg-white p-3">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-teal-700">01 · Screening</div>
            <h3 className="mt-2 text-sm font-semibold text-slate-950">Understand the subject</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">Establish identity, scope and declared characteristics.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-t-4 border-t-blue-600 bg-white p-3">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-700">02 · Evidence assessment</div>
            <h3 className="mt-2 text-sm font-semibold text-slate-950">Understand what supports the profile</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">Consider supporting records, provenance and limitations.</p>
          </article>
          <article className="rounded-xl border border-slate-200 border-t-4 border-t-amber-500 bg-white p-3">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-amber-700">03 · Deeper due diligence</div>
            <h3 className="mt-2 text-sm font-semibold text-slate-950">Investigate the details</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">Examine governance, operations, dependencies and material context.</p>
          </article>
        </div>
        <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[11px] leading-5 text-slate-600">Profile preparation does not establish that any review has been completed. Evidence and assessment outcomes must be supplied by their authoritative TTL domains.</p>
      </SectionCard>

      {newSubjectOpen ? (
        <div ref={newSubjectFormRef} id="ptl-new-subject-form" className="scroll-mt-6">
          <SectionCard title="Create a profile subject" description="Create an Institution, Fund or Strategy from declared details, or link an Account to an existing verified canonical workspace identity.">
            <form onSubmit={submitNewSubject} className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              <label className="space-y-1 text-xs font-medium text-slate-700">
                Subject type
                <select value={newSubject.subject_type} onChange={(event) => {
                  const subjectType = event.target.value as PTLCreateSubjectType;
                  setNewSubject((old) => ({ ...old, subject_type: subjectType }));
                  if (subjectType !== "INSTITUTION") setSelectedIecInstitutionalProfileId("");
                  if (subjectType !== "ACCOUNT") setSelectedWorkspaceAccountId("");
                }} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm">
                  <option value="INSTITUTION">Institution</option><option value="FUND">Fund</option><option value="STRATEGY">Strategy</option><option value="ACCOUNT">Account</option>
                </select>
              </label>
              {newSubject.subject_type !== "ACCOUNT" ? (
                <>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Subject code
                    <input required maxLength={96} value={newSubject.subject_code} onChange={(event) => setNewSubject((old) => ({ ...old, subject_code: event.target.value }))} placeholder="e.g. aurum-global-fund" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Display name
                    <input required maxLength={200} value={newSubject.display_name} onChange={(event) => setNewSubject((old) => ({ ...old, display_name: event.target.value }))} placeholder="Name shown in the profile workspace" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                  </label>
                </>
              ) : null}
              {newSubject.subject_type === "ACCOUNT" ? (
                <div className="rounded-xl border border-violet-200 bg-violet-50/50 p-4 md:col-span-2 xl:col-span-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs font-semibold text-slate-950">Link a canonical workspace account</div>
                    <span className="rounded-full border border-violet-200 bg-white px-2.5 py-1 text-[10px] font-semibold text-violet-800">Existing identity only</span>
                  </div>
                  <p className="mt-1 text-xs leading-5 text-slate-600">
                    Account profiles are linked to an existing Institutional Source Topology identity. They are not manually declared and do not create a new provider or broker account.
                  </p>
                  {accountCandidatesLoading ? (
                    <div className="mt-3 flex items-center gap-2 text-xs text-slate-600"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Loading eligible workspace accounts…</div>
                  ) : accountCandidatesError ? (
                    <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{accountCandidatesError}</p>
                  ) : eligibleAccountCandidates.length === 0 ? (
                    <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">No unlinked account currently meets the VERIFIED identity and active authoritative-binding requirements.</p>
                  ) : (
                    <label className="mt-3 block space-y-1 text-xs font-medium text-slate-700">
                      Eligible account
                      <select value={selectedWorkspaceAccountId} onChange={(event) => setSelectedWorkspaceAccountId(event.target.value)} className="w-full rounded-xl border border-violet-200 bg-white px-3 py-2.5 text-sm">
                        <option value="">Select a canonical account</option>
                        {eligibleAccountCandidates.map((candidate) => (
                          <option key={candidate.workspace_account_id} value={candidate.workspace_account_id}>
                            {(candidate.account_name || `${candidate.provider_name} account`)} · {candidate.provider_name} · {formatPtlDisplayLabel(candidate.environment)} · {candidate.provider_account_id_masked}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {selectedAccountCandidate ? (
                    <div className="mt-3 grid gap-2 rounded-xl border border-violet-200 bg-white p-3 text-xs sm:grid-cols-3">
                      <div><div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Canonical account</div><div className="mt-1 font-semibold text-slate-900">{selectedAccountCandidate.account_name || `${selectedAccountCandidate.provider_name} account`}</div></div>
                      <div><div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Provider / platform</div><div className="mt-1 text-slate-800">{selectedAccountCandidate.provider_name} · {selectedAccountCandidate.platform || "Not declared"}</div></div>
                      <div><div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Verified source bindings</div><div className="mt-1 text-slate-800">{selectedAccountCandidate.active_authoritative_binding_count} active authoritative</div></div>
                      <div className="sm:col-span-3 text-[10px] text-slate-500">Masked provider reference: {selectedAccountCandidate.provider_account_id_masked} · {formatPtlDisplayLabel(selectedAccountCandidate.environment)} · Identity {formatPtlDisplayLabel(selectedAccountCandidate.identity_state)}</div>
                    </div>
                  ) : null}
                  <div className="mt-3 rounded-lg border border-violet-200 bg-white px-3 py-2 text-[11px] leading-5 text-slate-700" role="note">
                    Linking creates a PTL Account subject from this existing verified canonical identity. It does not reconnect the provider, change source grants, reveal credentials, or establish broker-account reconciliation.
                  </div>
                </div>
              ) : null}
              {newSubject.subject_type === "INSTITUTION" ? (
                <div className="rounded-xl border border-blue-200 bg-blue-50/60 p-3 md:col-span-2 xl:col-span-3">
                  <div className="flex items-center justify-between gap-2"><div className="text-xs font-semibold text-slate-900">Existing IEC institutional identity <span className="font-normal text-slate-500">(optional)</span></div><span className="rounded-full border border-blue-200 bg-white px-2.5 py-1 text-[10px] font-semibold text-blue-800">Institution only</span></div>
                  <p className="mt-1 text-xs leading-5 text-slate-600">
                    Link this PTL institution subject to an existing IEC institution record. This does not create provider connections, copy source grants or imply verification. PTL profile fields remain separately maintained.
                  </p>
                  {iecProfilesLoading ? (
                    <div className="mt-3 flex items-center gap-2 text-xs text-slate-600"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Loading workspace IEC identities…</div>
                  ) : iecProfilesError ? (
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                      <span>{iecProfilesError}</span>
                      <button type="button" onClick={() => void refreshIecProfiles()} className="font-semibold underline">Retry</button>
                    </div>
                  ) : (
                    <>
                      <label className="mt-3 block space-y-1 text-xs font-medium text-slate-700">
                        IEC institutional profile
                        <select
                          value={selectedIecInstitutionalProfileId}
                          onChange={(event) => setSelectedIecInstitutionalProfileId(event.target.value)}
                          className="w-full rounded-xl border border-blue-200 bg-white px-3 py-2.5 text-sm"
                        >
                          <option value="">Create without an IEC identity link</option>
                          {iecProfiles.map((profile) => {
                            const alreadyLinked = linkedIecProfileIds.has(profile.institutional_profile_id);
                            return (
                              <option key={profile.institutional_profile_id} value={profile.institutional_profile_id} disabled={alreadyLinked}>
                                {profile.legal_name} · {formatPtlDisplayLabel(profile.institution_type)}{alreadyLinked ? " · Already linked" : ""}
                              </option>
                            );
                          })}
                        </select>
                      </label>
                      {selectedIecProfile ? (
                        <div className="mt-3 grid gap-2 rounded-lg border border-blue-200 bg-white p-3 text-xs sm:grid-cols-3">
                          <div><div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Registered legal identity</div><div className="mt-1 font-semibold text-slate-900">{selectedIecProfile.legal_name}</div></div>
                          <div><div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Institution type</div><div className="mt-1 text-slate-800">{formatPtlDisplayLabel(selectedIecProfile.institution_type)}</div></div>
                          <div><div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Jurisdiction</div><div className="mt-1 text-slate-800">{selectedIecProfile.jurisdiction || "Not declared"}</div></div>
                          <div className="sm:col-span-3 break-all text-[10px] text-slate-500">IEC profile reference: {selectedIecProfile.institutional_profile_id}</div>
                        </div>
                      ) : null}
                      <p className="mt-2 text-[11px] text-slate-500">The identity association is workspace-scoped and immutable through ordinary PTL profile editing. Provider sources, systems, grants and connectivity status remain owned by IEC.</p>
                    </>
                  )}
                </div>
              ) : null}
              {newSubject.subject_type !== "ACCOUNT" ? (
                <>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Legal name <span className="font-normal text-slate-400">(optional)</span>
                    <input maxLength={200} value={newSubject.legal_name} onChange={(event) => setNewSubject((old) => ({ ...old, legal_name: event.target.value }))} className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Jurisdiction <span className="font-normal text-slate-400">(optional)</span>
                    <input maxLength={120} value={newSubject.jurisdiction} onChange={(event) => setNewSubject((old) => ({ ...old, jurisdiction: event.target.value }))} placeholder="Declared jurisdiction" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Website URL <span className="font-normal text-slate-400">(optional)</span>
                    <input type="url" maxLength={320} value={newSubject.website_url} onChange={(event) => setNewSubject((old) => ({ ...old, website_url: event.target.value }))} placeholder="https://example.com" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700 md:col-span-2 xl:col-span-3">
                    Description <span className="font-normal text-slate-400">(optional, max 2,000 characters)</span>
                    <textarea maxLength={2000} rows={3} value={newSubject.description} onChange={(event) => setNewSubject((old) => ({ ...old, description: event.target.value }))} className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                  </label>
                </>
              ) : null}
              <div className="flex flex-wrap justify-end gap-2 md:col-span-2 xl:col-span-3">
                <button type="button" onClick={() => setNewSubjectOpen(false)} className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700">Cancel</button>
                {newSubject.subject_type === "ACCOUNT" ? (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.account_subject.manage">
                    <button type="submit" disabled={busyAction !== null || !selectedAccountCandidate} className="inline-flex items-center gap-2 rounded-xl bg-violet-700 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-800 disabled:opacity-50">
                      {busyAction === "link-account-subject" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Database className="h-3.5 w-3.5" />} Link Account profile
                    </button>
                  </EntitlementActionGate>
                ) : (
                  <PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Profile subject creation">
                    <button type="submit" disabled={busyAction !== null} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
                      {busyAction === "create-subject" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} Create subject
                    </button>
                  </PTLOperationPendingGate>
                )}
              </div>
            </form>
          </SectionCard>
        </div>
      ) : null}

      <div className="grid gap-5 xl:grid-cols-[minmax(280px,0.82fr)_minmax(0,1.7fr)]">
        <SectionCard
          title="Profile subjects"
          description="Institution, fund, strategy and account identities remain separate records and are never merged into one performance or trust profile."
          className="xl:sticky xl:top-4 xl:flex xl:h-[calc(100vh-7rem)] xl:min-h-[28rem] xl:flex-col xl:overflow-hidden"
        >
          {loading ? (
            <div className="flex items-center gap-2 py-8 text-sm text-slate-500"><LoaderCircle className="h-4 w-4 animate-spin" /> Loading profile subjects…</div>
          ) : subjects.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 px-4 py-8 text-center">
              <Building2 className="mx-auto h-6 w-6 text-slate-400" />
              <p className="mt-2 text-sm font-semibold text-slate-800">No profile subjects yet</p>
              <p className="mt-1 text-xs text-slate-500">Create an institution, fund, strategy or link an account to begin its internal profile.</p>
            </div>
          ) : (
            <div className="space-y-2 overflow-y-auto pr-1 xl:min-h-0 xl:flex-1">
              {subjects.map((subject) => (
                <button key={subject.subject_id} type="button" onClick={() => { setSelectedSubjectId(subject.subject_id); setActivationReason(""); }} className={`w-full rounded-xl border p-3 text-left transition ${selectedSubjectId === subject.subject_id ? "border-slate-900 bg-slate-50 shadow-sm" : "border-slate-200 hover:bg-slate-50"}`}>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{subjectTypeLabel(subject.subject_type)} · {formatPtlDisplayLabel(subject.profile_status)}</div>
                      <div className="mt-1 truncate text-sm font-semibold text-slate-950">{subject.display_name}</div>
                      <div className="mt-1 truncate text-[11px] text-slate-500">{formatPtlDisplayLabel(subject.subject_code)} · Profile version {subject.version}{subject.iec_institutional_profile_id ? " · IEC linked" : ""}</div>
                    </div>
                    <ArrowRight className={`mt-1 h-4 w-4 shrink-0 ${selectedSubjectId === subject.subject_id ? "text-slate-900" : "text-slate-400"}`} />
                  </div>
                </button>
              ))}
            </div>
          )}
        </SectionCard>

        {selectedSubject ? (
          <div className="space-y-5">
            {selectedSubject.iec_institutional_profile_id ? (
              <SectionCard title="Linked IEC institutional identity" description="This is a reference to the canonical IEC institution record. It is not a verification or endorsement result.">
                <div className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-blue-200 bg-blue-50/60 p-3">
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-slate-950">{selectedSubjectIecProfile?.legal_name || "IEC institutional identity"}</div>
                    <div className="mt-1 text-xs text-slate-600">{selectedSubjectIecProfile?.institution_type ? formatPtlDisplayLabel(selectedSubjectIecProfile.institution_type) : "Institution type not available"} · {selectedSubjectIecProfile?.jurisdiction || "Jurisdiction not declared"}</div>
                    <div className="mt-2 break-all text-[10px] text-slate-500">{selectedSubject.iec_institutional_profile_id}</div>
                  </div>
                  <span className="rounded-full border border-blue-200 bg-white px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-blue-800">IEC linked</span>
                </div>
                <p className="mt-2 text-[11px] leading-5 text-slate-500">IEC continues to own institutional source topology, provider connections, internal systems, authorization grants and connectivity events. This PTL link does not duplicate or alter those records.</p>
              </SectionCard>
            ) : null}

            <SectionCard
              title="Fund and strategy entity discovery"
              description="Identify fund and strategy candidates already represented in the linked institution's canonical Evidence Registry. The registry scan is read-only; reviewer decisions are recorded separately in the existing append-only PTL decision ledger and do not create subjects, merge candidate rows, create relationships or publish profile material."
            >
              {selectedSubject.subject_type !== "INSTITUTION" ? (
                <p className="rounded-xl border border-dashed border-slate-300 px-3 py-4 text-xs leading-5 text-slate-600">
                  Select a PTL Institution subject linked to an existing IEC institutional profile to use entity discovery.
                </p>
              ) : !selectedSubject.iec_institutional_profile_id ? (
                <p className="rounded-xl border border-dashed border-amber-200 bg-amber-50 px-3 py-4 text-xs leading-5 text-amber-900">
                  This institution is not linked to an IEC institutional profile. Entity discovery is available only for a PTL Institution subject created with an existing, workspace-scoped IEC identity.
                </p>
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-slate-900">Linked IEC source scope</div>
                      <div className="mt-1 break-all text-[10px] text-slate-500">{selectedSubject.iec_institutional_profile_id}</div>
                      <div className="mt-1 text-[11px] text-slate-600">Registry only · maximum 500 records per scan · no provider calls</div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => void refreshDiscovery()}
                        disabled={discoveryLoading || discoveryBusy}
                        className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        <RefreshCw className={`h-3.5 w-3.5 ${discoveryLoading ? "animate-spin" : ""}`} /> Refresh
                      </button>
                      <PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Entity discovery">
                        <button
                          type="button"
                          onClick={() => void runEntityDiscovery()}
                          disabled={discoveryBusy || discoveryLoading || busyAction !== null}
                          className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                        >
                          {discoveryBusy ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <GitBranch className="h-3.5 w-3.5" />}
                          Run registry discovery
                        </button>
                      </PTLOperationPendingGate>
                    </div>
                  </div>

                  {discoveryError ? (
                    <div className="mt-3">
                      <WorkspaceRequestFailureNotice
                        error={discoveryError}
                        areaLabel="PTL entity discovery"
                        onRetry={() => void refreshDiscovery()}
                      />
                    </div>
                  ) : null}

                  {discoveryRuns[0] ? (
                    <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                      <div className="rounded-lg border border-slate-200 px-3 py-2">
                        <div className="text-[10px] text-slate-500">Latest run status</div>
                        <div className="mt-1 text-sm font-semibold text-slate-900">{formatPtlDisplayLabel(discoveryRuns[0].run_status)}</div>
                      </div>
                      <div className="rounded-lg border border-slate-200 px-3 py-2">
                        <div className="text-[10px] text-slate-500">Registry records scanned</div>
                        <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{discoveryRuns[0].registry_records_scanned}</div>
                      </div>
                      <div className="rounded-lg border border-slate-200 px-3 py-2">
                        <div className="text-[10px] text-slate-500">Candidates observed</div>
                        <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{discoveryRuns[0].candidate_count}</div>
                      </div>
                      <div className="rounded-lg border border-slate-200 px-3 py-2">
                        <div className="text-[10px] text-slate-500">Conflicts recorded</div>
                        <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{discoveryRuns[0].conflict_count}</div>
                      </div>
                    </div>
                  ) : null}

                  <div className="mt-4">
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <h3 className="text-xs font-semibold text-slate-900">Discovery run history</h3>
                      <span className="text-[10px] text-slate-500">{discoveryRuns.length} recent runs</span>
                    </div>
                    {discoveryLoading && discoveryRuns.length === 0 ? (
                      <div className="flex items-center gap-2 py-4 text-xs text-slate-500"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Loading discovery history…</div>
                    ) : discoveryRuns.length === 0 ? (
                      <p className="rounded-xl border border-dashed border-slate-300 px-3 py-4 text-center text-xs text-slate-500">No discovery runs recorded for this institution.</p>
                    ) : (
                      <div className="space-y-2">
                        {discoveryRuns.map((run) => (
                          <div key={run.discovery_run_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2.5">
                            <div className="min-w-0">
                              <div className="text-xs font-semibold text-slate-900">{formatPtlDisplayLabel(run.run_status)} · {run.algorithm_version}</div>
                              <div className="mt-1 text-[10px] text-slate-500">{formatDateTime(run.created_at)} · {run.registry_records_scanned} records · {run.candidate_count} candidates · {run.unresolved_relationship_count} unresolved source relationships</div>
                              {run.worker_attempt_count > 0 ? (
                                <div className="mt-1 text-[10px] text-slate-500">Worker attempt {run.worker_attempt_count}{run.worker_heartbeat_at ? ` · heartbeat ${formatDateTime(run.worker_heartbeat_at)}` : ""}</div>
                              ) : null}
                              {run.error_code ? <div className="mt-1 text-[10px] text-amber-800">Run code: {run.error_code}</div> : null}
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                onClick={() => void refreshDiscoveryRun(run.discovery_run_id)}
                                disabled={discoveryLoading || discoveryBusy}
                                className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                              >
                                Refresh status
                              </button>
                              {run.dispatch_available ? (
                                <button
                                  type="button"
                                  onClick={() => void dispatchDiscoveryRun(run.discovery_run_id)}
                                  disabled={discoveryLoading || discoveryBusy}
                                  className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[10px] font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
                                >
                                  Dispatch / resume
                                </button>
                              ) : null}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="mt-5">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-xs font-semibold text-slate-900">Discovered fund and strategy candidates</h3>
                      <span className="text-[10px] text-slate-500">{discoveryCandidateTotal} total · showing {discoveryCandidates.length}</span>
                    </div>
                    {discoveryLoading && discoveryCandidates.length === 0 ? (
                      <div className="flex items-center gap-2 py-4 text-xs text-slate-500"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Loading candidates…</div>
                    ) : discoveryCandidates.length === 0 ? (
                      <p className="rounded-xl border border-dashed border-slate-300 px-3 py-4 text-center text-xs text-slate-500">No fund or strategy candidates have been observed yet. Run registry discovery to inspect eligible records already in the Evidence Registry.</p>
                    ) : (
                      <div className="min-w-0 max-h-[34rem] overflow-x-hidden overflow-y-auto overscroll-contain rounded-xl border border-slate-200">
                        <table aria-label="Discovered fund and strategy candidates" className="w-full table-fixed border-separate border-spacing-0 text-left text-[11px]">
                          <colgroup>
                            <col style={{ width: "26%" }} />
                            <col style={{ width: "13%" }} />
                            <col style={{ width: "8%" }} />
                            <col style={{ width: "9%" }} />
                            <col style={{ width: "12%" }} />
                            <col style={{ width: "17%" }} />
                            <col style={{ width: "15%" }} />
                          </colgroup>
                          <thead className="sticky top-0 z-20 bg-slate-100">
                            <tr>
                              <th scope="col" className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100 px-2 py-2.5 font-semibold leading-tight text-slate-700">Candidate</th>
                              <th scope="col" className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100 px-2 py-2.5 font-semibold leading-tight text-slate-700">Status</th>
                              <th scope="col" className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100 px-2 py-2.5 text-center font-semibold leading-tight text-slate-700">Identifiers</th>
                              <th scope="col" className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100 px-2 py-2.5 text-center font-semibold leading-tight text-slate-700">Evidence</th>
                              <th scope="col" className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100 px-2 py-2.5 text-center font-semibold leading-tight text-slate-700">Relationships</th>
                              <th scope="col" className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100 px-2 py-2.5 font-semibold leading-tight text-slate-700">Sources</th>
                              <th scope="col" className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100 px-2 py-2.5 text-center font-semibold leading-tight text-slate-700">Action</th>
                            </tr>
                          </thead>
                          <tbody className="bg-white">
                            {discoveryCandidates.map((candidate) => (
                              <Fragment key={candidate.candidate_id}>
                                <tr className="align-top hover:bg-slate-50/80">
                                  <td className="min-w-0 border-b border-slate-100 px-2 py-3 align-top">
                                    <div className="break-words text-[10px] font-bold uppercase tracking-wide text-slate-500">{formatPtlDisplayLabel(candidate.entity_kind)}</div>
                                    <div className="mt-1 break-words font-semibold leading-snug text-slate-950 [overflow-wrap:anywhere]">{candidate.candidate_display_name || candidate.candidate_legal_name || "Unnamed source candidate"}</div>
                                    {candidate.candidate_legal_name && candidate.candidate_display_name ? <div className="mt-0.5 break-words text-[10px] text-slate-600 [overflow-wrap:anywhere]">{candidate.candidate_legal_name}</div> : null}
                                    {candidate.conflicting_fields.length ? <div className="mt-1.5 break-words text-[10px] text-amber-800 [overflow-wrap:anywhere]">Conflicting fields: {candidate.conflicting_fields.join(", ")}</div> : null}
                                  </td>
                                  <td className="min-w-0 border-b border-slate-100 px-2 py-3 align-top break-words text-slate-700 [overflow-wrap:anywhere]">{formatPtlDisplayLabel(candidate.candidate_status)}</td>
                                  <td className="border-b border-slate-100 px-1 py-3 text-center align-top tabular-nums text-slate-700">{candidate.identifier_count}</td>
                                  <td className="border-b border-slate-100 px-1 py-3 text-center align-top tabular-nums text-slate-700">{candidate.evidence_observation_count}</td>
                                  <td className="border-b border-slate-100 px-1 py-3 text-center align-top tabular-nums text-slate-700">{candidate.relationship_observation_count}</td>
                                  <td className="min-w-0 border-b border-slate-100 px-2 py-3 align-top text-[10px] text-slate-600">
                                    {candidate.source_systems.length ? <span className="break-words [overflow-wrap:anywhere]">{candidate.source_systems.join(", ")}</span> : "—"}
                                  </td>
                                  <td className="min-w-0 border-b border-slate-100 px-1 py-3 text-center align-top">
                                    <button
                                      type="button"
                                      onClick={() => void inspectDiscoveryCandidate(candidate.candidate_id)}
                                      disabled={candidateDetailLoading}
                                      aria-expanded={selectedDiscoveryCandidateId === candidate.candidate_id}
                                      className="w-full min-w-0 whitespace-normal break-words rounded-lg border border-slate-300 px-1.5 py-1.5 text-center text-[10px] font-semibold leading-tight text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                                    >
                                      {selectedDiscoveryCandidateId === candidate.candidate_id ? "Hide details" : "Inspect evidence"}
                                    </button>
                                  </td>
                                </tr>
                                {selectedDiscoveryCandidateId === candidate.candidate_id ? (
                                  <tr>
                                    <td colSpan={7} className="min-w-0 max-w-full overflow-hidden border-b border-slate-200 bg-slate-50/70 px-3 py-4">
                                      {candidateDetailLoading ? (
                                        <div className="flex items-center gap-2 py-3 text-xs text-slate-500"><LoaderCircle className="h-3.5 w-3.5 animate-spin" /> Loading candidate evidence…</div>
                                      ) : discoveryCandidateDetail ? (
                                        <>
                                          <div className="grid min-w-0 gap-2 sm:grid-cols-2">
                                            <div className="rounded-lg bg-white px-3 py-2">
                                              <div className="text-[10px] text-slate-500">Identity basis</div>
                                              <div className="mt-1 text-xs font-semibold text-slate-900">{formatPtlDisplayLabel(discoveryCandidateDetail.candidate.identity_basis || "Not resolved")}</div>
                                            </div>
                                            <div className="rounded-lg bg-white px-3 py-2">
                                              <div className="text-[10px] text-slate-500">Name resolution state</div>
                                              <div className="mt-1 text-xs font-semibold text-slate-900">{formatPtlDisplayLabel(discoveryCandidateDetail.candidate.name_resolution_state)}</div>
                                            </div>
                                          </div>
                                          <div className="mt-3">
                                            <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Source identifiers</div>
                                            {discoveryCandidateDetail.identifiers.length === 0 ? (
                                              <p className="mt-1 text-xs text-slate-500">No native source identifier is recorded.</p>
                                            ) : (
                                              <div className="mt-2 grid min-w-0 gap-1.5 lg:grid-cols-2">
                                                {discoveryCandidateDetail.identifiers.map((identifier) => (
                                                  <div key={identifier.identifier_id} className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px]">
                                                    <div className="break-all font-semibold text-slate-900">{identifier.source_namespace_key} · {identifier.native_entity_id}</div>
                                                    <div className="mt-0.5 break-words text-slate-500 [overflow-wrap:anywhere]">{identifier.source_name || "Source name not supplied"} · {formatPtlDisplayLabel(identifier.identifier_status)}</div>
                                                  </div>
                                                ))}
                                              </div>
                                            )}
                                          </div>
                                          <div className="mt-3">
                                            <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Evidence observations</div>
                                            {discoveryCandidateDetail.evidence_observations.length === 0 ? (
                                              <p className="mt-1 text-xs text-slate-500">No field-level evidence observations are recorded.</p>
                                            ) : (
                                              <div className="mt-2 grid min-w-0 gap-1.5 lg:grid-cols-2">
                                                {discoveryCandidateDetail.evidence_observations.slice(0, 8).map((observation) => (
                                                  <div key={observation.observation_id} className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px]">
                                                    <div className="break-all font-semibold text-slate-800">{observation.source_field_path}</div>
                                                    <div className="mt-1 break-words text-slate-700">{observation.source_field_value}</div>
                                                    <div className="mt-1 break-all text-[10px] text-slate-500">Registry evidence: {observation.canonical_evidence_id} · {formatDateTime(observation.evidence_registered_at)}</div>
                                                  </div>
                                                ))}
                                              </div>
                                            )}
                                            {discoveryCandidateDetail.evidence_observations.length > 8 ? <p className="mt-1 text-[10px] text-slate-500">Showing 8 of {discoveryCandidateDetail.evidence_observations.length} returned observations.</p> : null}
                                          </div>
                                          <div className="mt-3">
                                            <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Raw source relationship observations</div>
                                            {discoveryCandidateDetail.source_relationship_observations.length === 0 ? (
                                              <p className="mt-1 text-xs text-slate-500">No source relationship observations are recorded.</p>
                                            ) : (
                                              <div className="mt-2 grid min-w-0 gap-1.5 lg:grid-cols-2">
                                                {discoveryCandidateDetail.source_relationship_observations.slice(0, 5).map((relationship) => (
                                                  <div key={relationship.source_relationship_observation_id} className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px]">
                                                    <div className="break-words font-semibold text-slate-800 [overflow-wrap:anywhere]">{relationship.relationship_type_raw || "Unspecified source relationship"} · {formatPtlDisplayLabel(relationship.resolution_state)}</div>
                                                    <div className="mt-1 break-all text-slate-600">{relationship.parent_entity_ref || "Unknown parent"} → {relationship.child_entity_ref || "Unknown child"}</div>
                                                    <div className="mt-1 break-all text-[10px] text-slate-500">Registry evidence: {relationship.canonical_evidence_id}</div>
                                                  </div>
                                                ))}
                                              </div>
                                            )}
                                            {discoveryCandidateDetail.source_relationship_observations.length > 5 ? <p className="mt-1 text-[10px] text-slate-500">Showing 5 of {discoveryCandidateDetail.source_relationship_observations.length} returned observations.</p> : null}
                                          </div>
                                          <PTLEntityDiscoveryReviewWorkspace
                                            workspaceId={workspaceId}
                                            institutionSubjectId={selectedSubject.subject_id}
                                            candidate={discoveryCandidateDetail.candidate}
                                            candidateDetail={discoveryCandidateDetail}
                                            candidates={discoveryCandidates}
                                            subjects={subjects}
                                            onDecisionCommitted={refreshDiscoveryCandidate}
                                          />
                                        </>
                                      ) : (
                                        <p className="text-xs text-slate-500">Candidate details are unavailable.</p>
                                      )}
                                    </td>
                                  </tr>
                                ) : null}
                              </Fragment>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </>
              )}
            </SectionCard>

            <SectionCard title="Subject identity" description="Declared profile attributes are not independently substantiated by creating this record.">
              <PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Profile subject editing">
            <form onSubmit={saveSubject} className="grid gap-3 md:grid-cols-2">
                <div className="md:col-span-2 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2.5">
                  <div>
                    <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">{subjectTypeLabel(selectedSubject.subject_type)} · {formatPtlDisplayLabel(selectedSubject.subject_code)}</div>
                    <div className="mt-0.5 text-xs text-slate-600">Subject ID {selectedSubject.subject_id}</div>
                  </div>
                  <div className="text-xs text-slate-600">Version {selectedSubject.version}</div>
                </div>
                {([
                  ["display_name", "Display name"],
                  ["legal_name", "Legal name"],
                  ["jurisdiction", "Jurisdiction"],
                  ["website_url", "Website URL"],
                ] as const).map(([key, label]) => (
                  <label key={key} className="space-y-1 text-xs font-medium text-slate-700">
                    {label}
                    <input value={editSubject[key]} type={key === "website_url" ? "url" : "text"} onChange={(event) => setEditSubject((old) => ({ ...old, [key]: event.target.value }))} maxLength={key === "display_name" || key === "legal_name" ? 200 : key === "jurisdiction" ? 120 : 320} required={key === "display_name"} className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                  </label>
                ))}
                <label className="space-y-1 text-xs font-medium text-slate-700 md:col-span-2">
                  Description
                  <textarea rows={3} maxLength={2000} value={editSubject.description} onChange={(event) => setEditSubject((old) => ({ ...old, description: event.target.value }))} className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                </label>
                <div className="flex justify-end md:col-span-2">
                  {selectedSubject.subject_type === "ACCOUNT" ? (
                    <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.account_subject.manage">
                      <button type="submit" disabled={busyAction !== null || detailsLoading} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
                        {busyAction === "save-subject" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />} Save Account details
                      </button>
                    </EntitlementActionGate>
                  ) : (
                    <button type="submit" disabled={busyAction !== null || detailsLoading} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
                      {busyAction === "save-subject" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />} Save subject details
                    </button>
                  )}
                </div>
              </form>
              </PTLOperationPendingGate>
            </SectionCard>

            <SectionCard title="Subject lifecycle" description="Activation is an explicit, audited internal eligibility transition. It is separate from publication and recipient-access governance.">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
                <div>
                  <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">Current lifecycle status</div>
                  <div className="mt-1 text-sm font-semibold text-slate-950">{formatPtlDisplayLabel(selectedSubject.profile_status)}</div>
                </div>
                <div className="text-xs text-slate-500">Profile version {selectedSubject.version}</div>
              </div>
              {selectedSubject.profile_status === "DRAFT" ? (
                <div className="mt-3 space-y-3">
                  <p className="text-xs leading-5 text-slate-600">Activating this subject makes it selectable for internal Allocator Due Diligence Report generation. It does not publish the profile, create a recipient grant, approve disclosure, or enable external access.</p>
                  <label className="block space-y-1 text-xs font-medium text-slate-700">
                    Activation reason <span className="font-normal text-slate-400">(required, maximum 2,000 characters)</span>
                    <textarea
                      rows={3}
                      maxLength={2000}
                      required
                      value={activationReason}
                      onChange={(event) => setActivationReason(event.target.value)}
                      placeholder="Record why this institution, fund or strategy is ready for internal report eligibility."
                      className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm"
                    />
                  </label>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-[11px] text-slate-500">The transition records the acting user, previous and new versions, and this reason in workspace audit history.</p>
                    <button
                      type="button"
                      onClick={() => void activateSelectedSubject()}
                      disabled={busyAction !== null || detailsLoading || activationReason.trim().length === 0}
                      className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      {busyAction === "activate-subject" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />} Activate for internal reporting
                    </button>
                  </div>
                </div>
              ) : selectedSubject.profile_status === "ACTIVE" ? (
                <p className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-900">This subject is active and eligible for the Active PTL subject selector, subject to the report&apos;s remaining validation requirements. Publication and external access remain separately governed.</p>
              ) : (
                <p className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-600">Archived subjects cannot be activated through this operation. No reactivation or unarchive transition is provided here.</p>
              )}
            </SectionCard>


            <SectionCard title="Subject relationships" description="Relationships are directed and effective-dated. Ending one preserves its historical record.">
              <PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Profile relationship creation">
              <form onSubmit={addRelationship} className="grid gap-3 md:grid-cols-3">
                <label className="space-y-1 text-xs font-medium text-slate-700">
                  Related subject
                  <select value={targetSubjectId} onChange={(event) => { setTargetSubjectId(event.target.value); setRelationshipType(""); }} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm">
                    <option value="">Select subject</option>
                    {availableTargets.map((target) => <option key={target.subject_id} value={target.subject_id}>{subjectTypeLabel(target.subject_type)} · {target.display_name}</option>)}
                  </select>
                </label>
                <label className="space-y-1 text-xs font-medium text-slate-700">
                  Relationship
                  <select value={relationshipType} onChange={(event) => setRelationshipType(event.target.value)} disabled={relationshipOptions.length === 0} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm disabled:bg-slate-50">
                    <option value="">Select relationship</option>
                    {relationshipOptions.map((item) => <option key={item} value={item}>{relationshipLabel(item)}</option>)}
                  </select>
                </label>
                <label className="space-y-1 text-xs font-medium text-slate-700">
                  Effective from
                  <input type="date" required value={relationshipEffectiveFrom} onChange={(event) => setRelationshipEffectiveFrom(event.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm" />
                </label>
                <div className="flex justify-end md:col-span-3">
                  <button type="submit" disabled={!relationshipType || busyAction !== null} className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                    <GitBranch className="h-3.5 w-3.5" /> Add relationship
                  </button>
                </div>
              </form>
              </PTLOperationPendingGate>
              <div className="mt-4 space-y-2">
                {relationships.length === 0 ? <p className="rounded-xl border border-dashed border-slate-300 px-3 py-5 text-center text-xs text-slate-500">No relationships recorded for this subject.</p> : relationships.map((relation) => {
                  const source = subjects.find((item) => item.subject_id === relation.source_subject_id);
                  const target = subjects.find((item) => item.subject_id === relation.target_subject_id);
                  const active = relation.status === "ACTIVE";
                  return (
                    <div key={relation.relationship_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-3">
                      <div className="min-w-0">
                        <div className="text-xs font-semibold text-slate-900">{source?.display_name ?? "Subject"} <ArrowRight className="mx-1 inline h-3 w-3 text-slate-400" /> {target?.display_name ?? "Subject"}</div>
                        <div className="mt-1 text-[11px] text-slate-500">{relationshipLabel(relation.relationship_type)} · {formatDate(relation.effective_from)} to {formatDate(relation.effective_to)}</div>
                      </div>
                      {active ? <button type="button" onClick={() => void closeRelationship(relation.relationship_id)} disabled={busyAction !== null} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">End relationship today</button> : <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Ended</span>}
                    </div>
                  );
                })}
              </div>
            </SectionCard>

            <SectionCard title="Profile section selection" description="Choose the sections that belong in this internal draft. These selections do not determine who can access them.">
              {configuration ? (
                <>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {configuration.available_sections.map((section) => {
                      const checked = includedSections.includes(section);
                      return (
                        <label key={section} className="flex cursor-pointer items-start gap-2 rounded-xl border border-slate-200 px-3 py-2.5 text-xs text-slate-700 hover:bg-slate-50">
                          <input type="checkbox" checked={checked} onChange={(event) => {
                            if (event.target.checked) {
                              setIncludedSections((old) => [...old, section]);
                              setSectionOrder((old) => [...old, section]);
                            } else {
                              setIncludedSections((old) => old.filter((item) => item !== section));
                              setSectionOrder((old) => old.filter((item) => item !== section));
                            }
                          }} className="mt-0.5 rounded border-slate-300" />
                          <span>{SECTION_LABELS[section] ?? formatPtlDisplayLabel(section)}</span>
                        </label>
                      );
                    })}
                  </div>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] text-slate-500">Configuration version {configuration.version}</span>
                    {selectedSubject.subject_type === "ACCOUNT" ? (
                      <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.account_subject.manage">
                        <PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Account profile configuration changes">
                          <button type="button" onClick={() => void saveConfiguration()} disabled={busyAction !== null} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
                            {busyAction === "save-configuration" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />} Save section selection
                          </button>
                        </PTLOperationPendingGate>
                      </EntitlementActionGate>
                    ) : (
                      <PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Profile configuration changes">
                        <button type="button" onClick={() => void saveConfiguration()} disabled={busyAction !== null} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
                          {busyAction === "save-configuration" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />} Save section selection
                        </button>
                      </PTLOperationPendingGate>
                    )}
                  </div>
                </>
              ) : <div className="text-xs text-slate-500">{detailsLoading ? "Loading profile configuration…" : "Profile configuration is unavailable."}</div>}
            </SectionCard>

            {selectedSubject.subject_type === "INSTITUTION" ? (
              <PTLOwnershipStructureWorkspace workspaceId={workspaceId} subjectId={selectedSubject.subject_id} />
            ) : null}

            <SectionCard title="Internal publication draft" description="A draft is a workspace working record. Snapshot creation preserves the current profile version but does not publish it.">
              {drafts.length === 0 ? (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-slate-300 p-4">
                  <div>
                    <div className="text-sm font-semibold text-slate-900">No publication draft</div>
                    <p className="mt-1 text-xs text-slate-500">Create an internal draft candidate for this profile subject.</p>
                  </div>
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.profile.publish">
                    <button type="button" onClick={() => void createDraft()} disabled={busyAction !== null} className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                      {busyAction === "create-draft" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <FileClock className="h-3.5 w-3.5" />} Create draft
                    </button>
                  </EntitlementActionGate>
                  </EntitlementActionGate>
                </div>
              ) : drafts.map((draft) => (
                <div key={draft.publication_id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{formatPtlDisplayLabel(draft.lifecycle_state)} · {formatPtlDisplayLabel(draft.publication_type)}</div>
                      <div className="mt-1 text-sm font-semibold text-slate-950">Internal profile draft</div>
                      <div className="mt-1 text-[11px] text-slate-500">Draft ID {draft.publication_id}</div>
                    </div>
                    <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                      <button type="button" onClick={() => void createSnapshot(draft.publication_id)} disabled={busyAction !== null} className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">
                        {busyAction === "create-snapshot" ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Camera className="h-3.5 w-3.5" />} Capture draft snapshot
                      </button>
                    </EntitlementActionGate>
                  </div>
                  <div className="mt-3 grid gap-2 sm:grid-cols-3">
                    <div className="rounded-lg bg-slate-50 px-3 py-2"><div className="text-[10px] text-slate-500">Draft snapshot version</div><div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{draft.publication_version}</div></div>
                    <div className="rounded-lg bg-slate-50 px-3 py-2"><div className="text-[10px] text-slate-500">Source profile version</div><div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{draft.source_profile_version ?? "Not captured"}</div></div>
                    <div className="rounded-lg bg-slate-50 px-3 py-2"><div className="text-[10px] text-slate-500">External access</div><div className="mt-1 text-sm font-semibold text-slate-900">Disabled</div></div>
                  </div>
                  {draft.latest_snapshot ? (
                    <div className="mt-3 break-all rounded-lg border border-slate-200 px-3 py-2 text-[11px] leading-5 text-slate-600">
                      <span className="font-semibold text-slate-800">Latest immutable draft preview · </span>
                      v{draft.latest_snapshot.publication_version} · SHA-256 {draft.latest_snapshot.snapshot_sha256}
                    </div>
                  ) : <p className="mt-3 text-xs text-slate-500">No draft snapshot has been captured yet.</p>}
                </div>
              ))}
            </SectionCard>
          </div>
        ) : (
          <div className="flex min-h-80 flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white px-5 text-center">
            <CircleAlert className="h-7 w-7 text-slate-400" />
            <h2 className="mt-3 text-sm font-semibold text-slate-900">Select a profile subject</h2>
            <p className="mt-1 max-w-sm text-xs leading-5 text-slate-500">Choose an institution, fund or strategy from the list, or create the first subject.</p>
          </div>
        )}
      </div>

      <SectionCard
        title="Institutional Profile Access"
        description="After creating and completing a subject’s Profile Foundation workflow, open its dedicated internal presentation. The shared workspace PTL register includes institutions, funds, strategies and accounts; this access point does not create a second profile record."
      >
        <div className="flex flex-col gap-3 rounded-xl border border-blue-200 bg-gradient-to-r from-slate-950 to-blue-950 p-4 text-white sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-xs font-semibold"><ShieldCheck className="h-4 w-4 text-cyan-300" /> Open an established profile</div>
            <p className="mt-1 max-w-2xl text-[11px] leading-5 text-blue-100">Browse existing institutions, funds, strategies and accounts, inspect their governed subject context, and open any ACTIVE subject in its internal profile presentation.</p>
            <div className="mt-2 flex flex-wrap gap-2 text-[10px] font-semibold text-blue-100" aria-label="Profile subject counts">
              <span className="rounded-full border border-white/20 px-2.5 py-1">{subjectCounts.institution} institutions</span>
              <span className="rounded-full border border-white/20 px-2.5 py-1">{subjectCounts.fund} funds</span>
              <span className="rounded-full border border-white/20 px-2.5 py-1">{subjectCounts.strategy} strategies</span>
              <span className="rounded-full border border-violet-200/40 bg-violet-400/10 px-2.5 py-1 text-violet-100">{subjectCounts.account} accounts</span>
            </div>
          </div>
          <a
            href={`/workspace/${workspaceId}/public-trust-layer/institutional-profile-access`}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-white px-4 py-2.5 text-xs font-semibold text-slate-950 shadow-sm hover:bg-blue-50"
          >
            Open Institutional Profile Access <ArrowRight className="h-3.5 w-3.5" />
          </a>
        </div>
      </SectionCard>
      <footer className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[11px] leading-5 text-slate-600">
        <div className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" /><p>Profile review depth is separate from audience permissions. Publication approval, recipient grants and external access remain governed by their dedicated PTL controls.</p></div>
      </footer>
    </div>
  );
}
