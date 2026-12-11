from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.claim_lifecycle_gate import ClaimLifecycleGate
from app.services.claim_operations_v2.models import ClaimType


def test_institutional_evidence_awareness_check_is_non_blocking_when_eligible_counts_present() -> None:
    gate = ClaimLifecycleGate()
    claim = SimpleNamespace(specification=SimpleNamespace(claim_type=ClaimType.IDENTITY))
    evidence = SimpleNamespace(
        eligible_evidence_type_counts={
            "ACCOUNT_IDENTITY": 4,
            "LEGAL_ENTITY": 4,
            "OWNERSHIP_RECORD": 4,
            "SOURCE_METRIC": 44,
        },
        evidence_type_counts={
            "ACCOUNT_IDENTITY": 6,
            "LEGAL_ENTITY": 6,
            "OWNERSHIP_RECORD": 6,
            "SOURCE_METRIC": 48,
        },
    )
    checks = []
    blockers: list[str] = []

    gate._add_institutional_evidence_awareness(
        claim=claim,
        evidence=evidence,
        checks=checks,
        blockers=blockers,
    )

    assert len(checks) == 1
    assert checks[0].key == "institutional_supporting_evidence"
    assert checks[0].required is False
    assert checks[0].passed is True
    assert "Account identity: 4" in checks[0].detail
    assert "Source metric: 44" in checks[0].detail
    assert "do not replace primary evidence requirements" in checks[0].detail
    assert blockers == []


def test_lifecycle_gate_does_not_treat_observed_but_unconfirmed_iec_counts_as_eligible() -> None:
    status, detail = ClaimLifecycleGate._institutional_evidence_summary(
        SimpleNamespace(
            eligible_evidence_type_counts={},
            evidence_type_counts={"ACCOUNT_IDENTITY": 6, "SOURCE_METRIC": 48},
        ),
        ClaimType.IDENTITY,
    )
    assert status == "SUPPORTING_EVIDENCE_ELIGIBILITY_UNCONFIRMED"
    assert "eligible per-class counts are not established" in detail
