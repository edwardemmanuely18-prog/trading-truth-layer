"use client";

import { useEffect, useMemo, useState, type FormEvent } from "react";
import Link from "next/link";
import {
  api,
  institutionalEvidenceConnectivityApi,
  institutionalSystemConnectivityApi,
  type InstitutionalAccount,
  type InstitutionalProfile,
  type InstitutionalSystemConnection,
  type UCSClaimLibraryRecord,
} from "@/lib/api";
import {
  institutionalInvestigationV2Api,
  makeIISIdempotencyKey,
  formatIISLabel,
  type IISIntakeRecord,
} from "@/lib/institutional-investigation-v2-api";
import {
  classifyIISFailure,
  getIISFailureMessage,
  IISAccessDeniedState,
  IISAuthenticationState,
} from "../shared/IISStates";
import IISActionButton from "../shared/IISActionButton";
import {
  getPTLRelationshipGraph,
  listPTLSubjects,
  type PTLSubject,
} from "@/lib/public-trust-layer-api";
import {
  buildIISRelatedPTLSubjectOptions,
  type IISRelatedPTLSubjectOption,
} from "./iisRelatedSubjectOptions";

const inputClass =
  "mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500";
const labelClass = "block text-xs font-semibold text-slate-700";
const sectionLabelClass = "text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400";

const CASE_TYPES = [
  { value: "INSTITUTIONAL_REVIEW", label: "Institutional review" },
  { value: "CLAIM_REVIEW", label: "Claim-related concern" },
  { value: "EVIDENCE_REVIEW", label: "Evidence-related concern" },
  { value: "FINANCIAL_REVIEW", label: "Financial or valuation concern" },
  { value: "STRATEGY_REVIEW", label: "Strategy or portfolio concern" },
  { value: "MARKET_EVENT_REVIEW", label: "Market-event concern" },
  { value: "FINANCING_LIQUIDITY_REVIEW", label: "Financing or liquidity concern" },
  { value: "RISK_OPERATIONAL_REVIEW", label: "Risk or operational concern" },
  { value: "GOVERNANCE_REVIEW", label: "Governance concern" },
  { value: "TRANSPARENCY_INTEGRITY_REVIEW", label: "Transparency or integrity concern" },
  { value: "TRUST_INTELLIGENCE_REVIEW", label: "Trust Intelligence referral" },
  { value: "OTHER", label: "Other / not yet categorized" },
] as const;

const SUBJECT_TYPES = [
  { value: "INSTITUTION", label: "Institution" },
  { value: "ACCOUNT", label: "Account" },
  { value: "CLAIM", label: "Claim" },
] as const;

const REFERRAL_REASONS = [
  { value: "REPORTED_DISCREPANCY", label: "Reported discrepancy between sources or records" },
  { value: "EVIDENCE_LIMITATION", label: "Evidence gap or limitation" },
  { value: "FINANCIAL_CONCERN", label: "Financial, valuation or reconciliation concern" },
  { value: "STRATEGY_PORTFOLIO_CONCERN", label: "Strategy, portfolio or exposure concern" },
  { value: "MARKET_FINANCING_EVENT", label: "Market, financing or liquidity event" },
  { value: "RISK_OPERATIONAL_CONCERN", label: "Risk, operational or control concern" },
  { value: "GOVERNANCE_INTEGRITY_CONCERN", label: "Governance, transparency or integrity concern" },
  { value: "TRUST_INTELLIGENCE_SIGNAL", label: "Trust Intelligence signal or referral" },
  { value: "OTHER", label: "Other / not yet determined" },
] as const;

const LIMITATION_OPTIONS = [
  { value: "REPORTING_PERIOD_NOT_CONFIRMED", label: "Reporting period not confirmed" },
  { value: "SOURCE_DOCUMENTS_NOT_SUPPLIED", label: "Source documents not supplied" },
  { value: "CANONICAL_EVIDENCE_NOT_LINKED", label: "Canonical Evidence Registry records not linked" },
  { value: "SOURCE_INDEPENDENCE_NOT_ASSESSED", label: "Source independence not assessed" },
  { value: "MEASUREMENT_BASIS_MAY_DIFFER", label: "Reporting units or measurement basis may differ" },
  { value: "INDEPENDENT_CORROBORATION_UNAVAILABLE", label: "Independent corroboration unavailable" },
  { value: "CANONICAL_CLAIM_NOT_LINKED", label: "Canonical claim or snapshot not linked" },
] as const;

const SCREENING_QUESTION_OPTIONS = [
  "What is established, and what remains unresolved?",
  "Which reporting period and source records are relevant?",
  "What additional information may be required for triage?",
] as const;

function lines(value: string): string[] {
  return value
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function toggleValue(current: string[], value: string): string[] {
  return current.includes(value)
    ? current.filter((item) => item !== value)
    : [...current, value];
}

export default function InvestigationIntakeForm({
  workspaceId,
  onCreated,
}: {
  workspaceId: number;
  onCreated: (intake: IISIntakeRecord) => void;
}) {
  const [caseType, setCaseType] = useState<(typeof CASE_TYPES)[number]["value"]>("INSTITUTIONAL_REVIEW");
  const [classification, setClassification] = useState<"INTERNAL" | "CONFIDENTIAL" | "RESTRICTED">("CONFIDENTIAL");
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [referralReason, setReferralReason] = useState<(typeof REFERRAL_REASONS)[number]["value"]>("REPORTED_DISCREPANCY");
  const [purposeDetail, setPurposeDetail] = useState("");
  const [subjectType, setSubjectType] = useState<(typeof SUBJECT_TYPES)[number]["value"]>("INSTITUTION");
  const [subjectId, setSubjectId] = useState("");
  const [reportedSubjectLabel, setReportedSubjectLabel] = useState("");
  const [institutionalAccounts, setInstitutionalAccounts] = useState<InstitutionalAccount[]>([]);
  const [iecProfiles, setIecProfiles] = useState<InstitutionalProfile[]>([]);
  const [iecProfileId, setIecProfileId] = useState("");
  const [iecSystems, setIecSystems] = useState<InstitutionalSystemConnection[]>([]);
  const [iecProfilesLoading, setIecProfilesLoading] = useState(false);
  const [iecSystemsLoading, setIecSystemsLoading] = useState(false);
  const [iecSourceContextError, setIecSourceContextError] = useState("");
  const [selectedParentConnectionIds, setSelectedParentConnectionIds] = useState<string[]>([]);
  const [ptlInstitutionSubjectId, setPtlInstitutionSubjectId] = useState("");
  const [relatedPTLSubjects, setRelatedPTLSubjects] = useState<IISRelatedPTLSubjectOption[]>([]);
  const [relatedPTLSubjectsLoading, setRelatedPTLSubjectsLoading] = useState(false);
  const [relatedPTLSubjectsError, setRelatedPTLSubjectsError] = useState("");
  const [relatedPTLGraphTruncated, setRelatedPTLGraphTruncated] = useState(false);
  const [selectedRelatedSubjectIds, setSelectedRelatedSubjectIds] = useState<string[]>([]);
  const [accountsLoading, setAccountsLoading] = useState(false);
  const [accountsError, setAccountsError] = useState("");
  const [claimLinkEnabled, setClaimLinkEnabled] = useState(false);
  const [claimIdText, setClaimIdText] = useState("");
  const [claimVersionText, setClaimVersionText] = useState("");
  const [snapshotId, setSnapshotId] = useState("");
  const [claimSearch, setClaimSearch] = useState("");
  const [claimResults, setClaimResults] = useState<UCSClaimLibraryRecord[]>([]);
  const [claimsLoading, setClaimsLoading] = useState(false);
  const [claimsError, setClaimsError] = useState("");
  const [selectedClaim, setSelectedClaim] = useState<UCSClaimLibraryRecord | null>(null);
  const [claimHydrating, setClaimHydrating] = useState(false);
  const [claimSnapshotMessage, setClaimSnapshotMessage] = useState("");
  const [claimSnapshotAvailable, setClaimSnapshotAvailable] = useState(false);
  const [selectedQuestions, setSelectedQuestions] = useState<string[]>([]);
  const [customQuestionsText, setCustomQuestionsText] = useState("");
  const [selectedLimitations, setSelectedLimitations] = useState<string[]>([]);
  const [customLimitationsText, setCustomLimitationsText] = useState("");
  const [showQuestionOptions, setShowQuestionOptions] = useState(false);
  const [showContextPreview, setShowContextPreview] = useState(false);
  const [error, setError] = useState("");
  const [submitFailure, setSubmitFailure] = useState<unknown>(null);
  const [submitting, setSubmitting] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState(() => makeIISIdempotencyKey("create-intake"));

  useEffect(() => {
    if (subjectType !== "ACCOUNT") return;
    let active = true;
    setAccountsLoading(true);
    setAccountsError("");
    api.getInstitutionalAccounts(workspaceId)
      .then((response) => {
        if (active) setInstitutionalAccounts(
          Array.isArray(response.accounts)
            ? response.accounts.filter((account) => String(account.identity_state || "").toUpperCase() === "VERIFIED")
            : [],
        );
      })
      .catch((cause) => {
        if (active) setAccountsError(cause instanceof Error ? cause.message : "Institutional account records could not be loaded.");
      })
      .finally(() => { if (active) setAccountsLoading(false); });
    return () => { active = false; };
  }, [subjectType, workspaceId]);

  useEffect(() => {
    let active = true;
    setIecProfilesLoading(true);
    setIecSourceContextError("");
    institutionalEvidenceConnectivityApi.listProfiles(workspaceId)
      .then((response) => {
        if (!active) return;
        const profiles = Array.isArray(response.profiles) ? response.profiles : [];
        setIecProfiles(profiles);
        setIecProfileId((current) =>
          current && profiles.some((profile) => profile.institutional_profile_id === current)
            ? current
            : "",
        );
      })
      .catch((cause) => {
        if (active) {
          setIecProfiles([]);
          setIecProfileId("");
          setIecSourceContextError(cause instanceof Error ? cause.message : "Registered IEC profiles could not be loaded.");
        }
      })
      .finally(() => { if (active) setIecProfilesLoading(false); });
    return () => { active = false; };
  }, [workspaceId]);

  useEffect(() => {
    if (!iecProfileId) {
      setIecSystems([]);
      setSelectedParentConnectionIds([]);
      setIecSystemsLoading(false);
      setIecSourceContextError("");
      return;
    }
    let active = true;
    setIecSystemsLoading(true);
    setIecSourceContextError("");
    institutionalSystemConnectivityApi.list(workspaceId, iecProfileId)
      .then((response) => {
        if (!active) return;
        const systems = Array.isArray(response.systems) ? response.systems : [];
        setIecSystems(systems);
        setSelectedParentConnectionIds((current) => current.filter((id) =>
          systems.some((system) => system.system_connection_id === id
            && !system.parent_system_connection_id
            && Boolean(system.last_test_at)
            && ["HEALTHY", "CAPABILITIES_DISCOVERED"].includes(String(system.state || "").toUpperCase())),
        ));
      })
      .catch((cause) => {
        if (active) {
          setIecSystems([]);
          setSelectedParentConnectionIds([]);
          setIecSourceContextError(cause instanceof Error ? cause.message : "Registered IEC parent connections could not be loaded.");
        }
      })
      .finally(() => { if (active) setIecSystemsLoading(false); });
    return () => { active = false; };
  }, [workspaceId, iecProfileId]);

  useEffect(() => {
    if (subjectType !== "INSTITUTION" || !iecProfileId) {
      setPtlInstitutionSubjectId("");
      setRelatedPTLSubjects([]);
      setSelectedRelatedSubjectIds([]);
      setRelatedPTLSubjectsError("");
      setRelatedPTLGraphTruncated(false);
      setRelatedPTLSubjectsLoading(false);
      return;
    }

    let active = true;
    setRelatedPTLSubjectsLoading(true);
    setRelatedPTLSubjectsError("");
    setRelatedPTLGraphTruncated(false);
    setPtlInstitutionSubjectId("");
    setRelatedPTLSubjects([]);
    setSelectedRelatedSubjectIds([]);

    void (async () => {
      const institutions: PTLSubject[] = [];
      let page = 1;
      let hasMore = true;
      while (hasMore && page <= 20) {
        const response = await listPTLSubjects(workspaceId, page, 100, "INSTITUTION");
        institutions.push(...(Array.isArray(response.items) ? response.items : []));
        hasMore = response.has_more === true;
        page += 1;
      }
      if (hasMore) {
        throw new Error("The PTL Institution register exceeds the supported lookup window. Narrow the workspace register before selecting related entities.");
      }

      const ptlInstitution = institutions.find((item) =>
        item.workspace_id === workspaceId
        && item.iec_institutional_profile_id === iecProfileId
        && item.subject_type === "INSTITUTION"
        && item.profile_status !== "ARCHIVED",
      );
      if (!ptlInstitution) {
        if (active) {
          setRelatedPTLSubjectsError(
            "This IEC profile is not yet linked to a canonical PTL Institution subject. Funds and Strategies cannot be selected until that PTL link exists.",
          );
        }
        return;
      }

      const graph = await getPTLRelationshipGraph(workspaceId, ptlInstitution.subject_id);
      const options = buildIISRelatedPTLSubjectOptions(ptlInstitution, graph);
      if (active) {
        setPtlInstitutionSubjectId(ptlInstitution.subject_id);
        setRelatedPTLSubjects(options);
        setRelatedPTLGraphTruncated(graph.scan?.truncated === true);
      }
    })()
      .catch((cause) => {
        if (active) {
          setPtlInstitutionSubjectId("");
          setRelatedPTLSubjects([]);
          setSelectedRelatedSubjectIds([]);
          setRelatedPTLSubjectsError(
            cause instanceof Error
              ? cause.message
              : "Canonical PTL Institution relationships could not be loaded.",
          );
        }
      })
      .finally(() => {
        if (active) setRelatedPTLSubjectsLoading(false);
      });

    return () => {
      active = false;
    };
  }, [subjectType, workspaceId, iecProfileId]);

  function toggleRelatedPTLSubject(subjectId: string) {
    setSelectedRelatedSubjectIds((current) => {
      if (current.includes(subjectId)) {
        return current.filter((item) => item !== subjectId);
      }
      if (current.length >= 50) {
        setRelatedPTLSubjectsError("An institution intake may reference at most 50 verified PTL Funds or Strategies.");
        return current;
      }
      setRelatedPTLSubjectsError("");
      return [...current, subjectId];
    });
  }

  const eligibleParentConnections = useMemo(
    () => iecSystems.filter((system) =>
      !system.parent_system_connection_id
      && Boolean(system.last_test_at)
      && ["HEALTHY", "CAPABILITIES_DISCOVERED"].includes(String(system.state || "").toUpperCase()),
    ),
    [iecSystems],
  );

  function toggleParentConnection(connectionId: string) {
    setSelectedParentConnectionIds((current) => {
      if (current.includes(connectionId)) return current.filter((item) => item !== connectionId);
      if (current.length >= 20) {
        setIecSourceContextError("An intake may reference at most 20 registered IEC parent APIs.");
        return current;
      }
      setIecSourceContextError("");
      return [...current, connectionId];
    });
  }

  async function searchCanonicalClaims() {
    setClaimsLoading(true);
    setClaimsError("");
    try {
      const response = await api.getUcsV2ClaimLibrary(workspaceId, {
        search: claimSearch,
        pageSize: 50,
        sort: "NEWEST",
      });
      setClaimResults((response.claims || []).filter((record) => Number.isSafeInteger(record.id) && Number(record.id) > 0));
    } catch (cause) {
      setClaimsError(cause instanceof Error ? cause.message : "The canonical Claim Library could not be searched.");
    } finally {
      setClaimsLoading(false);
    }
  }

  async function selectCanonicalClaim(record: UCSClaimLibraryRecord) {
    if (!record.id || !Number.isSafeInteger(record.id) || record.id < 1) {
      setClaimsError("The selected Claim Library entry does not contain a valid canonical claim ID.");
      return;
    }
    setSelectedClaim(record);
    setClaimIdText(String(record.id));
    setClaimVersionText(String(record.version_number));
    setSnapshotId("");
    setClaimSnapshotAvailable(false);
    setClaimSnapshotMessage("");
    setClaimsError("");
    if (subjectType === "CLAIM") {
      setSubjectId(String(record.id));
      setReportedSubjectLabel(record.name || "");
    }
    setClaimHydrating(true);
    try {
      const canonical = await api.getUcsV2Claim(workspaceId, record.id, record.claim_type, record.version_number, true);
      const snapshotAvailable = canonical.metadata?.snapshot_available === true;
      const exactSnapshotId = typeof canonical.state?.snapshot_id === "string" ? canonical.state.snapshot_id.trim() : "";
      if (snapshotAvailable && exactSnapshotId) {
        setSnapshotId(exactSnapshotId);
        setClaimSnapshotAvailable(true);
        setClaimSnapshotMessage(`Exact materialized snapshot resolved for ${record.name}, version ${record.version_number}.`);
      } else {
        setClaimSnapshotAvailable(false);
        setClaimSnapshotMessage(`Claim ${record.id}, version ${record.version_number} exists, but its exact composite snapshot is not currently available. Materialize this exact version through Claim Operations before linking it to an intake.`);
      }
    } catch (cause) {
      setClaimSnapshotAvailable(false);
      setClaimSnapshotMessage(cause instanceof Error ? cause.message : "The selected claim version could not be resolved.");
    } finally {
      setClaimHydrating(false);
    }
  }

  const generatedScope = useMemo(
    () => ({
      context_type: "IIS_INTAKE_SCREENING",
      lifecycle_stage: "PRE_AUTHORIZATION",
      scope_status: "NOT_ESTABLISHED",
      approved_investigative_scope: false,
      referral_reason_code: referralReason,
    }),
    [referralReason],
  );

  const evidenceLimitations = useMemo(() => {
    const selected = selectedLimitations.map((value) => {
      const option = LIMITATION_OPTIONS.find((item) => item.value === value);
      return option?.label ?? value;
    });
    return [...selected, ...lines(customLimitationsText)];
  }, [selectedLimitations, customLimitationsText]);

  const initialQuestions = useMemo(
    () => [...selectedQuestions, ...lines(customQuestionsText)],
    [selectedQuestions, customQuestionsText],
  );

  const selectedReasonLabel = REFERRAL_REASONS.find((item) => item.value === referralReason)?.label ?? "Other / not yet determined";
  const claimLinkRequired = claimLinkEnabled || subjectType === "CLAIM";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSubmitFailure(null);

    if (!subjectId.trim() && !reportedSubjectLabel.trim()) {
      setError("Select a canonical subject ID or enter the reported subject name so the intake can retain it as PENDING.");
      return;
    }
    if (subjectType === "CLAIM" && !subjectId.trim()) {
      setError("A Claim subject must be selected from the canonical Claim Library; a reported label cannot replace its canonical claim ID.");
      return;
    }
    if (referralReason === "OTHER" && purposeDetail.trim().length < 8) {
      setError("Add a short explanation when the referral reason is Other.");
      return;
    }

    let claimId: number | undefined;
    let claimVersion: number | undefined;
    if (claimLinkRequired) {
      claimId = claimIdText.trim() ? Number(claimIdText) : undefined;
      claimVersion = claimVersionText.trim() ? Number(claimVersionText) : undefined;
      if (claimId === undefined || claimVersion === undefined || !snapshotId.trim() || !claimSnapshotAvailable || !selectedClaim) {
        setError("Select an existing canonical claim and resolve its exact materialized snapshot before creating a claim-linked intake. If no snapshot exists, materialize that version in Claim Operations first.");
        return;
      }
      if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(claimVersion) || claimVersion < 1) {
        setError("Claim ID and claim version must be positive integers.");
        return;
      }
    }

    if (initialQuestions.length > 100 || evidenceLimitations.length > 100) {
      setError("Initial questions and evidence limitations are each limited to 100 entries.");
      return;
    }
    if ([...initialQuestions, ...evidenceLimitations].some((item) => item.length > 2_000)) {
      setError("Each initial question or evidence limitation must be 2,000 characters or fewer.");
      return;
    }

    const purpose = `Referral reason: ${selectedReasonLabel}.${purposeDetail.trim() ? ` ${purposeDetail.trim()}` : ""}`;
    if (purpose.length < 8 || purpose.length > 2_000) {
      setError("The referral purpose must contain between 8 and 2,000 characters.");
      return;
    }

    setSubmitting(true);
    try {
      const response = await institutionalInvestigationV2Api.createIntake(workspaceId, {
        intake_source: "INTERNAL_USER",
        case_type: caseType,
        title: title.trim(),
        summary: summary.trim(),
        purpose,
        classification,
        subject_reference: {
          type: subjectType,
          ...(subjectId.trim() ? { id: subjectId.trim() } : {}),
          ...(reportedSubjectLabel.trim() ? { reported_label: reportedSubjectLabel.trim() } : {}),
          ...(subjectType === "INSTITUTION" && selectedRelatedSubjectIds.length > 0
            ? { related_subject_ids: selectedRelatedSubjectIds }
            : {}),
        },
        ...(selectedParentConnectionIds.length > 0
          ? { iec_source_context: { institutional_profile_id: iecProfileId, parent_system_connection_ids: selectedParentConnectionIds } }
          : {}),
        scope: generatedScope,
        ...(claimLinkRequired && claimId !== undefined && claimVersion !== undefined
          ? { claim_id: claimId, claim_version: claimVersion, composite_snapshot_id: snapshotId.trim() }
          : {}),
        initial_questions: initialQuestions,
        evidence_limitations: evidenceLimitations,
        idempotency_key: idempotencyKey,
      });
      onCreated(response.intake);
      setTitle("");
      setSummary("");
      setPurposeDetail("");
      setSubjectId("");
      setReportedSubjectLabel("");
      setIecProfileId("");
      setIecSystems([]);
      setIecSystemsLoading(false);
      setIecSourceContextError("");
      setSelectedParentConnectionIds([]);
      setPtlInstitutionSubjectId("");
      setRelatedPTLSubjects([]);
      setRelatedPTLSubjectsLoading(false);
      setRelatedPTLSubjectsError("");
      setRelatedPTLGraphTruncated(false);
      setSelectedRelatedSubjectIds([]);
      setClaimLinkEnabled(false);
      setClaimIdText("");
      setClaimVersionText("");
      setSnapshotId("");
      setSelectedClaim(null);
      setClaimResults([]);
      setClaimSearch("");
      setClaimSnapshotAvailable(false);
      setClaimSnapshotMessage("");
      setSelectedQuestions([]);
      setCustomQuestionsText("");
      setSelectedLimitations([]);
      setCustomLimitationsText("");
      setShowQuestionOptions(false);
      setShowContextPreview(false);
      setIdempotencyKey(makeIISIdempotencyKey("create-intake"));
    } catch (submitError) {
      setSubmitFailure(submitError);
      setError(getIISFailureMessage(submitError));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className={sectionLabelClass}>New matter · IIS-01</div>
          <h2 className="mt-1 text-lg font-semibold text-slate-950">Create investigation intake</h2>
          <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">
            Capture the reported concern and enough context for triage. Intake creation does not create a formal case or approve investigative scope; an authorized triage decision creates a case pending authority.
          </p>
        </div>
        <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-slate-600">Internal intake</span>
      </div>

      <form onSubmit={submit} className="mt-5 space-y-5">
        <section className="space-y-3" aria-labelledby="iis-intake-matter-heading">
          <div>
            <div className={sectionLabelClass}>01 · Matter details</div>
            <h3 id="iis-intake-matter-heading" className="mt-1 text-sm font-semibold text-slate-900">What has been reported?</h3>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <label className={labelClass}>
              Matter category
              <select className={inputClass} value={caseType} onChange={(event) => setCaseType(event.target.value as typeof caseType)} required>
                {CASE_TYPES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
            </label>
            <label className={labelClass}>
              Confidentiality classification
              <select className={inputClass} value={classification} onChange={(event) => setClassification(event.target.value as typeof classification)}>
                <option value="INTERNAL">Internal</option>
                <option value="CONFIDENTIAL">Confidential</option>
                <option value="RESTRICTED">Restricted</option>
              </select>
            </label>
          </div>
          <label className={labelClass}>
            Intake title
            <input className={inputClass} value={title} onChange={(event) => setTitle(event.target.value)} minLength={5} maxLength={300} required placeholder="Describe the matter in a few words" />
          </label>
          <label className={labelClass}>
            Reported concern and known facts
            <textarea className={inputClass} value={summary} onChange={(event) => setSummary(event.target.value)} minLength={12} maxLength={10_000} rows={3} required placeholder="What was reported? Include the facts presently known and what is still uncertain. Avoid stating an unverified allegation as an established fact." />
          </label>
          <div className="grid gap-3 md:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
            <label className={labelClass}>
              Reason for referral
              <select className={inputClass} value={referralReason} onChange={(event) => setReferralReason(event.target.value as typeof referralReason)} required>
                {REFERRAL_REASONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
            </label>
            <label className={labelClass}>
              Additional context <span className="font-normal text-slate-400">(optional)</span>
              <input className={inputClass} value={purposeDetail} onChange={(event) => setPurposeDetail(event.target.value)} maxLength={1_800} placeholder="Why may this matter warrant further assessment?" />
            </label>
          </div>
          <p className="text-[11px] leading-5 text-slate-500">TTL combines the selected referral reason and any explanation into the intake purpose field. Formal authority and mandate are established later, not here.</p>
        </section>

        <section className="space-y-3 border-t border-slate-100 pt-5" aria-labelledby="iis-intake-subject-heading">
          <div>
            <div className={sectionLabelClass}>02 · Subject and canonical references</div>
            <h3 id="iis-intake-subject-heading" className="mt-1 text-sm font-semibold text-slate-900">Who or what is the matter about?</h3>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className={labelClass}>
                Subject type
                <select className={inputClass} value={subjectType} onChange={(event) => {
                  const next = event.target.value as typeof subjectType;
                  const selectedInstitutionProfile = next === "INSTITUTION"
                    ? iecProfiles.find((profile) => profile.institutional_profile_id === iecProfileId)
                    : undefined;
                  setSubjectType(next);
                  setSubjectId(
                    next === "CLAIM" && selectedClaim?.id
                      ? String(selectedClaim.id)
                      : next === "INSTITUTION"
                        ? iecProfileId
                        : "",
                  );
                  setReportedSubjectLabel(
                    next === "CLAIM" && selectedClaim?.name
                      ? selectedClaim.name
                      : next === "INSTITUTION"
                        ? selectedInstitutionProfile?.legal_name || ""
                        : "",
                  );
                  setSelectedRelatedSubjectIds([]);
                  setAccountsError("");
                  if (next === "CLAIM") {
                    // A Claim primary subject cannot carry IEC source context.
                    // Clear it now so a previously selected Institution profile
                    // or parent API cannot leak into the Claim intake payload.
                    setIecProfileId("");
                    setIecSystems([]);
                    setIecSystemsLoading(false);
                    setSelectedParentConnectionIds([]);
                    setIecSourceContextError("");
                  }
                }} required>
                  {SUBJECT_TYPES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                </select>
              </label>
              {subjectType === "ACCOUNT" ? (
                <label className={labelClass}>
                  Registered institutional account
                  <select className={inputClass} value={subjectId} onChange={(event) => {
                    const nextId = event.target.value;
                    setSubjectId(nextId);
                    const selected = institutionalAccounts.find((account) => account.workspace_account_id === nextId);
                    setReportedSubjectLabel(selected ? (selected.account_name || selected.provider_name || "") : reportedSubjectLabel);
                  }} disabled={accountsLoading}>
                    <option value="">{accountsLoading ? "Loading account registry…" : "No canonical account selected yet"}</option>
                    {institutionalAccounts.map((account) => <option key={account.workspace_account_id} value={account.workspace_account_id}>{`${account.account_name || account.provider_name} · ${account.provider_account_id} · ${formatIISLabel(account.identity_state)}`}</option>)}
                  </select>
                </label>
              ) : subjectType === "CLAIM" ? (
                <div className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2.5">
                  <div className="text-[10px] font-bold uppercase tracking-wide text-blue-700">Canonical claim subject</div>
                  <div className="mt-1 break-all font-mono text-xs font-semibold text-slate-800">{subjectId || "Select a canonical claim below"}</div>
                  <p className="mt-1 text-[10px] leading-4 text-blue-800">The subject identifier is populated from the selected Claim Operations record.</p>
                </div>
              ) : subjectType === "INSTITUTION" ? (
                <div className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2.5">
                  <div className="text-[10px] font-bold uppercase tracking-wide text-blue-700">Canonical institution identity</div>
                  <div className="mt-1 break-all font-mono text-xs font-semibold text-slate-800">{subjectId || "Select an IEC institutional profile below"}</div>
                  <p className="mt-1 text-[10px] leading-4 text-blue-800">The IEC workspace profile is the canonical institution reference for this resolver. A parent API connection is separate source context and is not required to identify the profile.</p>
                </div>
              ) : null}
            </div>
            {subjectType === "ACCOUNT" ? (
              <div className="mt-2 text-[11px] leading-5 text-slate-500">
                {accountsLoading ? "Resolving verified workspace accounts from Institutional Source Topology…" : accountsError ? <span className="text-rose-700">{accountsError}</span> : institutionalAccounts.length ? "Only VERIFIED workspace account identities are selectable. The server rechecks the active Provider Connections / PSC binding before accepting the intake." : "No VERIFIED workspace accounts were returned. Reconcile the account through Institutional Source Topology before using it as an intake subject."}
              </div>
            ) : subjectType === "INSTITUTION" ? (
              <p className="mt-2 text-[11px] leading-5 text-slate-500">Select the exact institutional profile below to resolve this subject. Profile selection establishes institutional identity; optional registered parent APIs establish source context only.</p>
            ) : subjectType !== "CLAIM" ? (
              <p className="mt-2 text-[11px] leading-5 text-slate-500">The reported label is retained as a pending subject. A typed identifier cannot be treated as canonical until its owning TTL domain exposes a verified resolver.</p>
            ) : null}
            {subjectType !== "CLAIM" ? (
              <label className={`${labelClass} mt-3`}>
                Reported subject name / description {subjectId.trim() ? <span className="font-normal text-slate-400">(optional)</span> : <span className="text-rose-600">(required while canonical ID is unavailable)</span>}
                <input
                  className={inputClass}
                  value={reportedSubjectLabel}
                  onChange={(event) => setReportedSubjectLabel(event.target.value)}
                  maxLength={512}
                  placeholder="Name supplied in the referral or reported concern"
                  required={!subjectId.trim()}
                />
              </label>
            ) : null}
          </div>

          <div className="rounded-xl border border-slate-200 p-4">
            <div className={sectionLabelClass}>IEC · Registered source context</div>
            <h4 className="mt-1 text-xs font-semibold text-slate-900">Select existing parent API connections</h4>
            <p className="mt-1 text-[11px] leading-5 text-slate-500">This records source context for later governed review. IIS reads already-registered parent APIs and their registered child APIs; it does not test connections, discover new APIs, request grants or acquire evidence.</p>
            <div className="mt-3 grid gap-3 sm:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
              <label className={labelClass}>
                {subjectType === "INSTITUTION" ? "Canonical institution / IEC profile" : "IEC institutional source profile"}
                <select
                  className={inputClass}
                  value={iecProfileId}
                  disabled={iecProfilesLoading || iecProfiles.length === 0 || subjectType === "CLAIM"}
                  onChange={(event) => {
                    const nextProfileId = event.target.value;
                    setIecProfileId(nextProfileId);
                    setSelectedParentConnectionIds([]);
                    if (subjectType === "INSTITUTION") {
                      const profile = iecProfiles.find((item) => item.institutional_profile_id === nextProfileId);
                      setSubjectId(nextProfileId);
                      setReportedSubjectLabel(profile?.legal_name || "");
                      setSelectedRelatedSubjectIds([]);
                    }
                  }}
                >
                  <option value="">{iecProfilesLoading ? "Loading IEC profiles…" : "Select an IEC profile"}</option>
                  {iecProfiles.map((profile) => <option key={profile.institutional_profile_id} value={profile.institutional_profile_id}>{`${profile.legal_name} · ${profile.institutional_profile_id}`}</option>)}
                </select>
              </label>
              <div className="min-w-0">
                <div className={labelClass}>Registered parent API connections</div>
                <div className="mt-1 max-h-48 space-y-2 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50 p-2">
                  {iecProfilesLoading || iecSystemsLoading ? (
                    <p className="p-2 text-[11px] text-slate-500">Loading registered IEC connections…</p>
                  ) : eligibleParentConnections.length === 0 ? (
                    <p className="p-2 text-[11px] leading-5 text-slate-500">No tested, healthy parent API connections are registered in this profile. Register and test a parent API in IEC first, then reload the intake form.</p>
                  ) : eligibleParentConnections.map((parent) => {
                    const children = iecSystems.filter((system) => system.parent_system_connection_id === parent.system_connection_id);
                    const checked = selectedParentConnectionIds.includes(parent.system_connection_id);
                    return (
                      <label key={parent.system_connection_id} className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-200 bg-white p-2.5">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleParentConnection(parent.system_connection_id)}
                          className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-slate-900 focus:ring-slate-500"
                        />
                        <span className="min-w-0">
                          <span className="block break-words text-xs font-semibold text-slate-800">{parent.system_name}</span>
                          <span className="mt-0.5 block text-[10px] text-slate-500">{parent.vendor_name} · {formatIISLabel(parent.state)} · {children.length} registered child API(s)</span>
                          {children.length > 0 ? <span className="mt-1 block break-words text-[10px] leading-4 text-slate-500">{children.map((child) => child.system_name).join(" · ")}</span> : null}
                        </span>
                      </label>
                    );
                  })}
                </div>
                <p className="mt-1 text-[10px] text-slate-500">{selectedParentConnectionIds.length} of 20 parent API(s) selected. Selection records only registered connection references.</p>
              </div>
            </div>

            {subjectType === "INSTITUTION" ? (
              <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className={sectionLabelClass}>PTL · Institution relationships</div>
                    <h5 className="mt-1 text-xs font-semibold text-slate-900">Related Funds and Strategies</h5>
                    <p className="mt-1 max-w-2xl text-[11px] leading-5 text-slate-500">
                      Choose only canonical PTL Funds and Strategies connected to the selected institution by a current relationship. PTL remains the owner of these records; IIS records references only.
                    </p>
                  </div>
                  <span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[9px] font-semibold text-slate-600">
                    {selectedRelatedSubjectIds.length} / 50 selected
                  </span>
                </div>

                {relatedPTLSubjectsLoading ? (
                  <p className="mt-3 rounded-lg border border-slate-200 bg-white p-3 text-[11px] text-slate-500">
                    Resolving the PTL Institution and its current Fund / Strategy relationships…
                  </p>
                ) : relatedPTLSubjectsError ? (
                  <p role="alert" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">
                    {relatedPTLSubjectsError}
                  </p>
                ) : !ptlInstitutionSubjectId ? (
                  <p className="mt-3 rounded-lg border border-slate-200 bg-white p-3 text-[11px] leading-5 text-slate-500">
                    Select an IEC institutional profile above. A matching PTL Institution subject is required before related entities can be selected.
                  </p>
                ) : relatedPTLSubjects.length === 0 ? (
                  <p className="mt-3 rounded-lg border border-slate-200 bg-white p-3 text-[11px] leading-5 text-slate-500">
                    No current, non-archived PTL Funds or Strategies are linked to this institution. Nothing is created automatically.
                  </p>
                ) : (
                  <div className="mt-3 max-h-64 space-y-2 overflow-y-auto rounded-lg border border-slate-200 bg-white p-2">
                    {relatedPTLSubjects.map((related) => {
                      const checked = selectedRelatedSubjectIds.includes(related.subject_id);
                      return (
                        <label
                          key={related.subject_id}
                          className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-100 p-2.5 hover:bg-slate-50"
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleRelatedPTLSubject(related.subject_id)}
                            className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-slate-900 focus:ring-slate-500"
                          />
                          <span className="min-w-0 flex-1">
                            <span className="flex flex-wrap items-center gap-2">
                              <span className="break-words text-xs font-semibold text-slate-800">{related.display_name}</span>
                              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-slate-600">{related.subject_type}</span>
                              <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[9px] font-semibold text-emerald-800">{related.profile_status}</span>
                            </span>
                            <span className="mt-1 block text-[10px] text-slate-500">{related.relationship_label}</span>
                            <span className="mt-1 block break-all font-mono text-[9px] text-slate-400">{related.subject_id}</span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                )}
                {relatedPTLGraphTruncated ? (
                  <p className="mt-2 text-[10px] leading-4 text-amber-800">
                    The PTL graph reached its 500-edge read limit. The list may be incomplete; every selected ID is revalidated by IIS before it is accepted.
                  </p>
                ) : null}
                <p className="mt-2 text-[10px] text-slate-500">
                  Selection is optional. Only selected related-entity IDs are stored on this IIS intake.
                </p>
              </div>
            ) : null}

            {iecSourceContextError ? <p role="alert" className="mt-2 text-[11px] text-rose-700">{iecSourceContextError}</p> : null}
            {iecProfiles.length === 0 && !iecProfilesLoading && !iecSourceContextError ? <p className="mt-2 text-[11px] text-slate-500">No IEC profiles are registered for this workspace. You can still create the intake without IEC source context.</p> : null}
          </div>

          <div className="rounded-xl border border-slate-200 p-4">
            <label className="flex cursor-pointer items-start gap-3">
              <input
                type="checkbox"
                checked={claimLinkRequired}
                disabled={subjectType === "CLAIM"}
                onChange={(event) => {
                  if (subjectType === "CLAIM") return;
                  const enabled = event.target.checked;
                  setClaimLinkEnabled(enabled);
                  setError("");
                  if (!enabled) {
                    setSelectedClaim(null);
                    setClaimIdText("");
                    setClaimVersionText("");
                    setSnapshotId("");
                    setClaimSnapshotAvailable(false);
                    setClaimSnapshotMessage("");
                  }
                }}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-500"
              />
              <span>
                <span className="block text-xs font-semibold text-slate-800">Link an exact canonical claim and snapshot</span>
                <span className="mt-1 block text-[11px] leading-5 text-slate-500">Optional unless the subject type is Claim. TTL searches the canonical Claim Library and resolves the selected version and its existing snapshot. It never creates or materializes a snapshot during intake.</span>
              </span>
            </label>
            {(claimLinkEnabled || subjectType === "CLAIM") ? (
              <div className="mt-4 space-y-3">
                <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_auto]">
                  <label className={labelClass}>
                    Search Claim Operations / UCS
                    <input className={inputClass} value={claimSearch} onChange={(event) => setClaimSearch(event.target.value)} maxLength={200} placeholder="Search claim name or institutional question" onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); void searchCanonicalClaims(); } }} />
                  </label>
                  <div className="flex items-end">
                    <IISActionButton type="button" onClick={() => void searchCanonicalClaims()} pending={claimsLoading} pendingLabel="Searching claims…" className="inline-flex min-h-10 w-full items-center justify-center gap-2 rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-wait disabled:opacity-60 md:w-auto">Search claims</IISActionButton>
                  </div>
                </div>
                {claimsError ? <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-800">{claimsError}</p> : null}
                {claimResults.length > 0 ? (
                  <label className={labelClass}>
                    Select canonical claim version
                    <select className={inputClass} value={selectedClaim ? `${selectedClaim.id}:${selectedClaim.version_number}:${selectedClaim.claim_type}` : ""} onChange={(event) => {
                      const selected = claimResults.find((item) => `${item.id}:${item.version_number}:${item.claim_type}` === event.target.value);
                      if (selected) void selectCanonicalClaim(selected);
                    }}>
                      <option value="">Choose a claim and exact version</option>
                      {claimResults.map((item) => <option key={`${item.id}:${item.version_number}:${item.claim_type}`} value={`${item.id}:${item.version_number}:${item.claim_type}`}>{`${item.name} · ${item.claim_type} · v${item.version_number} · ${formatIISLabel(item.lifecycle)}`}</option>)}
                    </select>
                  </label>
                ) : claimsLoading ? null : <p className="text-[11px] text-slate-500">Search the canonical Claim Library to choose an existing claim. No claim identifier is generated by IIS.</p>}
                {selectedClaim ? (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Selected canonical claim</div>
                        <div className="mt-1 text-sm font-semibold text-slate-900">{selectedClaim.name}</div>
                        <div className="mt-1 text-[10px] text-slate-500">Claim {selectedClaim.id} · {selectedClaim.claim_type} · Version {selectedClaim.version_number}</div>
                      </div>
                      <span className={`rounded-md px-2 py-1 text-[9px] font-bold uppercase tracking-wide ${claimHydrating ? "bg-blue-50 text-blue-700" : claimSnapshotAvailable ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>{claimHydrating ? "Resolving snapshot" : claimSnapshotAvailable ? "Snapshot resolved" : "Snapshot unavailable"}</span>
                    </div>
                    <div className="mt-3 grid gap-2 sm:grid-cols-3">
                      <div className="rounded-lg border border-slate-200 bg-white p-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Canonical claim ID</div><div className="mt-1 font-mono text-[11px] text-slate-800">{claimIdText || "—"}</div></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Exact version</div><div className="mt-1 font-mono text-[11px] text-slate-800">{claimVersionText || "—"}</div></div>
                      <div className="rounded-lg border border-slate-200 bg-white p-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Composite snapshot</div><div className="mt-1 break-all font-mono text-[10px] text-slate-800">{snapshotId || "Not materialized"}</div></div>
                    </div>
                    {claimSnapshotMessage ? <p className={`mt-2 text-[11px] leading-5 ${claimSnapshotAvailable ? "text-emerald-800" : "text-amber-800"}`}>{claimSnapshotMessage}</p> : null}
                    {!claimSnapshotAvailable && !claimHydrating ? <Link href={`/workspace/${workspaceId}/claim-operations/library`} className="mt-2 inline-flex text-[11px] font-semibold text-slate-700 underline decoration-slate-300 underline-offset-2">Open Claim Operations to inspect / materialize the exact version</Link> : null}
                  </div>
                ) : null}
                {claimLinkRequired && !claimSnapshotAvailable ? <p className="text-[10px] leading-5 text-amber-800">A claim-linked intake requires an already materialized exact snapshot. The intake form will not automatically materialize it.</p> : null}
              </div>
            ) : null}
          </div>
        </section>

        <section className="space-y-3 border-t border-slate-100 pt-5" aria-labelledby="iis-intake-screening-heading">
          <div>
            <div className={sectionLabelClass}>03 · Initial screening context</div>
            <h3 id="iis-intake-screening-heading" className="mt-1 text-sm font-semibold text-slate-900">What is missing or still unclear?</h3>
          </div>
          <div className="rounded-xl border border-slate-200 p-4">
            <div className="text-xs font-semibold text-slate-800">Known evidence limitations <span className="font-normal text-slate-400">(select any that apply)</span></div>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {LIMITATION_OPTIONS.map((item) => (
                <label key={item.value} className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-100 px-3 py-2 text-xs leading-5 text-slate-700 hover:bg-slate-50">
                  <input type="checkbox" checked={selectedLimitations.includes(item.value)} onChange={() => setSelectedLimitations((current) => toggleValue(current, item.value))} className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-500" />
                  <span>{item.label}</span>
                </label>
              ))}
            </div>
            <label className={`${labelClass} mt-3`}>
              Other limitation or note <span className="font-normal text-slate-400">(optional; one per line)</span>
              <textarea className={inputClass} value={customLimitationsText} onChange={(event) => setCustomLimitationsText(event.target.value)} rows={2} maxLength={10_000} placeholder="Add any limitation not listed above…" />
            </label>
          </div>

          <div className="rounded-xl border border-slate-200 p-4">
            <button type="button" onClick={() => setShowQuestionOptions((current) => !current)} aria-expanded={showQuestionOptions} className="flex w-full items-center justify-between gap-3 text-left">
              <span>
                <span className="block text-xs font-semibold text-slate-800">Initial screening questions <span className="font-normal text-slate-400">(optional)</span></span>
                <span className="mt-1 block text-[11px] leading-5 text-slate-500">Choose prompts only if they help explain the referral. Detailed investigative questions are created under Authority, Scope & Planning after authorization.</span>
              </span>
              <span className="shrink-0 text-xs font-semibold text-slate-600">{showQuestionOptions ? "Hide" : "Add questions"}</span>
            </button>
            {showQuestionOptions ? (
              <div className="mt-3 space-y-2">
                {SCREENING_QUESTION_OPTIONS.map((question) => (
                  <label key={question} className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-100 px-3 py-2 text-xs leading-5 text-slate-700 hover:bg-slate-50">
                    <input type="checkbox" checked={selectedQuestions.includes(question)} onChange={() => setSelectedQuestions((current) => toggleValue(current, question))} className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-500" />
                    <span>{question}</span>
                  </label>
                ))}
                <label className={labelClass}>
                  Additional screening question <span className="font-normal text-slate-400">(optional; one per line)</span>
                  <textarea className={inputClass} value={customQuestionsText} onChange={(event) => setCustomQuestionsText(event.target.value)} rows={2} maxLength={10_000} placeholder="Add only questions needed to understand the referral…" />
                </label>
              </div>
            ) : null}
          </div>
        </section>

        <section className="space-y-3 border-t border-slate-100 pt-5" aria-labelledby="iis-intake-system-context-heading">
          <div>
            <div className={sectionLabelClass}>04 · System-generated context</div>
            <h3 id="iis-intake-system-context-heading" className="mt-1 text-sm font-semibold text-slate-900">TTL prepares the screening context</h3>
            <p className="mt-1 text-[11px] leading-5 text-slate-500">No JSON entry is required. The backend receives a structured marker that explicitly says the formal investigative scope has not yet been established or approved.</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-800">Intake screening context</span>
              <span className="rounded-md bg-emerald-50 px-2 py-1 text-[9px] font-bold uppercase tracking-wide text-emerald-700">Generated automatically</span>
            </div>
            <div className="mt-2 flex flex-wrap gap-2 text-[10px] text-slate-600">
              <span className="rounded-md bg-white px-2 py-1">Stage: Pre-authorization</span>
              <span className="rounded-md bg-white px-2 py-1">Scope: Not established</span>
              <span className="rounded-md bg-white px-2 py-1">Approval: Not approved</span>
            </div>
            <button type="button" onClick={() => setShowContextPreview((current) => !current)} aria-expanded={showContextPreview} className="mt-3 text-[11px] font-semibold text-slate-700 underline decoration-slate-300 underline-offset-2">
              {showContextPreview ? "Hide generated object" : "Preview generated object"}
            </button>
            {showContextPreview ? (
              <pre className="mt-2 overflow-x-auto rounded-lg border border-slate-200 bg-white p-3 text-[10px] leading-5 text-slate-700">{JSON.stringify(generatedScope, null, 2)}</pre>
            ) : null}
          </div>
        </section>

        {submitFailure && classifyIISFailure(submitFailure) === "access_denied" ? (
          <IISAccessDeniedState title="Intake creation not authorized" description="Your current Authorization workspace capability does not permit creating investigation intake records." error={submitFailure} />
        ) : submitFailure && classifyIISFailure(submitFailure) === "authentication" ? (
          <IISAuthenticationState />
        ) : error ? (
          <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs leading-5 text-rose-800">{error}</p>
        ) : null}

        <div className="flex flex-col gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="max-w-2xl text-[11px] leading-5 text-slate-500">TTL records the authenticated actor, server timestamp, intake identity, correlation and idempotency metadata. External submissions must enter through an authorized IEAN request.</p>
          <IISActionButton type="submit" pending={submitting} pendingLabel="Creating intake…" className="inline-flex min-h-10 shrink-0 items-center justify-center gap-2 rounded-xl bg-slate-950 px-5 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-wait disabled:opacity-60">Create intake</IISActionButton>
        </div>
      </form>
    </section>
  );
}
