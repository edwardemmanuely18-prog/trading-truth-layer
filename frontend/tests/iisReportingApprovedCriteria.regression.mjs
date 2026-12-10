import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const sourcePath = path.resolve(here, "../src/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench.tsx");
const source = readFileSync(sourcePath, "utf8");
let assertions = 0;
function check(label, condition) {
  assertions += 1;
  assert.ok(condition, label);
  process.stdout.write(`PASS | ${label}\n`);
}

check("Reporting methodology consumes approved_assessment_criteria from linked scope questions", source.includes("question.approved_assessment_criteria"));
check("Legacy criteria_json is not used as a methodology or report-generation fallback", !source.includes("row.criteria_json") && !source.includes("criteria_json))"));
check("Criteria readiness fails closed when the backend reports the governance schema unavailable", source.includes("planning.assessment_criteria_available !== true"));
check("Approved criteria are tied to current scope identity", source.includes("firstText(approved, [\"scope_version_id\"]) === currentScopeId"));
const approvedWorkplanIdentityBound = /firstText\(approved,\s*\["workplan_id"\]\)\s*===\s*firstText\(currentPlan,\s*\["workplan_id"\]\)/.test(source);
const approvedWorkplanVersionBound = /Number\(approved\?\.workplan_version_number\s*\|\|\s*0\)\s*===\s*Number\(currentPlan\?\.version_number\s*\|\|\s*0\)/.test(source);
check("Approved criteria are tied to current workplan identity and version", approvedWorkplanIdentityBound && approvedWorkplanVersionBound);
check("Approved criteria are tied to current scope, workplan and question hashes", source.includes("firstText(approved, [\"scope_hash\"]) === firstText(currentPlan, [\"scope_hash\"])") && source.includes("firstText(approved, [\"workplan_hash\"]) === firstText(currentPlan, [\"plan_hash\"])") && source.includes("firstText(approved, [\"question_record_hash\"]) === firstText(question, [\"record_hash\"])"));
check("Every workpaper-linked question must have a valid approved criteria revision", source.includes("criteriaByQuestion.every((item) => item.valid)") && source.includes("linkedQuestions.length > 0"));
check("Criterion narrative preserves its statement, evaluation method, acceptance and failure conditions", source.includes("criterion_code") && source.includes("evaluation_method") && source.includes("acceptance_condition") && source.includes("failure_condition"));
check("Criterion narrative preserves explicit evidence requirements without inventing them", source.includes("evidence_requirements") && source.includes("None specified"));
check("Stale or malformed criteria fail closed rather than being omitted silently", source.includes("narratives.length === rawCriteria.length") && source.includes("narratives.every(Boolean)"));
check("The workpaper request uses a stable scalar context dependency set", source.includes("const requestContext = {") && source.includes("api.getAnalysisWorkpaper(requestContext, workpaperId)") && source.includes("[context.workspaceId, context.investigationId, context.accessPurpose, workpaperId]"));
check("Clearing workpaper selection also clears the loading state", source.includes("setSelectedWorkpaper(null);\n      setWorkpaperLoading(false);\n      return;"));
check("Obsolete criteria workflow disclaimer is removed", !source.includes("current planning workflow does not expose a governed criteria-amendment operation"));
check("Report generation remains gated by methodologyNarrative validity", source.includes("!methodologyNarrative.valid"));

process.stdout.write(`IIS Reporting Approved Criteria Integration regression: PASS\nAssertions: ${assertions}\nScope: source-contract regression; browser behavior and live API authorization remain separate acceptance gates.\n`);
