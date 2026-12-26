import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/app/workspace/[workspaceId]/roles/page.tsx", "utf8");

// The API deliberately includes archived profiles so historical assignments
// can still be reconstructed. The active role catalogue must filter them out.
assert.match(
  page,
  /const activeProfiles = useMemo\(\s*\(\) => profiles\.filter\(\(item\) => item\.status === "active"\)/,
  "the catalogue derives a distinct active-only profile collection",
);
assert.match(
  page,
  /activeProfiles\.find\(\(item\) => item\.id === selectedProfileId\)/,
  "an archived profile cannot remain the selected current profile",
);
assert.match(
  page,
  /const activeProfileResult = profileResult\.filter\(\(item\) => item\.status === "active"\)/,
  "loading selects only an active profile by default",
);
assert.match(
  page,
  /setProfiles\(profileResult\)/,
  "the full API response is retained for historical profile context",
);
assert.match(
  page,
  /activeProfiles\.map\(\(profile\) => \(/,
  "only active profiles are rendered as catalogue cards",
);
assert.match(
  page,
  /<Metric label="Access profiles" value=\{activeProfiles\.length\} \/>/,
  "the page summary counts only profiles offered in the active catalogue",
);
assert.match(
  page,
  /activeProfiles\.length === 0/,
  "the empty state is based on available active profiles, not archived history",
);
assert.doesNotMatch(
  page,
  /\{profiles\.map\(\(profile\) => \(/,
  "raw API profiles are never rendered directly as active role cards",
);

const apiProfiles = [
  { id: 1, code: "reviewer", status: "active" },
  { id: 2, code: "approver", status: "active" },
  { id: 3, code: "reviewer_approver", status: "archived" },
];
const activeProfiles = apiProfiles.filter((profile) => profile.status === "active");
assert.deepEqual(activeProfiles.map((profile) => profile.code), ["reviewer", "approver"]);
assert.equal(activeProfiles.some((profile) => profile.code === "reviewer_approver"), false);
assert.equal(apiProfiles.find((profile) => profile.code === "reviewer_approver").status, "archived");

console.log("Archived profile catalogue regression: passed");
