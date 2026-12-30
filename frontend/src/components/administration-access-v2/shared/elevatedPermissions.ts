/** Elevated permissions are independent grants, never implied by Operating. */
export const ELEVATED_PERMISSION_ACTIONS = [
  "approve",
  "verify",
  "publish",
  "lock",
  "export",
  "administer",
] as const;

export type ElevatedPermissionAction =
  (typeof ELEVATED_PERMISSION_ACTIONS)[number];

export const ELEVATED_PERMISSION_LABELS: Record<
  ElevatedPermissionAction,
  string
> = {
  approve: "Approve",
  verify: "Verify",
  publish: "Publish",
  lock: "Lock",
  export: "Export",
  administer: "Administer",
};

/** Explicit backend-matched V2 action/domain allowlist. Unsupported pairs are not selectable. */
export function getElevatedPermissionLabel(domain: string, action: ElevatedPermissionAction): string {
  if (domain === "claim_operations" && action === "approve") return "Verify (legacy grant)";
  return ELEVATED_PERMISSION_LABELS[action];
}

export const ELEVATED_PERMISSION_DOMAIN_ACTIONS = {
  dashboard: ["export"],
  evidence_acquisition: ["export", "administer"],
  evidence_registry: ["export", "administer"],
  claim_operations: ["verify", "publish", "lock", "export"],
  market_environment: ["export", "administer"],
  trust_intelligence: ["export"],
  iis: ["approve", "export", "administer"],
  public_trust_layer: ["approve", "publish", "export", "administer"],
  administration: ["approve", "export", "administer"],
} as const satisfies Record<string, readonly ElevatedPermissionAction[]>;
