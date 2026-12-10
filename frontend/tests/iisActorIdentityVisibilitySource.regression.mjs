import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = process.cwd();
const read = (relativePath) => readFileSync(join(root, relativePath), "utf8");

const authProvider = read("src/components/AuthProvider.tsx");
const api = read("src/lib/api.ts");
const shell = read("src/components/institutional-investigation-v2/domain/IISDomainShell.tsx");
const workbench = read("src/components/institutional-investigation-v2/authority/AuthorityPlanningWorkbench.tsx");

assert.doesNotMatch(authProvider, /window\.addEventListener\(["']focus/, "AuthProvider must not revalidate on ordinary window focus (OS overlays/screenshots cause focus changes)");
assert.match(authProvider, /AUTH_SESSION_CHANGE_STORAGE_KEY/, "AuthProvider must listen for a cross-tab principal-change signal");
assert.match(authProvider, /window\.addEventListener\("storage", handleAuthSessionStorageChange\)/, "Cross-tab session changes must be delivered through the storage event");
assert.doesNotMatch(authProvider, /MIN_BACKGROUND_HIDDEN_MS|lastBackgroundRevalidationAtRef|hiddenAtRef/, "Ordinary tab visibility must not trigger an unconditional /auth/me revalidation");
assert.match(authProvider, /if \(!pendingExternalSessionChangeRef\.current\) return/, "Visibility restoration may resume verification only when another tab already signaled a session change");
assert.match(authProvider, /sessionRevision: number/, "AuthProvider must expose an authenticated-principal revision");
assert.match(authProvider, /sessionRevalidationRequired: boolean/, "AuthProvider must retain the protected-content gate until identity is verified");
assert.match(authProvider, /sessionRevalidationError: boolean/, "AuthProvider must expose a recoverable verification failure state");
const applySnapshot = authProvider.match(/const applySessionSnapshot = useCallback\(([\s\S]*?)\n  \}, \[\]\);/);
assert.ok(applySnapshot, "AuthProvider must define its authenticated-session snapshot application");
assert.match(applySnapshot[0], /principalChanged = hasResolvedSessionRef\.current && previousUserId !== nextUserId/, "Only a resolved principal transition may advance the actor revision");
assert.match(applySnapshot[0], /if \(principalChanged\) \{[\s\S]*?setSessionRevision/, "Same-user /auth/me revalidation must not invalidate actor-bound IIS data");
assert.match(applySnapshot[0], /if \(announcePrincipalChange\) publishAuthSessionChange\(\)/, "Only an actual principal transition may publish a cross-tab session signal");
assert.match(authProvider, /const activeSync = sessionSyncPromiseRef\.current;[\s\S]*?await activeSync;[\s\S]*?syncAuthenticatedSession\(true, true\)/, "Login/MFA refresh must not reuse an older in-flight bootstrap request");
const revalidateSession = authProvider.match(/const revalidateSession = useCallback\(\(\): Promise<void> => \{([\s\S]*?)\n  \}, \[syncAuthenticatedSession\]\);/);
assert.ok(revalidateSession, "AuthProvider must define the cross-tab session revalidation operation");
assert.match(revalidateSession[0], /finally \{[\s\S]*?setSessionRevalidating\(false\)/, "The pending indicator must always be cleared after success or failure");
assert.match(revalidateSession[0], /setSessionRevalidationError\(true\)/, "A failed identity check must expose a retryable error while retaining the protected-content gate");
assert.match(authProvider, /retrySessionRevalidation: revalidateSession/, "The retry action must be available to the IIS shell");
assert.match(api, /shouldCoalesceApiGet\(requestMethod, finalPath\)/, "apiFetch must use the actor-sensitive GET policy");
assert.match(api, /from "\.\/iis-actor-session-request-policy"/, "apiFetch must import the helper file added by this package");
assert.match(shell, /!sessionRevalidating && !sessionRevalidationRequired && snapshot\?\.key === stateKey/, "IISDomainShell must hide protected case pages until a signaled session transition is verified");
assert.match(shell, /sessionRevalidationError \? \(/, "IISDomainShell must distinguish failed verification from an active loading state");
assert.match(shell, /Retry session verification/, "IISDomainShell must provide a manual retry instead of leaving a permanent spinner");
assert.match(workbench, /eligibilitySessionRevision === sessionRevision/, "Workplan actions must require an eligibility projection from the current session revision");
assert.match(workbench, /loadSequenceRef\.current === requestSequence/, "Late workbench responses must not overwrite a newer actor/session load");
assert.match(workbench, /setEligibilitySessionRevision\(sessionRevision\)/, "Successful planning reads must bind eligibility to the current session revision");
assert.match(workbench, /status === "SUBMITTED" && actorCanReviewWorkplans/, "Only a current reviewer projection may expose submitted-workplan review controls");
assert.match(workbench, /status === "REVIEWED" && actorCanApproveWorkplans/, "Only a current approver projection may expose reviewed-workplan approval controls");

console.log("IIS actor-identity and cross-tab session-state regression checks passed.");
