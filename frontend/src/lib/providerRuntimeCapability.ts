import capabilityCatalogue from "../generated/provider_runtime_capability_catalogue.json";
import {
  resolveProviderIdentity,
  type CanonicalEngineId,
  type ResolvedProviderIdentity,
} from "./providerIdentity";

export type ProviderCapabilityState =
  | "implemented"
  | "partial"
  | "not_implemented"
  | "not_applicable"
  | "unknown";

export type ProviderReadinessState =
  | "not_implemented"
  | "implementation_incomplete"
  | "capability_gap"
  | "verification_pending"
  | "adapter_contract_verified"
  | "compatibility_only"
  | "transport_only"
  | "unknown";

export interface ProviderRuntimeCapabilityRecord {
  provider_id: string;
  engine_id: CanonicalEngineId;
  adapter: {
    status: "present" | "present_unverified" | "partial" | "absent" | "compatibility_only";
    module: string | null;
    entrypoint: string | null;
  };
  capabilities: Record<string, ProviderCapabilityState>;
  authentication: { status: string; modes: string[] };
  acquisition_surfaces: string[];
  verification: {
    status: "contract_tested" | "offline_pipeline_tested" | "partial" | "not_verified";
    evidence: string[];
    scope: string;
    live_provider_connection: "not_verified";
  };
}

interface ProviderRuntimeCapabilityCatalogue {
  schema_version: number;
  contract_id: string;
  contract_version: string;
  readiness_states: ProviderReadinessState[];
  capability_states: ProviderCapabilityState[];
  engines: Record<string, { required_capabilities: string[] }>;
  providers: ProviderRuntimeCapabilityRecord[];
  transports: Array<{
    transport_id: string;
    engine_id: CanonicalEngineId;
    provider_connection_eligible: false;
  }>;
}

const catalogue = capabilityCatalogue as unknown as ProviderRuntimeCapabilityCatalogue;
const VERIFIED_TEST_STATES = new Set(["contract_tested", "offline_pipeline_tested"]);
const CONNECTION_MATURITIES = new Set([
  "validated_existing",
  "in_progress",
  "existing_implementation",
  "legacy_compatibility",
]);
const BLOCKED_LEGACY_PROVIDER_IDS = new Set([
  "ibkr_desktop_legacy",
  "trading_technologies_desktop_legacy",
  "bank",
]);

export interface ProviderRuntimeReadiness {
  provider_id?: string;
  engine_id?: CanonicalEngineId;
  identity_kind: "provider" | "transport" | "unknown";
  readiness_state: ProviderReadinessState;
  adapter_status?: string;
  capabilities: Record<string, ProviderCapabilityState>;
  required_capabilities: string[];
  missing_required_capabilities: string[];
  unknown_required_capabilities: string[];
  verification_status: string;
  verification_evidence: string[];
  live_provider_connection: "not_verified";
  runtime_registered: boolean;
  runtime_state: "registered" | "not_registered";
  connection_test_eligible: boolean;
  new_connection_eligible: boolean;
}

export function getProviderRuntimeCapability(
  provider: string,
  engineHint?: CanonicalEngineId | string,
): ProviderRuntimeCapabilityRecord | null {
  const identity = resolveProviderIdentity(provider, engineHint);
  if (!identity || identity.kind === "transport") return null;
  return catalogue.providers.find(
    (item) => item.provider_id === identity.provider_id && item.engine_id === identity.engine_id,
  ) ?? null;
}

export function evaluateProviderRuntimeReadiness(
  provider: string,
  engineHint?: CanonicalEngineId | string,
): ProviderRuntimeReadiness {
  const identity: ResolvedProviderIdentity | null = resolveProviderIdentity(provider, engineHint);
  if (!identity) {
    return {
      identity_kind: "unknown",
      readiness_state: "unknown",
      capabilities: {},
      required_capabilities: [],
      missing_required_capabilities: [],
      unknown_required_capabilities: [],
      verification_status: "not_verified",
      verification_evidence: [],
      live_provider_connection: "not_verified",
      runtime_registered: false,
      runtime_state: "not_registered",
      connection_test_eligible: false,
      new_connection_eligible: false,
    };
  }

  if (identity.kind === "transport") {
    return {
      identity_kind: "transport",
      engine_id: identity.engine_id,
      readiness_state: "transport_only",
      capabilities: {},
      required_capabilities: [],
      missing_required_capabilities: [],
      unknown_required_capabilities: [],
      verification_status: "not_verified",
      verification_evidence: [],
      live_provider_connection: "not_verified",
      runtime_registered: false,
      runtime_state: "not_registered",
      connection_test_eligible: false,
      new_connection_eligible: false,
    };
  }

  const record = getProviderRuntimeCapability(identity.provider_id, identity.engine_id);
  const required = catalogue.engines[identity.engine_id]?.required_capabilities ?? [];
  const capabilities = record?.capabilities ?? {};
  const missing = required.filter((key) =>
    ["partial", "not_implemented", "not_applicable"].includes(capabilities[key] ?? "unknown"),
  );
  const unknown = required.filter((key) => (capabilities[key] ?? "unknown") === "unknown");
  let state: ProviderReadinessState = "unknown";
  if (record) {
    if (record.adapter.status === "absent") state = "not_implemented";
    else if (record.adapter.status === "compatibility_only") state = "compatibility_only";
    else if (record.adapter.status === "partial") state = "implementation_incomplete";
    else if (missing.length) state = "capability_gap";
    else if (unknown.length || !VERIFIED_TEST_STATES.has(record.verification.status)) state = "verification_pending";
    else if (record.adapter.status !== "present") state = "verification_pending";
    else state = "adapter_contract_verified";
  }

  const maturityEligible =
    CONNECTION_MATURITIES.has(identity.maturity) &&
    !BLOCKED_LEGACY_PROVIDER_IDS.has(identity.provider_id);
  const eligible = state === "adapter_contract_verified" && maturityEligible;

  return {
    provider_id: identity.provider_id,
    engine_id: identity.engine_id,
    identity_kind: "provider",
    readiness_state: state,
    adapter_status: record?.adapter.status ?? "unknown",
    capabilities,
    required_capabilities: [...required],
    missing_required_capabilities: missing,
    unknown_required_capabilities: unknown,
    verification_status: record?.verification.status ?? "not_verified",
    verification_evidence: [...(record?.verification.evidence ?? [])],
    live_provider_connection: "not_verified",
    runtime_registered: false,
    runtime_state: "not_registered",
    connection_test_eligible: eligible,
    new_connection_eligible: eligible,
  };
}

export function getProviderRuntimeCapabilityCatalogue(): ProviderRuntimeCapabilityCatalogue {
  return catalogue;
}
