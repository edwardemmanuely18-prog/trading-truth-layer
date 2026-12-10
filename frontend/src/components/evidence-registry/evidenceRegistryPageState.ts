import {
  getWorkspaceAccessErrorMessage,
  resolveWorkspaceAccessError,
} from "@/lib/workspace-access-messaging";

type RegistryFailureKind =
  | "authorization"
  | "plan"
  | "service"
  | "configuration"
  | "neutral";

export type EvidenceRegistryPageFailure = {
  kind: RegistryFailureKind;
  context: string;
};

type ErrorRecord = Record<string, unknown>;

function isRecord(value: unknown): value is ErrorRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function normalizedErrorRecord(error: unknown): ErrorRecord {
  if (!isRecord(error)) return {};

  const payload = isRecord(error.payload) ? error.payload : {};
  const payloadDetail = isRecord(payload.detail) ? payload.detail : {};
  const rootDetail = isRecord(error.detail) ? error.detail : {};

  return {
    ...error,
    ...rootDetail,
    ...payload,
    ...payloadDetail,
  };
}

function errorCode(record: ErrorRecord): string {
  return String(record.code ?? "").trim().toLowerCase();
}

function isNetworkTransportFailure(error: unknown, record: ErrorRecord): boolean {
  const rawError = isRecord(error) ? error : {};
  const name = String(record.name ?? rawError.name ?? "");
  const message = String(record.message ?? rawError.message ?? "");
  return name === "TypeError" &&
    /(failed to fetch|networkerror|load failed|fetch failed|network request failed)/i.test(message);
}

/**
 * Classifies only source-backed Evidence Registry failures.
 *
 * The core commercial denial is recognized only by the explicit backend
 * response code. Unvalidated mappings and a disabled rollout remain neutral.
 * Advanced-lineage redaction is handled by the backend and is not a page denial.
 */
export function resolveEvidenceRegistryPageFailure(
  error: unknown,
): EvidenceRegistryPageFailure {
  const record = normalizedErrorRecord(error);
  const code = errorCode(record);
  const statusValue = Number(record.status);
  const status = Number.isFinite(statusValue) ? statusValue : 0;
  const accessFailure = resolveWorkspaceAccessError(error);
  if (accessFailure) {
    const details = getWorkspaceAccessErrorMessage(accessFailure);
    return {
      kind: "authorization",
      context: details.description,
    };
  }

  if (
    status === 403 &&
    code === "workspace_entitlement_denied" &&
    record.entitlement_key === "feature.evidence.registry.core"
  ) {
    return {
      kind: "plan",
      context: "The Evidence Registry service confirmed that the workspace does not have an effective grant for its core registry capability.",
    };
  }

  if (
    code === "evidence_registry_resource_mapping_unvalidated" ||
    code === "resource_mapping_unvalidated"
  ) {
    return {
      kind: "configuration",
      context: "The required Evidence Registry resource mapping has not been validated. Registry data remains unavailable until the configuration is reviewed.",
    };
  }

  if (code === "entitlements_v2_disabled") {
    return {
      kind: "neutral",
      context: "The registry capability is not currently activated for this workspace. No plan or authorization denial has been inferred.",
    };
  }

  if (
    (status >= 500 && status <= 599) ||
    isNetworkTransportFailure(error, record)
  ) {
    return {
      kind: "service",
      context: "A network or server failure interrupted the Evidence Registry read. Any previously verified snapshot is retained only for the same workspace.",
    };
  }

  return {
    kind: "neutral",
    context: "TTL could not verify the Evidence Registry response. No authorization or plan decision has been inferred from this response.",
  };
}
