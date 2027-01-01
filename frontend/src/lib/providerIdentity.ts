import catalogue from "../generated/provider_identity_catalogue.json";

export type CanonicalEngineId = "desktop_trading" | "gateway" | "financial";
export type ProviderEngine = "desktop_engine" | "gateway" | "financial";

type EngineRecord = {
  engine_id: CanonicalEngineId;
  aliases: string[];
};

export type CanonicalProviderRecord = {
  provider_id: string;
  display_name: string;
  engine_id: CanonicalEngineId;
  target: boolean;
  maturity: string;
  pack: string;
  aliases: string[];
  legacy_provider_code?: string;
};

type TransportRecord = {
  transport_id: string;
  display_name: string;
  engine_id: CanonicalEngineId;
  aliases: string[];
};

type Contract = {
  schema_version: number;
  contract_id: string;
  contract_version: string;
  canonical_engine_ids: CanonicalEngineId[];
  engines: EngineRecord[];
  providers: CanonicalProviderRecord[];
  transports: TransportRecord[];
};

export type ResolvedProviderIdentity =
  | (CanonicalProviderRecord & { kind: "provider" })
  | (TransportRecord & { kind: "transport" });

export class ProviderTransportIdentityError extends Error {
  constructor(provider: string, transportId: string) {
    super("Gateway transport identity " + provider + " (" + transportId + ") is not a provider identity.");
    this.name = "ProviderTransportIdentityError";
  }
}

export class UnknownProviderIdentityError extends Error {
  constructor(provider: string) {
    super(`Unknown TTL provider or transport identity: ${provider}`);
    this.name = "UnknownProviderIdentityError";
  }
}

export class AmbiguousProviderIdentityError extends Error {
  constructor(provider: string, candidates: string[]) {
    super(`Provider identity '${provider}' is ambiguous; supply an engine hint (${candidates.join(", ")}).`);
    this.name = "AmbiguousProviderIdentityError";
  }
}

const contract = catalogue as Contract;

export function normalizeIdentityKey(value: unknown): string {
  return String(value ?? "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "");
}

const ENGINE_ALIASES = new Map<string, CanonicalEngineId>();
for (const engine of contract.engines) {
  for (const alias of [engine.engine_id, ...engine.aliases]) {
    const key = normalizeIdentityKey(alias);
    const previous = ENGINE_ALIASES.get(key);
    if (previous && previous !== engine.engine_id) {
      throw new Error(`Conflicting canonical engine alias in provider contract: ${alias}`);
    }
    ENGINE_ALIASES.set(key, engine.engine_id);
  }
}

export function normalizeCanonicalEngineId(value: unknown): CanonicalEngineId | null {
  return ENGINE_ALIASES.get(normalizeIdentityKey(value)) ?? null;
}

function formEngine(engineId: CanonicalEngineId): ProviderEngine {
  return engineId === "desktop_trading" ? "desktop_engine" : engineId;
}

export function resolveProviderIdentity(
  provider: string,
  engineHint?: ProviderEngine | CanonicalEngineId | string,
): ResolvedProviderIdentity | null {
  const key = normalizeIdentityKey(provider);
  if (!key) return null;

  const normalizedEngine = engineHint == null ? null : normalizeCanonicalEngineId(engineHint);
  if (engineHint != null && !normalizedEngine) {
    throw new Error(`Unknown canonical engine hint: ${engineHint}`);
  }

  let providers = contract.providers.filter((item) =>
    [item.provider_id, item.display_name, ...item.aliases].some(
      (alias) => normalizeIdentityKey(alias) === key,
    ),
  );
  if (normalizedEngine) providers = providers.filter((item) => item.engine_id === normalizedEngine);

  if (providers.length) {
    const unique = new Map(providers.map((item) => [item.provider_id, item]));
    if (unique.size > 1) {
      throw new AmbiguousProviderIdentityError(provider, [...unique.keys()].sort());
    }
    return { ...[...unique.values()][0], kind: "provider" };
  }

  let transports = contract.transports.filter((item) =>
    [item.transport_id, item.display_name, ...item.aliases].some(
      (alias) => normalizeIdentityKey(alias) === key,
    ),
  );
  if (normalizedEngine) transports = transports.filter((item) => item.engine_id === normalizedEngine);
  const uniqueTransports = new Map(transports.map((item) => [item.transport_id, item]));
  if (uniqueTransports.size > 1) {
    throw new AmbiguousProviderIdentityError(provider, [...uniqueTransports.keys()].sort());
  }
  if (uniqueTransports.size) {
    return { ...[...uniqueTransports.values()][0], kind: "transport" };
  }

  return null;
}

export function getProviderEngineFromIdentity(
  provider: string,
  engineHint?: ProviderEngine | CanonicalEngineId | string,
): ProviderEngine {
  const identity = resolveProviderIdentity(provider, engineHint);
  if (!identity) throw new UnknownProviderIdentityError(provider);
  if (identity.kind === "transport") {
    throw new ProviderTransportIdentityError(provider, identity.transport_id);
  }
  return formEngine(identity.engine_id);
}

export function assertProviderEngineMatches(
  provider: string,
  engine: ProviderEngine,
): ResolvedProviderIdentity {
  const identity = resolveProviderIdentity(provider, engine);
  if (!identity) throw new UnknownProviderIdentityError(provider);
  if (identity.kind === "transport") {
    throw new ProviderTransportIdentityError(provider, identity.transport_id);
  }
  if (formEngine(identity.engine_id) !== engine) {
    throw new Error(`Provider '${provider}' is not owned by engine '${engine}'.`);
  }
  return identity;
}

export function getCanonicalTargetProviders(
  engine: CanonicalEngineId,
): CanonicalProviderRecord[] {
  return contract.providers.filter((item) => item.engine_id === engine && item.target);
}

export function getLegacyCompatibilityProviders(
  engine: CanonicalEngineId,
): CanonicalProviderRecord[] {
  return contract.providers.filter((item) => item.engine_id === engine && !item.target);
}
