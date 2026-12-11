from backend.app.services.verification_v2.acceptance.acceptance_cases import (
    build_acceptance_cases,
)
from backend.app.services.verification_v2.acceptance.runner import (
    run_acceptance_suite,
)


def test_acceptance_matrix_has_required_v2_cases():
    cases = build_acceptance_cases()
    names = {case.name for case in cases}

    assert {
        "01_trading_only",
        "02_multi_evidence_complete",
        "03_insufficient_evidence",
        "04_reconciliation_conflict",
        "05_independent_sources",
        "06_financial_only",
        "07_duplicate_dependent_sources",
    }.issubset(names)


def test_every_case_has_sub_second_latency_gate():
    cases = build_acceptance_cases()

    assert all(
        case.max_total_seconds <= 1.0
        for case in cases
    )


def test_acceptance_cases_define_canonical_evidence_profile_counts():
    cases = build_acceptance_cases()

    for case in cases:
        profile = case.registry_context["evidence_profile"]

        assert profile["total_objects"] >= 0
        assert profile.get("registry_snapshot_id")


def test_conflict_case_is_explicitly_unresolved():
    case = next(
        case
        for case in build_acceptance_cases()
        if case.name == "04_reconciliation_conflict"
    )

    assert (
        case.registry_context["reconciliation_context"]["state"]
        == "conflict"
    )
    assert (
        case.registry_context["sufficiency_context"]["state"]
        == "insufficient"
    )


def test_dependent_case_is_explicitly_dependent():
    case = next(
        case
        for case in build_acceptance_cases()
        if case.name == "07_duplicate_dependent_sources"
    )

    assert (
        case.registry_context["dependency_context"]["state"]
        == "dependent"
    )
    assert (
        case.registry_context["independence_context"]["state"]
        == "dependent"
    )
