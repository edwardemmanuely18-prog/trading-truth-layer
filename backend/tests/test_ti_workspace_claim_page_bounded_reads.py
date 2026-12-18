from __future__ import annotations

from app.services.trust_intelligence_v2.domain_resolver import (
    resolve_trust_intelligence_workspace_claim_page,
)


def _claim(
    claim_id: int,
    version_number: int,
    root_claim_id: int,
    *,
    parent_claim_id: int | None = None,
    relationship: str | None = None,
) -> dict:
    return {
        "specification": {
            "identity": {
                "claim_id": claim_id,
                "claim_number": 1000 + root_claim_id,
                "version_number": version_number,
                "root_claim_id": root_claim_id,
                "parent_claim_id": parent_claim_id,
                "version_relationship": relationship,
            },
            "claim_type": "RISK",
            "name": f"Risk claim {claim_id}",
            "purpose": "Canonical risk posture",
            "institutional_question": "What is the risk posture?",
        },
        "lifecycle": {
            "lifecycle": "LOCKED",
            "visibility": "PUBLIC",
            "mutable": False,
            "terminal": True,
        },
        "lineage": {
            "claim_hash": f"{claim_id:064x}",
            "root_claim_id": root_claim_id,
            "parent_claim_id": parent_claim_id,
            "version_number": version_number,
        },
        "created_at": f"2026-01-{min(version_number, 28):02d}T00:00:00Z",
    }


class _PagedInventoryService:
    persistence = None

    def __init__(self) -> None:
        self.directory_calls = 0
        self.selected_inventory_calls: list[tuple[tuple[int, int], ...]] = []
        self.projection_calls: list[tuple[tuple[int, int], ...]] = []
        self.full_inventory_calls = 0
        self.selected_claims = {
            (101, 1): _claim(101, 1, 101, relationship="ROOT"),
            (102, 2): _claim(102, 2, 101, parent_claim_id=101, relationship="REVISION"),
            (201, 1): _claim(201, 1, 201),
        }

    def list_claim_inventory_directory(self, *, workspace_id: int):
        self.directory_calls += 1
        assert workspace_id == 1
        return tuple(self.selected_claims.values())

    def list_claim_inventory(self, *, workspace_id: int, claim_versions=None):
        assert workspace_id == 1
        assert claim_versions is not None
        batch = tuple(claim_versions)
        self.selected_inventory_calls.append(batch)
        return tuple(self.selected_claims[key] for key in batch)

    def load_workspace_trust_intelligence_claim_projections(
        self,
        *,
        workspace_id: int,
        claim_versions=None,
    ):
        assert workspace_id == 1
        batch = tuple(claim_versions or ())
        self.projection_calls.append(batch)
        return {}

    def list_claims(self, *, workspace_id: int):
        self.full_inventory_calls += 1
        raise AssertionError("the paginated production path must not load full workspace inventory")


def test_workspace_page_uses_lightweight_directory_and_selected_claim_hydration():
    service = _PagedInventoryService()

    response = resolve_trust_intelligence_workspace_claim_page(
        workspace_id=1,
        ucs=service,
        limit=1,
    )

    assert service.directory_calls == 1
    assert service.full_inventory_calls == 0
    assert service.selected_inventory_calls == [((101, 1), (102, 2))]
    assert service.projection_calls == [((101, 1), (102, 2))]
    assert response["page"]["count"] == 1
    assert response["page"]["has_more"] is True
    assert response["next_cursor"] == {"pillar": "RISK", "series_id": 101}
    assert response["workspace_claim_monitoring"]["read_mode"] == "KEYSET_PAGINATED_CANONICAL_CLAIM_SERIES"
    risk = response["pillar_intelligence"]["RISK"]
    assert risk["page_claim_series_count"] == 1
    assert risk["page_version_count"] == 2
    assert len(risk["claim_series"]) == 1
    assert risk["claim_series"][0]["linked_version_lineage"] is True
