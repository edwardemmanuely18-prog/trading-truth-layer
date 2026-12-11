import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const source = readFileSync(
  resolve(process.cwd(), "src/components/public-trust-layer/RecipientRegistryManager.tsx"),
  "utf8",
);

assert.match(source, /!legalName\.trim\(\) \? "Legal name"/, "new identity requires a legal name");
assert.match(source, /!institutionType\.trim\(\) \? "Institution type"/, "new identity requires an institution type");
assert.match(source, /!createReason\.trim\(\) \? "registration reason"/, "every registration requires a reason");
assert.match(source, /valid canonical recipient reference/, "existing identity mode explains an invalid canonical reference");
assert.match(source, /Complete the following before creating the registration:/, "disabled submission explains the missing requirements");
assert.match(source, /role="status"\s+aria-live="polite"/, "validation guidance is announced accessibly");
assert.match(source, /disabled=\{createBlocked\}/, "submit remains disabled until prerequisites are met");
assert.match(source, /aria-describedby=\{createBlockMessage && !creating \? "recipient-registration-create-hint" : undefined\}/, "submit control is associated with its explanation");
assert.match(source, /Creating registrationâ€¦/, "active submission continues to show progress");
assert.match(source, /if \(createInFlightRef\.current\) return;/, "duplicate submits remain blocked");
console.log("PTL Recipient Registry required-field feedback regression: PASS (10 assertions)");