import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const source = readFileSync(
  resolve(process.cwd(), "src/components/public-trust-layer/RecipientRegistryManager.tsx"),
  "utf8",
);

const noticeIndex = source.indexOf("{notice && (");
const detailsIndex = source.indexOf('<details className="rounded-lg border border-slate-200 bg-slate-50 p-3" open>');
assert.ok(noticeIndex >= 0 && detailsIndex > noticeIndex, "operation notice renders outside and before the collapsible registry details section");
assert.match(source, /role=\{notice\.tone === "success" \? "status" : "alert"\}/, "success and error messages use distinct accessible roles");
assert.match(source, /aria-live=\{notice\.tone === "success" \? "polite" : "assertive"\}/, "notice urgency is announced accessibly");
assert.match(source, /const \[creating, setCreating\] = useState\(false\);/, "registration creation has dedicated pending state");
assert.match(source, /if \(createInFlightRef\.current\) return;/, "rapid repeated submissions are blocked synchronously");
assert.match(source, /createInFlightRef\.current = true;\s*setCreating\(true\);/, "submission lock and pending state activate before the API request");
assert.match(source, /finally \{\s*createInFlightRef\.current = false;\s*setCreating\(false\);/, "submission state and lock reset after success or failure");
assert.match(source, /aria-busy=\{creating\}/, "create form exposes its busy state");
assert.ok(
  source.includes("const createBlocked = creating || !registryAvailable || loading || createMissingFields.length > 0;")
    && source.includes("disabled={createBlocked}"),
  "submit button is disabled through the centralized creation guard",
);
assert.match(source, /Creating registrationâ€¦/, "submit button shows clear in-progress text");
assert.match(source, /await createPTLRecipientRegistration\(workspaceId, payload\);/, "existing registration API call remains intact");
assert.match(source, /await refresh\(\);/, "successful creation still refreshes the registry");
assert.match(source, /New registrations are eligible for the normal grant workflow after a different authorized approver attests to the exact recipient identity/, "maker-checker helper text remains intact");
assert.match(source, /Supporting evidence exception review/, "supporting identity evidence remains an optional exception");
console.log("PTL Recipient Registry feedback regression: PASS (13 assertions)");