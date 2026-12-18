from app.api.routes import trust_intelligence_v2 as ti_routes

class _SnapshotAvailabilityQuery:
    def filter(self, *_criteria):
        return self

    def all(self):
        return ()


class _DatabaseSession:
    def query(self, *_columns):
        return _SnapshotAvailabilityQuery()

class _WorkspaceClaimOperations:
    def list_claims(self, *, workspace_id):
        return ()

    def load_workspace_trust_intelligence_claim_projections(self, *, workspace_id):
        return {}


def _source_metric(*, evidence_id: str, disclosed: bool):
    item = {
        "evidence_id": evidence_id,
        "label": "Net Asset Value",
        "native_key": "net_asset_value",
        "source_metric_key": "NAV",
        "source_system_id": "provider-a",
        "source_schema_version": "2.1",
        "metric_definition_id": "nav-definition",
        "quantity_dimension": "CURRENCY",
        "period_semantics": "POINT_IN_TIME",
        "source_reported_unit": "USD",
        "source_reported_currency": "USD",
        "reported_at": "2026-11-01T10:00:00Z",
        "scope_status": "IN_SCOPE",
        "scope_eligible": True,
        "value_disclosed": disclosed,
        "eligible_for_claim": disclosed,
        "mapping_status": "APPROVED" if disclosed else "NOT_MAPPED",
        "claim_disposition": "SUPPORTING" if disclosed else "WITHHELD",
        "diagnostic_visualization_graphable": disclosed,
    }
    if disclosed:
        item["source_reported_value"] = 125.5
    return item


def test_ti06_metric_catalogue_includes_iec_entries_with_claim_type_and_disclosure_counts(monkeypatch):
    inventory = {
        "contract_version": "TTL_SOURCE_METRIC_INVENTORY_V3",
        "claim_type": "FINANCIAL",
        "items": (
            _source_metric(evidence_id="iec-disclosed", disclosed=True),
            _source_metric(evidence_id="iec-withheld", disclosed=False),
        ),
    }
    claim_row = {
        "claim_id": 501,
        "version_number": 1,
        "root_claim_id": 501,
        "claim_type": "FINANCIAL",
        "name": "Fund Financial Position",
        "is_latest_version": True,
        "analytics": {"source_metric_inventory": inventory},
    }

    monkeypatch.setattr(
        ti_routes,
        "resolve_public_subdomain",
        lambda _slug: {"key": "material-change"},
    )
    monkeypatch.setattr(
        ti_routes,
        "build_workspace_pillar_claim_history",
        lambda **_kwargs: (
            {"FINANCIAL": {"claims": (claim_row,)}},
            {
                "lower_pillar_claim_versions": 1,
                "materialized_claim_versions": 0,
                "unresolved_claim_versions": 1,
            },
        ),
    )
    monkeypatch.setattr(
        ti_routes,
        "build_analytical_profile",
        lambda _payload: {"observations": (), "series": ()},
    )

    response = ti_routes.get_trust_intelligence_subdomain_analytics(
        workspace_id=77,
        subdomain_slug="material-change",
        pillar="FINANCIAL",
        metric=None,
        owner=None,
        limit=100,
        access=None,
        db=_DatabaseSession(),
        ucs=_WorkspaceClaimOperations(),
    )

    iec_entries = [item for item in response["metric_catalog"] if item["owner"] == "IEC"]
    assert len(iec_entries) == 1

    metric = iec_entries[0]
    assert metric["label"] == "Net Asset Value"
    assert metric["claim_type"] == "FINANCIAL"
    assert metric["claim_types"] == ["FINANCIAL"]
    assert metric["claim_name"] == "Fund Financial Position"
    assert metric["claim_names"] == ["Fund Financial Position"]
    assert metric["observed_claim_versions"] == 1
    assert metric["source_evidence_record_count"] == 2
    assert metric["disclosed_source_record_count"] == 1
    assert metric["withheld_source_record_count"] == 1
    assert metric["scope_eligible_source_record_count"] == 2
    assert metric["claim_eligible_source_record_count"] == 1
    assert metric["diagnostic_graphable_source_record_count"] == 1
    assert metric["mapping_status"] is None
    assert metric["mapping_statuses"] == ["APPROVED", "NOT_MAPPED"]
    assert metric["claim_disposition"] is None
    assert metric["claim_dispositions"] == ["SUPPORTING", "WITHHELD"]
    assert metric["source_reported_not_independently_verified"] is True
