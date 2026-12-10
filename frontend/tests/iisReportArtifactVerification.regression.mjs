import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, '..');
const componentPath = process.argv[2] || path.join(frontendRoot, 'src/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench.tsx');
const apiPath = path.join(frontendRoot, 'src/lib/institutional-investigation-v2-api.ts');
const component = fs.readFileSync(componentPath, 'utf8');
const api = fs.readFileSync(apiPath, 'utf8');
let assertions = 0;
function check(label, condition) {
  assert.ok(condition, label);
  assertions += 1;
  process.stdout.write(`PASS | ${label}\n`);
}

check('Generation sends the current same-origin base URL for offline QR creation', component.includes('const verificationBaseUrl = window.location.origin') && component.includes('verification_base_url: verificationBaseUrl'));
check('Verification QR origin is derived from the active browser origin and not hard-coded to localhost', component.includes('window.location.origin') && !/https?:\/\/localhost(?::\d+)?/i.test(component));
check('QR generation origin participates in the idempotency request basis', component.includes('verification_base_url: verificationBaseUrl,') && component.includes('getRequestKey("report-generation", keyBasis)'));
check('QR query parsing requires report, positive version and artifact identity', ['verifyReport', 'verifyVersion', 'verifyArtifact'].every((value) => component.includes(`query.get("${value}")`)) && component.includes('Number.isSafeInteger(version)'));
check('The verifier calls the canonical case-scoped API method', component.includes('api.verifyReportArtifact(context, reportId, version, artifactId)'));
check('The verification API sends a protected caseOperation request', api.includes('async verifyReportArtifact(') && api.includes('/artifacts/${encodeURIComponent(validateOpaqueId(artifactId, "artifactId"))}/verification') && api.includes('return caseOperation('));
check('Integrity result is explicit and separates integrity from findings assurance', component.includes('artifactVerification.status === "verified"') && component.includes('This confirms stored-file integrity; it does not certify the truth of the report findings'));
check('The verification panel displays server-computed PDF and source snapshot hashes', component.includes('content_sha256') && component.includes('source_snapshot_sha256'));
check('The requested QR version remains selected instead of being overwritten by current version', component.includes('requestedReportId === selectedReportId') && component.includes('setSelectedVersion(String(queryVersionIsValid ? requestedVersion : current))'));
check('Verification UI does not add public publication or disclosure controls', !/public verification route|publish.*QR/i.test(component));

check('Interrupted-generation recovery supplies the same-origin verification base URL', component.includes('recovery_reason: generationRecoveryReason.trim()') && component.includes('verification_base_url: window.location.origin'));
process.stdout.write(`IIS report artifact verification UI regression: PASS (${assertions}/${assertions})\n`);
