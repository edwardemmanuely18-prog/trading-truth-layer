import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const source = readFileSync(resolve(root, "src/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench.tsx"), "utf8");
let assertions = 0;
function check(label, condition) {
  assert.ok(condition, label);
  assertions += 1;
  process.stdout.write(`PASS | ${label}\n`);
}

check(
  "approved assessment criteria have a dedicated structured report type",
  source.includes("type AssessmentCriterionRecord =") && source.includes("question_id: string;") && source.includes("evidence_requirements: string[];")
);
check(
  "criteria retain their parent approved question identity and code",
  source.includes("question_id: questionId") && source.includes("question_code: questionCode") && source.includes("firstText(question, [\"question_code\", \"code\"])")
);
check(
  "all governed criterion fields are copied without flattening into one summary string",
  source.includes("criterion_code: firstText(criterion, [\"criterion_code\"])")
    && source.includes("evaluation_method: firstText(criterion, [\"evaluation_method\"])")
    && source.includes("acceptance_condition: firstText(criterion, [\"acceptance_condition\"])")
    && source.includes("failure_condition: firstText(criterion, [\"failure_condition\"])")
    && source.includes("evidence_requirements: stringArray(criterion.evidence_requirements)")
    && !source.includes("return `${code}: ${statement} | Evaluation method:")
);
check(
  "criteria validation uses separate field limits rather than the obsolete 1,000-character flattened-item limit",
  source.includes("criterion.statement.length <= 4000")
    && source.includes("criterion.evaluation_method.length <= 8000")
    && source.includes("criterion.acceptance_condition.length <= 4000")
    && source.includes("criterion.failure_condition.length <= 4000")
    && source.includes("criterion.evidence_requirements.every((item) => item.length >= 1 && item.length <= 1000)")
    && !source.includes("criteria.some((item) => item.length > 1000)")
);
check(
  "report-generation contract sends structured criteria unchanged",
  source.includes("const resolvedCriteria = methodologyNarrative.criteria")
    && source.includes("description: methodologyNarrative.description, criteria: resolvedCriteria")
);
check(
  "operator preview shows criteria by question and criterion code",
  source.includes("criterion.question_code ? `${criterion.question_code} · ` : \"\"")
    && source.includes("criterion.criterion_code")
    && source.includes("View full criterion")
);
check(
  "expanded criterion preview displays evaluation, acceptance, failure and evidence fields separately",
  source.includes("Evaluation method")
    && source.includes("Acceptance condition")
    && source.includes("Failure condition")
    && source.includes("Evidence requirements")
    && source.includes("criterion.evidence_requirements.map")
);
check(
  "criteria readiness remains fail-closed for stale approvals and limits the report contract to 50 records",
  source.includes("criteriaCoverageComplete")
    && source.includes("criteria.length > 50")
    && source.includes("!methodologyNarrative.valid")
);

process.stdout.write(`Structured assessment criteria report regression: PASS\nAssertions: ${assertions}\nScope: frontend source-contract regression; backend contract, PDF assembly, TypeScript and live browser/API acceptance remain separate gates.\n`);
