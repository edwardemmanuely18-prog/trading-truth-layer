# TTL A0.3.3 — Route Coverage and IEC Authorization Correction

## Purpose

Synchronize the source-controlled route inventory with the live FastAPI route graph discovered after the optional IBKR and required HTTPX import corrections. Correct the two IEC acquisition operations to use the V2 workspace authorization model without changing public URLs.

This patch is an inventory and route-authorization correction. It does not declare the entire API authorization-ready.

## Changes

### 1. Live route inventory

The inventory is expanded from 516 to 527 route registrations. The 11 additions are:

- Eight account-security routes under `/auth`: four MFA step-up routes, three session-management routes, and one account-security event read route.
- One IIS V2 assignment-preflight route.
- Two IEC source-acquisition routes.

The summary records 523 unique method/path pairs and retains the four known duplicate method/path registrations for separate remediation.

### 2. Account-session authorization classification

The eight account-security routes are classified as `account_session_user` with `account_session_guard_verified`. They use account-level browser-session enforcement in their handler bodies rather than workspace authorization.

Regression tests verify:
- Each handler requires the current browser session.
- MFA step-up challenges are bound to the current session/user.
- Session revocation requires recent MFA.
- A caller cannot revoke the current session through the session-id endpoint.
- Session queries are restricted to the current user.
- Account-security events are restricted to the current user's account-security provenance and non-workspace scope.

These routes are counted separately from workspace V2 capability routes.

### 3. IEC acquisition authorization

The claim-scoped staging acquisition and general institutional-source acquisition handlers now require both:

- Evidence Acquisition domain access at `operating` level through the central route-policy registry.
- The explicit `evidence.acquisition.manage` V2 capability.

The two handlers no longer use the legacy `owner` / `operator` membership-role dependency as their operation authorization gate. The parent IEC router's workspace-member check remains temporarily as a compatibility membership fact; the new V2 dependencies independently enforce active membership and a V2 assignment.

The existing handler/runtime protections are preserved, including persisted workspace/profile/connection identity checks, topology and source scope checks, staging/environment restrictions, source authorization grants, and acquisition-plan authorization.

### 4. IIS assignment-preflight route

The new IIS preflight route is recorded with its existing V2 `investigation.assignment.manage` workspace capability guard.

Its service implementation, `CaseGovernancePlanningService.preflight_assignment`, was not included in the collector snapshot. Consequently, the route is classified as `v2_guard_resource_scope_review_required`. The inventory does not claim that investigation-level scope has been verified. That service-layer boundary must be inspected before this route can be considered fully reviewed.

### 5. Coverage validator

The validator now reports account-session guarded routes and V2-guarded resource-scope review routes separately. A workspace-level V2 guard does not erase unresolved case/resource-scope review debt.

## Expected coverage after installation

| Measure | Expected |
|---|---:|
| Live route registrations | 527 |
| Inventory route registrations | 527 |
| Unique method/path pairs | 523 |
| Central route-policy bindings | 42 |
| Existing V2 guard routes, including the IIS scope-review route | 127 |
| Account-session guarded routes | 8 |
| Resource-scope review required | 1 |
| Security-review-required routes | 351 |
| Duplicate method/path registrations | 4 |
| Authorization ready | No |

`coverage_complete` should be true after the live graph test passes. `authorization_ready` must remain false.

## Unchanged

- All public route URLs and HTTP methods.
- IEC acquisition data contracts and response models.
- IEC persisted source-grant evaluation and runtime acquisition checks.
- IIS assignment-preflight business logic.
- Database schema and records.
- `.env` files, runtime dependency installation, Git state, and deployment state.

## Required follow-up

1. Inspect `backend/app/services/investigation_center_v2/services/case_governance_planning.py`, especially `preflight_assignment`, to verify the case belongs to the requested workspace and that candidate member resolution is properly scoped.
2. Resolve the four duplicate method/path registrations without removing handlers until all frontend and external consumers have been checked.
3. Continue the route-by-route security review for the remaining 351 operations.

A0.3.3 is complete only when its focused tests, full A0 regression suite, and Python compilation pass. It is not a production release authorization.
