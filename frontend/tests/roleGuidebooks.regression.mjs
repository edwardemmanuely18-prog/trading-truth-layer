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
  {n:"04", slug:"reviewer", name:"Reviewer", code:"reviewer", matrix:["Read-only","No Access","Read-only","Read-only","No Access","Read-only","Read-only","Read-only","No Access"]},
  {n:"05", slug:"approver", name:"Approver", code:"approver", matrix:["Read-only","No Access","Read-only","Read-only","No Access","Read-only","Read-only","Read-only","No Access"]},
  {n:"06", slug:"auditor", name:"Auditor", code:"auditor", matrix:["Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only"]},
  {n:"07", slug:"billing-administrator", name:"Billing Administrator", code:"billing_administrator", matrix:["Read-only","No Access","No Access","No Access","No Access","No Access","No Access","No Access","Read-only"]},
  {n:"08", slug:"read-only-viewer", name:"Read-only Viewer", code:"read_only_viewer", matrix:["Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only","Read-only"]},
];
const domains = ["Dashboard","Evidence Acquisition","Evidence Registry","Claim Operations","Market Environment","Trust Intelligence","Institutional Investigation Centre (IIS)","Public Trust Layer","Administration"];
const domainCodes = ["dashboard","evidence_acquisition","evidence_registry","claim_operations","market_environment","trust_intelligence","iis","public_trust_layer","administration"];

assert.equal((page.match(/guidebookPath: "\/guidebooks\/roles\//g) ?? []).length, 8,
  "All eight active profiles must have dedicated reader routes.");
assert.match(page, /Eight active system access-profile templates/,
  "The Guidebook Centre must identify the eight active profiles.");
assert.match(page, /Read role guidebook/);
assert.doesNotMatch(page, /Access audit pending|Mapping pending/);
assert.match(reader, /contentLabel\?: "Domain" \| "Workflow" \| "Role"/);
assert.match(reader, /Role Guidebook preview/);
assert.match(catalogSource, /WORKSPACE_OWNER_BASELINE_CODE_V1/);
assert.match(catalogSource, /WORKSPACE_OWNER_BASELINE_CODE = "workspace_owner_v2"/);
assert.ok(profileSource.includes("starting templates, not role-to-capability"),
  "System profiles must remain templates, not implicit capabilities.");
assert.match(profileSource, /# mappings\./);

for (const p of profiles) {
  const publicContent = readFileSync(resolve(appRoot,"public/guidebooks",`role-${p.n}-${p.slug}.md`),"utf8").trim();
  const master = readFileSync(resolve(repoRoot,"docs/guidebooks",`role-${p.n}-${p.slug}.md`),"utf8");
  const route = readFileSync(resolve(appRoot,"src/app/guidebooks/roles",p.slug,"page.tsx"),"utf8");
  const s = master.indexOf(startMarker);
  const e = master.indexOf(endMarker,s+startMarker.length);
  assert.ok(s >= 0 && e > s, `${p.name}: master source must mark its customer article`);
  assert.equal(publicContent,master.slice(s+startMarker.length,e).trim(),
    `${p.name}: public article must exactly match master source`);
  assert.match(publicContent,new RegExp(`^# Role ${p.n} — ${p.name}$`,"m"));
  assert.equal((publicContent.match(/^## \d+\. /gm) ?? []).length,9,
    `${p.name}: expected nine public sections`);
  assert.doesNotMatch(publicContent,/\bV2\b|_v2|\/v2\b|backend\/app\/|Internal reviewer appendix|profile_code/i);
  assert.match(route,/Domain01GuidebookReader/);
  assert.match(route,/readFile\(/);
  assert.ok(route.includes(`role-${p.n}-${p.slug}.md`));
  assert.ok(route.includes('contentLabel="Role"'));
  assert.ok(route.includes(`/guidebooks/roles/${p.slug}`));
  assert.match(route,/showOperationalLink=\{false\}/);
  for(let i=0;i<domains.length;i++) {
    assert.ok(publicContent.includes(`| ${domains[i]} | ${p.matrix[i]} |`),
      `${p.name}: source matrix differs at ${domains[i]}`);
  }
  assert.match(publicContent,/Approve.*Publish.*Lock.*Export.*Administer/s);
  assert.match(publicContent,/published profile version/i);
  assert.ok(profileSource.includes(`"profile_code": "${p.code}"`));
  assert.ok(profileSource.includes(`"name": "${p.name}"`));
  const profileStart=profileSource.indexOf(`"profile_code": "${p.code}"`);
  const nextProfile=profileSource.indexOf('"profile_code": "',profileStart+1);
  const profileBlock=profileSource.slice(profileStart,nextProfile<0?profileSource.length:nextProfile);
  if(p.code==="workspace_owner") {
    assert.match(profileBlock,/domain_access": dict\(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS\)/);
    assert.match(catalogSource,/definition.key.value: "operating" for definition in TTL_DOMAINS/);
  } else if(p.code==="auditor" || p.code==="read_only_viewer") {
    assert.match(profileBlock,/domain_access": \{domain: "read_only" for domain in DOMAIN_KEYS\}/);
  } else {
    for(let i=0;i<domainCodes.length;i++) {
      const level=p.matrix[i]==="No Access"?"no_access":p.matrix[i]==="Read-only"?"read_only":"operating";
      assert.match(profileBlock,new RegExp(`"${domainCodes[i]}": "${level}"`),
        `${p.name}: backend profile mismatch for ${domainCodes[i]}`);
    }
  }
}

// The previous combined URL remains available only as a historical reader.
const legacyMaster=readFileSync(resolve(repoRoot,"docs/guidebooks/role-04-reviewer-approver.md"),"utf8");
const legacyPublic=readFileSync(resolve(appRoot,"public/guidebooks/role-04-reviewer-approver.md"),"utf8").trim();
const legacyRoute=readFileSync(resolve(appRoot,"src/app/guidebooks/roles/reviewer-approver/page.tsx"),"utf8");
const ls=legacyMaster.indexOf(startMarker), le=legacyMaster.indexOf(endMarker,ls+startMarker.length);
assert.ok(ls>=0 && le>ls);
assert.equal(legacyPublic,legacyMaster.slice(ls+startMarker.length,le).trim());
assert.match(legacyPublic,/archived for new assignments/i);
assert.match(legacyPublic,/existing member assignments/i);
assert.match(legacyRoute,/Historical combined profile/);
assert.match(legacyRoute,/reviewer-approver/);
assert.doesNotMatch(page,/guidebookPath: "\/guidebooks\/roles\/reviewer-approver"/);

// Verify the additive migration contract and its identical preflight/apply/postcheck payloads.
const migrationDir=resolve(repoRoot,"backend/app/services/administration_v2/sql");
const migrationNames=[
  "006_reviewer_approver_split_preflight_read_only.sql",
  "006_reviewer_approver_split_apply.sql",
  "006_reviewer_approver_split_postcheck_read_only.sql",
];
const migrations=migrationNames.map(name=>readFileSync(resolve(migrationDir,name),"utf8"));
const payloads=migrations.map((source,i)=>{
  const match=source.match(/\$profiles\$(.*?)\$profiles\$::jsonb/s);
  assert.ok(match,`Missing canonical profile payload in ${migrationNames[i]}`);
  return JSON.parse(match[1]);
});
assert.deepEqual(payloads[0],payloads[1]);
assert.deepEqual(payloads[1],payloads[2]);
assert.deepEqual(new Set(payloads[0].map(x=>x.profile_code)),new Set(["reviewer_approver","reviewer","approver"]));
for(const code of ["reviewer","approver"]) {
  const p=payloads[0].find(x=>x.profile_code===code);
  assert.equal(p.status,"active");
  assert.equal(Object.keys(p.domain_access).length,9);
  assert.ok(p.domain_access.claim_operations==="read_only");
  assert.ok(p.domain_access.iis==="read_only");
}
const legacy=payloads[0].find(x=>x.profile_code==="reviewer_approver");
assert.equal(legacy.status,"archived");
assert.equal(payloads[0].filter(x=>x.status==="active").length,2);
assert.equal(payloads[0].filter(x=>x.status==="archived").length,1);
const apply=migrations[1].toLowerCase();
assert.match(apply,/set status\s*=\s*'archived'/);
assert.doesNotMatch(apply,/update public\.workspace_member_access_assignments/);
assert.doesNotMatch(apply,/delete from public\.workspace_member_access_assignments/);
assert.doesNotMatch(apply,/delete from public\.workspace_access_profile_versions/);
assert.doesNotMatch(apply,/workspace_elevated_permission_grants/);
assert.doesNotMatch(apply,/enable row level security/);
assert.match(profileSource,/LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES/);
assert.match(profileSource,/profile_code": "reviewer_approver"/);
for(const domain of domainCodes) assert.ok(catalogSource.includes(`"${domain}"`));
console.log("PASS: eight active role guides, legacy route retention, exact nine-domain matrices, additive migration and separate elevated permissions.");
