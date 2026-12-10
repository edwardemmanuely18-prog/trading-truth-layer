import type { UCSClaimResponse } from "@/lib/api";

type RecordLike = Record<string, unknown>;

export type ClaimOutputSource =
  | "TPS"
  | "DAS"
  | "TVS"
  | "TRUST_INTELLIGENCE"
  | "INVESTIGATION"
  | "CLAIM_OPERATIONS"
  | "UNAVAILABLE";

export type ResolvedClaimOutput = {
  value: unknown;
  source: ClaimOutputSource;
  state?: string;
};

function asRecord(value: unknown): RecordLike {
  return value !== null && typeof value === "object"
    ? (value as RecordLike)
    : {};
}

function readDasValueInternal(
  response: UCSClaimResponse,
  key: string,
): ResolvedClaimOutput {
  const outputs = response.state?.analytics?.domain_outputs;

  if (!outputs || typeof outputs !== "object") {
    return {
      value: undefined,
      source: "UNAVAILABLE",
    };
  }

  const outputRecord = outputs as RecordLike;

  if (!(key in outputRecord)) {
    return {
      value: undefined,
      source: "UNAVAILABLE",
    };
  }

  const states = response.state?.analytics?.domain_output_states as
    | RecordLike
    | undefined;

  const state = states?.[key];

  return {
    value: outputRecord[key],
    source: "DAS",
    state: typeof state === "string" ? state : undefined,
  };
}

function readVerificationValueInternal(
  response: UCSClaimResponse,
  key: string,
  aliases: string[],
): ResolvedClaimOutput {
  const source = asRecord(response.state?.verification);

  for (const candidate of [key, ...aliases]) {
    const value = source[candidate];

    if (value !== undefined && value !== null) {
      return {
        value,
        source: "TVS",
      };
    }
  }

  return {
    value: undefined,
    source: "UNAVAILABLE",
  };
}

function readTrustValueInternal(
  response: UCSClaimResponse,
  key: string,
  aliases: string[],
): ResolvedClaimOutput {
  /*
   * UCS defines trust_intelligence directly on Plane B state.
   *
   * downstream is intentionally treated as an untyped compatibility
   * container, so we normalize it through asRecord() rather than
   * accessing a property that TypeScript may infer as {}.
   */
  const stateRecord = asRecord(response.state);

  const containers: unknown[] = [
    stateRecord["trust_intelligence"],
    asRecord(stateRecord["downstream"])["trust_intelligence"],
  ];

  for (const container of containers) {
    const source = asRecord(container);

    for (const candidate of [key, ...aliases]) {
      const value = source[candidate];

      if (value !== undefined && value !== null) {
        return {
          value,
          source: "TRUST_INTELLIGENCE",
        };
      }
    }
  }

  return {
    value: undefined,
    source: "UNAVAILABLE",
  };
}

function readFindingsValueInternal(
  response: UCSClaimResponse,
  key: string,
  aliases: string[],
): ResolvedClaimOutput {
  const source = asRecord(response.state?.findings);

  for (const candidate of [key, ...aliases]) {
    const value = source[candidate];

    if (value !== undefined && value !== null) {
      return {
        value,
        source: "CLAIM_OPERATIONS",
      };
    }
  }

  return {
    value: undefined,
    source: "UNAVAILABLE",
  };
}

function readTpsValueInternal(
  response: UCSClaimResponse,
  key: string,
  aliases: string[],
): ResolvedClaimOutput {
  const source = asRecord(response.state?.performance);

  for (const candidate of [key, ...aliases]) {
    const value = source[candidate];

    if (value !== undefined && value !== null) {
      return {
        value,
        source: "TPS",
      };
    }
  }

  return {
    value: undefined,
    source: "UNAVAILABLE",
  };
}

export function readTpsValue(
  response: UCSClaimResponse,
  key: string,
  ...aliases: string[]
): ResolvedClaimOutput {
  return readTpsValueInternal(response, key, aliases);
}

export function readDasValue(
  response: UCSClaimResponse,
  key: string,
): ResolvedClaimOutput {
  return readDasValueInternal(response, key);
}

export function readVerificationValue(
  response: UCSClaimResponse,
  key: string,
  ...aliases: string[]
): ResolvedClaimOutput {
  return readVerificationValueInternal(response, key, aliases);
}

export function readTrustValue(
  response: UCSClaimResponse,
  key: string,
  ...aliases: string[]
): ResolvedClaimOutput {
  return readTrustValueInternal(response, key, aliases);
}

/**
 * Canonical reader for due-diligence / investigation findings.
 */
export function readFindingsValue(
  response: UCSClaimResponse,
  key: string,
  ...aliases: string[]
): ResolvedClaimOutput {
  return readFindingsValueInternal(response, key, aliases);
}

/**
 * Compatibility alias for callers that use the broader investigation name.
 */
export function readInvestigationValue(
  response: UCSClaimResponse,
  key: string,
  ...aliases: string[]
): ResolvedClaimOutput {
  return readFindingsValueInternal(response, key, aliases);
}

export function displayClaimOutput(value: unknown): string {
  if (value === undefined || value === null || value === "") {
    return "—";
  }

  if (Array.isArray(value)) {
    return value.length
      ? value.map(displayClaimOutput).join(", ")
      : "—";
  }

  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }

  return String(value);
}