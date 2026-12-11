from __future__ import annotations

from app.services.claim_operations_v2.models import CLAIM_EVIDENCE_MATRIX, ClaimType


def _required_metric_keys(claim_type: ClaimType) -> dict[str, tuple[str, ...]]:
    result = {}
    for requirement in CLAIM_EVIDENCE_MATRIX[claim_type]:
        level = str(getattr(getattr(requirement, "level", None), "value", getattr(requirement, "level", ""))).upper()
        if level == "REQUIRED":
            result[str(requirement.evidence_type).strip().upper()] = tuple(
                str(key).strip().lower() for key in (requirement.source_metric_keys or ()) if str(key).strip()
            )
    return result


def test_infrastructure_profile_has_only_target_specific_required_metric_alternatives() -> None:
    profile = _required_metric_keys(ClaimType.INFRASTRUCTURE)
    assert profile["AUTHENTICATION"] == ("authentication_success_rate",)
    assert profile["CONNECTION"] == ("connection_availability_ratio",)
    assert profile["GATEWAY"] == ("gateway_availability_ratio",)
    assert profile["SESSION"] == ("session_continuity_ratio",)
    assert "uptime_ratio" not in profile["GATEWAY"]


def test_financial_profile_targets_actual_required_cash_balance_obligation() -> None:
    profile = _required_metric_keys(ClaimType.FINANCIAL)
    assert profile["CASH_BALANCE"] == ("cash_balance",)
    assert profile.get("BALANCE", ()) == ()


def test_other_claim_types_do_not_receive_uncatalogued_raw_requirement_substitutions() -> None:
    for claim_type in (
        ClaimType.IDENTITY, ClaimType.TRADING, ClaimType.RISK, ClaimType.GOVERNANCE,
        ClaimType.DUE_DILIGENCE, ClaimType.COMPLIANCE, ClaimType.INTEGRITY,
        ClaimType.REPUTATION, ClaimType.TRANSPARENCY,
    ):
        profile = _required_metric_keys(claim_type)
        for requirement, keys in profile.items():
            if requirement != "SOURCE_METRIC":
                assert keys == (), f"Unexpected metric substitution for {claim_type.value}/{requirement}: {keys}"
