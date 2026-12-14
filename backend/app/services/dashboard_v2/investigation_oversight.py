"""Read-only, principal-scoped Investigation & Action Oversight projection.

This adapter deliberately reports only aggregates over cases that pass both
CaseRepository.list_accessible and the authoritative per-case READ check. It
never returns case titles, summaries, identifiers, workpapers or raw register
rows to the Dashboard.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import bindparam, text


_CASE_LIMIT = 50
_ACTIVE_CASE_STATUSES = frozenset({
    "TRIAGE", "AUTHORIZATION_PENDING", "AUTHORIZED", "PLANNING",
    "ACTIVE_INVESTIGATION", "ANALYSIS", "INDEPENDENT_REVIEW",
    "REPORTING", "REOPENED", "OPEN", "IN_REVIEW", "REMEDIATION",
})
_ACTION_READ_EXCLUDED_CASE_STATUSES = frozenset({
    "CLOSED", "RESOLVED", "CANCELLED", "REOPENING_PENDING",
})
_OUTSTANDING_ACTION_STATUSES = frozenset({
    "OUTSTANDING", "IN_PROGRESS", "OVERDUE", "DISPUTED", "ESCALATED",
    "DEFERRED", "REFERRED",
})


def _normalized_counts(values: Iterable[Any]) -> dict[str, int]:
    return dict(sorted(Counter(str(value or "NOT_REPORTED").upper() for value in values).items()))


def _grouped_counts(db, statement: str, *, workspace_id: int, investigation_ids: list[str]) -> dict[str, int]:
    if not investigation_ids:
        return {}
    query = text(statement).bindparams(bindparam("investigation_ids", expanding=True))
    rows = db.execute(
        query,
        {"workspace_id": workspace_id, "investigation_ids": investigation_ids},
    ).mappings().all()
    return {
        str(row["status"] or "NOT_REPORTED").upper(): int(row["record_count"] or 0)
        for row in rows
    }


def _grouped_dimension_counts(
    db,
    statement: str,
    *,
    workspace_id: int,
    investigation_ids: list[str],
) -> dict[str, dict[str, int]]:
    """Read several bounded status dimensions in one database round trip."""
    if not investigation_ids:
        return {"status": {}, "completion_validation": {}, "issue_resolution": {}}
    query = text(statement).bindparams(bindparam("investigation_ids", expanding=True))
    rows = db.execute(
        query,
        {"workspace_id": workspace_id, "investigation_ids": investigation_ids},
    ).mappings().all()
    result: dict[str, dict[str, int]] = {
        "status": {},
        "completion_validation": {},
        "issue_resolution": {},
    }
    for row in rows:
        dimension = str(row["dimension"] or "").lower()
        if dimension not in result:
            continue
        status = str(row["status"] or "NOT_REPORTED").upper()
        result[dimension][status] = int(row["record_count"] or 0)
    return result



def _portfolio_dimension_counts(
    db,
    statement: str,
    *,
    workspace_id: int,
    investigation_ids: list[str],
) -> dict[str, dict[str, int]]:
    """Read a bounded set of IIS register dimensions in one round trip."""
    if not investigation_ids:
        return {}
    query = text(statement).bindparams(bindparam("investigation_ids", expanding=True))
    rows = db.execute(
        query,
        {"workspace_id": workspace_id, "investigation_ids": investigation_ids},
    ).mappings().all()
    result: dict[str, dict[str, int]] = {}
    for row in rows:
        dimension = str(row["dimension"] or "").lower()
        status = str(row["status"] or "NOT_REPORTED").upper()
        result.setdefault(dimension, {})[status] = int(row["record_count"] or 0)
    return result


def _workspace_dimension_counts(
    db,
    statement: str,
    *,
    workspace_id: int,
) -> dict[str, dict[str, int]]:
    """Read pre-case IIS intake/referral summaries in one round trip."""
    query = text(statement)
    rows = db.execute(query, {"workspace_id": workspace_id}).mappings().all()
    result: dict[str, dict[str, int]] = {}
    for row in rows:
        dimension = str(row["dimension"] or "").lower()
        status = str(row["status"] or "NOT_REPORTED").upper()
        result.setdefault(dimension, {})[status] = int(row["record_count"] or 0)
    return result


def _module_access_state(module_access: dict[str, bool], key: str) -> str:
    return "available" if bool(module_access.get(key, False)) else "restricted"


def _total_dimension(dimensions: dict[str, dict[str, int]], key: str) -> int:
    return sum(int(value) for value in dimensions.get(key, {}).values())


def _sum_counts(counts: dict[str, int]) -> int:
    return sum(int(value) for value in counts.values())


def _latest_timestamp(cases: list[dict[str, Any]]) -> str | None:
    values = [
        value for case in cases
        for value in (case.get("updated_at"), case.get("detected_at"))
        if isinstance(value, datetime)
    ]
    if not values:
        return None
    normalized = [
        value.replace(tzinfo=timezone.utc) if value.tzinfo is None
        else value.astimezone(timezone.utc)
        for value in values
    ]
    return max(normalized).isoformat()


def read_investigation_action_oversight_summary(
    *,
    workspace_id: int,
    principal_id: str,
    access_purpose: str,
    db,
    case_repository: Any | None = None,
    case_access_checker=None,
    case_access_denied_exception: type[Exception] | None = None,
    module_access: dict[str, bool] | None = None,
    case_action_entitlements_prevalidated: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    """Build a bounded summary for the current principal's authorized IIS cases.

    A Dashboard capability is not treated as case access. Candidate cases are
    first filtered by the canonical IIS assignment/clearance/boundary/conflict
    query, then authoritatively revalidated and audited by the IIS read-batch
    policy. Each specialist module is queried only when its canonical workspace
    capability and commercial entitlement were verified by the route. The
    Dashboard receives counts, never record data.
    """
    if not isinstance(access_purpose, str) or len(access_purpose.strip()) < 8:
        raise ValueError("A specific IIS workspace access purpose of at least 8 characters is required.")
    principal = str(principal_id or "").strip()
    if not principal:
        raise ValueError("An authenticated IIS principal is required.")

    from app.services.dashboard_v2.diagnostics import timed_stage

    available_modules = {
        "intake": True,
        "authority_scope": True,
        "governance": True,
        "evidence": True,
        "temporal": True,
        "analysis": True,
        "actions": True,
        "reporting_closure": True,
    }
    if module_access is not None:
        available_modules.update({key: bool(value) for key, value in module_access.items()})

    use_batch_case_policy = (
        case_repository is None
        and case_access_checker is None
        and case_access_denied_exception is None
    )
    if use_batch_case_policy:
        # Production uses the canonical IIS candidate repository plus the
        # batched counterpart of require_case_access for read-only summaries.
        from app.services.investigation_center_v2.policies.access_policy import (
            require_case_read_access_batch_for_actions,
        )
        from app.services.investigation_center_v2.repositories.case_repository import CaseRepository
        case_repository = CaseRepository(db)
    else:
        if case_repository is None or case_access_checker is None or case_access_denied_exception is None:
            from app.services.investigation_center_v2.policies.access_policy import (
                CaseAccessDenied as _CaseAccessDenied,
                require_case_access as _require_case_access,
            )
            from app.services.investigation_center_v2.repositories.case_repository import CaseRepository
            case_repository = case_repository or CaseRepository(db)
            case_access_checker = case_access_checker or _require_case_access
            case_access_denied_exception = case_access_denied_exception or _CaseAccessDenied

    with timed_stage("investigation_oversight.case_candidates"):
        candidates = case_repository.list_accessible(
            workspace_id=workspace_id,
            principal_id=principal,
            status=None,
            claim_id=None,
            limit=_CASE_LIMIT,
        )

    candidate_ids = [
        str(case.get("investigation_id") or "")
        for case in candidates
        if str(case.get("investigation_id") or "")
    ]
    requested_case_actions = ["READ"]
    if available_modules["temporal"]:
        requested_case_actions.append("READ_TEMPORAL")
    if available_modules["analysis"]:
        requested_case_actions.append("READ_ANALYSIS")
    if available_modules["reporting_closure"]:
        requested_case_actions.append("READ_REPORTS")

    access_by_action: dict[str, dict[str, Any]] = {
        action: {} for action in requested_case_actions
    }
    if use_batch_case_policy:
        with timed_stage("investigation_oversight.case_access_batch"):
            access_by_action = require_case_read_access_batch_for_actions(
                db,
                workspace_id=workspace_id,
                investigation_ids=candidate_ids,
                principal_id=principal,
                purpose=access_purpose,
                actions=requested_case_actions,
                prevalidated_entitlement_actions=set(case_action_entitlements_prevalidated or ()),
            )
    else:
        # Test/custom repository path mirrors each canonical action boundary.
        # Production uses the batched implementation above.
        for action in requested_case_actions:
            for investigation_id in candidate_ids:
                try:
                    with timed_stage(f"investigation_oversight.case_access_{action.lower()}"):
                        result = case_access_checker(
                            db,
                            workspace_id=workspace_id,
                            investigation_id=investigation_id,
                            principal_id=principal,
                            action=action,
                            purpose=access_purpose,
                        )
                    access_by_action[action][investigation_id] = result or {"action": action}
                except case_access_denied_exception:
                    continue
                except KeyError:
                    continue

    authorized_ids = set(access_by_action.get("READ", {}))
    authorized_cases = [
        case for case in candidates
        if str(case.get("investigation_id") or "") in authorized_ids
    ]
    case_ids = [str(case["investigation_id"]) for case in authorized_cases]
    temporal_case_ids = [
        case_id for case_id in case_ids
        if case_id in access_by_action.get("READ_TEMPORAL", {})
    ]
    analysis_case_ids = [
        case_id for case_id in case_ids
        if case_id in access_by_action.get("READ_ANALYSIS", {})
    ]
    reporting_case_ids = [
        case_id for case_id in case_ids
        if case_id in access_by_action.get("READ_REPORTS", {})
    ]
    case_status_counts = _normalized_counts(case.get("status") for case in authorized_cases)
    case_type_counts = _normalized_counts(case.get("case_type") for case in authorized_cases)
    materiality_counts = _normalized_counts(case.get("materiality") for case in authorized_cases)
    active_case_count = sum(
        1 for case in authorized_cases
        if str(case.get("status") or "").upper() in _ACTIVE_CASE_STATUSES
    )

    def portfolio_dimensions(
        stage: str,
        sql: str,
        investigation_ids: list[str] | None = None,
    ) -> dict[str, dict[str, int]]:
        selected_ids = case_ids if investigation_ids is None else investigation_ids
        with timed_stage(stage):
            return _portfolio_dimension_counts(
                db,
                sql,
                workspace_id=workspace_id,
                investigation_ids=selected_ids,
            )

    # Intake and referrals are workspace-level before a case exists. This
    # module is queried only after the canonical intake-read capability passed.
    if available_modules["intake"]:
        with timed_stage("investigation_oversight.intake_triage_aggregate"):
            intake_dimensions = _workspace_dimension_counts(
                db,
                """
                SELECT 'referral_status' AS dimension, COALESCE(referral_status, 'NOT_REPORTED') AS status,
                       COUNT(*) AS record_count
                FROM ttl_iis_referrals_v2 WHERE workspace_id=:workspace_id
                GROUP BY COALESCE(referral_status, 'NOT_REPORTED')
                UNION ALL
                SELECT 'intake_status' AS dimension, COALESCE(intake_status, 'NOT_REPORTED') AS status,
                       COUNT(*) AS record_count
                FROM ttl_iis_intakes_v2 WHERE workspace_id=:workspace_id
                GROUP BY COALESCE(intake_status, 'NOT_REPORTED')
                UNION ALL
                SELECT 'subject_resolution' AS dimension, COALESCE(subject_resolution_status, 'NOT_REPORTED') AS status,
                       COUNT(*) AS record_count
                FROM ttl_iis_intakes_v2 WHERE workspace_id=:workspace_id
                GROUP BY COALESCE(subject_resolution_status, 'NOT_REPORTED')
                UNION ALL
                SELECT 'preliminary_materiality' AS dimension, COALESCE(preliminary_materiality, 'NOT_REPORTED') AS status,
                       COUNT(*) AS record_count
                FROM ttl_iis_intakes_v2 WHERE workspace_id=:workspace_id
                GROUP BY COALESCE(preliminary_materiality, 'NOT_REPORTED')
                """,
                workspace_id=workspace_id,
            )
    else:
        intake_dimensions = {}

    authority_dimensions = portfolio_dimensions(
        "investigation_oversight.authority_scope_aggregate",
        """
        SELECT 'mandate_status' AS dimension, COALESCE(status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_mandates_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'scope_status' AS dimension, COALESCE(status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_scope_versions_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'jurisdiction_assessments' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_jurisdiction_assessments_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        UNION ALL
        SELECT 'authority_decisions' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_authority_decisions_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        """,
    ) if available_modules["authority_scope"] else {}

    governance_dimensions = portfolio_dimensions(
        "investigation_oversight.governance_aggregate",
        """
        SELECT 'assignment_lifecycle' AS dimension,
               CASE
                 WHEN revoked_at IS NOT NULL THEN 'REVOKED'
                 WHEN effective_at > NOW() THEN 'PENDING'
                 WHEN expires_at IS NOT NULL AND expires_at <= NOW() THEN 'EXPIRED'
                 ELSE 'ACTIVE'
               END AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_case_access_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY 2
        UNION ALL
        SELECT 'conflict_status' AS dimension, COALESCE(conflict_status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_case_conflicts_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(conflict_status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'question_status' AS dimension, COALESCE(record_status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_questions_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(record_status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'hypothesis_state' AS dimension, COALESCE(hypothesis_state, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_hypotheses_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(hypothesis_state, 'NOT_REPORTED')
        UNION ALL
        SELECT 'workplan_status' AS dimension, COALESCE(status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_workplans_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'criteria_revision_status' AS dimension, COALESCE(status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_question_criteria_revisions_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'criteria_review_decision' AS dimension, COALESCE(review_decision, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_question_criteria_reviews_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(review_decision, 'NOT_REPORTED')
        UNION ALL
        SELECT 'criteria_final_decision' AS dimension, COALESCE(decision, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_question_criteria_decisions_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(decision, 'NOT_REPORTED')
        """,
    ) if available_modules["governance"] else {}

    evidence_dimensions = portfolio_dimensions(
        "investigation_oversight.evidence_preservation_aggregate",
        """
        SELECT 'requirement_coordination' AS dimension, COALESCE(coordination_status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_evidence_requirements_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(coordination_status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'requirement_assessment' AS dimension, COALESCE(assessment_status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_evidence_requirements_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(assessment_status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'acquisition_status' AS dimension, COALESCE(request_status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_evidence_acquisition_requests_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(request_status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'evidence_links' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_evidence_links_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        UNION ALL
        SELECT 'preservation_records' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_preservation_records_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        UNION ALL
        SELECT 'derived_artifact_requests' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_derived_artifact_requests_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        """,
    ) if available_modules["evidence"] else {}

    temporal_dimensions = portfolio_dimensions(
        "investigation_oversight.temporal_reconstruction_aggregate",
        """
        SELECT 'record_type' AS dimension, COALESCE(record_type, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_temporal_records_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(record_type, 'NOT_REPORTED')
        UNION ALL
        SELECT 'window_type' AS dimension, COALESCE(window_type, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_temporal_windows_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(window_type, 'NOT_REPORTED')
        UNION ALL
        SELECT 'reconstruction_type' AS dimension, COALESCE(reconstruction_type, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_temporal_reconstructions_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(reconstruction_type, 'NOT_REPORTED')
        UNION ALL
        SELECT 'historical_replay_status' AS dimension, COALESCE(replay_status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_historical_replays_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(replay_status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'strategy_lifecycle_segments' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_strategy_lifecycle_segments_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        """,
        temporal_case_ids,
    ) if available_modules["temporal"] and temporal_case_ids else {}

    analysis_dimensions = portfolio_dimensions(
        "investigation_oversight.investigative_analysis_aggregate",
        """
        SELECT 'workpaper_status' AS dimension, COALESCE(status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_analysis_workpapers_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'review_decision' AS dimension, COALESCE(decision, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_analysis_reviews_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(decision, 'NOT_REPORTED')
        UNION ALL
        SELECT 'discrepancies' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_analysis_discrepancies_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        UNION ALL
        SELECT 'hypothesis_examinations' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_hypothesis_examinations_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        UNION ALL
        SELECT 'canonical_outputs' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_analysis_output_refs_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        """,
        analysis_case_ids,
    ) if available_modules["analysis"] and analysis_case_ids else {}

    findings_counts: dict[str, int] = {}
    conclusions_counts: dict[str, int] = {}
    # Findings and conclusions are part of the specialist investigative-analysis
    # surface. Do not use the broader READ-authorized portfolio here: each case
    # must also pass the case-scoped READ_ANALYSIS decision above.
    if available_modules["analysis"] and analysis_case_ids:
        with timed_stage("investigation_oversight.findings_and_conclusions_aggregate"):
            analysis_outcome_dimensions = _portfolio_dimension_counts(
                db,
                """
                SELECT 'finding_workflow' AS dimension,
                       COALESCE(latest.workflow_status, 'NOT_REPORTED') AS status,
                       COUNT(*) AS record_count
                FROM (
                    SELECT DISTINCT ON (v.investigation_id, v.finding_id)
                           v.investigation_id, v.finding_id, v.workflow_status
                    FROM ttl_iis_findings_v2 a
                    JOIN ttl_iis_finding_versions_v2 v
                      ON v.workspace_id=a.workspace_id
                     AND v.investigation_id=a.investigation_id
                     AND v.finding_id=a.finding_id
                    WHERE a.workspace_id=:workspace_id
                      AND a.investigation_id IN :investigation_ids
                    ORDER BY v.investigation_id, v.finding_id, v.finding_version DESC
                ) latest
                GROUP BY COALESCE(latest.workflow_status, 'NOT_REPORTED')
                UNION ALL
                SELECT 'conclusion_workflow' AS dimension,
                       COALESCE(latest.workflow_status, 'NOT_REPORTED') AS status,
                       COUNT(*) AS record_count
                FROM (
                    SELECT DISTINCT ON (v.investigation_id, v.conclusion_id)
                           v.investigation_id, v.conclusion_id, v.workflow_status
                    FROM ttl_iis_conclusions_v2 a
                    JOIN ttl_iis_conclusion_versions_v2 v
                      ON v.workspace_id=a.workspace_id
                     AND v.investigation_id=a.investigation_id
                     AND v.conclusion_id=a.conclusion_id
                    WHERE a.workspace_id=:workspace_id
                      AND a.investigation_id IN :investigation_ids
                    ORDER BY v.investigation_id, v.conclusion_id, v.conclusion_version DESC
                ) latest
                GROUP BY COALESCE(latest.workflow_status, 'NOT_REPORTED')
                """,
                workspace_id=workspace_id,
                investigation_ids=analysis_case_ids,
            )
            findings_counts = analysis_outcome_dimensions.get("finding_workflow", {})
            conclusions_counts = analysis_outcome_dimensions.get("conclusion_workflow", {})

    # Recommendations and actions have their own canonical IIS read capability.
    action_case_ids = [
        str(case["investigation_id"])
        for case in authorized_cases
        if str(case.get("authority_status") or "").upper() == "AUTHORIZED"
        and str(case.get("status") or "").upper() not in _ACTION_READ_EXCLUDED_CASE_STATUSES
    ] if available_modules["actions"] else []

    recommendation_counts: dict[str, int] = {}
    action_dimensions: dict[str, dict[str, int]] = {
        "status": {}, "completion_validation": {}, "issue_resolution": {},
    }
    management_response_total = 0
    if available_modules["actions"] and action_case_ids:
        with timed_stage("investigation_oversight.recommendations_actions_aggregate"):
            action_register_dimensions = _portfolio_dimension_counts(
                db,
                """
                SELECT 'recommendation_status' AS dimension,
                       COALESCE(current_status, 'NOT_REPORTED') AS status,
                       COUNT(*) AS record_count
                FROM ttl_iis_recommendations_v2
                WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
                GROUP BY COALESCE(current_status, 'NOT_REPORTED')
                UNION ALL
                SELECT dimensions.dimension, dimensions.status, COUNT(*) AS record_count
                FROM ttl_iis_actions_v2 a
                CROSS JOIN LATERAL (
                    VALUES
                        ('action_status', COALESCE(a.current_status, 'NOT_REPORTED')),
                        ('completion_validation', COALESCE(a.completion_validation_status, 'NOT_REPORTED')),
                        ('issue_resolution', COALESCE(a.issue_resolution_status, 'NOT_REPORTED'))
                ) AS dimensions(dimension, status)
                WHERE a.workspace_id=:workspace_id AND a.investigation_id IN :investigation_ids
                GROUP BY dimensions.dimension, dimensions.status
                UNION ALL
                SELECT 'management_response_total' AS dimension, 'TOTAL' AS status,
                       COUNT(*) AS record_count
                FROM ttl_iis_management_responses_v2
                WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
                """,
                workspace_id=workspace_id,
                investigation_ids=action_case_ids,
            )
            recommendation_counts = action_register_dimensions.get("recommendation_status", {})
            action_dimensions = {
                "status": action_register_dimensions.get("action_status", {}),
                "completion_validation": action_register_dimensions.get("completion_validation", {}),
                "issue_resolution": action_register_dimensions.get("issue_resolution", {}),
            }
            management_response_total = action_register_dimensions.get(
                "management_response_total", {}
            ).get("TOTAL", 0)

    reporting_dimensions = portfolio_dimensions(
        "investigation_oversight.reporting_closure_aggregate",
        """
        SELECT 'report_workflow_status' AS dimension, COALESCE(v.workflow_status, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_reports_v2 r
        JOIN ttl_iis_report_versions_v2 v
          ON v.workspace_id=r.workspace_id AND v.investigation_id=r.investigation_id
         AND v.report_id=r.report_id AND v.version_number=r.current_version
        WHERE r.workspace_id=:workspace_id AND r.investigation_id IN :investigation_ids
        GROUP BY COALESCE(v.workflow_status, 'NOT_REPORTED')
        UNION ALL
        SELECT 'report_review_decision' AS dimension, COALESCE(decision, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_report_reviews_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(decision, 'NOT_REPORTED')
        UNION ALL
        SELECT 'report_approval_decision' AS dimension, COALESCE(decision, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_report_approvals_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(decision, 'NOT_REPORTED')
        UNION ALL
        SELECT 'distribution_event_type' AS dimension, COALESCE(event_type, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_report_distribution_events_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(event_type, 'NOT_REPORTED')
        UNION ALL
        SELECT 'recipient_grants' AS dimension, 'TOTAL' AS status, COUNT(*) AS record_count
        FROM ttl_iis_report_recipient_grants_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        UNION ALL
        SELECT 'final_snapshot_disposition' AS dimension, COALESCE(disposition, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_case_final_snapshots_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(disposition, 'NOT_REPORTED')
        UNION ALL
        SELECT 'closure_lifecycle_event' AS dimension, COALESCE(event_type, 'NOT_REPORTED') AS status,
               COUNT(*) AS record_count
        FROM ttl_iis_case_lifecycle_events_v2
        WHERE workspace_id=:workspace_id AND investigation_id IN :investigation_ids
        GROUP BY COALESCE(event_type, 'NOT_REPORTED')
        """,
        reporting_case_ids,
    ) if available_modules["reporting_closure"] and reporting_case_ids else {}

    truncated = len(candidates) >= _CASE_LIMIT
    limitations: list[str] = [
        "Counts include only cases for which the current principal has an active, case-scoped READ assignment, sufficient classification clearance, matching subject/claim boundaries, no disqualifying conflict and a successful purpose-bound access check."
    ]
    if truncated:
        limitations.append(
            f"The candidate list reached the {_CASE_LIMIT}-case retrieval cap. Counts describe this bounded recent case set, not the complete workspace investigation portfolio."
        )
    if not authorized_cases:
        limitations.append(
            "No case was returned within the current principal's permitted investigation scope. This does not establish that the workspace contains no investigations."
        )
    if not action_case_ids:
        limitations.append(
            "Recommendation and corrective-action summaries are limited to cases whose authority is authorized and whose lifecycle permits those register reads."
        )
    if available_modules["temporal"] and not temporal_case_ids:
        limitations.append("No returned case has the case-scoped READ_TEMPORAL action required for Temporal Reconstruction; its register counts are therefore not reported.")
    if available_modules["analysis"] and not analysis_case_ids:
        limitations.append("No returned case has the case-scoped READ_ANALYSIS action required for Investigative Analysis; its workpaper and analytical counts are therefore not reported.")
    if available_modules["reporting_closure"] and not reporting_case_ids:
        limitations.append("No returned case has the case-scoped READ_REPORTS action required for Reporting & Closure; its report and closure counts are therefore not reported.")
    restricted_modules = sorted(key for key, value in available_modules.items() if not value)
    if restricted_modules:
        limitations.append(
            "One or more IIS submodules are omitted because their canonical workspace capability or commercial entitlement is not available to the current principal."
        )
    case_action_scope_partial = bool(
        (available_modules["temporal"] and len(temporal_case_ids) < len(case_ids))
        or (available_modules["analysis"] and len(analysis_case_ids) < len(case_ids))
        or (available_modules["reporting_closure"] and len(reporting_case_ids) < len(case_ids))
    )
    if case_action_scope_partial:
        limitations.append(
            "Temporal, investigative-analysis and reporting summaries are restricted to cases for which the current principal also holds the corresponding case-scoped read action. General case READ access does not imply those specialist actions."
        )

    retrieved_at = datetime.now(timezone.utc)
    source_updated_at = _latest_timestamp(authorized_cases)
    source_status = "partial" if truncated or restricted_modules or case_action_scope_partial else "available"
    limitation_code = (
        "AUTHORIZED_CASE_SCOPE_CAPPED" if truncated
        else "IIS_MODULES_RESTRICTED" if restricted_modules
        else "IIS_CASE_ACTION_SCOPE_LIMITED" if case_action_scope_partial
        else None
    )
    outstanding_action_count = sum(
        count for status, count in action_dimensions["status"].items()
        if status in _OUTSTANDING_ACTION_STATUSES
    )

    def module_envelope(key: str, dimensions: dict[str, dict[str, int]]) -> dict[str, Any]:
        return {
            "access_status": _module_access_state(available_modules, key),
            "dimensions": dimensions if available_modules[key] else {},
        }

    return {
        "source": {
            "domain": "institutional_investigation_centre",
            "status": source_status,
            "observed_at": None,
            "source_updated_at": source_updated_at,
            "retrieved_at": retrieved_at.isoformat(),
            "source_reference": "IIS case, intake, governance, evidence, temporal, analysis, action and reporting register aggregates",
            "limitation_code": limitation_code,
            "limitation_message": limitations[1] if truncated else (
                "Some IIS modules are restricted by the current principal's capability or commercial entitlement."
                if restricted_modules else (
                    "Specialist case-register summaries are limited by the principal's case-scoped read actions."
                    if case_action_scope_partial else None
                )
            ),
        },
        "data": {
            "workspace_id": workspace_id,
            "case_scope": {
                "kind": "principal_authorized_assignments",
                "candidate_limit": _CASE_LIMIT,
                "candidate_count": len(candidates),
                "authorized_case_count": len(authorized_cases),
                "capped": truncated,
            },
            "module_access": {key: _module_access_state(available_modules, key) for key in available_modules},
            "investigations": {
                "total_authorized": len(authorized_cases),
                "active": active_case_count,
                "status_counts": case_status_counts,
                "case_type_counts": case_type_counts,
                "materiality_counts": materiality_counts,
                "latest_case_activity_at": source_updated_at,
            },
            "intake": {
                **module_envelope("intake", intake_dimensions),
                "referrals_total": _total_dimension(intake_dimensions, "referral_status"),
                "intakes_total": _total_dimension(intake_dimensions, "intake_status"),
            },
            "authority_scope": {
                **module_envelope("authority_scope", authority_dimensions),
                "mandates_total": _total_dimension(authority_dimensions, "mandate_status"),
                "scope_versions_total": _total_dimension(authority_dimensions, "scope_status"),
                "jurisdiction_assessments_total": _total_dimension(authority_dimensions, "jurisdiction_assessments"),
                "authority_decisions_total": _total_dimension(authority_dimensions, "authority_decisions"),
            },
            "governance": {
                **module_envelope("governance", governance_dimensions),
                "assignments_total": _total_dimension(governance_dimensions, "assignment_lifecycle"),
                "conflicts_total": _total_dimension(governance_dimensions, "conflict_status"),
                "questions_total": _total_dimension(governance_dimensions, "question_status"),
                "hypotheses_total": _total_dimension(governance_dimensions, "hypothesis_state"),
                "workplans_total": _total_dimension(governance_dimensions, "workplan_status"),
            },
            "evidence_preservation": {
                **module_envelope("evidence", evidence_dimensions),
                "evidence_links_total": _total_dimension(evidence_dimensions, "evidence_links"),
                "preservation_records_total": _total_dimension(evidence_dimensions, "preservation_records"),
                "derived_artifact_requests_total": _total_dimension(evidence_dimensions, "derived_artifact_requests"),
            },
            "temporal_reconstruction": {
                **module_envelope("temporal", temporal_dimensions),
                "authorized_case_count": len(temporal_case_ids),
                "strategy_lifecycle_segments_total": _total_dimension(temporal_dimensions, "strategy_lifecycle_segments"),
            },
            "investigative_analysis": {
                **module_envelope("analysis", analysis_dimensions),
                "authorized_case_count": len(analysis_case_ids),
                "discrepancies_total": _total_dimension(analysis_dimensions, "discrepancies"),
                "hypothesis_examinations_total": _total_dimension(analysis_dimensions, "hypothesis_examinations"),
                "canonical_outputs_total": _total_dimension(analysis_dimensions, "canonical_outputs"),
            },
            "findings": {
                "access_status": _module_access_state(available_modules, "analysis"),
                "authorized_analysis_case_count": len(analysis_case_ids),
                "current_total": _sum_counts(findings_counts),
                "workflow_status_counts": findings_counts,
            },
            "conclusions": {
                "access_status": _module_access_state(available_modules, "analysis"),
                "authorized_analysis_case_count": len(analysis_case_ids),
                "current_total": _sum_counts(conclusions_counts),
                "workflow_status_counts": conclusions_counts,
            },
            "recommendations": {
                "access_status": _module_access_state(available_modules, "actions"),
                "current_total": _sum_counts(recommendation_counts),
                "status_counts": recommendation_counts,
                "authorized_action_case_count": len(action_case_ids),
            },
            "actions": {
                "access_status": _module_access_state(available_modules, "actions"),
                "current_total": _sum_counts(action_dimensions["status"]),
                "outstanding": outstanding_action_count,
                "overdue": action_dimensions["status"].get("OVERDUE", 0),
                "status_counts": action_dimensions["status"],
                "completion_validation_counts": action_dimensions["completion_validation"],
                "issue_resolution_counts": action_dimensions["issue_resolution"],
                "management_responses_total": management_response_total,
                "authorized_action_case_count": len(action_case_ids),
            },
            "reporting_closure": {
                **module_envelope("reporting_closure", reporting_dimensions),
                "authorized_case_count": len(reporting_case_ids),
                "recipient_grants_total": _total_dimension(reporting_dimensions, "recipient_grants"),
            },
            "limitations": limitations,
        },
    }
