import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const shell = read("../src/components/platform-owner/PlatformOwnerControlCentreShell.tsx");
const view = read("../src/components/platform-owner/PlatformOwnerControlCentre.tsx");
const api = read("../src/lib/platform-owner-control-api.ts");
const auditRoute = read("../src/app/internal/owner/audit/page.tsx");

assert.match(shell, /getPlatformOwnerAccess/);
assert.match(shell, /Restricted platform area/);
assert.match(shell, /Read-only control plane/);
assert.match(shell, /workspace 1 founder record/);
assert.match(shell, /MFA/);
assert.match(shell, /Access & audit/);
assert.match(shell, /BASE \+ "\/audit"/);
assert.match(view, /getPlatformOwnerOverview/);
assert.match(view, /listPlatformOwnerUsers/);
assert.match(view, /listPlatformOwnerWorkspaces/);
assert.match(view, /listPlatformOwnerSubscriptions/);
assert.match(view, /listPlatformOwnerAuditEvents/);
assert.match(view, /section === "audit"/);
assert.match(view, /Access audit register/);
assert.match(view, /timeZone:\s*"UTC"/);
assert.match(view, /UTC/);
assert.match(view, /workspace baseline/);
assert.doesNotMatch(view, /password_hash|token_hash|paddle_subscription_id|stripe_customer_id|ip_address|user_agent/i);
assert.match(api, /cache:\s*"no-store"/);

assert.doesNotMatch(view, /User reference #/);

assert.match(auditRoute, /PlatformOwnerControlCentre/);

const navbar = read("../src/components/Navbar.tsx");

assert.doesNotMatch(view, /\bV2\b|\bv2\b/i);
assert.doesNotMatch(shell, /\bV2\b|\bv2\b/i);
assert.match(view, /function displayLabel/);
assert.match(view, /xl:table-cell/);
assert.match(view, /xl:table-row/);
assert.match(view, /grid-cols-1/);
assert.doesNotMatch(view, /overflow-x-auto|minWidth=/);
assert.match(navbar, /const isWorkspaceOneRoute/);
assert.match(navbar, /resolvedWorkspaceId === 1/);
assert.match(navbar, /href="\/internal\/owner"/);
assert.match(navbar, /Platform Control Centre/);
assert.doesNotMatch(navbar, /getPlatformOwnerAccess\(\)/);
