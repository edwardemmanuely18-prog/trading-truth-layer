import assert from 'node:assert/strict';
import fs from 'node:fs';

const sourcePath = process.argv[2];
assert.ok(sourcePath, 'Pass the staged or installed ReportingClosureWorkbench.tsx path');
const source = fs.readFileSync(sourcePath, 'utf8');
let assertions = 0;
function check(label, condition) {
  assert.ok(condition, label);
  assertions += 1;
  process.stdout.write(`PASS | ${label}\n`);
}

const historyStart = source.indexOf('  const loadGenerationRuns = async () => {');
const historyEnd = source.indexOf('  const loadLifecycleDetail = async () => {', historyStart);
assert.ok(historyStart >= 0 && historyEnd > historyStart, 'Generation-history loader boundaries are present');
const historyLoader = source.slice(historyStart, historyEnd);

check('Generation-history retrieval has its own loading state', source.includes('const [generationRunsLoading, setGenerationRunsLoading] = useState(false)'));
check('Generation-history retrieval has a dedicated error state', source.includes('const [generationRunsError, setGenerationRunsError] = useState<string | null>(null)'));
check('Generation-history requests are guarded against duplicate submission', historyLoader.includes('if (!selectedReportId || generationRunsLoading) return;'));
check('Generation-history requests are protected from stale report responses', historyLoader.includes('generationRunsRequestRef.current === requestId') && source.includes('generationRunsRequestRef.current += 1;'));
check('Generation history calls the read API directly', historyLoader.includes('await api.listReportGenerationRuns(context, reportId)'));
check('Generation history no longer invokes the global runAction refresh cycle', !historyLoader.includes('runAction(') && !historyLoader.includes('refreshRegister(') && !historyLoader.includes('refreshReferences('));
check('Generation-history retrieval clears prior results and errors before loading', historyLoader.includes('setGenerationRuns(undefined)') && historyLoader.includes('setGenerationRunsError(null)'));
check('Generation-history retrieval always clears its loading state after completion', historyLoader.includes('finally {') && historyLoader.includes('setGenerationRunsLoading(false)'));
check('The history button uses the dedicated pending state', source.includes('pending={generationRunsLoading}') && source.includes('generationRunsLoading} onClick={() => void loadGenerationRuns()}'));
check('A visible accessible loading message is rendered for generation history', source.includes('role="status" aria-live="polite"') && source.includes('Loading generation history for the selected report'));
check('An explicit empty state is shown when the API returns no generation runs', source.includes('No generation runs have been recorded for this report.') && source.includes('rowsFrom(generationRuns, ["generation_runs"])'));
check('Generation-history errors have an explicit accessible error state', source.includes('Generation history could not be retrieved: {generationRunsError}') && source.includes('role="alert"'));

check('Artifact lookup has an independent loading state', source.includes('const [artifactLoading, setArtifactLoading] = useState(false)'));
check('Artifact lookup has an independent error state', source.includes('const [artifactError, setArtifactError] = useState<string | null>(null)'));
check('Artifact loading clears stale artifact selections and prior records', source.includes('setArtifacts([]);\n    setSelectedArtifactId("");\n    setArtifactError(null);\n    setArtifactLoading(true);'));
check('Disclosure lookup remains separate from artifact lookup', source.includes('api.listReportDisclosures(context, selectedReportId, Number(selectedVersion)).then') && source.includes('api.listReportArtifacts(context, selectedReportId, Number(selectedVersion)).then'));
check('Artifact lookup always exits its loading state', source.includes('if (active) setArtifactLoading(false);'));
check('Artifact lookup displays an accessible loading message', source.includes('Loading available artifacts for Version {selectedVersion}'));
check('Artifact lookup displays an explicit failure state', source.includes('Available report artifacts could not be loaded: {artifactError}'));
check('Artifact lookup explains that no PDF exists yet when the exact version has no artifact', source.includes('No protected PDF artifact has been generated for Version {selectedVersion} yet.'));
check('Artifact selector remains disabled while loading, on error, or without an artifact', source.includes('artifactLoading || Boolean(artifactError) || artifacts.length === 0'));
check('PDF download remains disabled until a valid artifact is selected', source.includes('artifactLoading || Boolean(artifactError) || !selectedArtifactId'));
check('Existing full-width register-card layout remains in the workbench', source.includes('function RegisterRecordList(') && source.includes('return <div className="w-full min-w-0 space-y-3">'));
check('The workbench continues to use the exact selected report and version for artifact retrieval', source.includes('api.listReportArtifacts(context, selectedReportId, Number(selectedVersion))'));
check('The UI-only patch does not include database, route, or commercial-system changes', !/\b(?:ALTER TABLE|CREATE TABLE|DROP TABLE|DATABASE_URL|Paddle|Stripe|entitlement)\b/i.test(source));

process.stdout.write(`Reporting history and artifact loading regression: PASS (${assertions}/${assertions})\n`);
