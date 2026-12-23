import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const appRoot = resolve(here, "..");
const repoRoot = resolve(appRoot, "..");
const page = readFileSync(resolve(appRoot, "src/app/guidebooks/page.tsx"), "utf8");
const reader = readFileSync(resolve(appRoot, "src/components/guidebooks/Domain01GuidebookReader.tsx"), "utf8");
const profileSource = readFileSync(resolve(repoRoot, "backend/app/services/administration_v2/access_profiles.py"), "utf8");
const catalogSource = readFileSync(resolve(repoRoot, "backend/app/services/administration_v2/access_catalog.py"), "utf8");
const startMarker = "<!-- CUSTOMER_GUIDEBOOK_START -->";
const endMarker = "<!-- CUSTOMER_GUIDEBOOK_END -->";
const profiles = [
  {n:"01", slug:"workspace-owner", name:"Workspace Owner", code:"workspace_owner", matrix:["Operating","Operating","Operating","Operating","Operating","Operating","Operating","Operating","Operating"]},
  {n:"02", slug:"workspace-administrator", name:"Workspace Administrator", code:"workspace_administrator", matrix:["Read-only","No Access","No Access","No Access","No Access","No Access","No Access","No Access","Operating"]},
  {n:"03", slug:"domain-operator", name:"Domain Operator", code:"domain_operator", matrix:["Read-only","Operating","Operating","Operating","Read-only","Read-only","Read-only","No Access","No Access"]},
  {n:"04", slug:"reviewer-approver", name:"Reviewer / Approver", code:"reviewer_approver", matrix:["Read-only","No Access","Read-only","Read-only","No Access","Read-only","Read-only","Read-only","No Access"]},
  {n:"05", slug:"auditor", name:"Auditor", code:"auditor", matrix:["Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only"]},
  {n:"06", slug:"billing-administrator", name:"Billing Administrator", code:"billing_administrator", matrix:["Read-only","No Access","No Access","No Access","No Access","No Access","No Access","No Access","Read-only"]},
  {n:"07", slug:"read-only-viewer", name:"Read-only Viewer", code:"read_only_viewer", matrix:["Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only"]},
];
const domains = ["Dashboard","Evidence Acquisition","Evidence Registry","Claim Operations","Market Environment","Trust Intelligence","Institutional Investigation Centre (IIS)","Public Trust Layer","Administration"];
const domainCodes = ["dashboard","evidence_acquisition","evidence_registry","claim_operations","market_environment","trust_intelligence","iis","public_trust_layer","administration"];

assert.equal((page.match(/guidebookPath: "\/guidebooks\/roles\//g) ?? []).length, 7, "All seven profiles must have dedicated readers.");
assert.match(page, /System access profile library/, "The role family must identify the system access profile library.");
assert.match(page, /Read role guidebook/, "Each profile card must expose its reader action.");
assert.doesNotMatch(page, /Access audit pending|Mapping pending/, "The role library must not retain generic pending cards.");
assert.match(reader, /contentLabel\?: "Domain" \| "Workflow" \| "Role"/, "Shared reader must support role guidebooks.");
assert.match(reader, /Role Guidebook preview/, "Reader must identify role articles.");
assert.match(catalogSource, /WORKSPACE_OWNER_BASELINE_CODE_V1/);
assert.match(catalogSource, /WORKSPACE_OWNER_BASELINE_CODE = "workspace_owner_v2"/);
assert.ok(profileSource.includes("starting templates, not role-to-capability"), "System profiles must remain templates, not implicit capabilities.");
assert.match(profileSource, /# mappings\./, "Profile source must retain the role-to-capability mapping boundary.");

for (const p of profiles) {
  const publicContent = readFileSync(resolve(appRoot,"public/guidebooks",`role-${p.n}-${p.slug}.md`),"utf8").trim();
  const master = readFileSync(resolve(repoRoot,"docs/guidebooks",`role-${p.n}-${p.slug}.md`),"utf8");
  const route = readFileSync(resolve(appRoot,"src/app/guidebooks/roles",p.slug,"page.tsx"),"utf8");
  const s = master.indexOf(startMarker);
  const e = master.indexOf(endMarker,s+startMarker.length);
  assert.ok(s >= 0 && e > s, `${p.name}: master source must mark its customer article`);
  assert.equal(publicContent,master.slice(s+startMarker.length,e).trim(),`${p.name}: public article must exactly match master source`);
  assert.match(publicContent,new RegExp(`^# Role ${p.n} — ${p.name}$`,"m"));
  assert.equal((publicContent.match(/^## \d+\. /gm) ?? []).length,9,`${p.name}: expected nine public sections`);
  assert.doesNotMatch(publicContent,/\bV2\b|_v2|\/v2\b|backend\/app\/|Internal reviewer appendix|profile_code/i,`${p.name}: internal identifiers must not enter the public asset`);
  assert.match(route,/Domain01GuidebookReader/);
  assert.match(route,/readFile\(/);
  assert.ok(route.includes(`role-${p.n}-${p.slug}.md`));
  assert.ok(route.includes('contentLabel="Role"'));
  assert.ok(route.includes(`/guidebooks/roles/${p.slug}`));
  assert.match(route,/showOperationalLink=\{false\}/);
  for(let i=0;i<domains.length;i++) {
    assert.ok(publicContent.includes(`| ${domains[i]} | ${p.matrix[i]} |`),`${p.name}: source matrix differs at ${domains[i]}`);
  }
  assert.match(publicContent,/Approve.*Publish.*Lock.*Export.*Administer/s);
  assert.match(publicContent,/published profile version/i);
  assert.ok(profileSource.includes(`"profile_code": "${p.code}"`),`${p.name}: canonical profile code missing in source`);
  assert.ok(profileSource.includes(`"name": "${p.name}"`),`${p.name}: canonical name missing in source`);
  const profileStart = profileSource.indexOf(`"profile_code": "${p.code}"`);
  assert.ok(profileStart >= 0, `${p.name}: system profile source block missing`);
  const nextProfile = profileSource.indexOf('"profile_code": "', profileStart + 1);
  const profileBlock = profileSource.slice(profileStart, nextProfile < 0 ? profileSource.length : nextProfile);
  if (p.code === "workspace_owner") {
    assert.match(profileBlock, /domain_access": dict\(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS\)/);
    assert.match(catalogSource, /definition.key.value: "operating" for definition in TTL_DOMAINS/);
  } else if (p.code === "auditor" || p.code === "read_only_viewer") {
    assert.match(profileBlock, /domain_access": \{domain: "read_only" for domain in DOMAIN_KEYS\}/);
  } else {
    for (let i = 0; i < domainCodes.length; i++) {
      const sourceLevel = p.matrix[i] === "No Access" ? "no_access" : p.matrix[i] === "Read-only" ? "read_only" : "operating";
      assert.match(profileBlock, new RegExp(`"${domainCodes[i]}": "${sourceLevel}"`), `${p.name}: backend profile mismatch for ${domainCodes[i]}`);
    }
  }
}
for(const domain of ["dashboard","evidence_acquisition","evidence_registry","claim_operations","market_environment","trust_intelligence","iis","public_trust_layer","administration"]) {
  assert.ok(catalogSource.includes(`"${domain}"`),`Authorization catalogue missing domain ${domain}`);
}
assert.match(page,/Seven published system access-profile templates/);
console.log("PASS: seven role guidebooks, nine-domain profile matrices, master/public parity, reader routes and authorization boundaries.");
