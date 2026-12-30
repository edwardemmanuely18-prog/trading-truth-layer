import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx", "utf8");
const reports = readFileSync("src/components/public-trust-layer/PTLReportPublicationWorkspace.tsx", "utf8");
const api = readFileSync("src/lib/public-trust-layer-api.ts", "utf8");
const verification = readFileSync("src/app/verify/report/[reportId]/page.tsx", "utf8");
assert.match(verification, /src=\{\`\/api\/public\/verify\/report\/\$\{encodeURIComponent\(report\.report_id\)\}\/qr\`\}/);
assert.doesNotMatch(verification, /Document access is not authorized/);
assert.doesNotMatch(verification, /not permission to download/);
assert.doesNotMatch(verification, /original report document is not made available/);


assert.match(page, /Institutional profile &amp; recipients/);
assert.match(page, /Report publication/);
assert.match(page, /<PTLReportPublicationWorkspace workspaceId=\{workspaceId\} \/>/);

for (const type of [
  "VERIFICATION_CERTIFICATE",
  "INSTITUTIONAL_CLAIM_REPORT",
  "ALLOCATOR_DUE_DILIGENCE_REPORT",
  "INVESTIGATION_REPORT_PROJECTION",
]) {
  assert.ok(reports.includes(type), "missing PTL report type: " + type);
}
assert.match(reports, /Evidence Bundles require their own component manifest review/);
assert.match(reports, /candidate_for_review/);
assert.match(reports, /DISCLOSURE_REVIEW/);
assert.match(reports, /PUBLICATION_AUTHORIZATION/);
assert.match(reports, /pdf_file_access_authorized/);
assert.match(api, /listPTLReportPublicationReviews/);
assert.match(api, /createPTLReportPublicationReview/);
assert.match(api, /decidePTLReportPublicationReview/);
assert.match(api, /publishPTLReportPublicationReview/);

process.stdout.write("PTL publication governance workspace regression: passed\n");

assert.match(reports, /reportArtifacts\.find\(\(item\) => item\.publication_readiness\?\.candidate_for_review\)/);
assert.match(reports, /RPT2 \+ AIV2 linked/);
assert.match(reports, /candidateCount/);
assert.doesNotMatch(reports, /Summary publication is not file sharing/);

