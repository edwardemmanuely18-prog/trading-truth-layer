import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const cwd = process.cwd();
const repoRoot = fs.existsSync(path.join(cwd, "frontend", "src"))
  ? cwd
  : path.resolve(cwd, "..");

const workbenchPath = path.join(
  repoRoot,
  "frontend/src/components/institutional-investigation-v2/operations/IISOperationalWorkbench.tsx",
);
const analysisPagePath = path.join(
  repoRoot,
  "frontend/src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/investigative-analysis/page.tsx",
);
const analysisContractPath = path.join(
  repoRoot,
  "backend/app/api/routes/investigation_center_v2.py",
);
const analysisRulesPath = path.join(
  repoRoot,
  "backend/app/services/investigation_center_v2/contracts/analysis.py",
);
const derivedResolverPath = path.join(
  repoRoot,
  "backend/app/services/investigation_center_v2/services/evidence_coordination.py",
);

for (const file of [workbenchPath, analysisPagePath, analysisContractPath, analysisRulesPath, derivedResolverPath]) {
  assert.ok(fs.existsSync(file), `Required source file is missing: ${file}`);
}

const workbench = fs.readFileSync(workbenchPath, "utf8");
const page = fs.readFileSync(analysisPagePath, "utf8");
const route = fs.readFileSync(analysisContractPath, "utf8");
const rules = fs.readFileSync(analysisRulesPath, "utf8");
const derivedResolver = fs.readFileSync(derivedResolverPath, "utf8");

let assertions = 0;
const check = (condition, message) => {
  assertions += 1;
  assert.ok(condition, message);
};

// A custom buildPayload is the complete backend request contract.
// Raw UI-only selector keys must not be added to strict API request bodies.
check(
  workbench.includes('else if (!spec.buildPayload && value !== undefined && value !== "")'),
  "Custom payload builders must prevent raw UI field keys from leaking into API request bodies",
);
check(
  workbench.includes("const built = spec.buildPayload ? spec.buildPayload(values, { datasets, values, selectedContext: selectionContext, idempotencyKey: structuredIdempotencyKey }) : {};") &&
    workbench.includes("Object.assign(payload, built)"),
  "The custom payload builder must remain the authoritative request-body mapper",
);

// The selected procedure code is a UI selector used to resolve server-compatible methodology fields.
const builderStart = page.indexOf("function buildWorkpaperPayload");
const builderEnd = page.indexOf("function buildOutputReferencePayload", builderStart);
check(builderStart >= 0 && builderEnd > builderStart, "Workpaper payload builder must be present");
const workpaperBuilder = page.slice(builderStart, builderEnd);
check(
  workpaperBuilder.includes("values.methodology_procedure_code") &&
    workpaperBuilder.includes("selectedMethodologyProcedure(context.datasets, methodologyProcedureCode)"),
  "The selected procedure code must resolve against the current approved workplan before submission",
);
check(
  workpaperBuilder.includes("methodology_name: methodologyProcedure.title") &&
    workpaperBuilder.includes("methodology_version: methodologyProcedure.methodologyVersion"),
  "The API payload must carry TTL-resolved methodology name and workplan/procedure-pinned version",
);
check(
  !/methodology_procedure_code\s*:/.test(workpaperBuilder),
  "The UI-only methodology_procedure_code key must not be serialized as a backend workpaper field",
);
check(
  page.includes("methodologyVersion: `WORKPLAN-${workplanVersion}/${resolvedCode}`"),
  "The methodology version must retain the exact approved workplan version and procedure code",
);

// Keep strict backend validation. The fix belongs at the frontend payload boundary.
const strictStart = route.indexOf("class _StrictRequest");
const workpaperRequestStart = route.indexOf("class AnalysisWorkpaperCreateRequest");
const discrepancyRequestStart = route.indexOf("class AnalysisDiscrepancyRequest", workpaperRequestStart);
check(strictStart >= 0 && workpaperRequestStart > strictStart && discrepancyRequestStart > workpaperRequestStart,
  "Strict request models and the workpaper request model must remain present");
const strictModel = route.slice(strictStart, workpaperRequestStart);
const workpaperRequest = route.slice(workpaperRequestStart, discrepancyRequestStart);
check(
  strictModel.includes('ConfigDict(extra="forbid")') && !/methodology_procedure_code\s*:/.test(workpaperRequest),
  "Do not weaken extra-forbid validation or add a client-controlled procedure-code field to the API schema",
);

// Backend validation maps the title + pinned methodology version to exactly one current approved procedure.
// Derived Artifact resolution later extracts that procedure code and validates the approved output type.
check(
  rules.includes("expected_version = f\"WORKPLAN-{workplan_version}/{procedure_code}\"") &&
    rules.includes("supplied_name == procedure_title and supplied_version == expected_version"),
  "Workpaper methodology must be matched to exactly one current approved-workplan procedure",
);
check(
  derivedResolver.includes(`expected_prefix = f"WORKPLAN-{int(row.get('workplan_version') or 0)}/"`) &&
    derivedResolver.includes("procedure_code = methodology_version[len(expected_prefix):]") &&
    derivedResolver.includes("normalized_artifact_type in {str(value).strip().upper() for value in supported}"),
  "Derived Artifact provenance must continue resolving the exact workplan procedure and checking its declared output types",
);

console.log(`IIS-06 workpaper request payload contract regression: PASS\nAssertions: ${assertions}`);
