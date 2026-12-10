from __future__ import annotations

from typing import Any, Mapping


class TemporalPolicyConflict(ValueError):
    pass


def require_authorized_temporal_case(case: Mapping[str, Any]) -> None:
    if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
        raise TemporalPolicyConflict("Temporal reconstruction requires an approved IIS-02 authority decision")
    if case.get("current_scope_version") is None or case.get("current_mandate_version") is None:
        raise TemporalPolicyConflict("Temporal reconstruction requires a current approved mandate and scope")
    if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "REOPENING_PENDING"}:
        raise TemporalPolicyConflict("Closed or reopening-pending cases cannot create new temporal records")


def require_same_case_scope(record: Mapping[str, Any], case: Mapping[str, Any]) -> None:
    if int(record.get("workspace_id")) != int(case.get("workspace_id")) or str(record.get("investigation_id")) != str(case.get("investigation_id")):
        raise TemporalPolicyConflict("Temporal source record belongs to another workspace or investigation")
    if int(record.get("scope_version_number") or 0) > int(case.get("current_scope_version") or 0):
        raise TemporalPolicyConflict("Temporal source record is bound to a future scope version")


def require_no_causal_claim(payload: Mapping[str, Any]) -> None:
    # Timeline and reconstruction records may describe association, not silently assert causation.
    prohibited = {"causal_conclusion", "root_cause_confirmed", "causation_established"}
    if prohibited.intersection(payload):
        raise TemporalPolicyConflict("IIS-05 cannot establish causation; causal conclusions belong to reviewed IIS-06/IIS-07 analysis")


__all__ = ["TemporalPolicyConflict", "require_authorized_temporal_case", "require_same_case_scope", "require_no_causal_claim"]
