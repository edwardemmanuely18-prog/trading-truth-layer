/** Canonical TTL V2 domain identifiers. Keep in sync with backend access_catalog.py. */
export const TTL_DOMAINS = [
  { key: "dashboard", label: "Dashboard" },
  { key: "evidence_acquisition", label: "Evidence Acquisition" },
  { key: "evidence_registry", label: "Evidence Registry" },
  { key: "claim_operations", label: "Claim Operations" },
  { key: "market_environment", label: "Market Environment" },
  { key: "trust_intelligence", label: "Trust Intelligence" },
  { key: "iis", label: "Institutional Investigation Centre" },
  { key: "public_trust_layer", label: "Public Trust Layer" },
  { key: "administration", label: "Administration" },
] as const;

export type TTLDomainKey = (typeof TTL_DOMAINS)[number]["key"];
export const TTL_DOMAIN_KEYS: readonly TTLDomainKey[] = TTL_DOMAINS.map(
  (domain) => domain.key,
);

export function isTTLDomainKey(value: string): value is TTLDomainKey {
  return TTL_DOMAIN_KEYS.some((key) => key === value);
}
