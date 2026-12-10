import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const read = (relative) => fs.readFileSync(path.join(root, relative), 'utf8');
const ui = read('frontend/src/components/institutional-investigation-v2/governance/EvidenceCoordinationWorkbench.tsx');
const api = read('frontend/src/lib/institutional-investigation-v2-api.ts');
const route = read('backend/app/api/routes/investigation_center_v2.py');
const service = read('backend/app/services/investigation_center_v2/services/evidence_coordination.py');
const contract = read('backend/app/services/investigation_center_v2/contracts/evidence.py');
const analysisService = read('backend/app/services/investigation_center_v2/services/investigative_analysis.py');
const inventory = JSON.parse(read('backend/app/services/authorization_v2/route_policy_inventory.json'));

// SQL ships with the signed/hashed installer package, not in the application repository.
// Require the installer/verifier to pass its package-local SQL directory explicitly.
const sqlArgIndex = process.argv.indexOf('--sql-dir');
if (sqlArgIndex < 0 || !process.argv[sqlArgIndex + 1]) {
  throw new Error('Required argument missing: --sql-dir <package SQL directory>');
}
const sqlDirectory = path.resolve(process.argv[sqlArgIndex + 1]);
const readSql = (name) => fs.readFileSync(path.join(sqlDirectory, name), 'utf8');
const migration = readSql('IIS04_DERIVED_ARTIFACT_PRODUCER_MIGRATION.sql');
const preflight = readSql('IIS04_DERIVED_ARTIFACT_PRODUCER_PREFLIGHT.sql');
const postcheck = readSql('IIS04_DERIVED_ARTIFACT_PRODUCER_POSTCHECK.sql');

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
  process.stdout.write(`PASS | ${message}\n`);
}

// User-facing fields and case-scoped member selector.
check(ui.includes('Producer (assigned case member)'), 'Producer is presented as a case-assigned member selector');
check(ui.includes('value: item.assignment_id'), 'Producer option value is the exact IIS case assignment ID');
check(ui.includes('item.producer_name') && ui.includes('formatIISLabel(item.role)') && ui.includes('formatIISLabel(item.clearance_level)'), 'Producer options display member name, case role and clearance');
check(ui.includes('currentDerivedArtifactContext?.producers || []'), 'Producer options come only from the current protected case context');
check(ui.includes('Only active, unconflicted internal members assigned to this exact investigation with sufficient case-classification clearance are listed'), 'UI explains the exact case-scoped producer eligibility boundary');
check(!/TextInput\s+label="Producer"/.test(ui), 'Producer cannot be entered as unverified free text');
check(!/TextInput\s+label="Producer version"|TextInput\s+label="Methodology name"|TextInput\s+label="Methodology version"/.test(ui), 'Producer and methodology metadata are no longer user-entered fields');
check(ui.includes('Producer identity version:</strong> Workspace membership version'), 'UI labels membership provenance as producer identity version, not software version');
check(ui.includes('Methodology source:</strong> Independently accepted IIS-06 analytical workpaper'), 'UI identifies the authoritative methodology source');
check(ui.includes('resolvedMethodology.methodology_name') && ui.includes('resolvedMethodology.methodology_version'), 'UI displays methodology name and version resolved from the reviewed workpaper');
check(ui.includes('resolvedMethodology.workpaper_id') && ui.includes('resolvedMethodology.workpaper_hash'), 'UI exposes the reviewed workpaper identity and digest');
check(ui.includes('resolvedMethodology.workplan_id') && ui.includes('resolvedMethodology.workplan_hash'), 'UI exposes the exact approved workplan provenance');
check(ui.includes('contextInputsKey === currentDerivedInputsKey'), 'UI refuses stale producer/methodology context after evidence selections change');
check(ui.includes('inputLinkIds.some((linkId) => !availableLinkIds.has(linkId))'), 'UI blocks submission when a selected evidence link is no longer present');
check(ui.includes('producer_assignment_id: producerAssignmentId'), 'Create payload submits the selected case assignment identity');
check(ui.includes('input_evidence_link_ids: inputLinkIds'), 'Create payload preserves existing IIS evidence-link identifiers');
check(!/const createDerivedRequest[\s\S]{0,2300}producer_version\s*:|const createDerivedRequest[\s\S]{0,2300}methodology_name\s*:|const createDerivedRequest[\s\S]{0,2300}methodology_version\s*:/.test(ui), 'Frontend does not submit producer or methodology metadata as user-authored values');
check(ui.includes('<EvidenceInputSelector links={links} value={inputLinkIds} onChange={setInputLinkIds} />'), 'Previously installed full-ID evidence selector remains integrated');

// API input-set binding and backend route contract.
check(api.includes('async getDerivedArtifactRegistrationContext(') && api.includes('inputEvidenceLinkIds: string[] = []'), 'Frontend context read accepts the exact selected input-link set');
check(api.includes('params.append("input_evidence_link_ids"') && api.includes('params.set("artifact_type"'), 'Frontend serializes selected evidence-link IDs and the requested artifact type as query parameters');
check(route.includes('input_evidence_link_ids: list[str] = Query(default=[])') && route.includes('artifact_type: str | None = Query(default=None, max_length=96)'), 'Backend context route accepts selected evidence-link IDs and the requested output type');
check(route.includes('authorization: Any = Depends(_IIS_EVIDENCE_MANAGE)'), 'Producer-context read is protected by the existing evidence-management capability');
check(route.includes('producer_assignment_id: str = Field(min_length=3, max_length=256)'), 'Create request requires a producer assignment ID');
check(!/class DerivedArtifactRequestCreate[\s\S]*?producer\s*:\s*str/.test(route), 'Public request schema no longer accepts producer free text');
check(route.includes('/evidence/derived-artifact-context'), 'Protected producer-context route is registered');

// Case producer eligibility and write-time revalidation.
check(service.includes('WHERE a.workspace_id=:workspace_id') && service.includes('AND a.investigation_id=:investigation_id'), 'Producer lookup is scoped to the exact workspace and investigation');
check(service.includes("a.principal_type='INTERNAL_USER'"), 'Producer lookup excludes service principals');
check(service.includes("LOWER(wm.membership_status) = 'active'") && service.includes('wm.activated_at <= NOW()') && service.includes('wm.revoked_at IS NULL') && service.includes('wm.suspended_at IS NULL'), 'Producer lookup requires an active, activated, unsuspended and unrevoked workspace membership');
check(service.includes('a.effective_at <= NOW()') && service.includes('(a.expires_at IS NULL OR a.expires_at > NOW())') && service.includes('a.revoked_at IS NULL'), 'Producer lookup requires a current effective and non-revoked case assignment');
check(service.includes('CASE UPPER(a.clearance_level)') && service.includes('CASE UPPER(:case_classification)'), 'Producer eligibility enforces clearance at or above case classification');
check(service.includes('ttl_iis_case_conflicts_v2') && service.includes("'RECUSAL_ACCEPTED'"), 'Producer lookup excludes active conflicts and recusal states');
check(service.includes('FOR SHARE OF a, wm, u'), 'Selected producer assignment, membership and identity are locked during write-time validation');
check(service.includes('_resolve_derived_artifact_producer(') && service.indexOf('_resolve_derived_artifact_producer(') < service.indexOf('INSERT INTO ttl_iis_derived_artifact_requests_v2'), 'Create operation revalidates the producer before inserting the request');
check(service.includes('\"producer_assignment_id\": producer[\"assignment_id\"]') && service.includes('\"producer_membership_version\": producer[\"membership_version\"]'), 'Create operation persists exact assignment and membership-version provenance');

// Methodology resolution is tied to one accepted workpaper covering all selected inputs.
check(service.includes('_resolve_reviewed_workpaper_methodology('), 'Methodology is resolved through the dedicated reviewed-workpaper resolver');
check(service.includes('ttl_iis_analysis_workpapers_v2') && service.includes('ttl_iis_analysis_input_refs_v2'), 'Methodology resolver uses IIS-06 workpaper and input-reference records');
check(service.includes("w.status='REVIEWED'") && service.includes('w.reviewed_by_user_id IS NOT NULL') && service.includes('w.reviewed_at IS NOT NULL'), 'Only independently accepted workpapers with review identity and timestamp qualify');
check(analysisService.includes('status = "REVIEWED" if item["decision"] == "ACCEPTED" else "RETURNED"'), 'IIS-06 source confirms REVIEWED corresponds to an ACCEPTED decision');
check(service.includes("input_ref.reference_type='EVIDENCE_LINK'") && service.includes('input_ref.reference_id=selected.reference_id'), 'Every selected evidence-link ID must occur in the matched workpaper input references');
check(service.includes('case["current_workplan_version"]') && service.includes("current_workplan.status='APPROVED'"), 'Methodology resolution is pinned to the exact current approved workplan');
check(service.includes('w.mandate_id=:mandate_id') && service.includes('w.scope_version_id=:scope_version_id'), 'Methodology source must match the current case mandate and scope');
check(service.includes('LIMIT 101') && service.includes('AMBIGUOUS_REVIEWED_WORKPAPER_MATCH'), 'Methodology resolution fails closed when more than one reviewed workpaper matches');
check(service.includes('NO_REVIEWED_WORKPAPER_MATCH') && service.includes('INCOMPLETE_WORKPAPER_METHODOLOGY'), 'Methodology resolution fails closed for missing or incomplete provenance');
check(service.includes('methodology_name = str(row.get("methodology_name")') && service.includes('methodology_version = str(row.get("methodology_version")'), 'Methodology name and version come from IIS-06 methodology fields, not a workplan title');
check(!service.includes('methodology_name": title') && !service.includes('methodology_version": str(workplan["version_number"])'), 'Workplan title/version are not misrepresented as methodology metadata');
check(service.includes('FOR SHARE OF w, p'), 'Exact reviewed workpaper and approved workplan are locked during request creation');
check(service.includes('\"methodology_source_workpaper_id\": methodology[\"workpaper_id\"]') && service.includes('methodology_source_workpaper_hash": methodology["workpaper_hash"]'), 'Create operation stores exact reviewed-workpaper provenance');
check(service.includes('\"methodology_source_workplan_id\": methodology[\"workplan_id\"]') && service.includes('methodology_source_workplan_hash": methodology["workplan_hash"]'), 'Create operation stores exact approved-workplan provenance');
check(service.includes('"input_evidence_link_ids": selected_input_ids'), 'Context response echoes the exact input set used for methodology resolution');

// Contract, immutable database provenance and additive/tenant-safe SQL.
check(contract.includes('methodology_source_workpaper_id') && contract.includes('methodology_source_workpaper_hash'), 'Backend request contract normalizes reviewed-workpaper provenance');
check(contract.includes('Producer and methodology provenance must be complete or entirely absent'), 'Backend contract rejects partial provenance snapshots');
check(contract.includes('methodology_source_workpaper_hash must be a SHA-256 hex digest') && contract.includes('methodology_source_workplan_hash must be a SHA-256 hex digest'), 'Backend contract validates both source SHA-256 digests');
const routeRow = inventory.routes.find((row) => row.endpoint === 'get_derived_artifact_registration_context');
check(Boolean(routeRow), 'Producer-context route is registered in Authorization V2 route inventory');
check(routeRow?.dependencies?.includes('_IIS_BASE_ACCESS') && routeRow?.dependencies?.includes('_IIS_EVIDENCE_MANAGE') && routeRow?.case_access_policy_required === true, 'Route inventory records the existing IIS domain and evidence-management gates');
check(inventory.route_registration_count === 553 && inventory.unique_method_path_count === 549, 'Authorization V2 route inventory counts are reconciled');
check((migration.match(/ADD COLUMN IF NOT EXISTS/g) || []).length === 7, 'Migration adds exactly seven nullable producer/methodology provenance columns');
check(migration.includes('fk_iis_derived_request_producer_assignment') && migration.includes('fk_iis_derived_request_workpaper_provenance') && migration.includes('fk_iis_derived_request_workplan_provenance'), 'Migration adds exact assignment, workpaper and workplan foreign keys');
check(migration.includes('ck_iis_derived_request_provenance_complete'), 'Migration enforces all-or-none complete provenance while allowing legacy rows');
check(migration.includes('NEW.methodology_source_workpaper_id IS DISTINCT FROM OLD.methodology_source_workpaper_id') && migration.includes('NEW.methodology_source_workplan_hash IS DISTINCT FROM OLD.methodology_source_workplan_hash'), 'Existing immutable-request trigger covers every new source-provenance field');
check(!/ENABLE ROW LEVEL SECURITY|FORCE ROW LEVEL SECURITY|CREATE POLICY|GRANT\s+/i.test(migration), 'Migration does not alter RLS policies, force-RLS state or grants');
check(preflight.includes('ttl_iis_analysis_workpapers_v2') && preflight.includes('ttl_iis_analysis_input_refs_v2') && preflight.includes('relrowsecurity'), 'Read-only SQL preflight verifies IIS-06 source tables and existing RLS state');
check(postcheck.includes('v_column_count <> 7') && postcheck.includes('v_constraint_count <> 4') && postcheck.includes('legacy_rows_without_new_provenance'), 'Read-only SQL postcheck verifies all columns, constraints, RLS and legacy-row preservation');

process.stdout.write(`IIS-04 derived-artifact producer resolution regression: PASS\nAssertions: ${assertions}\nScope: source-contract only; live Neon migration, API, database and browser acceptance remain separate.\n`);
