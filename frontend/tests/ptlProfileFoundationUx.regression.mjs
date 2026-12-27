import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "src");
const profile = readFileSync(resolve(root, "components/public-trust-layer/ProfileFoundationWorkspace.tsx"), "utf8");
const ownership = readFileSync(resolve(root, "components/public-trust-layer/PTLOwnershipStructureWorkspace.tsx"), "utf8");
const api = readFileSync(resolve(root, "lib/public-trust-layer-api.ts"), "utf8");

// The canonical inventory keeps the four summary cards outside the disclosure.
const summaryStart = profile.indexOf('title="Canonical workspace account inventory"');
const summaryEnd = profile.indexOf('title="Profile review depth"', summaryStart);
assert.ok(summaryStart >= 0 && summaryEnd > summaryStart, "account inventory section must remain present");
const inventory = profile.slice(summaryStart, summaryEnd);
assert.match(inventory, /Registry accounts/, "inventory summary must show total canonical accounts");
assert.match(inventory, /Eligible identities/, "inventory summary must show eligible identities");
assert.match(inventory, /Already profiled/, "inventory summary must show linked identities");
assert.match(inventory, /Not yet eligible/, "inventory summary must show blocked identities");
assert.match(inventory, /aria-expanded=\{accountInventoryExpanded\}/, "inventory disclosure must expose expanded state");
assert.match(inventory, /aria-controls="ptl-canonical-account-inventory-details"/, "inventory disclosure must control the detailed inventory region");
assert.match(inventory, /hidden=\{!accountInventoryExpanded\}/, "only the detailed account table must collapse");
assert.ok(
  inventory.indexOf("Registry accounts") < inventory.indexOf('id="ptl-canonical-account-inventory-details"'),
  "four summary cards must remain outside the collapsible details region",
);
assert.match(inventory, /Expand account inventory/, "collapsed inventory must have an explicit expand action");
assert.match(inventory, /Collapse account inventory/, "expanded inventory must have an explicit collapse action");
assert.match(inventory, /Load more accounts/, "paginated inventory loading must remain available");
assert.match(inventory, /provider_account_id_masked/, "account reference must remain masked in the inventory");

// ACCOUNT is a canonical-link workflow, never a manually declared identity.
assert.match(profile, /type PTLCreateSubjectType = PTLSubjectType/, "subject selector contract must include ACCOUNT");
assert.match(profile, /<option value="ACCOUNT">Account<\/option>/, "create form must expose Account subject type");
assert.match(profile, /Link a canonical workspace account/, "account selection must be explicit in the create form");
assert.match(profile, /eligibleAccountCandidates\.map/, "link selector must use only eligible account candidates");
assert.match(profile, /candidate\.available_for_profile && !candidate\.already_linked/, "account selector must exclude ineligible or already-linked records");
assert.match(profile, /selectedWorkspaceAccountId/, "account selector must bind the chosen canonical identity");
assert.match(profile, /account_subject\.manage/, "account linking is gated by its dedicated workspace operation entitlement");
assert.match(profile, /EntitlementActionGate workspaceId=\{workspaceId\} entitlementKey="feature\.public_trust\.account_subject\.manage"/, "single-account linking requires the dedicated operation entitlement");
assert.match(profile, /createPTLAccountSubject\(/, "single-account linking uses the canonical account-subject API");
assert.match(profile, /linkAllEligibleAccountSubjects/, "bulk linking is available for the full eligible account inventory");
assert.match(profile, /Link all eligible/, "bulk linking is explicit in the account inventory");
assert.match(profile, /activatePTLSubject\(/, "linked account subjects are activated only after the backend revalidates identity and source binding");
assert.match(profile, /remain DRAFT/, "activation failures leave a visible PTL draft instead of hiding partial results");
assert.match(profile, /accountCandidatesHasMore/, "bulk linking requires the full candidate inventory before processing");
assert.match(api, /workspace_account_id: string/, "account link must reference the canonical workspace account ID");
assert.doesNotMatch(
  inventory,
  /provider_account_id\s*\}\}/,
  "raw provider account identity must not be exposed in inventory rows",
);

// Evidence links are optional ownership-declaration references, not a second registry.
assert.match(ownership, /Supporting Evidence Registry links/, "ownership evidence subsection must be clearly named");
assert.match(ownership, /This is not a second evidence register/, "ownership page must explain registry ownership boundary");
assert.match(ownership, /Add \/ view evidence links/, "supporting references must be explicitly disclosed on demand");
assert.match(ownership, /aria-expanded=\{evidenceReferencesExpanded\}/, "evidence link disclosure must expose its state");
assert.match(ownership, /hidden=\{!evidenceReferencesExpanded\}|evidenceReferencesExpanded \? \(/, "evidence inputs must be collapsed by default");
assert.match(ownership, /payload\.evidence_references\.length/, "existing evidence links must remain visible by count");
assert.match(ownership, /Evidence Registry ID, version and SHA-256/, "the reference must remain bound to an exact canonical evidence version");

console.log("PTL profile foundation UX regressions: PASS");
