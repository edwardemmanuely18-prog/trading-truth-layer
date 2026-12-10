import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const read = (p) => fs.readFileSync(path.join(frontendRoot, p), "utf8");
const placeholder = read("src/components/WorkspaceV2Placeholder.tsx");
const navbar = read("src/components/Navbar.tsx");

assert.ok(placeholder.includes('import Navbar from "./Navbar";'), "Shared V2 placeholder must import the canonical workspace Navbar.");
assert.ok(/<Navbar\s*\/>/.test(placeholder), "Shared V2 placeholder must render the canonical workspace Navbar.");
assert.ok(placeholder.indexOf("<Navbar") < placeholder.indexOf("<main"), "Workspace Navbar must appear above placeholder content.");
assert.equal((placeholder.match(/<Navbar\s*\/>/g) || []).length, 1, "The canonical workspace Navbar must render exactly once.");
assert.ok(navbar.includes('aria-label="Primary institutional domains"'), "Canonical Navbar must retain primary institutional domain navigation.");
assert.ok(navbar.includes('aria-label="Current system modules"'), "Canonical Navbar must retain the Current Module navigation row.");
assert.ok(navbar.includes("DASHBOARD_V2_ROUTES"), "Dashboard V2 module links must remain available through the canonical Navbar.");
assert.ok(navbar.includes("PUBLIC_TRUST_V2_ROUTES"), "Public Trust Layer V2 module links must remain available through the canonical Navbar.");
assert.ok(navbar.includes('activeDomain === "dashboard"'), "Dashboard path must resolve to Dashboard module navigation.");
assert.ok(navbar.includes('activeDomain === "public"'), "Public Trust Layer path must resolve to Public Trust module navigation.");
assert.ok(navbar.includes("contextualLinks.map"), "The standard Current Module navigation renderer must remain authoritative.");

console.log("TTL V2 shared workspace Navbar integration regression: PASS (10 assertions)");
