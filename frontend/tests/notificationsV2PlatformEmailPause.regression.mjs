import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const settingsPage = fs.readFileSync(
  path.join(frontend, "src/components/settings-v2/WorkspaceSettingsV2Page.tsx"),
  "utf8",
);
const settingsApi = fs.readFileSync(
  path.join(frontend, "src/lib/workspace-settings-v2-api.ts"),
  "utf8",
);

assert.ok(settingsPage.includes("Workspace email notifications are currently disabled"));
assert.ok(settingsPage.includes("Workspace-generated email notifications are paused platform-wide."));
assert.ok(settingsPage.includes("Mandatory account-security communications"));
assert.ok(settingsPage.includes("will not trigger a backlog when email delivery is re-enabled."));
assert.ok(settingsPage.includes("!notificationPolicy.email_delivery_available"));
assert.ok(settingsPage.includes(' : "Disabled"'));
assert.ok(settingsPage.includes("Disabled platform-wide. Workspaces cannot enable email notifications"));
assert.ok(settingsPage.includes("checked={notificationPolicyDraft.in_app_enabled}"));
assert.ok(settingsPage.includes("Permit in-app inbox notifications"));
assert.ok(settingsApi.includes("email_delivery_available: boolean;"));

console.log("NOTIFICATIONS_V2_PLATFORM_EMAIL_PAUSE_UI=PASS");
