import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const helper = readFileSync("src/lib/claimLifecycleAuthorization.ts", "utf8");
const component = readFileSync("src/components/ClaimLifecycleActions.tsx", "utf8");
const gate = readFileSync("src/hooks/useWorkspaceGate.ts", "utf8");

assert.match(helper, /claims\.manage/);
assert.match(helper, /resource_domain_access/);
assert.match(helper, /resource_scoped_actions/);
assert.match(helper, /elevated_actions/);
assert.match(helper, /verify: "verify"/);
const elevated = readFileSync("src/components/administration-access-v2/shared/elevatedPermissions.ts", "utf8");
assert.match(elevated, /claim_operations: \["verify", "publish", "lock", "export"\]/);
assert.match(elevated, /Verify \(legacy grant\)/);
assert.doesNotMatch(elevated.match(/claim_operations: \[([^\]]+)\]/)?.[1] || "", /approve/);
assert.match(helper, /no_access/);

assert.match(component, /getWorkspaceAuthorizationV2\(workspaceId\)/);
assert.match(component, /hasClaimLifecycleAuthorization\(authorization, action, claimId\)/);
assert.match(component, /Lifecycle actions remain disabled/);
assert.match(component, /claimId: claimSchemaId,\s*authorization: effectiveAuthorization/);
assert.equal((component.match(/authorization: effectiveAuthorization/g) || []).length, 6);
assert.doesNotMatch(component.slice(component.indexOf("function getActionAvailability"), component.indexOf("export default function ClaimLifecycleActions")), /workspaceRole|isOwner|isOperator/);

assert.match(gate, /hasClaimLifecycleAuthorization\(ctx\.authorization, lifecycleAction, ctx\.claimId/);
assert.doesNotMatch(gate.slice(gate.indexOf("const checkGate"), gate.indexOf("const gateAndExecute")).split("if (action === \"edit_draft\"")[0], /isOwner\(|isOperator\(/);

process.stdout.write("Claim lifecycle effective-authorization source contracts: passed\n");
