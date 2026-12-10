/** Base domain access states. No Access is the mandatory onboarding default. */
export const DOMAIN_ACCESS_LEVELS = [
  "no_access",
  "read_only",
  "operating",
] as const;

export type DomainAccessLevel = (typeof DOMAIN_ACCESS_LEVELS)[number];

export const DOMAIN_ACCESS_LEVEL_LABELS: Record<DomainAccessLevel, string> = {
  no_access: "No Access",
  read_only: "Read-only",
  operating: "Operating",
};

export const DEFAULT_DOMAIN_ACCESS_LEVEL: DomainAccessLevel = "no_access";

export function isDomainAccessLevel(value: string): value is DomainAccessLevel {
  return DOMAIN_ACCESS_LEVELS.some((level) => level === value);
}
