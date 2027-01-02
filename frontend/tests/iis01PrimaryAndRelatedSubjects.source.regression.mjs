import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const form = await readFile(
  new URL("../src/components/institutional-investigation-v2/intake/InvestigationIntakeForm.tsx", import.meta.url),
  "utf8",
);
const ptlApi = await readFile(
  new URL("../src/lib/public-trust-layer-api.ts", import.meta.url),
  "utf8",
);
const resolver = await readFile(
  new URL("../../backend/app/services/investigation_center_v2/services/canonical_subject_resolution.py", import.meta.url),
  "utf8",
);

const subjectTypes = form.slice(
  form.indexOf("const SUBJECT_TYPES = ["),
  form.indexOf("const REFERRAL_REASONS = ["),
);
const subjectTypeValues = [...subjectTypes.matchAll(/value: "([A-Z_]+)"/g)].map((match) => match[1]);
assert.deepEqual(subjectTypeValues, ["INSTITUTION", "ACCOUNT", "CLAIM"]);
assert.match(form, /related_subject_ids:\s*selectedRelatedSubjectIds/);
assert.match(form, /getPTLRelationshipGraph\(workspaceId, ptlInstitution\.subject_id\)/);
assert.match(form, /iec_institutional_profile_id === iecProfileId/);
assert.match(form, /setSelectedRelatedSubjectIds\(\[\]\)/);
assert.ok(form.includes('if (next === "CLAIM")') && form.includes('setIecProfileId("")'));
assert.match(form, /if \(!iecProfileId\)[\s\S]*?setIecSystemsLoading\(false\)/);
assert.ok(form.includes('setIecProfileId("")'));
assert.match(form, /\$\{item\.name\} · \$\{formatIISLabel\(item\.claim_type\)\} · \$\{formatIISLabel\(item\.lifecycle\)\}/);
assert.doesNotMatch(form, /v\$\{item\.version_number\}/);
assert.ok(form.includes("Claim {selectedClaim.id} · {formatIISLabel(selectedClaim.claim_type)}"));
assert.ok(!form.includes("Version {selectedClaim.version_number}"));
assert.ok(form.includes('{claimVersionText || "—"}'));

assert.match(ptlApi, /export function listPTLSubjects\([\s\S]*?subjectType\?: PTLSubjectType/);
assert.match(ptlApi, /params\.set\("subject_type", subjectType\)/);
assert.match(ptlApi, /export function getPTLRelationshipGraph/);

assert.match(resolver, /workspace_id=:workspace_id[\s\S]*?iec_institutional_profile_id=:profile_id/);
assert.match(resolver, /effective_from <= :as_of/);
assert.match(resolver, /effective_to IS NULL OR r\.effective_to >= :as_of/);
assert.match(resolver, /INSTITUTION_MANAGES_FUND/);
assert.match(resolver, /INSTITUTION_MANAGES_STRATEGY/);
assert.match(resolver, /FUND_HAS_STRATEGY/);
assert.match(resolver, /profile_status <> 'ARCHIVED'/);

console.log("IIS primary / related subject source regression: 23 assertions PASS");
