from pathlib import Path
import ast


def _method_source(path: Path, class_name: str, method_name: str) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == method_name)
    return ast.get_source_segment(source, method) or ""


def test_replay_selector_projection_is_bounded_and_case_scoped():
    root = Path(__file__).resolve().parents[1]
    repository = root / "app/services/investigation_center_v2/repositories/temporal_repository.py"
    method = _method_source(repository, "TemporalRepository", "list_replays")
    assert "FROM ttl_iis_historical_replays_v2" in method
    assert "WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id" in method
    assert "LIMIT :limit" in method
    assert "max(1, min(limit, 500))" in method
    assert "replay_payload_json" not in method


def test_existing_timeline_projection_includes_historical_replay_metadata():
    root = Path(__file__).resolve().parents[1]
    service = root / "app/services/investigation_center_v2/services/temporal_reconstruction.py"
    method = _method_source(service, "TemporalReconstructionService", "get_timeline")
    assert "self.repo.list_replays" in method
    assert '"historical_replays": historical_replays' in method
