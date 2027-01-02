from __future__ import annotations

from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationService,
)
from app.services.claim_operations_v2.models import ClaimType


def test_trading_registry_query_includes_provider_native_and_institutional_rows():
    requirements = tuple(
        {"evidence_type": evidence_type, "origin": "ACQUISITION"}
        for evidence_type in ("ORDER", "EXECUTION", "POSITION", "TRADE")
    )

    semantic_types, registry_types = (
        ClaimMaterializationService._registry_query_evidence_types(
            ClaimType.TRADING,
            requirements,
        )
    )

    assert set(semantic_types) == {"ORDER", "EXECUTION", "POSITION", "TRADE"}
    assert set(registry_types) == {
        "INSTITUTIONAL_SOURCE_RECORD",
        "ORDER",
        "DEAL",
        "EXECUTION",
        "POSITION",
        "TRADE",
    }
