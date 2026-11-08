from __future__ import annotations

from types import SimpleNamespace

from .models import AcceptanceCase



def _complete_context(evidence: dict[str, list[dict]], registry_id: str) -> dict:
    return {
        "evidence": evidence,
        "evidence_profile": {
            "total_objects": sum(len(v) for v in evidence.values()),
            "providers": tuple(
                sorted({
                    str(item.get("provider_name"))
                    for values in evidence.values()
                    for item in values
                    if item.get("provider_name")
                })
            ),
            "evidence_types": tuple(evidence.keys()),
            "registry_snapshot_id": registry_id,
            "limitations": (),
        },
        "coverage_context": {"state": "complete"},
        "freshness_context": {"state": "current"},
        "authority_context": {"state": "available"},
        "independence_context": {"state": "independent"},
        "dependency_context": {"state": "resolved"},
        "sufficiency_context": {"state": "sufficient"},
        "reconciliation_context": {"state": "reconciled"},
    }


def _canonical_locked_claim():
    """Canonical claim fixture for the V2 transparency acceptance path."""
    return SimpleNamespace(
        specification=SimpleNamespace(
            claim_type="TRADING",
            identity=SimpleNamespace(claim_id=1, workspace_id=1, version_number=1, root_claim_id=1),
            scope=SimpleNamespace(
                period_start="2026-01-01T00:00:00Z",
                period_end="2026-10-31T23:59:59Z",
                symbols=("XAUUSD", "EURUSD"),
                resolution_status="DEFINED",
            ),
        ),
        lifecycle=SimpleNamespace(lifecycle="LOCKED", visibility="PUBLIC"),
        lineage=SimpleNamespace(root_claim_id=1, parent_claim_id=None, version_number=1, claim_hash="a" * 64),
        verified_at="2026-10-30T10:00:00Z",
        verified_by="acceptance-reviewer",
        published_at="2026-10-30T10:05:00Z",
        locked_at="2026-10-30T10:10:00Z",
    )


def build_acceptance_cases() -> tuple[AcceptanceCase, ...]:
    return (
        AcceptanceCase(
            name="01_trading_only",
            description=(
                "Legacy-like trading evidence remains sufficient for the "
                "historical verification path."
            ),
            registry_context={
                "evidence": {
                    "trading": [
                        {
                            "id": f"trade-{index}",
                            "symbol": "XAUUSD",
                            "opened_at": "2026-01-01T00:00:00Z",
                            "evidence_source": "mt5_live",
                            "verification_tier": "tier_3",
                        }
                        for index in range(8)
                    ],
                },
                "evidence_profile": {
                    "total_objects": 8,
                    "trading_objects": 8,
                    "infrastructure_objects": 0,
                    "financial_objects": 0,
                    "risk_objects": 0,
                    "providers": ("mt5",),
                    "evidence_types": ("trade",),
                    "registry_snapshot_id": "accept-001",
                    "limitations": (),
                },
                "integrity_context": {
                    "scan": {
                        "status": "completed",
                    },
                    "alerts": [],
                },
                "governance_context": {
                    "claim_status": "locked",
                    "locked": True,
                    "published": True,
                    "verified": True,
                    "claim_versions": [{"version": 1}],
                    "audit_events": [],
                },
                "dispute_context": {
                    "disputes": [],
                },
                "metadata": {
                    "registry_evidence_count": 8,
                    "claim_trade_count": 8,
                    "legacy_trades": [],
                },
            },
            expected_statuses={
                "evidence": "CONTEXT_INCOMPLETE",
                "governance": "Locked",
                "stability": "STABLE",
            },
        ),
        AcceptanceCase(
            name="02_multi_evidence_complete",
            description=(
                "Trading + financial + identity + infrastructure evidence "
                "are present from multiple providers."
            ),
            registry_context={
                "evidence": {
                    "identity": [
                        {
                            "id": "identity-1",
                            "provider_name": "broker-a",
                        }
                    ],
                    "infrastructure": [
                        {
                            "id": "account-1",
                            "provider_name": "broker-a",
                        }
                    ],
                    "trading": [
                        {
                            "id": "trade-1",
                            "symbol": "XAUUSD",
                            "opened_at": "2026-01-01T00:00:00Z",
                            "evidence_source": "mt5_live",
                        },
                        {
                            "id": "trade-2",
                            "symbol": "EURUSD",
                            "opened_at": "2026-01-01T01:00:00Z",
                            "evidence_source": "ibkr_live",
                        },
                    ],
                    "financial": [
                        {
                            "id": "cash-1",
                            "provider_name": "bank-a",
                        },
                        {
                            "id": "balance-1",
                            "provider_name": "broker-a",
                        },
                    ],
                    "risk": [
                        {
                            "id": "position-1",
                            "provider_name": "broker-a",
                        }
                    ],
                },
                "evidence_profile": {
                    "total_objects": 7,
                    "trading_objects": 2,
                    "infrastructure_objects": 1,
                    "financial_objects": 2,
                    "risk_objects": 1,
                    "identity_objects": 1,
                    "providers": (
                        "broker-a",
                        "bank-a",
                        "mt5",
                        "ibkr",
                    ),
                    "evidence_types": (
                        "identity",
                        "account",
                        "trade",
                        "cash",
                        "balance",
                        "position",
                    ),
                    "registry_snapshot_id": "accept-002",
                    "limitations": (),
                },
                "integrity_context": {
                    "scan": {
                        "status": "completed",
                    },
                    "alerts": [],
                },
                "governance_context": {
                    "claim_status": "locked",
                    "locked": True,
                    "published": True,
                    "verified": True,
                    "claim_versions": [{"version": 1}],
                    "audit_events": [],
                },
                "dispute_context": {
                    "disputes": [],
                },
                "metadata": {
                    "registry_evidence_count": 7,
                    "claim_trade_count": 2,
                    "canonical_audit_events_enumerated": True,
                    "canonical_audit_event_count": 3,
                    "governance_audit_events_enumerated": True,
                    "governance_audit_event_count": 1,
                    "network_provenance": {
                        "primary_tier": "tier_1",
                    },
                },
                "transparency_integrity_scan": {
                    "scan_id": "acceptance-integrity-scan-v1",
                    "source_engine": "INTEGRITY_MONITOR_V2",
                    "claim_id": 1,
                    "workspace_id": 1,
                    "version_number": 1,
                    "completed_at": "2026-10-30T10:11:00Z",
                    "status": "VALID",
                    "scanned_record_count": 7,
                    "registry_snapshot_id": "accept-002",
                },
            },
            claim=_canonical_locked_claim(),
            expected_statuses={
                "evidence": "CONTEXT_INCOMPLETE",
                "governance": "Locked",
                "transparency": "Transparent",
            },
        ),
        AcceptanceCase(
            name="03_insufficient_evidence",
            description=(
                "Evidence exists but the context explicitly lacks the "
                "assessment dimensions needed for full institutional "
                "verification."
            ),
            registry_context={
                "evidence": {
                    "trading": [
                        {
                            "id": "trade-1",
                            "symbol": "XAUUSD",
                        }
                    ],
                },
                "evidence_profile": {
                    "total_objects": 1,
                    "trading_objects": 1,
                    "providers": ("unknown-source",),
                    "evidence_types": ("trade",),
                    "registry_snapshot_id": "accept-003",
                    "limitations": (),
                },
            },
            expected_verification_state="V2_SCORE_READY",
            expected_statuses={
                "evidence": "CONTEXT_INCOMPLETE",
            },
        ),
        AcceptanceCase(
            name="04_reconciliation_conflict",
            description=(
                "Multiple evidence providers exist but reconciliation context "
                "contains an unresolved conflict."
            ),
            registry_context={
                "evidence": {
                    "trading": [
                        {
                            "id": "trade-1",
                            "provider_name": "broker-a",
                        },
                        {
                            "id": "trade-1",
                            "provider_name": "broker-b",
                        },
                    ],
                    "financial": [
                        {
                            "id": "balance-a",
                            "provider_name": "bank-a",
                        },
                        {
                            "id": "balance-b",
                            "provider_name": "broker-b",
                        },
                    ],
                },
                "evidence_profile": {
                    "total_objects": 4,
                    "trading_objects": 2,
                    "financial_objects": 2,
                    "providers": (
                        "broker-a",
                        "broker-b",
                        "bank-a",
                    ),
                    "registry_snapshot_id": "accept-004",
                    "limitations": (
                        "unresolved_reconciliation_conflict",
                    ),
                },
                "reconciliation_context": {
                    "state": "conflict",
                    "unresolved_conflicts": 1,
                },
                "coverage_context": {
                    "state": "partial",
                },
                "freshness_context": {
                    "state": "current",
                },
                "authority_context": {
                    "state": "available",
                },
                "independence_context": {
                    "state": "available",
                },
                "dependency_context": {
                    "state": "available",
                },
                "sufficiency_context": {
                    "state": "insufficient",
                },
            },
            expected_statuses={
                "evidence": "CONTEXT_INCOMPLETE",
            },
        ),
        AcceptanceCase(
            name="05_independent_sources",
            description=(
                "Independent source groups are present and dependency context "
                "is explicitly supplied."
            ),
            registry_context={
                "evidence": {
                    "identity": [
                        {"provider_name": "custodian-a"}
                    ],
                    "trading": [
                        {"provider_name": "broker-a"},
                        {"provider_name": "broker-b"},
                        {"provider_name": "broker-c"},
                    ],
                    "financial": [
                        {"provider_name": "bank-a"},
                    ],
                    "risk": [
                        {"provider_name": "broker-b"},
                    ],
                },
                "evidence_profile": {
                    "total_objects": 6,
                    "trading_objects": 3,
                    "financial_objects": 1,
                    "risk_objects": 1,
                    "identity_objects": 1,
                    "providers": (
                        "custodian-a",
                        "broker-a",
                        "broker-b",
                        "broker-c",
                        "bank-a",
                    ),
                    "evidence_types": (
                        "identity",
                        "trade",
                        "cash",
                        "risk",
                    ),
                    "registry_snapshot_id": "accept-005",
                    "limitations": (),
                },
                "independence_context": {
                    "state": "independent",
                    "independent_source_groups": 4,
                },
                "dependency_context": {
                    "state": "resolved",
                    "independent_source_groups": 4,
                },
                "coverage_context": {
                    "state": "complete",
                },
                "freshness_context": {
                    "state": "current",
                },
                "reconciliation_context": {
                    "state": "reconciled",
                },
                "authority_context": {
                    "state": "available",
                },
                "sufficiency_context": {
                    "state": "sufficient",
                },
                "metadata": {
                    "network_provenance": {
                        "primary_tier": "tier_1",
                    },
                },
            },
            expected_statuses={
                "evidence": "READY_FOR_VERIFICATION",
            },
        ),
        AcceptanceCase(
            name="06_financial_only",
            description=(
                "Financial evidence exists without historical trading evidence; "
                "TVS must not fabricate trade-derived verification."
            ),
            registry_context={
                "evidence": {
                    "financial": [
                        {
                            "id": "balance-1",
                            "provider_name": "bank-a",
                        },
                        {
                            "id": "cash-1",
                            "provider_name": "custodian-a",
                        },
                    ]
                },
                "evidence_profile": {
                    "total_objects": 2,
                    "financial_objects": 2,
                    "providers": (
                        "bank-a",
                        "custodian-a",
                    ),
                    "evidence_types": (
                        "balance",
                        "cash",
                    ),
                    "registry_snapshot_id": "accept-006",
                    "limitations": (),
                },
                "coverage_context": {
                    "state": "complete",
                },
                "freshness_context": {
                    "state": "current",
                },
                "metadata": {
                    "network_provenance": {
                        "primary_tier": "tier_1",
                    },
                },
            },
            expected_statuses={
                "evidence": "CONTEXT_INCOMPLETE",
            },
        ),
        AcceptanceCase(
            name="08_tier1_non_trading_evidence",
            description=(
                "A non-trading claim with explicit live-provider provenance "
                "receives a real Evidence Authenticity score."
            ),
            registry_context=_complete_context(
                {
                    "financial": [
                        {
                            "id": "financial-live-1",
                            "provider_name": "mt5",
                            "evidence_source": "mt5_live",
                        }
                    ]
                },
                "accept-008",
            ),
            expected_score=27.0,
            expected_statuses={
                "evidence": "READY_FOR_VERIFICATION",
            },
        ),
        AcceptanceCase(
            name="09_tier2_non_trading_evidence",
            description=(
                "A non-trading claim with broker statement provenance is scored "
                "below Tier I without being treated as unavailable."
            ),
            registry_context=_complete_context(
                {
                    "financial": [
                        {
                            "id": "financial-csv-1",
                            "provider_name": "broker-a",
                            "evidence_source": "broker_csv",
                        }
                    ]
                },
                "accept-009",
            ),
            expected_score=23.27,
            expected_statuses={
                "evidence": "READY_FOR_VERIFICATION",
            },
        ),
        AcceptanceCase(
            name="10_tier3_non_trading_evidence",
            description=(
                "Manual/imported evidence remains lower-tier and receives a "
                "nonzero provenance score."
            ),
            registry_context=_complete_context(
                {
                    "identity": [
                        {
                            "id": "identity-manual-1",
                            "evidence_source": "manual",
                        }
                    ]
                },
                "accept-010",
            ),
            expected_score=18.6,
            expected_statuses={
                "evidence": "READY_FOR_VERIFICATION",
            },
        ),
        AcceptanceCase(
            name="11_unknown_provenance_blocks_score",
            description=(
                "Eligible evidence with unknown provenance cannot receive a "
                "fabricated numeric authenticity score."
            ),
            registry_context=_complete_context(
                {
                    "financial": [
                        {
                            "id": "financial-unknown-1",
                            "provider_name": "broker-a",
                            "evidence_source": "unrecognized_source",
                        }
                    ]
                },
                "accept-011",
            ),
            expected_score=0.0,
            expected_statuses={
                "evidence": "CONTEXT_INCOMPLETE",
            },
        ),
        AcceptanceCase(
            name="12_manual_downgrade",
            description=(
                "A live-provider object that was manually modified is forcibly "
                "downgraded to Tier III."
            ),
            registry_context=_complete_context(
                {
                    "risk": [
                        {
                            "id": "risk-modified-1",
                            "provider_name": "mt5",
                            "evidence_source": "mt5_live",
                            "manually_modified": True,
                        }
                    ]
                },
                "accept-012",
            ),
            expected_score=18.6,
            expected_statuses={
                "evidence": "READY_FOR_VERIFICATION",
            },
        ),
        AcceptanceCase(
            name="07_duplicate_dependent_sources",
            description=(
                "Several evidence objects originate from a single dependent "
                "provider group; the context explicitly records dependency."
            ),
            registry_context={
                "evidence": {
                    "trading": [
                        {
                            "id": "trade-1",
                            "provider_name": "broker-a",
                        },
                        {
                            "id": "trade-2",
                            "provider_name": "broker-a",
                        },
                        {
                            "id": "execution-1",
                            "provider_name": "broker-a",
                        },
                    ],
                    "financial": [
                        {
                            "id": "balance-1",
                            "provider_name": "broker-a",
                        }
                    ],
                },
                "evidence_profile": {
                    "total_objects": 4,
                    "trading_objects": 3,
                    "financial_objects": 1,
                    "providers": ("broker-a",),
                    "evidence_types": (
                        "trade",
                        "execution",
                        "balance",
                    ),
                    "registry_snapshot_id": "accept-007",
                    "limitations": (
                        "dependent_source_group",
                    ),
                },
                "dependency_context": {
                    "state": "dependent",
                    "independent_source_groups": 1,
                },
                "independence_context": {
                    "state": "dependent",
                },
            },
            expected_statuses={
                "evidence": "CONTEXT_INCOMPLETE",
            },
        ),
    )
