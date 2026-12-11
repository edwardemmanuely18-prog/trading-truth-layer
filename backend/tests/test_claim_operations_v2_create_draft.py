from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.claim_operations_v2 import (
    _MANAGE_CLAIM_OPERATIONS_ACCESS,
    router,
)

from app.api.deps import (
    get_current_user,
    get_ucs_service,
)
from app.api.deps import get_ucs_service
from app.services.claim_operations_v2 import (
    ClaimOperationsService,
    ClaimOperationsEngine,
    ClaimType,
)


class FakeWorkspaceUser:
    id = 7


class FakePersistence:
    def __init__(self):
        self.next_id = 41
        self.saved = {}

    def allocate_claim_id(self, *, workspace_id: int) -> int:
        assert workspace_id == 1
        claim_id = self.next_id
        self.next_id += 1
        return claim_id

    def save_claim(
        self,
        *,
        claim,
        authoring_contract=None,
    ):
        claim_id = claim.specification.identity.claim_id

        self.saved[claim_id] = {
            "claim": claim,
            "authoring_contract": authoring_contract,
        }

        return claim

    def commit(self):
        return None

    def get_claim(
        self,
        *,
        workspace_id,
        claim_id,
    ):
        record = self.saved.get(claim_id)
        return (
            record["claim"]
            if record
            else None
        )

    def get_claim_for_type(
        self,
        *,
        workspace_id,
        claim_id,
        claim_type,
    ):
        record = self.saved.get(claim_id)

        if record is None:
            return None

        claim = record["claim"]

        if (
            claim.specification.claim_type
            is not claim_type
        ):
            return None

        return claim

    def get_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
    ):
        return None

    def save_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
        bundle,
    ):
        return None


def _service():
    return ClaimOperationsService(
        persistence=FakePersistence()
    )


def _client(service):
    app = FastAPI()

    app.include_router(
        router,
        prefix="/api",
    )

    app.dependency_overrides[
        get_ucs_service
    ] = lambda: service

    app.dependency_overrides[
        get_current_user
    ] = lambda: FakeWorkspaceUser()

    app.dependency_overrides[
        _MANAGE_CLAIM_OPERATIONS_ACCESS
    ] = lambda: FakeWorkspaceUser()

    return TestClient(app)


def _payload():
    return {
        "claim_type": "TRADING",
        "name": "Institutional Trading Verification",
        "institutional_question": (
            "How do you actually operate?"
        ),
        "purpose": (
            "Establish independently verifiable trading operations."
        ),
        "business_context": (
            "Institutional allocator due diligence."
        ),
        "decision_supported": (
            "Capital allocation readiness."
        ),
        "consumers": (
            "Allocators; Auditors; Investment Committee"
        ),
        "reliance_limits": (
            "Claim does not replace investment judgement."
        ),
        "evidence_classes": (
            "Broker records; Trade records; Execution records"
        ),
        "source_classes": "Primary broker records",
        "authority_requirements": "Broker-authoritative",
        # This happy-path test validates draft authoring/navigation, not an
        # independently-authorized claim. Do not claim an independent basis
        # without a real source-specific AuthorityBasis. The canonical Trading
        # default does not require independence at draft creation.
        "independence_requirements": "NOT_REQUIRED",
        "coverage_requirements": (
            "Full observation window."
        ),
        "verification_depth": "STANDARD",
        "evidence_quality_notes": (
            "Evidence no older than 30 days."
        ),
        "temporal_scope": {
            "mode": "PERIOD",
            "period_start": "2026-01-01",
            "period_end": "2026-03-31",
            "as_of_date": None,
            "lookback_value": None,
            "lookback_unit": None,
            "freshness_requirement": "30 days",
            "temporal_notes": "Quarterly observation window.",
        },
        "evidence_scope": (
            "Workspace trading accounts; EUR and USD."
        ),
        "verification_method": (
            "TVS_V2 canonical verification."
        ),
        "sufficiency_rules": (
            "Full required evidence coverage."
        ),
        "materiality_context": (
            "Material findings affect capital readiness."
        ),
        "freshness_revalidation": (
            "Revalidate on material evidence change."
        ),
        "methodology_notes": (
            "UCS V2 institutional trading claim."
        ),
    }


def test_create_draft_claim_returns_201_and_navigation():
    service = _service()
    client = _client(service)

    response = client.post(
        "/api/workspaces/1/claims/ucs",
        json=_payload(),
    )

    assert response.status_code == 201

    body = response.json()

    assert body["claim"]["claim_type"] == "TRADING"
    assert body["claim"]["workspace_id"] == 1
    assert body["claim"]["version_number"] == 1
    assert body["claim"]["lifecycle"] == "DRAFT"
    assert body["claim"]["visibility"] == "PRIVATE"
    assert body["claim"]["mutable"] is True
    assert body["claim"]["terminal"] is False

    assert body["navigation"]["claim_id"] == 41
    assert (
        body["navigation"]["internal_claim_path"]
        == "/workspace/1/ucs/41?claim_type=TRADING&version_number=1"
    )
    assert (
        body["navigation"]["library_path"]
        == "/workspace/1/claim-operations/library"
    )


def test_create_draft_claim_persists_authoring_contract():
    service = _service()
    client = _client(service)

    response = client.post(
        "/api/workspaces/1/claims/ucs",
        json=_payload(),
    )

    assert response.status_code == 201

    saved = service.persistence.saved[41]

    contract = saved["authoring_contract"]

    assert (
        contract["claim_type"]
        == "TRADING"
    )

    assert (
        contract["temporal_scope"]["mode"]
        == "PERIOD"
    )

    assert (
        contract["temporal_scope"]["period_start"]
        == "2026-01-01"
    )

    assert (
        contract["temporal_scope"]["period_end"]
        == "2026-03-31"
    )

    assert (
        contract["verification_method"]
        == "TVS_V2 canonical verification."
    )


def test_create_draft_claim_rejects_invalid_temporal_mode():
    service = _service()
    client = _client(service)

    payload = _payload()
    payload["temporal_scope"]["mode"] = "INVALID"

    response = client.post(
        "/api/workspaces/1/claims/ucs",
        json=payload,
    )

    assert response.status_code == 422

def test_create_draft_rejects_independent_authority_without_basis():
    service = _service()
    client = _client(service)

    payload = _payload()
    payload["independence_requirements"] = "Independent corroboration required."

    response = client.post(
        "/api/workspaces/1/claims/ucs",
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Independent authority is required but no independent authority basis is declared."
    )
    assert service.persistence.saved == {}
