import assert from "node:assert/strict";
import fs from "node:fs";

const helper = fs.readFileSync("src/lib/notifications-v2-time.ts", "utf8");
const center = fs.readFileSync("src/components/notifications-v2/NotificationCenter.tsx", "utf8");
const runtime = fs.readFileSync("src/components/notifications-v2/NotificationRuntimeProvider.tsx", "utf8");

assert.ok(helper.includes('formatWorkspaceDateTime('), "notification timestamps use the shared workspace datetime formatter");
assert.ok(helper.includes('"UTC"'), "notification timestamp formatter pins output to UTC");
assert.ok(helper.includes('+ " UTC"'), "notification timestamp formatter explicitly labels UTC");
assert.ok(helper.includes('normalized += "Z"'), "legacy zone-less API timestamps are interpreted as UTC");
assert.ok(center.includes('from "../../lib/notifications-v2-time"'), "Notification Center uses the shared notification UTC formatter");
assert.ok(center.includes('formatNotificationUtcTimestamp(value, locale, dateFormat)'), "occurred, received, and preference times use the canonical UTC helper");
assert.ok(!center.includes('formatWorkspaceDateTime('), "Notification Center cannot silently fall back to workspace-local time");
assert.ok(runtime.includes('from "../../lib/notifications-v2-time"'), "live notification toast uses the shared UTC formatter");
assert.ok(runtime.includes('Received · {formatNotificationUtcTimestamp(item.created_at)}'), "live toast displays its receipt time with UTC");

console.log("Notifications V2 UTC timestamp source regression checks passed.");
