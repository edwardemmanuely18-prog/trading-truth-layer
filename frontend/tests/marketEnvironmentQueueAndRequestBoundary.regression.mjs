import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
const section = read("src/components/market-environment/MarketEnvironmentSection.tsx");
const overview = read("src/components/market-environment/MarketEnvironmentOverview.tsx");
const api = read("src/lib/market-environment-api.ts");
const failureNotice = read("src/components/WorkspaceRequestFailureNotice.tsx");
let assertions = 0;

function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

check(section.includes('import WorkspaceRequestFailureNotice from "../WorkspaceRequestFailureNotice";'), "Market Environment section page reuses the shared request-failure boundary");
check(overview.includes('import WorkspaceRequestFailureNotice from "../WorkspaceRequestFailureNotice";'), "Market Environment overview reuses the shared request-failure boundary");
check(section.includes("const [requestFailure, setRequestFailure] = useState<unknown | null>(null);"), "section loader preserves the original structured request error");
check(section.includes("const [hasLoaded, setHasLoaded] = useState(false);"), "section distinguishes initial-load failure from refresh failure");
check(section.includes("onRetry={() => void load(!hasLoaded)}"), "section failure retry repeats the relevant initial or quiet load");
check(section.includes("!hasLoaded && requestFailure ? null"), "failed initial load does not render empty-state data as if retrieval succeeded");
check(section.includes("setHasLoaded(true);"), "section is marked loaded only after its required data requests succeed");
check(overview.includes("const [requestFailure, setRequestFailure] = useState<unknown | null>(null);"), "overview preserves the original structured request error");
check(overview.includes("onRetry={() => void load()}"), "overview initial-load failure exposes an explicit retry");
check(overview.includes("onRetry={() => void load(true)}"), "overview refresh failure retries without discarding previously loaded data");
check(failureNotice.includes('state: "plan_unavailable"'), "shared request boundary keeps commercial plan state classification");
check(failureNotice.includes("resolveWorkspaceAccessError(error)"), "shared request boundary keeps structured authorization classification");
check(failureNotice.includes("isNetworkOrServiceFailure(error)"), "shared request boundary keeps transient service/network classification");

check(!section.includes("execute pending work synchronously"), "acquisition section metadata no longer claims synchronous execution");
check(!section.includes("provider execution is synchronous"), "acquisition creation description no longer claims synchronous provider execution");
check(section.includes("dedicated worker claims pending runs"), "acquisition register explains that dedicated worker owns provider collection");
check(section.includes('result.queued === true && result.execution_mode === "DEDICATED_WORKER"'), "queue acknowledgement is derived from the API response contract");
check(section.includes("was queued for dedicated worker processing"), "success feedback confirms queue acceptance rather than provider completion");
check(section.includes("queue request was accepted, but the run history could not be refreshed"), "post-acceptance refresh failure is not misreported as queue rejection");
check(section.includes('"Queue execution"'), "desktop and mobile controls use queue-execution language");
check(section.includes('"Queue retry"'), "desktop and mobile controls use queue-retry language");
check(section.includes('"Queueing…"'), "queue action in-progress state is explicit");
check(section.includes('"Queueing retry…"'), "retry queue action in-progress state is explicit");
check(section.includes("Awaiting dedicated worker"), "pending status communicates that the worker has not claimed the run yet");
check(section.includes("Worker execution in progress"), "running status attributes execution to the worker");
check(api.includes("queued?: boolean;"), "run response type models the optional queue acknowledgement");
check(api.includes("execution_mode?: string | null;"), "run response type models the execution ownership mode");

check(!/V[12]/.test(section + overview), "user-facing Market Environment copy contains no internal version labels");
check(!section.includes("AcquisitionExecutionService.execute_run"), "frontend does not acquire provider execution responsibilities");
check(!section.includes("billing-v2"), "request presentation does not introduce billing implementation dependencies");

console.log(`Market Environment queue semantics and request-boundary regression: PASS (${assertions} assertions)`);
