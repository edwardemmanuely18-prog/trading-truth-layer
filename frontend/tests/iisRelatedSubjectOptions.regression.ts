import {
  buildIISRelatedPTLSubjectOptions,
  type IISRelatedPTLRelationshipGraph,
  type IISRelatedPTLSubject,
} from "../src/components/institutional-investigation-v2/intake/iisRelatedSubjectOptions";

const workspaceId = 17;
const institution: IISRelatedPTLSubject = {
  subject_id: "institution-ptl-001",
  workspace_id: workspaceId,
  subject_type: "INSTITUTION",
  display_name: "Aurum Capital",
  profile_status: "ACTIVE",
};

const fund: IISRelatedPTLSubject = {
  subject_id: "fund-001",
  workspace_id: workspaceId,
  subject_type: "FUND",
  display_name: "Aurum Macro Fund",
  profile_status: "DRAFT",
};

const strategy: IISRelatedPTLSubject = {
  subject_id: "strategy-001",
  workspace_id: workspaceId,
  subject_type: "STRATEGY",
  display_name: "Global Macro",
  profile_status: "ACTIVE",
};

const directStrategy: IISRelatedPTLSubject = {
  subject_id: "strategy-002",
  workspace_id: workspaceId,
  subject_type: "STRATEGY",
  display_name: "Absolute Return",
  profile_status: "ACTIVE",
};

const archivedFund: IISRelatedPTLSubject = {
  subject_id: "fund-archived",
  workspace_id: workspaceId,
  subject_type: "FUND",
  display_name: "Archived Fund",
  profile_status: "ARCHIVED",
};

const otherWorkspaceFund: IISRelatedPTLSubject = {
  ...fund,
  subject_id: "fund-other-workspace",
  workspace_id: workspaceId + 1,
  display_name: "Other Workspace Fund",
};

const graph: IISRelatedPTLRelationshipGraph = {
  workspace_id: workspaceId,
  subject_id: institution.subject_id,
  scan: { edge_limit: 500, edges_returned: 8, truncated: false },
  subjects: [fund, strategy, directStrategy, archivedFund, otherWorkspaceFund],
  items: [
    {
      workspace_id: workspaceId,
      source_subject_id: institution.subject_id,
      target_subject_id: fund.subject_id,
      relationship_type: "INSTITUTION_MANAGES_FUND",
      effective_from: "2020-01-01",
      effective_to: null,
      status: "ACTIVE",
    },
    {
      // Effective through 2028. PTL serializes any non-null effective_to as
      // ENDED, so IIS must use the effective dates rather than that status.
      workspace_id: workspaceId,
      source_subject_id: institution.subject_id,
      target_subject_id: directStrategy.subject_id,
      relationship_type: "INSTITUTION_MANAGES_STRATEGY",
      effective_from: "2020-01-01",
      effective_to: "2028-12-31",
      status: "ENDED",
    },
    {
      workspace_id: workspaceId,
      source_subject_id: fund.subject_id,
      target_subject_id: strategy.subject_id,
      relationship_type: "FUND_HAS_STRATEGY",
      effective_from: "2020-01-01",
      effective_to: null,
      status: "ACTIVE",
    },
    {
      workspace_id: workspaceId,
      source_subject_id: institution.subject_id,
      target_subject_id: archivedFund.subject_id,
      relationship_type: "INSTITUTION_MANAGES_FUND",
      effective_from: "2020-01-01",
      effective_to: null,
      status: "ACTIVE",
    },
    {
      workspace_id: workspaceId,
      source_subject_id: institution.subject_id,
      target_subject_id: otherWorkspaceFund.subject_id,
      relationship_type: "INSTITUTION_MANAGES_FUND",
      effective_from: "2020-01-01",
      effective_to: null,
      status: "ACTIVE",
    },
    {
      workspace_id: workspaceId,
      source_subject_id: institution.subject_id,
      target_subject_id: "expired-fund",
      relationship_type: "INSTITUTION_MANAGES_FUND",
      effective_from: "2020-01-01",
      effective_to: "2026-12-31",
      status: "ENDED",
    },
    {
      workspace_id: workspaceId,
      source_subject_id: institution.subject_id,
      target_subject_id: "future-fund",
      relationship_type: "INSTITUTION_MANAGES_FUND",
      effective_from: "2028-01-01",
      effective_to: null,
      status: "ACTIVE",
    },
    {
      workspace_id: workspaceId + 1,
      source_subject_id: institution.subject_id,
      target_subject_id: "cross-workspace-fund",
      relationship_type: "INSTITUTION_MANAGES_FUND",
      effective_from: "2020-01-01",
      effective_to: null,
      status: "ACTIVE",
    },
  ],
};

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

const options = buildIISRelatedPTLSubjectOptions(institution, graph, "2027-01-02");
assert(options.length === 3, `Expected 3 eligible related subjects, received ${options.length}`);
assert(options[0].subject_id === fund.subject_id, "Funds should be ordered before Strategies");
assert(options[0].relationship_label === "Managed by this institution", "Fund relationship label is incorrect");

const strategyOption = options.find((item) => item.subject_id === strategy.subject_id);
assert(strategyOption?.relationship_label === "Available through Aurum Macro Fund", "Fund-mediated strategy relationship was not projected");

const directStrategyOption = options.find((item) => item.subject_id === directStrategy.subject_id);
assert(directStrategyOption?.relationship_label === "Managed directly by this institution", "A future-ending direct relationship should remain current");

assert(!options.some((item) => item.subject_id === archivedFund.subject_id), "Archived PTL subjects must not be selectable");
assert(!options.some((item) => item.subject_id === otherWorkspaceFund.subject_id), "Subjects outside the current workspace must not be selectable");
assert(!options.some((item) => item.subject_id === "expired-fund"), "Expired relationships must not be selectable");
assert(!options.some((item) => item.subject_id === "future-fund"), "Future relationships must not be selectable");
assert(buildIISRelatedPTLSubjectOptions(institution, { ...graph, subject_id: "another-institution" }, "2027-01-02").length === 0, "A graph for another institution must be rejected");
assert(buildIISRelatedPTLSubjectOptions({ ...institution, profile_status: "ARCHIVED" }, graph, "2027-01-02").length === 0, "Archived Institutions must not expose related-entity choices");

console.log("IIS related PTL subject projection regression: 11 assertions PASS");
