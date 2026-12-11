from pathlib import Path
import ast

REPOSITORY = Path(__file__).parents[1] / "repositories" / "evidence_repository.py"
SERVICE = Path(__file__).parents[1] / "services" / "evidence_coordination.py"
ROUTE = Path(__file__).parents[3] / "api" / "routes" / "investigation_center_v2.py"


def _function(source: str, name: str):
    tree = ast.parse(source)
    matches = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(matches) == 1, f"Expected one {name}, found {len(matches)}"
    return ast.get_source_segment(source, matches[0])


def test_acquisition_register_page_query_is_workspace_and_case_scoped():
    source = REPOSITORY.read_text(encoding="utf-8")
    method = _function(source, "list_acquisition_requests_page")
    assert "WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id" in method
    assert "LIMIT :page_size OFFSET :offset" in method
    assert "ORDER BY created_at DESC, acquisition_request_id DESC" in method
    assert "page_size not in (10, 25, 50)" in method


def test_matrix_can_omit_unbounded_register_but_keeps_legacy_default():
    source = REPOSITORY.read_text(encoding="utf-8")
    method = _function(source, "list_matrix")
    assert "include_acquisitions: bool = True" in method
    assert "active_acquisition_requests" in method
    assert "acquisition_summary" in method
    assert "request_status IN ('READY_FOR_IEC', 'SUBMITTED')" in method


def test_service_page_read_enforces_case_scoped_read_before_repository_query():
    source = SERVICE.read_text(encoding="utf-8")
    method = _function(source, "list_iec_acquisition_requests")
    assert 'action="READ"' in method
    assert "self._case(workspace_id=workspace_id, investigation_id=investigation_id)" in method
    assert "self.repo.list_acquisition_requests_page" in method


def test_page_query_uses_existing_evidence_read_capability_without_adding_a_router_operation():
    source = ROUTE.read_text(encoding="utf-8")
    route = _function(source, "get_case_evidence_matrix")
    assert "Depends(_IIS_EVIDENCE_READ)" in route
    assert "acquisition_page: int | None = Query" in route
    assert 'acquisition_page_size: Literal["10", "25", "50"]' in route
    assert "page_size=int(acquisition_page_size)" in route
    assert "list_iec_acquisition_requests" in route
    assert "X-IIS-Access-Purpose" in route


def test_repository_returns_requested_page_and_exact_navigation_metadata():
    from app.services.investigation_center_v2.repositories.evidence_repository import EvidenceRepository

    class FakeResult:
        def __init__(self, *, count=None, rows=None):
            self.count = count
            self.rows = rows or []

        def scalar_one(self):
            return self.count

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class FakeSession:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params):
            sql = str(statement)
            self.calls.append((sql, params))
            if "COUNT(*)" in sql:
                return FakeResult(count=26)
            return FakeResult(rows=[{"acquisition_request_id": "iis-request-11"}])

    db = FakeSession()
    result = EvidenceRepository(db).list_acquisition_requests_page(
        workspace_id=7,
        investigation_id="iis-case:tenant-seven",
        page=2,
        page_size=10,
    )

    assert result["records"] == [{"acquisition_request_id": "iis-request-11"}]
    assert result["pagination"] == {
        "page": 2,
        "page_size": 10,
        "total_records": 26,
        "total_pages": 3,
        "has_previous": True,
        "has_next": True,
    }
    page_sql, page_params = db.calls[1]
    assert "workspace_id=:workspace_id AND investigation_id=:investigation_id" in page_sql
    assert "ORDER BY created_at DESC, acquisition_request_id DESC" in page_sql
    assert page_params["workspace_id"] == 7
    assert page_params["investigation_id"] == "iis-case:tenant-seven"
    assert page_params["page_size"] == 10
    assert page_params["offset"] == 10
