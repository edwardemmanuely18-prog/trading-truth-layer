import { parseEntitlementsV2RolloutStatus } from "../src/lib/entitlements-v2-rollout";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

assert(
  parseEntitlementsV2RolloutStatus({ workspace_id: 1, enabled: false }, 1) === false,
  "disabled rollout must be represented as disabled",
);
assert(
  parseEntitlementsV2RolloutStatus({ workspace_id: 1, enabled: true }, 1) === true,
  "enabled rollout must allow page-decision evaluation to continue",
);

let rejectedWorkspaceMismatch = false;
try {
  parseEntitlementsV2RolloutStatus({ workspace_id: 2, enabled: false }, 1);
} catch {
  rejectedWorkspaceMismatch = true;
}
assert(rejectedWorkspaceMismatch, "rollout status from another workspace must be rejected");

let rejectedMissingFlag = false;
try {
  parseEntitlementsV2RolloutStatus({ workspace_id: 1 }, 1);
} catch {
  rejectedMissingFlag = true;
}
assert(rejectedMissingFlag, "missing rollout flag must fail closed");

console.log("IIS Entitlements V2 rollout compatibility regression checks passed.");
