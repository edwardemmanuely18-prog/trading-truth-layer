import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(frontend, relative), "utf8");
const has = (source, pattern, message) => assert.match(source, pattern, message);
const lacks = (source, pattern, message) => assert.doesNotMatch(source, pattern, message);

const api = read("src/lib/notifications-v2-api.ts");
const center = read("src/components/notifications-v2/NotificationCenter.tsx");
const page = read("src/app/workspace/[workspaceId]/notifications/page.tsx");
const navbar = read("src/components/Navbar.tsx");
const layout = read("src/app/workspace/[workspaceId]/layout.tsx");

// API contract: recipient inbox and personal preferences are scoped to a workspace.
for (const route of [
  "/notifications/v2/inbox",
  "/notifications/v2/preferences",
  "/settings/v2/notifications",
]) assert.ok(api.includes(route), `missing API route ${route}`);
for (const operation of [
  "getNotificationsInbox",
  "updateNotificationsInboxItem",
  "getNotificationPreferences",
  "updateNotificationPreferences",
  "getWorkspaceNotificationPolicy",
  "updateWorkspaceNotificationPolicy",
]) assert.ok(api.includes(`function ${operation}`), `missing API client ${operation}`);
assert.ok(api.includes("expected_updated_at"), "inbox mutations must use optimistic timestamp concurrency");
assert.ok(api.includes("expected_version"), "preference mutations must use optimistic version concurrency");

// Inbox contract: only recipient-copy state changes; source alert lifecycle remains immutable.
assert.ok(center.includes("recipient_state: nextState"), "inbox actions must update recipient copy state");
assert.ok(center.includes("ARCHIVED") && center.includes("UNREAD") && center.includes("READ"), "recipient-state filters are incomplete");
assert.ok(center.includes("next_cursor"), "cursor pagination is missing");
assert.ok(center.includes("cannot override workspace policy"), "personal preferences must respect workspace policy");
assert.ok(center.includes("Mandatory account-security communications"), "Authentication security-email boundary is missing");
lacks(center, /source_entity_id/i, "UI must not infer or expose source entity identifiers");
lacks(center, /acknowledge|investigate|resolve/i, "UI must not mutate source alert lifecycle");

// Route contract: page resolves a positive workspace id, uses the shared workspace shell,
// and mounts the recipient-facing Notification Center.
assert.ok(page.includes("useParams"), "workspace route must resolve its route parameter");
assert.ok(page.includes("Number.isSafeInteger(workspaceId) && workspaceId > 0"), "workspace id must be validated");
assert.ok(page.includes("NotificationCenter") && page.includes("Navbar"), "workspace route must mount the shared Navbar and Notification Center");

// Parent-layout integration contract. The layout is a dynamic preflight rather than a stale hash lock:
// it must still provide workspace time context and must not mount a second Navbar.
assert.ok(layout.includes("WorkspaceTimeProvider"), "workspace layout must provide the time context required by NotificationCenter");
lacks(layout, /import[^\r\n]*\bNavbar\b[^\r\n]*from|<Navbar(?:\s|\/|>)/, "workspace layout already renders Navbar; do not add a duplicate Navbar in this route");

// Navigation rebase: workspace-specific, accessible, active on the inbox route.
assert.ok(navbar.includes("import { Bell, Fingerprint, Lock, MonitorSmartphone } from \"lucide-react\";"), "Bell icon import missing from current Navbar");
assert.ok(navbar.includes("href={`${base}/notifications`}"), "workspace Notification Center navigation link is missing");
assert.ok(navbar.includes("resolvedWorkspaceId ? ("), "Notification Center link must require a resolved workspace");
assert.ok(navbar.includes("startsWithPath(currentPath, `${base}/notifications`)"), "Notification Center active-route state is missing");
assert.ok(navbar.includes("aria-label={unreadCount > 0 ? `Open personal Notification Center, ${unreadCount} unread` : \"Open personal Notification Center\"}"), "Notification Center link needs an accessible label including unread count when present");
assert.ok(navbar.includes("<Bell size={15} aria-hidden=\"true\" />"), "decorative Bell icon must be hidden from assistive technology");
assert.ok(navbar.includes("flex flex-wrap items-center justify-start gap-3 xl:justify-end"), "operator area must wrap without displacing workspace controls");

// Current-version preservation checks prevent accidental replacement with the older 01D-02 Navbar.
for (const marker of [
  "getWorkspaceNavigationEntitlementsV2",
  "formatWorkspaceRelationship",
  "data-ttl-iis-navbar=\"true\"",
  "data-iis-case-shell-aware=\"true\"",
  "aria-label=\"Account security\"",
  "data-iis-case-navigation=\"compact\"",
  "Current system modules",
  "Workspace navigation",
]) assert.ok(navbar.includes(marker), `current Navbar functionality marker missing: ${marker}`);

console.log("NOTIFICATIONS_01D_02_REBASED_FRONTEND_SOURCE_TESTS=PASS");
console.log("CHECKS=38/38");
