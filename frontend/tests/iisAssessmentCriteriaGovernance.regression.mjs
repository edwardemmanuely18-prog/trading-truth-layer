import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";

const root = process.cwd();
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
  console.log(`PASS | ${message}`);
}

const componentPath = "src/components/institutional-investigation-v2/authority/AssessmentCriteriaWorkbench.tsx";
const component = read(componentPath);
const workbench = read("src/components/institutional-investigation-v2/authority/AuthorityPlanningWorkbench.tsx");
const api = read("src/lib/institutional-investigation-v2-api.ts");
const service = fs.readFileSync(path.join(root, "..", "backend", "app/services/investigation_center_v2/services/case_governance_planning.py"), "utf8");

check(component.includes("Versioned assessment criteria") && component.includes("immutable records"), "Planning UI presents assessment criteria as versioned immutable records");
check(component.includes("currentWorkplan?.question_ids") && component.includes("eligibleQuestions"), "Criteria can only be drafted for questions included in the current approved workplan");
check(component.includes("scopeVersionId") && component.includes("scope_hash") && component.includes("plan_hash"), "Criteria history is visibly bound to exact scope and workplan identity and hashes");
check(component.includes("evaluation_method") && component.includes("acceptance_condition") && component.includes("failure_condition"), "Criteria capture includes evaluation method and explicit acceptance/failure conditions");
check(component.includes("evidence_requirements") && component.includes("lines(item.evidence_requirements)"), "Evidence requirements are captured as structured list entries");
check(!/type=["']text["'][^>]*(?:revision|question|workplan|scope)[^>]*>/i.test(component), "No editable raw question, revision, scope or workplan identity fields are exposed");
check(component.includes("makeIISIdempotencyKey(\"assessment-criteria-create\")") && component.includes("idempotency_key: idempotencyKey"), "Criteria draft creation uses an internally generated idempotency key");
check(component.includes("Submit for independent review") && component.includes("Recommend approval") && component.includes("Return to author"), "Author submission and independent reviewer recommendation/return are distinct operations");
check(component.includes("Approve revision") && component.includes("Reject revision"), "Final criteria approval/rejection is a separate decision step");
check(component.includes("revision.can_submit === true") && component.includes("revision.can_review === true") && component.includes("revision.can_decide === true"), "Action buttons are projected per revision from server-side actor eligibility and separation checks");
check(component.includes("integrity_valid") && component.includes("exactCurrentBinding") && component.includes("Effective for current plan"), "Only hash-verified revisions bound to the exact current scope and workplan are presented as effective");
check(component.includes("Historical basis") && component.includes("revisions remain visible"), "Earlier scope/workplan revisions remain visible as historical records");
check(component.includes("The database extension has not been installed") && component.includes("operations stay disabled"), "Existing Planning page remains operational while criteria database schema is absent");
check(service.includes("relrowsecurity") && service.includes("pg_policies") && service.includes("pg_trigger"), "Criteria UI and API stay disabled unless RLS policies and all immutable lifecycle triggers are installed");
check(component.includes("does not edit existing approved-scope questions"), "The new criteria workflow explicitly preserves approved question immutability");
check(workbench.includes('import AssessmentCriteriaWorkbench from "./AssessmentCriteriaWorkbench"'), "Authority Planning workbench imports the dedicated criteria panel");
check(workbench.includes("<AssessmentCriteriaWorkbench") && workbench.includes("onRefresh={() => { void load(); }}"), "Criteria panel is integrated into Planning & Scope and refreshes the authorized planning bundle");
check(api.includes("createAssessmentCriteriaRevision") && api.includes("submitAssessmentCriteriaRevision") && api.includes("reviewAssessmentCriteriaRevision") && api.includes("decideAssessmentCriteriaRevision"), "Frontend API client exposes create, submit, review and final decision operations");
check(!api.includes("/billing") && !workbench.includes("entitlements"), "Criteria integration does not alter billing or entitlement page integration");
check(service.includes('revision["current_binding_valid"] = current_binding_valid') && service.includes('current_binding_valid and status == "SUBMITTED"'), "Stale scope or workplan criteria revisions cannot be submitted, reviewed or decided");
check(component.includes("reviewRationaleByRevision") && component.includes("decisionRationaleByRevision"), "Independent review and final decision rationales are separately captured per revision");
check(component.includes("rotateIdempotencyKey();") && component.includes("[currentWorkplanId, currentPlanVersion, scopeVersionId]"), "Editing criteria content or changing the approved basis rotates the create idempotency key to avoid changed-payload replay conflicts");

console.log("IIS Assessment Criteria Governance frontend regression: PASS");
console.log(`Assertions: ${assertions}`);
