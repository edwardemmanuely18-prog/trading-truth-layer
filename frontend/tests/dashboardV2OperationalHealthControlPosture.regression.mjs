import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const api = fs.readFileSync(path.join(root, "src/lib/dashboard-v2-api.ts"), "utf8");
const client = fs.readFileSync(path.join(root, "src/components/dashboard-v2/OperationalHealthControlPostureClient.tsx"), "utf8");
const page = fs.readFileSync(path.join(root, "src/app/workspace/[workspaceId]/dashboard/operational-health-control-posture/page.tsx"), "utf8");
const purposeSession = fs.readFileSync(path.join(root, "src/lib/iis-access-purpose-session.ts"), "utf8");
const iisApi = fs.readFileSync(path.join(root, "src/lib/investigation-action-oversight-api.ts"), "utf8");

assert.match(api, /DashboardOperationalHealthControlPostureResponse/);
assert.match(api, /getDashboardV2OperationalHealthControlPosture\(/);
assert.match(api, /\/dashboard\/v2\/operational-health-control-posture/);
assert.match(api, /method: "GET"/);
assert.match(api, /cache: "no-store"/);
assert.match(client, /getDashboardV2OperationalHealthControlPosture\(workspaceId,\s*controller\.signal\)/);
assert.match(client, /getInvestigationActionOversight\(/);
assert.match(client, /readIISAccessPurposeRecordWithWorkspaceSharing\(/);
assert.match(client, /pruneIISAccessPurposeRecordsForUser\(/);
assert.match(iisApi, /"X-IIS-Access-Purpose": normalizedPurpose/);
assert.match(purposeSession, /readIISAccessPurposeRecordWithWorkspaceSharing/);
assert.match(client, /already-applied workspace IIS access purpose/);
assert.match(client, /does not calculate a universal health score/);
assert.match(client, /Trust Intelligence remains the owner of institutional trust assessment/);
assert.match(client, /current principal's authorized case portfolio/i);
assert.match(client, /Not reported/);
assert.match(page, /OperationalHealthControlPostureClient/);
assert.doesNotMatch(page, /WorkspaceV2Placeholder/);
assert.doesNotMatch(client, /method:\s*"(POST|PUT|PATCH|DELETE)"/);
assert.doesNotMatch(client, /createIISAccessPurposeRecord|writeIISAccessPurposeRecord|applyIISAccessPurpose|retryMarketEnvironment|executeMarketEnvironmentAcquisition|materializeMarketEnvironmentState/);
assert.doesNotMatch(client, /setIISAccessPurpose|submitIISAccessPurpose|approveAction|retryAction/);

console.log("DASHBOARD_V2_OPERATIONAL_HEALTH_CONTROL_POSTURE_SOURCE_REGRESSION=PASS");
