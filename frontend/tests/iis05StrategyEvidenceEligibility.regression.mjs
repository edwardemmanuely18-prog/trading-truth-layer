import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { normalizeStrategyInvestigationId, resolveStrategyEvidenceIdentity } from "../src/components/institutional-investigation-v2/temporal/temporalStrategyEvidence.mjs";

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

const normalizedCaseId = "iis:51bcf769-f4fa-42e4-b022-b1e184b74ecf";
check(normalizeStrategyInvestigationId(normalizedCaseId) === normalizedCaseId, "Already-decoded case IDs remain unchanged");
check(normalizeStrategyInvestigationId("iis%3A51bcf769-f4fa-42e4-b022-b1e184b74ecf") === normalizedCaseId, "One encoded route layer normalizes to the server case ID");
check(normalizeStrategyInvestigationId("iis%253A51bcf769-f4fa-42e4-b022-b1e184b74ecf") === undefined, "Double-encoded case IDs fail closed");
check(normalizeStrategyInvestigationId("iis%ZZ51bcf769-f4fa-42e4-b022-b1e184b74ecf") === undefined, "Malformed encoded case IDs fail closed");
check(normalizeStrategyInvestigationId(" ") === undefined, "Blank case IDs fail closed");

const base = {
  evidence_link_id: "iis-evidence-link:1f5476d8-c0a4-4d00-90c8-e65b266b4693",
  investigation_id: "iis:51bcf769-f4fa-42e4-b022-b1e184b74ecf",
  workspace_id: 1,
  canonical_evidence_id: "CE-8AAA9D2224274CD2B4FAF53230C08FE0",
  evidence_version: 1,
  evidence_hash: "8b4c4f267940af459161fdf8960500fd5f660b94d0ddb66760a3dd1ab6aef3e8",
  registry_lifecycle: "REGISTERED",
  evidence_type: "INSTITUTIONAL_SOURCE_RECORD",
  registry_identity_snapshot_json: {
    lifecycle: "REGISTERED",
    workspace_id: 1,
    evidence_hash: "8b4c4f267940af459161fdf8960500fd5f660b94d0ddb66760a3dd1ab6aef3e8",
    evidence_type: "INSTITUTIONAL_SOURCE_RECORD",
    evidence_version: 1,
    canonical_evidence_id: "CE-8AAA9D2224274CD2B4FAF53230C08FE0",
    source_context: {
      provider_id: "meridian-crown-governance-api",
      institutional_source_record_type: "MCC_COMMITTEE_DECISION",
      institutional_source_system_id: "meridian-crown-governance-api",
    },
  },
};

// This is the actual compact IIS case-matrix shape: it contains exact case-link
// identity and source record type, but not the full strategy/portfolio fields.
const compactOnly = resolveStrategyEvidenceIdentity(base);
check(compactOnly.eligible === false, "Compact case-link snapshot alone must not invent strategy/portfolio scope");
check(compactOnly.reason === "NO_SOURCE_DECLARED_STRATEGY_OR_PORTFOLIO_SCOPE", "Compact-only governance decision remains unqualified until Registry inspection");

// Actual Evidence Registry detail contract: source-native scope and fields are
// available in canonical_payload, and the inspection repeats identity/hash.
const inspection = {
  canonical_evidence_id: base.canonical_evidence_id,
  workspace_id: 1,
  evidence_type: "INSTITUTIONAL_SOURCE_RECORD",
  evidence_hash: base.evidence_hash,
  evidence_version: 1,
  lifecycle: "REGISTERED",
  canonical_payload: {
    scope: {
      fund_id: "MCC-FUND-079169A1",
      account_id: "SYN-ACCT-079169A1",
      strategy_id: "MCC-STRAT-GLOBAL-MACRO",
    },
    fields: {
      decision_id: "MCC-IC-2026-093",
      strategy_id: "MCC-STRAT-GLOBAL-MACRO",
      portfolio_id: "SYN-PORT-079169A1",
    },
    raw_payload: {
      source_identity: { native_record_type: "MCC_COMMITTEE_DECISION" },
    },
  },
  provenance_payload: {},
};
const resolved = resolveStrategyEvidenceIdentity({ ...base, canonical_record_inspection: inspection });
check(resolved.eligible === true, "Full canonical Registry inspection makes a declared strategy-scoped decision eligible");
check(resolved.reason === "STRATEGY_SCOPE_DECLARED", "Strategy scope is the primary eligibility basis");
check(resolved.strategyId === "MCC-STRAT-GLOBAL-MACRO", "Exact source-declared strategy ID is preserved");
check(resolved.portfolioId === "SYN-PORT-079169A1", "Exact source-declared portfolio ID is preserved");
check(resolved.canonicalEvidenceId === base.canonical_evidence_id, "Exact canonical Evidence Registry ID is retained");
check(resolved.evidenceVersion === "1", "Exact evidence version is retained");
check(resolved.evidenceLinkId === base.evidence_link_id, "Exact case evidence-link identity is retained");

const portfolioOnly = {
  ...base,
  canonical_record_inspection: {
    ...inspection,
    canonical_payload: { scope: { portfolio_id: "PORT-ONLY-001" } },
  },
};
const portfolioResult = resolveStrategyEvidenceIdentity(portfolioOnly);
check(portfolioResult.eligible === true, "A declared portfolio scope is eligible without a strategy ID");
check(portfolioResult.reason === "PORTFOLIO_SCOPE_DECLARED", "Portfolio-only source reports portfolio eligibility");

const nestedPayload = {
  ...base,
  canonical_record_inspection: {
    ...inspection,
    canonical_payload: { raw_payload: { institutional_source_fields: { strategy_id: "STRAT-RAW-002" } } },
  },
};
check(resolveStrategyEvidenceIdentity(nestedPayload).strategyId === "STRAT-RAW-002", "Strategy IDs nested in full source-native raw payload are resolved");

const oldSnapshotShape = {
  ...base,
  registry_identity_snapshot_json: {
    source_context: {
      institutional_source_record_type: "MCC_COMMITTEE_DECISION",
      institutional_source_scope: { strategy_id: "STRAT-SNAPSHOT-003" },
    },
  },
};
check(resolveStrategyEvidenceIdentity(oldSnapshotShape).strategyId === "STRAT-SNAPSHOT-003", "Previously available explicit snapshot strategy scope remains supported");

const genericInspection = {
  ...inspection,
  canonical_payload: {
    scope: { fund_id: "FUND-001", account_id: "ACCOUNT-001" },
    fields: { decision_id: "DEC-001" },
  },
};
const genericResult = resolveStrategyEvidenceIdentity({ ...base, canonical_record_inspection: genericInspection });
check(genericResult.eligible === false, "Generic institutional source without declared strategy/portfolio scope remains excluded");
check(genericResult.reason === "NO_SOURCE_DECLARED_STRATEGY_OR_PORTFOLIO_SCOPE", "Generic exclusion reason remains explicit");

for (const [field, value] of [
  ["canonical_evidence_id", "CE-OTHER"],
  ["evidence_version", 2],
  ["evidence_hash", "0".repeat(64)],
  ["workspace_id", 2],
  ["lifecycle", "ARCHIVED"],
]) {
  const badInspection = { ...inspection, [field]: value };
  check(resolveStrategyEvidenceIdentity({ ...base, canonical_record_inspection: badInspection }).eligible === false,
    `Mismatched inspected ${field} must fail closed`);
}

check(resolveStrategyEvidenceIdentity({ ...base, evidence_link_id: undefined }).eligible === false, "A source scope must not bypass the exact case evidence-link ID");
check(resolveStrategyEvidenceIdentity({ ...base, canonical_evidence_id: undefined }).eligible === false, "A source scope must not bypass the canonical Evidence Registry ID");
check(resolveStrategyEvidenceIdentity({ ...base, evidence_version: undefined }).eligible === false, "A source scope must not bypass the exact evidence version");
check(resolveStrategyEvidenceIdentity(null).eligible === false, "Null records fail closed");

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const temporalPage = readFileSync(
  resolve(frontendRoot, "src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/temporal-reconstruction/page.tsx"),
  "utf8",
);
check(temporalPage.includes("api.inspectCaseEvidenceRegistryRecord(context, canonicalId)"), "Strategy lifecycle re-reads full canonical Registry detail through the existing API helper");
check(temporalPage.includes("loadSelectionContext: async (fieldKey, evidenceLinkId)"), "Strategy selection triggers exact lazy source inspection");
check(temporalPage.includes("normalizeStrategyInvestigationId(context.investigationId)"), "Active route ID is normalized before case-link comparison");
check(temporalPage.includes("linkedInvestigationId !== activeInvestigationId"), "Case-link comparison remains exact after single-layer route normalization");
check(temporalPage.includes("const enrichedLink = { ...linked, canonical_record_inspection: inspection }"), "Full Registry detail is attached only to the selected case-linked row");
check(temporalPage.includes("verifiedIdentity.eligible !== true"), "Payload construction requires the verified strategy/portfolio identity");
check(temporalPage.includes('target: "path"'), "Strategy selector invokes the workbench selection-context loader");
check(temporalPage.includes("The selected canonical source does not explicitly declare strategy_id or portfolio_id"), "Non-strategy source records fail closed after inspection");
check(!temporalPage.includes("DATABASE_URL"), "The correction does not introduce runtime database configuration changes");

console.log(`IIS-05A live Registry detail / strategy eligibility regression: PASS (${assertions} assertions)`);
