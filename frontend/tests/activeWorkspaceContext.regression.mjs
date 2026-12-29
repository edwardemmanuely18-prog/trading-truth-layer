import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
const helper = read("src/lib/active-workspace-context.ts");
const api = read("src/lib/api.ts");
const workspaceApi = read("src/lib/active-workspace-api.ts");
const login = read("src/app/login/page.tsx");
const mfa = read("src/app/mfa/page.tsx");
const register = read("src/app/register/page.tsx");
const home = read("src/app/page.tsx");
const layout = read("src/app/workspace/[workspaceId]/layout.tsx");
const navbar = read("src/components/Navbar.tsx");
const selector = read("src/app/workspaces/select/page.tsx");
const authProvider = read("src/components/AuthProvider.tsx");
const logoutButton = read("src/components/LogoutButton.tsx");

let checks = 0;
function check(condition, message) {
  assert.ok(condition, message);
  checks += 1;
}

check(helper.includes("normalizeSafeInternalRedirect"), "safe internal redirect normalizer exists");
check(helper.includes('candidate.startsWith("//")'), "protocol-relative redirect rejected");
check(helper.includes('candidate.includes("\\\\")'), "backslash redirect rejected");
check(helper.includes("PENDING_INVITE_SESSION_KEY"), "pending invitation key is centralized");
check(helper.includes("POST_AUTH_REDIRECT_SESSION_KEY"), "MFA redirect key is centralized");
check(helper.indexOf("if (options?.pendingInvite)") < helper.indexOf("const redirect = normalizeSafeInternalRedirect"), "pending invite has destination precedence");
check(helper.includes('reason: "workspace_selection"'), "multiple workspaces route to explicit selector");
check(helper.includes('reason: "single_workspace"'), "single workspace retains direct entry");
check(helper.includes("formatWorkspaceRelationship"), "workspace relationship display formatter exists");
check(helper.includes("resolveBillingWorkspace"), "billing navigation uses a verified active-workspace resolver");
check(helper.includes('reason: "active_workspace"'), "saved workspace wins only when it remains an active membership");
check(helper.includes('reason: "workspace_selection"'), "multiple memberships require explicit billing workspace selection");
check(helper.includes("preferredWorkspaceId"), "post-authentication billing intent accepts a selected workspace preference");
check(workspaceApi.includes("getMyWorkspaceAuthorizationV2"), "frontend exposes the authenticated current-context endpoint in an isolated client");
check(workspaceApi.includes("/authorization/me") && !workspaceApi.includes("/members/authorization/me"), "V2 context method uses the exact existing read-only authorization endpoint");
check(workspaceApi.includes("context.workspace_id !== workspaceId") && workspaceApi.includes("context.assignment_id < 1"), "workspace activation requires matching workspace and active V2 assignment context");
check(api.includes("createBillingCheckoutSession") && api.includes("getWorkspaceEntitlements"), "existing billing and entitlement API client remains intact");
check(login.includes("resolvePostAuthenticationDestinationWithAccess"), "login resolves module access after authentication");
check(login.includes("storePostAuthRedirect(window.sessionStorage, safeRedirect)"), "login preserves intended destination across MFA");
check(login.includes("PENDING_INVITE_SESSION_KEY"), "login preserves pending-invitation precedence");
check(mfa.includes("readPostAuthRedirect(window.sessionStorage)"), "MFA restores intended destination after successful verification");
check(mfa.includes("resolvePostAuthenticationDestinationWithAccess"), "MFA completion uses the same permission-aware resolver");
check(register.includes("resolvePostAuthenticationDestinationWithAccess"), "already-authenticated registration uses the permission-aware resolver");
check(register.includes("PENDING_INVITE_SESSION_KEY"), "registration preserves invitation acceptance routing");
check(home.includes('"/workspaces/select"'), "authenticated home CTA selects among multiple workspaces");
check(home.includes('"Choose Workspace"'), "home CTA labels multi-workspace selection clearly");
check(home.includes('`/workspace/${workspaces[0].workspace_id}`'), "single-workspace home entry uses the canonical resolver route instead of Dashboard");
check(layout.includes('router.replace("/workspaces/select")'), "invalid workspace route does not silently select first workspace for multi-workspace users");
check(layout.includes("getStoredActiveWorkspaceId"), "URL-validated workspace context updates last-used preference only");
check(layout.includes("getWorkspaceLandingPath(onlyWorkspaceId)"), "single-workspace route recovery uses the permission-aware resolver");
check(navbar.includes("getWorkspaceLandingPath(nextWorkspaceId)"), "navbar switches to an authorized module in the selected workspace");
check(navbar.includes('import { getWorkspaceLandingPath } from "../lib/active-workspace-api";'), "navbar imports the permission-aware landing resolver");
check(navbar.includes("setStoredActiveWorkspaceId(nextWorkspaceId)"), "navbar stores preference only after V2 preflight");
check(navbar.includes("routeMatch = currentPath.match(/^\\/workspace"), "navbar resolves current route workspace before other hints");
check(!/return workspaces\[0\]\.workspace_id;/.test(navbar), "navbar no longer assumes first workspace is active");
check(navbar.includes("Workspace relationship only."), "navbar explains relationship badge is not effective permission source");
check(selector.includes("getMyWorkspaceAuthorizationV2(workspaceId)"), "selector verifies the active membership before workspace activation");
check(selector.includes("getWorkspaceLandingPath(workspaceId)"), "selector routes the member to an authorized module");
check(selector.includes("setStoredActiveWorkspaceId(workspaceId)"), "selector writes last-used workspace only after successful preflight");
check(selector.includes("PENDING_INVITE_SESSION_KEY"), "selector respects pending invitation flow");
check(selector.includes('params.get("billing_plan")'), "workspace selector restores the intended billing plan");
check(selector.includes('params.get("billing_interval")'), "workspace selector restores the intended billing interval");
const pricing = read("src/components/billing/PricingCatalogue.tsx");
check(pricing.includes("resolveBillingWorkspace"), "public pricing resolves the active workspace rather than selecting the first membership");
check(!pricing.includes("workspaces[0]"), "public pricing never defaults to the first workspace");
check(pricing.includes('router.push(`/workspaces/select?${query.toString()}`)'), "plan selection is preserved when explicit workspace choice is needed");
for (const route of [login, mfa, register]) {
  check(route.includes("preferredWorkspaceId: getStoredActiveWorkspaceId()"), "authentication and registration preserve the selected workspace preference");
}
check(!read("src/components/AuthProvider.tsx").includes("POST_AUTH_REDIRECT_SESSION_KEY"), "AuthProvider session/security lifecycle remains untouched");
const workspaceLandingRoute = read("src/app/workspace/[workspaceId]/page.tsx");
check(workspaceLandingRoute.includes("getWorkspaceLandingPath(workspaceId)"), "canonical workspace entry resolves the accessible module");
const denialGate = read("src/components/entitlement/EntitlementPageGate.tsx");
check(!denialGate.includes("effective V2 domain access"), "member-facing Dashboard denial no longer exposes implementation version labels");
check(!denialGate.includes("Authorization V2 access assignment"), "member-facing assignment denial no longer exposes implementation version labels");
check(denialGate.includes("assigned domain access"), "member-facing denial explains assigned domain access");

const verifyEmail = read("src/app/verify-email/page.tsx");
const billingConsole = read("src/components/billing/WorkspaceBillingConsole.tsx");
check(register.includes('window.sessionStorage.setItem("ttl_billing_onboarding_pending", "true")'), "registration persists billing onboarding before redirecting to login");
check(register.includes('new URLSearchParams({ onboarding: "billing" })'), "registration email-verification link carries billing onboarding intent");
check(register.includes("setRedirecting(true)"), "registration enters a handoff state after successful account creation");
check(register.includes("if (redirecting)"), "registration form is replaced while the sign-in page opens");
check(register.includes("<fieldset disabled={loading}"), "registration inputs are disabled during submission");
check(verifyEmail.includes('params.get("onboarding") === "billing"'), "email verification restores billing onboarding intent from the verification URL");
check(verifyEmail.includes('window.sessionStorage.setItem("ttl_billing_onboarding_pending", "true")'), "email verification persists onboarding intent through login and MFA");
check(verifyEmail.includes('onboarding: "billing"'), "verified users continue to login with billing onboarding in the URL");
check(login.includes("setRedirecting(true)"), "login enters its navigation state before leaving the form");
check(login.includes("<fieldset disabled={loading || redirecting}"), "login credentials remain disabled during submission and navigation");
check(login.includes("postAuthNavigationStarted.current = true"), "authenticated post-login navigation is protected against duplicate effects");
check(login.includes("if (redirecting)"), "login form is replaced while MFA or the workspace destination opens");
check(login.includes('window.sessionStorage.setItem("ttl_billing_onboarding_pending", "true")'), "login carries billing onboarding through the MFA challenge");
check(mfa.includes("setRedirecting(true)"), "successful MFA verification enters a redirect state");
check(mfa.includes("if (redirecting)"), "MFA form is replaced while the secure workspace destination opens");
check(mfa.includes("<fieldset disabled={loading || passkeyLoading}"), "MFA code input is disabled while authenticator or passkey actions run");
check(mfa.includes("setRecoveryCodes(issuedRecoveryCodes)"), "MFA one-time recovery codes remain visible for review");
check(mfa.includes('window.sessionStorage.getItem("ttl_billing_onboarding_pending") === "true"'), "MFA resolves the saved billing onboarding intent after authentication");
check(mfa.includes('destination.reason === "billing_onboarding"'), "MFA clears onboarding intent only after the billing destination is resolved");


check(billingConsole.includes('const requestedPlan = query.get("plan")'), "billing restores the requested plan from the post-MFA onboarding URL");
check(billingConsole.includes('const requestedInterval = query.get("interval")'), "billing restores the requested interval from the post-MFA onboarding URL");
check(billingConsole.includes('["professional", "firm", "institutional"].includes(requestedPlan)'), "billing query input is restricted to the published paid plan allowlist");
check(billingConsole.includes('requestedInterval === "month" || requestedInterval === "year"'), "billing query input is restricted to published monthly and annual intervals");

console.log(`TTL active-workspace context source regression: PASS (${checks} assertions)`);


// TTL workspace-selector/logout transition source regression
check(selector.includes("getMyWorkspaceAuthorizationV2(workspaceId)"), "workspace selection confirms server-side authorization before navigation");
check(selector.indexOf("await getMyWorkspaceAuthorizationV2(workspaceId)") < selector.indexOf("setStoredActiveWorkspaceId(workspaceId)"), "workspace preference is not changed before authorization succeeds");
check(selector.includes("navigationStarted = true"), "workspace transition records that navigation has started");
check(selector.includes("setTransitioning(true)"), "workspace selector enters a dedicated transition state after resolving its destination");
check(selector.includes("if (transitioning && selectingWorkspaceId !== null)"), "workspace selector replaces its form with the transition surface");
check(selector.includes("Opening workspace"), "workspace transition gives the user an explicit opening status");
check(selector.includes("router.replace(destination)"), "workspace selection replaces the selector route instead of returning to it");
check(selector.includes("if (!navigationStarted) setSelectingWorkspaceId(null)"), "workspace selection only clears its pending state when navigation did not start");
check(selector.includes("setTransitioning(false)") && selector.includes("setError("), "failed workspace access restores the selector and presents an actionable error");
check(selector.includes("disabled={selectingWorkspaceId !== null}"), "workspace choices cannot be submitted twice during access confirmation");
check(authProvider.indexOf("await api.logout()") < authProvider.indexOf("clearAuthenticatedSnapshot(false)"), "logout clears the authenticated snapshot only after server logout succeeds");
check(authProvider.includes("if (logoutPromiseRef.current) return logoutPromiseRef.current"), "concurrent logout submissions share one in-flight operation");
check(authProvider.includes('setLogoutStatus("error")') && authProvider.includes("LOGOUT_FAILURE_MESSAGE"), "failed server logout preserves the authenticated UI and exposes an error");
check(authProvider.includes('setLogoutStatus("success")'), "successful server logout records the completed state");
check(authProvider.includes("onComplete(destination)"), "logout supports a caller-controlled post-revocation navigation handoff");
check(authProvider.includes("window.location.href = destination"), "logout retains the established hard-navigation fallback");
check(logoutButton.includes("router.replace(destination)"), "Navbar logout uses route replacement after server-confirmed logout");
check(logoutButton.includes('disabled={pending || logoutStatus === "success"}'), "logout button cannot be resubmitted while pending or after success");
check(logoutButton.includes("aria-busy={pending}"), "logout exposes its pending state accessibly");
check(logoutButton.includes("Signing out…"), "logout displays an in-progress label");
console.log("TTL workspace-selector/logout transition source regression: PASS (20 assertions)");
