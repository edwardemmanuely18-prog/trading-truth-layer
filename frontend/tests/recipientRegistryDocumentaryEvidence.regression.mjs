import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const component = readFileSync("src/components/public-trust-layer/RecipientRegistryManager.tsx", "utf8");
const api = readFileSync("src/lib/public-trust-layer-api.ts", "utf8");

for (const token of [
  "uploadPTLRecipientIdentityDocument",
  "listPTLRecipientIdentityDocuments",
  "downloadPTLRecipientIdentityDocument",
  "rejectPTLRecipientIdentityDocument",
]) {
  assert.ok(component.includes(token), "recipient registry UI must use " + token);
  assert.ok(api.includes("function " + token), "recipient registry API must expose " + token);
}

assert.match(component, /I inspected this exact document and attest that it identifies the legal entity and jurisdiction/);
assert.match(component, /documentIdentityAttested/);
assert.match(component, /selectedEvidence\.evidenceSourceType !== evidenceMode/);
assert.match(component, /another authorized reviewer must inspect the original file/);
assert.match(component, /Only PDF, PNG, JPG, JPEG or WEBP identity documents are accepted/);
assert.match(api, /X-PTL-Document-Integrity/);
assert.match(api, /verify-documentary/);
assert.match(api, /cache: "no-store"/);

process.stdout.write("PTL recipient documentary evidence frontend regression: passed\n");
