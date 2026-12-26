export type WorkspaceAccessLevel = "no_access" | "read_only" | "operating";
export type KnownWorkspaceAccessLevel = WorkspaceAccessLevel | "unknown";

type DomainAccessFailure = {
  kind: "domain_access";
  domain: string;
  requiredLevel: KnownWorkspaceAccessLevel;
  actualLevel: KnownWorkspaceAccessLevel;
};

type CapabilityFailure = {
  kind: "capability";
  area: string;
  operation?: string;
};

type ElevatedAuthorityFailure = {
  kind: "elevated_authority";
  operation: string;
  requiredAuthority: string;
};

type IisCaseAccessFailure = {
  kind: "iis_case_access";
  operation: string;
  reason: "separation_of_duties" | "assignment_or_scope" | "inactive_assignment" | "purpose_validation" | "other";
  requiredActor: string | null;
  nextStep: string;
  changesApplied: boolean | null;
  auditRecorded: boolean | null;
};

type MembershipInactiveFailure = {
  kind: "membership_inactive";
  workspaceName: string | null;
};

export type WorkspaceAccessError =
  | DomainAccessFailure
  | CapabilityFailure
  | ElevatedAuthorityFailure
  | IisCaseAccessFailure
  | MembershipInactiveFailure;

type UnknownRecord = Record<string, unknown>;

function isRecord(value: unknown): value is UnknownRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function parseRecord(value: unknown): UnknownRecord | null {
  if (isRecord(value)) {
    const detail = isRecord(value.detail) ? value.detail : null;
    return detail ? { ...value, ...detail } : value;
  }
  if (typeof value !== "string" || !value.trim()) return null;
  try {
    const parsed: unknown = JSON.parse(value);
    if (!isRecord(parsed)) return null;
    const detail = isRecord(parsed.detail) ? parsed.detail : null;
    return detail ? { ...parsed, ...detail } : parsed;
  } catch {
    return null;
  }
}

function getErrorRecord(error: unknown): UnknownRecord {
  if (!isRecord(error)) return parseRecord(error) ?? {};

  const rawBody = parseRecord(error.rawBody);
  const messageRecord = parseRecord(error.message);
  const payload = parseRecord(error.payload);
  return {
    ...(rawBody ?? {}),
    ...(messageRecord ?? {}),
    ...error,
    ...(payload ?? {}),
  };
}

function errorMessage(error: unknown, record: UnknownRecord): string {
  const candidates = [
    typeof record.message === "string" ? record.message : "",
    typeof record.detail === "string" ? record.detail : "",
    isRecord(error) && typeof error.message === "string" ? error.message : "",
  ];
  return candidates.find((value) => value.trim())?.trim() ?? "";
}

function safeNextStep(value: unknown, fallback: string): string {
  if (typeof value !== "string" || !value.trim()) return fallback;
  const candidate = value.trim();
  if (
    candidate.startsWith("{") ||
    /missing\s+(?:v\d+\s+)?capability\s*:/i.test(candidate) ||
    /\b(?:authorization|entitlement)\s+v\d+\b/i.test(candidate) ||
    /\b(?:workspace|actor|resource)[._][a-z0-9_.-]+\b/i.test(candidate)
  ) return fallback;
  return candidate;
}

function level(value: unknown): KnownWorkspaceAccessLevel {
  if (value === "no_access" || value === "read_only" || value === "operating") return value;
  return "unknown";
}

export function workspaceAccessLevelLabel(value: KnownWorkspaceAccessLevel): string {
  switch (value) {
    case "no_access": return "No access";
    case "read_only": return "Read-only";
    case "operating": return "Operating";
    default: return "Not confirmed";
  }
}

function domainLabel(value: unknown): string {
  const normalized = String(value ?? "workspace").replace(/[_-]+/g, " ").trim().toLowerCase();
  const labels: Record<string, string> = {
    administration: "Administration",
    dashboard: "Dashboard",
    "evidence acquisition": "Evidence Acquisition",
    "evidence registry": "Evidence Registry",
    "claim operations": "Claim Operations",
    "market environment": "Market Environment",
    "trust intelligence": "Trust Intelligence",
    iis: "Investigation Centre",
    "investigation centre": "Investigation Centre",
    "public trust layer": "Public Trust Layer",
  };
  return labels[normalized] ?? (normalized.replace(/\b\w/g, (letter) => letter.toUpperCase()) || "Workspace");
}

function capabilityLabels(record: UnknownRecord, message: string): { area: string; operation?: string } {
  const capability = String(
    record.capability ?? message.match(/Missing\s+(?:V\d+\s+)?capability\s*:\s*([^\s]+)/i)?.[1] ?? "",
  ).toLowerCase();
  const IEAN_PARTICIPANT_CAPABILITY_PREFIX = "iean.participant.";
  const known: Array<[RegExp, string, string?]> = [
    [/^iean\.participant\.read$/, "the external participant register", "view participant records"],
    [/^iean\.participant\./, "the external participant register", "manage participant records"],
    [/^iean\.(?:request|evidence_request)\./, "IEAN evidence requests", "manage evidence requests"],
    [/^(?:administration\.)?(?:member|members)\./, "workspace member administration", "manage workspace members"],
    [/^(?:administration\.)?(?:access_profile|access_assignment|role)\./, "access profiles and member assignments", "manage access profiles or assignments"],
    [/^(?:iis|investigation)\./, "the investigation workspace", "perform this investigation action"],
    [/^claim\./, "Claim Operations", "perform this claim operation"],
    [/^evidence\./, "the evidence workspace", "perform this evidence operation"],
    [/^public_trust_layer\./, "Public Trust Layer", "access this publication function"],
  ];
  if (capability.startsWith(IEAN_PARTICIPANT_CAPABILITY_PREFIX)) {
    const participantMapping = known.find(([pattern]) => pattern.test(capability));
    if (participantMapping) return { area: participantMapping[1], operation: participantMapping[2] };
    return { area: "the external participant register", operation: "manage participant records" };
  }
  for (const [pattern, area, operation] of known) {
    if (pattern.test(capability)) return { area, operation };
  }

  const inferredArea = String(record.area ?? record.domain ?? "").trim();
  return {
    area: inferredArea ? domainLabel(inferredArea) : "this area",
    operation: typeof record.operation === "string" ? record.operation : undefined,
  };
}

function operationLabel(record: UnknownRecord, fallback: string): string {
  const value = record.operation ?? record.action ?? record.action_label;
  if (typeof value === "string" && value.trim()) {
    const normalized = value.trim().replace(/[_-]+/g, " ").toLowerCase();
    const labels: Record<string, string> = {
      approve: "approve this request",
      publish: "publish this record",
      lock: "lock this record",
      export: "export this information",
      administer: "administer this workspace",
      verify_preservation: "verify evidence preservation",
      create: "create this record",
      update: "update this record",
      delete: "remove this record",
    };
    return labels[normalized] ?? normalized;
  }
  return fallback;
}

function resolveIisCaseFailure(record: UnknownRecord): IisCaseAccessFailure {
  const reasonCode = String(record.reason_code ?? record.code ?? "").toUpperCase();
  const operation = operationLabel(record, "complete this investigation action");
  const requiredActor = typeof record.required_actor === "string" && record.required_actor.trim()
    ? record.required_actor.trim()
    : null;

  if (reasonCode === "SEPARATION_OF_DUTIES_VIOLATION") {
    return {
      kind: "iis_case_access",
      operation,
      reason: "separation_of_duties",
      requiredActor: requiredActor ?? "An eligible independent case reviewer",
      nextStep: safeNextStep(
        record.next_step,
        "Ask the Case Manager to arrange an eligible independent reviewer. The case initiator and incompatible operational assignees cannot complete this review.",
      ),
      changesApplied: typeof record.changes_applied === "boolean" ? record.changes_applied : false,
      auditRecorded: typeof record.audit_recorded === "boolean" ? record.audit_recorded : null,
    };
  }

  if (reasonCode === "NO_ACTIVE_CASE_ASSIGNMENT") {
    return {
      kind: "iis_case_access",
      operation,
      reason: "inactive_assignment",
      requiredActor,
      nextStep: safeNextStep(record.next_step, "Ask the Case Manager to review whether you should have an active assignment to this investigation."),
      changesApplied: typeof record.changes_applied === "boolean" ? record.changes_applied : false,
      auditRecorded: typeof record.audit_recorded === "boolean" ? record.audit_recorded : null,
    };
  }

  if (reasonCode === "ROLE_CLEARANCE_OR_SCOPE_NOT_PERMITTED") {
    return {
      kind: "iis_case_access",
      operation,
      reason: "assignment_or_scope",
      requiredActor,
      nextStep: safeNextStep(record.next_step, "Ask the Case Manager to review your case assignment, clearance and subject scope for this action."),
      changesApplied: typeof record.changes_applied === "boolean" ? record.changes_applied : false,
      auditRecorded: typeof record.audit_recorded === "boolean" ? record.audit_recorded : null,
    };
  }

  if (reasonCode === "ACCESS_PURPOSE_TOO_SHORT") {
    return {
      kind: "iis_case_access",
      operation,
      reason: "purpose_validation",
      requiredActor,
      nextStep: safeNextStep(record.next_step, "Provide a clear purpose that meets the case's minimum explanation requirement, then submit again."),
      changesApplied: typeof record.changes_applied === "boolean" ? record.changes_applied : false,
      auditRecorded: typeof record.audit_recorded === "boolean" ? record.audit_recorded : null,
    };
  }

  return {
    kind: "iis_case_access",
    operation,
    reason: "other",
    requiredActor,
    nextStep: safeNextStep(record.next_step, "Ask the Case Manager to review the case-specific authority and assignment requirements for this action."),
    changesApplied: typeof record.changes_applied === "boolean" ? record.changes_applied : false,
    auditRecorded: typeof record.audit_recorded === "boolean" ? record.audit_recorded : null,
  };
}

export function resolveWorkspaceAccessError(error: unknown): WorkspaceAccessError | null {
  const record = getErrorRecord(error);
  const code = String(record.code ?? "").toLowerCase();
  const message = errorMessage(error, record);

  if (code === "workspace_domain_access_denied" || code === "workspace_resource_domain_access_denied") {
    return {
      kind: "domain_access",
      domain: domainLabel(record.domain),
      requiredLevel: level(record.required_level),
      actualLevel: level(record.actual_level),
    };
  }

  if (code === "iis_case_access_denied") return resolveIisCaseFailure(record);

  if (code === "membership_inactive_requires_reactivation" || code === "workspace_membership_inactive") {
    return {
      kind: "membership_inactive",
      workspaceName: typeof record.workspace_name === "string" ? record.workspace_name : null,
    };
  }

  if (code === "elevated_permission_denied" || code === "actor_capability_denied") {
    return {
      kind: "elevated_authority",
      operation: operationLabel(record, "complete this restricted action"),
      requiredAuthority: typeof record.required_actor === "string" && record.required_actor.trim()
        ? record.required_actor.trim()
        : "an authorized workspace administrator",
    };
  }

  if (
    code === "missing_workspace_capability" ||
    code === "missing_investigation_capability" ||
    code === "missing_v2_capability" ||
    /missing\s+(?:v\d+\s+)?capability\s*:/i.test(message) ||
    /your current (?:workspace )?authorization grants do not include the capability required/i.test(message)
  ) {
    return { kind: "capability", ...capabilityLabels(record, message) };
  }

  return null;
}

export function getWorkspaceAccessErrorMessage(failure: WorkspaceAccessError): { title: string; description: string; nextStep: string } {
  switch (failure.kind) {
    case "domain_access":
      return {
        title: `${failure.domain} access is restricted`,
        description: `This request requires ${workspaceAccessLevelLabel(failure.requiredLevel)} access. Your current access is ${workspaceAccessLevelLabel(failure.actualLevel)}.`,
        nextStep: `Contact the workspace administrator to review your access to ${failure.domain}. Changing workspace context does not change your permissions.`,
      };
    case "capability":
      return {
        title: "This operation is not available",
        description: failure.operation
          ? `Your current workspace permissions do not allow you to ${failure.operation} in ${failure.area}.`
          : `Your current workspace permissions do not include the permission required for ${failure.area}.`,
        nextStep: "Contact the workspace administrator to review the access assigned to your account. This request did not change your permissions.",
      };
    case "elevated_authority":
      return {
        title: "Additional authority is required",
        description: `Your current access does not authorize you to ${failure.operation}.`,
        nextStep: `This action must be completed or approved by ${failure.requiredAuthority}. Ask the workspace administrator to arrange the appropriate authority.`,
      };
    case "iis_case_access": {
      if (failure.reason === "separation_of_duties") {
        return {
          title: "Independent review is restricted",
          description: `This action requires an eligible reviewer who is independent of the case operation. The current account cannot ${failure.operation}.`,
          nextStep: failure.nextStep,
        };
      }
      if (failure.reason === "inactive_assignment") {
        return {
          title: "An active case assignment is required",
          description: `This account is not currently assigned to perform this investigation action: ${failure.operation}.`,
          nextStep: failure.nextStep,
        };
      }
      if (failure.reason === "assignment_or_scope") {
        return {
          title: "Case authority or scope does not permit this action",
          description: `The current case assignment, clearance or subject scope does not authorize this operation: ${failure.operation}.`,
          nextStep: failure.nextStep,
        };
      }
      if (failure.reason === "purpose_validation") {
        return {
          title: "Additional purpose information is required",
          description: "The stated purpose does not meet the requirements for this investigation action.",
          nextStep: failure.nextStep,
        };
      }
      return {
        title: "Investigation action restricted",
        description: `The current case authority does not permit this operation: ${failure.operation}.`,
        nextStep: failure.nextStep,
      };
    }
    case "membership_inactive":
      return {
        title: "Workspace membership is inactive",
        description: failure.workspaceName
          ? `Your membership in ${failure.workspaceName} is not currently active.`
          : "Your membership in this workspace is not currently active.",
        nextStep: "Ask the workspace administrator to review your membership status before continuing.",
      };
  }
}

export function getUserFacingWorkspaceError(error: unknown, fallback: string): string {
  const accessError = resolveWorkspaceAccessError(error);
  if (accessError) {
    const message = getWorkspaceAccessErrorMessage(accessError);
    return `${message.description} ${message.nextStep}`;
  }

  const record = getErrorRecord(error);
  const message = typeof error === "string" ? error.trim() : errorMessage(error, record);
  if (
    message &&
    !message.startsWith("{") &&
    !message.startsWith("[") &&
    !/missing\s+(?:v\d+\s+)?capability\s*:/i.test(message) &&
    !/\b(?:authorization|entitlement)\s+v\d+\b/i.test(message)
  ) return message;

  return fallback;
}
