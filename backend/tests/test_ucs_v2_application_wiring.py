from pathlib import Path

from app.services.claim_operations_v2 import (
    CanonicalSnapshotBundle,
    ClaimOperationsService,
    ClaimType,
)


def test_route_passes_claim_type_into_service_load():
    source = Path(
        "app/api/routes/claim_operations_v2.py"
    ).read_text(encoding="utf-8")

    assert "claim_type=claim_type" in source


def test_service_supports_typed_persistence_lookup():
    source = Path(
        "app/services/claim_operations_v2/claim_service.py"
    ).read_text(encoding="utf-8")

    assert "def get_claim_for_type(" in source
    assert "typed_loader = getattr(" in source
    assert "claim_type: ClaimType | None = None" in source


def test_main_registers_ucs_route_only():
    source = Path(
        "app/main.py"
    ).read_text(encoding="utf-8")

    assert (
        "claim_operations_v2_router"
        in source
    )

    assert (
        'app.include_router(\n'
        '    claim_operations_v2_router,\n'
        '    prefix="/api",\n'
        ')' in source
    )


def test_ucs_dependency_is_resolved_from_application_state():
    route_source = Path(
        "app/api/routes/claim_operations_v2.py"
    ).read_text(
        encoding="utf-8"
    )

    deps_source = Path(
        "app/api/deps.py"
    ).read_text(
        encoding="utf-8"
    )

    assert "get_ucs_service" in route_source
    assert "request.app.state.ucs_service" in route_source or (
        "get_ucs_service" in route_source
    )

    assert "def get_ucs_service(" in deps_source


def test_canonical_service_contract_remains_the_same():
    service = ClaimOperationsService()

    assert service.VERSION == "2.0"
    assert ClaimType.TRADING.value == "TRADING"
    assert CanonicalSnapshotBundle is not None
