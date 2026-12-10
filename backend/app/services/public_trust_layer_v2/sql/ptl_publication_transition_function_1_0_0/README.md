# TTL PTL Publication Transition Function Repair 1.0.0

## Purpose

Adds the missing PostgreSQL lifecycle function called by `publication_governance_service.py`:

`public.ttl_ptl_apply_publication_transition_v2(integer, uuid, integer, text, uuid, timestamptz, timestamptz, text)`

The active API database target is `notifications_acceptance` / database `neondb`. The approved router preflight identified Neon endpoint `ep-misty-base-al1g71ux.c-3.eu-central-1.aws.neon.tech` and API role `ttl_app_runtime`.

**Run this repair only after visually confirming that Neon Console is on branch `ttl-02b04a-notifications-acceptance` and database `neondb`.** PostgreSQL SQL does not provide a portable branch-name variable, so the branch identity is a manual console prerequisite.

## What this package changes

- Creates one new `SECURITY DEFINER` PostgreSQL function owned by `neondb_owner`.
- Revokes function execution from `PUBLIC` and grants `EXECUTE` only to `ttl_app_runtime`.
- Uses `search_path=pg_catalog` and a five-second statement timeout.
- Verifies caller runtime role, definer role, `ttl.workspace_id`, `ttl.user_id`, and active verified workspace membership.
- Locks the publication and subject rows while validating each transition.
- Validates exact current disclosure/source lineage, active profile version, independent approval records, valid publication windows and expiry constraints.
- Returns the superseded publication ID (when one is superseded) for the Python service to append the corresponding immutable event.
- Does **not** commit internally. The existing Python service appends the governance event and commits both the publication update and event in one transaction.

## State transitions implemented

| Operation | Required current state | Result |
|---|---|---|
| `SUBMIT_FOR_REVIEW` | `DRAFT` | `DISCLOSURE_REVIEW` |
| `REQUEST_APPROVAL` | `DISCLOSURE_REVIEW` | `APPROVAL` |
| `PUBLISH` | `APPROVAL` + both approved independent stages | `PUBLISHED` |
| `SUSPEND` | `PUBLISHED` | `SUSPENDED` |
| `WITHDRAW` | `DISCLOSURE_REVIEW`, `APPROVAL`, `PUBLISHED`, `UNDER_REVALIDATION`, `SUSPENDED`, or `EXPIRED` | `WITHDRAWN` |
| `BEGIN_REVALIDATION` | `PUBLISHED` | `UNDER_REVALIDATION` |
| `REVALIDATION_PASS` | `UNDER_REVALIDATION`, current active source, unexpired validity, both prior approvals still valid | `PUBLISHED` |
| `REVALIDATION_FAIL` | `UNDER_REVALIDATION` | `SUSPENDED` |
| `EXPIRE` | `PUBLISHED` or `UNDER_REVALIDATION`, with `valid_to` elapsed | `EXPIRED` |

The database function does not insert governance events. That remains the responsibility of the existing Python service within the same SQLAlchemy transaction.

## Important test coverage note

The inspected `test_ptl_08_governance.py` covers disclosure policy/projection, canonical event hashing, recipient references and ORM immutability expectations. It does not directly test this missing PostgreSQL transition function. This package therefore uses the existing service's operation names and call contract, with explicit DB guards. The workflow acceptance must validate each path in the actual app before the subdomain is marked complete.

## Install/stage

1. Extract the ZIP to `%USERPROFILE%\Downloads`.
2. Run `VERIFY.ps1`.
3. Run `INSTALL.ps1 -RepoRoot C:\PROJECTS\trading-truth-layer`.
4. Open the staged SQL files under:
   `backend\app\services\public_trust_layer_v2\sql\ptl_publication_transition_function_1_0_0`
5. In Neon SQL Editor on the confirmed Notifications acceptance branch, run `001_ptl_publication_transition_preflight_read_only.sql` and require `PTL_PUBLICATION_TRANSITION_PREFLIGHT_PASS_READ_ONLY`.
6. Review and then run `002_ptl_publication_transition_apply.sql` once. It has its own transactional preflight and aborts if any guard fails.
7. Run `003_ptl_publication_transition_postcheck_read_only.sql` and require `PTL_PUBLICATION_TRANSITION_POSTCHECK_PASS_READ_ONLY`.
8. Return to the application and retry **Submit exact snapshot for disclosure review** once.

## Preservation and scope

- Additive only: creates one function and grants its execution permission.
- No existing row is inserted, deleted, rewritten, backfilled or overwritten by the installation script.
- No table, column, constraint, trigger, RLS policy, role attribute or `.env` file is altered.
- No direct runtime UPDATE grant is added to publication lifecycle columns.
- No existing disclosure snapshot, source snapshot, approval or governance event is modified.
- No V1 implementation is modified.
- No schema is installed on production by this package.
