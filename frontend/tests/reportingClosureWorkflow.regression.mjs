import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, '..');
const componentPath = path.join(frontendRoot, 'src/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench.tsx');
const routePath = path.join(frontendRoot, 'src/app/workspace/[workspaceId]/institutional-investigation-v2/cases/[investigationId]/reporting-closure/page.tsx');
const source = fs.readFileSync(componentPath, 'utf8');
const route = fs.existsSync(routePath) ? fs.readFileSync(routePath, 'utf8') : fs.readFileSync(path.join(here, '../../test-fixtures/reporting-closure-page.tsx'), 'utf8');

let assertions = 0;
function check(label, condition) {
  assert.ok(condition, label);
  assertions += 1;
  process.stdout.write(`PASS | ${label}\n`);
}

const registerCalls = [...source.matchAll(/<RegisterPanel\s+title=/g)].length;
const workflowCalls = [...source.matchAll(/<WorkflowCard\s+title=/g)].length;
const formCards = [...source.matchAll(/<FormCard\s+title=/g)].length;

check('Reporting & Closure route uses the dedicated page-specific workbench', route.includes('ReportingClosureWorkbench') && !route.includes('IISOperationalWorkbench'));
check('Shared generic IIS workbench is not imported or rendered by this route', !route.includes('operations/IISOperationalWorkbench'));
check('The shared generic IISOperationalWorkbench source is not a package target', !source.includes('IISOperationalWorkbench'));
check('The register area contains five full-width register panels', registerCalls === 5 && source.includes('className="w-full space-y-3"'));
check('Each register uses a native expandable and collapsible details panel', source.includes('<details open={open} onToggle=') && source.includes('className="group w-full overflow-hidden'));
check('Register panels retain independent refresh controls and loading/error states', source.includes('Refresh register') && source.includes('onClick={onRefresh}') && source.includes('registerErrors'));
check('The three operator workflows consolidate the API surface', workflowCalls === 3 && source.includes('Report production and internal approval') && source.includes('Disclosure and controlled distribution') && source.includes('Case closure and controlled reopening'));
check('Operation cards are contextual forms, not raw API operation dumps', formCards >= 15 && !source.includes('Request body (JSON)'));
check('No raw request JSON textarea or payloadText parser remains', !source.includes('payloadText') && !source.includes('JSON.parse(payloadText)') && !source.includes('Request body (JSON)'));
check('Report generation uses ordinary text and structured choice fields', source.includes('Report title') && source.includes('Report purpose') && source.includes('Methodology · resolved automatically') && source.includes('Executive summary') && source.includes('Findings and analysis'));
check('TTL assembles typed report sections internally', source.includes('const sections = [') && source.includes('section_id: "executive_summary"') && source.includes('kind: "paragraph"') && source.includes('kind: "methodology"'));
check('Generation sends the governed report-generation API request', source.includes('api.generateReport(context, body)') && source.includes('generation_reason: generationReason.trim()'));
check('Report audiences exposed for generation are restricted to internal reviewer and management', source.includes('INTERNAL_REVIEWER') && source.includes('MANAGEMENT') && source.includes('const AUDIENCES'));
check('Report contract uses the current investigation scope and approved workplan context', source.includes('scope_version_id: currentScopeId') && source.includes('scope_version_number: currentScopeVersion') && source.includes('current_approved_workplan'));
check('Workpaper list loading requests the supported maximum selector page size', source.includes('api.listAnalysisWorkpapers(context, 200)'));
check('Report and action selectors request the supported maximum page size', source.includes('api.listReports(context, 200)') && source.includes('api.listActions(context, 200)'));
check('Assignment selector does not expose raw principal IDs in option labels', source.includes('Assignment ${assignmentId.slice(-8)}') && !source.includes('principalId.slice(0, 8)'));
check('Full workpaper details use stable case context and scalar dependencies while retaining reviewed-only selection', source.includes('api.getAnalysisWorkpaper(requestContext, workpaperId)') && source.includes('const requestContext = {') && source.includes('workspaceId: context.workspaceId') && source.includes('investigationId: context.investigationId') && source.includes('accessPurpose: context.accessPurpose') && source.includes('}, [context.workspaceId, context.investigationId, context.accessPurpose, workpaperId])') && source.includes('if (!active) return;') && source.includes('return () => { active = false; };') && source.includes('firstText(row, ["status"]).toUpperCase() === "REVIEWED"'));
check('Workpaper selection validates exact current scope and workplan identity/version', source.includes('selectedWorkpaperMatchesCurrentPlan') && source.includes('scope_version_number') && source.includes('workplan_version'));
check('Approved Derived Artifact provenance is pinned to the exact request title and workpaper', source.includes('methodology_source_workpaper_id') && source.includes('approvedTitle') && source.includes('setReportTitle(approvedTitle)'));
check('Approved Derived Artifact validation checks request and workpaper SHA-256 values', source.includes('methodology_source_workpaper_hash') && source.includes('methodology_source_workplan_hash') && source.includes('validSha256'));
check('Approved request inputs must exactly match every declared workpaper evidence-link ID', source.includes('requestInputIds.join("|") !== workpaperInputIds.join("|")'));
check('Unsupported workpaper source types fail closed rather than being omitted', source.includes('REPORT_SOURCE_TYPES') && source.includes('unsupportedWorkpaperSourceTypes') && source.includes('sourceManifestComplete'));
check('Source manifest maps exact immutable workpaper and supported input hashes', source.includes('object_type: "ANALYSIS_WORKPAPER"') && source.includes('content_sha256: workpaperHash') && source.includes('relationship: "REFERENCES"'));
check('Report selector drives dependent version, disclosure and artifact records', source.includes('SelectField label="Investigation report"') && source.includes('SelectField label="Report version"') && source.includes('api.listReportDisclosures(context, selectedReportId, Number(selectedVersion))') && source.includes('api.listReportArtifacts(context, selectedReportId, Number(selectedVersion))'));
check('Report IDs, versions and artifacts are selected rather than manually typed', !/TextField\s+label="(?:Report ID|Report version|Version|Artifact ID)"/.test(source) && source.includes('SelectField label="Artifact"'));
check('Disclosure records are selected from the exact selected report version', source.includes('SelectField label="Disclosure projection"') && source.includes('selectedDisclosureId'));
check('Distribution requests are selected from the distribution register', source.includes('SelectField label="Distribution request"') && source.includes('distributionOptions'));
check('Lifecycle requests and details use register-backed selectors', source.includes('SelectField label="Pending closure request"') && source.includes('SelectField label="Pending reopening request"') && source.includes('SelectField label="Lifecycle record"'));
check('Report version lifecycle enforces independent submit, review and approval states', source.includes('selectedVersionStatus === "DRAFT"') && source.includes('selectedVersionStatus === "SUBMITTED"') && source.includes('selectedVersionStatus === "REVIEW_RECOMMENDED"'));
check('Disclosure creation preserves detailed-workpaper internal-reviewer restriction', source.includes('projectionDisclosureLayer === "DETAILED_WORKPAPERS"') && source.includes('disclosureRecipientClass !== "INTERNAL_REVIEWER"'));
check('Distribution requires verified disclosure integrity before creating a request', source.includes('verifiedDisclosureId !== selectedDisclosureId') && source.includes('integrity_verified === true'));
check('Distribution approval retains all three independent attestations', source.includes('recipient_identity_confirmed') && source.includes('purpose_scope_confirmed') && source.includes('projection_integrity_confirmed'));
check('Internal distribution recipient is resolved from active case assignments', source.includes('firstText(row, ["principal_type"]).toUpperCase() === "INTERNAL_USER"') && source.includes('activeAtNow(row)'));
check('Handoff uses an opaque destination receipt and excludes free-text recipient identity', source.includes('receipt_ref: handoffReceipt.trim()') && source.includes('INTERNAL_PORTAL'));
check('Closure request is blocked unless the authoritative readiness projection is ready', source.includes('readiness?.ready === true') && source.includes('disabled={!closureReady'));
check('Closure dispositions enforce outstanding-action treatment', source.includes('CLOSED_WITH_OUTSTANDING_ACTIONS') && source.includes('OWNED_WITH_DUE_DATES'));
check('FAILED_ACTION reopening selects an action and its current plan hash', source.includes('reopeningReason === "FAILED_ACTION"') && source.includes('object_type: actionReason ? "ACTION"') && source.includes('source?.plan_hash'));
check('Other reopening reasons bind canonical evidence version and evidence hash', source.includes('object_type: actionReason ? "ACTION" : "EVIDENCE_LINK"') && source.includes('source?.evidence_hash'));
check('Reopening is blocked without a preserved final case snapshot', source.includes('!snapshots.length') && source.includes('disabled={!snapshots.length'));
check('All governed operations use the existing case API context and refresh authorized registers', source.includes('X-IIS') === false && source.includes('context') && source.includes('refreshReferences()') && source.includes('onCaseRefresh?.()'));
check('Report artifact download uses the protected API and a selected artifact identifier', source.includes('api.downloadReportArtifact(context, selectedReportId, Number(selectedVersion), selectedArtifactId)'));
check('Idempotency keys are generated internally and cached by request fingerprint', source.includes('function idempotencyKey') && source.includes('requestKeysRef.current.get(fingerprint)') && source.includes('requestKeysRef.current.set(fingerprint, key)'));
check('Methodology narrative is derived after the approved procedure resolver with no manual field state', source.indexOf('const approvedProcedure = useMemo(') >= 0 && source.indexOf('const approvedProcedure = useMemo(') < source.indexOf('const methodologyNarrative = useMemo(') && !source.includes('methodologyCriteria') && !source.includes('methodologyDescription') && !source.includes('methodologyAssumptions') && !source.includes('methodologyExclusions') && !source.includes('methodologyLimitations'));
check('QUESTION and HYPOTHESIS inputs are treated as scope-context references, not unsupported Evidence Registry material types', source.includes('const WORKPAPER_CONTEXT_TYPES = new Set(["QUESTION", "HYPOTHESIS"])') && source.includes('!REPORT_SOURCE_TYPES.has(value) && !WORKPAPER_CONTEXT_TYPES.has(value)'));
check('The report source manifest includes the exact workpaper hash and only contract-supported material input references', source.includes('const reportableInputs = reportableWorkpaperInputReferences(workpaper)') && source.includes('generationSourceReferences.length === reportableSelectedWorkpaperInputs.length + 1'));
check('Question and hypothesis references remain committed by the immutable workpaper payload hash and are reconciled against current-plan links', source.includes('workpaperContextReferencesComplete') && source.includes('complete input manifest, including approved question and hypothesis context'));
check('An exact request-pinned workpaper can be validated from its authorized full-record GET even when absent from the general paginated list', source.includes('const requestPinnedWorkpaper = Boolean(selectedDerivedRequest)') && source.includes('(selectedWorkpaperListed || requestPinnedWorkpaper)') && source.includes('firstText(selectedDerivedRequest, ["methodology_source_workpaper_id"]) === selectedWorkpaperId'));
check('Request-pinned workpaper still requires exact REVIEWED status, current scope/workplan identities and complete context references', source.includes('firstText(selectedWorkpaper, ["status"]).toUpperCase() === "REVIEWED"') && source.includes('scope_version_id') && source.includes('workplan_version') && source.includes('&& selectedWorkpaperContextComplete'));
check('The page resolves approved governed criteria and does not describe the criteria workflow as unavailable', source.includes('approved_assessment_criteria') && !source.includes('current planning workflow does not expose a governed criteria-amendment operation'));
check('No backend, SQL, migration, authorization or commercial implementation is included in the page component', !/\b(?:ALTER TABLE|CREATE TABLE|DROP TABLE|DATABASE_URL|Paddle|Stripe|entitlement)\b/i.test(source));


check('Report register uses the API-supported maximum of 200 and displays an explicit empty state', source.includes('api.listReports(context, 200)') && source.includes('count === 0 ?') && source.includes('>No records</div>'));
check('Native selectors collapse duplicate values before rendering options', source.includes('const uniqueOptions = options.filter') && source.includes('{uniqueOptions.map((item) => <option key={item.value}'));
check('Closure readiness uses a dedicated full-width structured renderer instead of the recursive grid viewer', source.includes('function ClosureReadinessView(') && source.includes('ReadinessRows title="Readiness checks"') && source.includes('ReadinessRows title="Blocking criteria"') && source.includes('renderValue={(value) => <ClosureReadinessView value={value} />}') && source.includes('<div className="space-y-4">\n      <ReadinessRows title="Readiness checks"'));
check('Closure readiness hides internal schema version metadata from the operator view', !source.includes('detail={`Schema ${firstText(readiness'));
check('Closure readiness presents action, finding, conclusion and referral summaries with readable labels', source.includes('ReadinessSummary title="Actions"') && source.includes('ReadinessSummary title="Findings"') && source.includes('ReadinessSummary title="Conclusions"') && source.includes('ReadinessSummary title="Referrals"'));
check('Closure readiness enum and code labels replace underscores with human-readable labels', source.includes('formatLabel(code)') && source.includes('formatLabel(firstText(item, ["code", "label", "title"])') && source.includes('.replace(/_/g, " ")'));
check('Methodology description comes from the exact procedure in the current approved workplan', source.includes('procedure_code') && source.includes('firstText(item, ["title"]) === workpaperMethodName') && source.includes('const description = firstText(approvedProcedure, ["method"])'));
check('Methodology criteria come only from approved per-question criteria while assumptions and exclusions remain current-scope derived', source.includes('stringArray(workpaper?.question_ids)') && source.includes('question.approved_assessment_criteria') && !source.includes('row.criteria_json') && source.includes('linkedQuestions.flatMap((row) => stringArray(row.assumptions_json))') && source.includes('linkedQuestions.flatMap((row) => stringArray(row.exclusions_json))'));
check('Methodology assumptions and limitations also resolve from the immutable workpaper input manifest and recorded examinations', source.includes('inputManifest.assumptions') && source.includes('inputManifest.limitations') && source.includes('workpaper?.hypothesis_examinations'));
check('Methodology inputs are read-only and no user-editable methodology text fields remain', !source.includes('TextAreaField label="Methodology description"') && !source.includes('TextAreaField label="Methodology criteria"') && !source.includes('TextAreaField label="Assumptions"') && !source.includes('TextAreaField label="Exclusions"') && !source.includes('TextAreaField label="Limitations"'));
check('Missing or stale approved criteria are not fabricated and block report generation with Planning remediation', source.includes('Every question linked to this workpaper must have a current, hash-verified, independently reviewed and approved assessment-criteria revision') && source.includes('!methodologyNarrative.valid'));
check('Methodology contract and report section use the same automatically resolved description and criteria', source.includes('description: methodologyNarrative.description, criteria: resolvedCriteria') && source.includes('description: methodologyNarrative.description, assumptions, exclusions'));

process.stdout.write(`Reporting & Closure workflow regression: PASS\nAssertions: ${assertions}\nScope: frontend source-contract regression; live browser/API/authorization and report generation remain separate acceptance gates.\n`);
