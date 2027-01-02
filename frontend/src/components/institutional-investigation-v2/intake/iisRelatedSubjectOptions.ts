export type IISRelatedPTLSubject = {
  subject_id: string;
  workspace_id: number;
  subject_type: "INSTITUTION" | "FUND" | "STRATEGY" | "ACCOUNT";
  display_name: string;
  profile_status: "DRAFT" | "ACTIVE" | "ARCHIVED";
};

export type IISRelatedPTLRelationship = {
  workspace_id: number;
  source_subject_id: string;
  target_subject_id: string;
  relationship_type: string;
  effective_from: string;
  effective_to: string | null;
  status: "ACTIVE" | "ENDED";
};

export type IISRelatedPTLRelationshipGraph = {
  workspace_id: number;
  subject_id: string;
  items: IISRelatedPTLRelationship[];
  subjects: IISRelatedPTLSubject[];
  scan: { edge_limit: number; edges_returned: number; truncated: boolean };
};

export type IISRelatedPTLSubjectOption = Pick<
  IISRelatedPTLSubject,
  "subject_id" | "subject_type" | "display_name" | "profile_status"
> & {
  relationship_label: string;
};

function isCurrentRelationship(
  relationship: IISRelatedPTLRelationship,
  asOfDate: string,
): boolean {
  return relationship.effective_from.slice(0, 10) <= asOfDate
    && (!relationship.effective_to || relationship.effective_to.slice(0, 10) >= asOfDate);
}

/**
 * Projects the already-registered PTL relationship graph into the Funds and
 * Strategies selectable for one IEC-linked Institution. This is presentation
 * filtering only; the IIS backend revalidates every submitted ID at intake.
 */
export function buildIISRelatedPTLSubjectOptions(
  institution: IISRelatedPTLSubject,
  graph: IISRelatedPTLRelationshipGraph,
  asOfDate = new Date().toISOString().slice(0, 10),
): IISRelatedPTLSubjectOption[] {
  if (
    institution.subject_type !== "INSTITUTION"
    || institution.profile_status === "ARCHIVED"
    || graph.workspace_id !== institution.workspace_id
    || graph.subject_id !== institution.subject_id
  ) {
    return [];
  }

  const subjectsById = new Map<string, IISRelatedPTLSubject>(
    graph.subjects
      .filter((subject) =>
        subject.workspace_id === institution.workspace_id
        && subject.profile_status !== "ARCHIVED",
      )
      .map((subject): [string, IISRelatedPTLSubject] => [subject.subject_id, subject]),
  );
  const currentRelationships = graph.items.filter((relationship) =>
    relationship.workspace_id === institution.workspace_id
    && isCurrentRelationship(relationship, asOfDate),
  );

  const institutionId = institution.subject_id;
  const managedFundIds = new Set<string>();
  const optionsById = new Map<string, IISRelatedPTLSubjectOption>();

  for (const relationship of currentRelationships) {
    if (
      relationship.source_subject_id === institutionId
      && relationship.relationship_type === "INSTITUTION_MANAGES_FUND"
    ) {
      const fund = subjectsById.get(relationship.target_subject_id);
      if (fund?.subject_type === "FUND") {
        managedFundIds.add(fund.subject_id);
        optionsById.set(fund.subject_id, {
          subject_id: fund.subject_id,
          subject_type: "FUND",
          display_name: fund.display_name,
          profile_status: fund.profile_status,
          relationship_label: "Managed by this institution",
        });
      }
    }
  }

  for (const relationship of currentRelationships) {
    if (
      relationship.source_subject_id === institutionId
      && relationship.relationship_type === "INSTITUTION_MANAGES_STRATEGY"
    ) {
      const strategy = subjectsById.get(relationship.target_subject_id);
      if (strategy?.subject_type === "STRATEGY") {
        optionsById.set(strategy.subject_id, {
          subject_id: strategy.subject_id,
          subject_type: "STRATEGY",
          display_name: strategy.display_name,
          profile_status: strategy.profile_status,
          relationship_label: "Managed directly by this institution",
        });
      }
    }
  }

  for (const relationship of currentRelationships) {
    if (
      relationship.relationship_type !== "FUND_HAS_STRATEGY"
      || !managedFundIds.has(relationship.source_subject_id)
    ) {
      continue;
    }
    const strategy = subjectsById.get(relationship.target_subject_id);
    if (strategy?.subject_type !== "STRATEGY" || optionsById.has(strategy.subject_id)) {
      continue;
    }
    const parentFund = subjectsById.get(relationship.source_subject_id);
    optionsById.set(strategy.subject_id, {
      subject_id: strategy.subject_id,
      subject_type: "STRATEGY",
      display_name: strategy.display_name,
      profile_status: strategy.profile_status,
      relationship_label: parentFund
        ? `Available through ${parentFund.display_name}`
        : "Available through an institution-managed fund",
    });
  }

  return [...optionsById.values()].sort((left, right) => {
    if (left.subject_type !== right.subject_type) {
      return left.subject_type === "FUND" ? -1 : 1;
    }
    return left.display_name.localeCompare(right.display_name);
  });
}
