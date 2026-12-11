from __future__ import annotations

import ast
from pathlib import Path


def _repo_root() -> Path:
    current = Path(__file__).resolve()
    return next(parent for parent in current.parents if (parent / "frontend").is_dir())


def test_conclusion_register_keeps_one_current_row_and_projects_all_immutable_versions():
    root = _repo_root()
    repository_path = (
        root / "backend" / "app" / "services" / "investigation_center_v2"
        / "repositories" / "finding_repository.py"
    )
    source = repository_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    repository_class = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "FindingRepository"
    )
    method = next(
        node for node in repository_class.body
        if isinstance(node, ast.FunctionDef) and node.name == "list_conclusions"
    )
    body = ast.get_source_segment(source, method) or ""

    # The register remains one row per permanent conclusion anchor/current version.
    assert "FROM ttl_iis_conclusions_v2 a" in body
    assert "MAX(v2.conclusion_version)" in body

    # Each current row receives the complete, ordered version timeline.
    assert 'item["version_history"] = history' in body
    assert "jsonb_build_object" in body
    assert "ORDER BY v.conclusion_id, v.conclusion_version" in body
    assert "supersedes_version" in body
    assert "payload_hash" in body
    assert "review_decisions" in body
    assert "approval_decisions" in body
    assert "v.workflow_status" in body
    assert "ma.assessment AS materiality" in body
    assert "version_item[\"is_current\"]" in body


def test_conclusion_register_ui_shows_current_version_and_expandable_version_history():
    root = _repo_root()
    component_path = (
        root / "frontend" / "src" / "components" / "institutional-investigation-v2"
        / "operations" / "IISOperationalWorkbench.tsx"
    )
    source = component_path.read_text(encoding="utf-8")

    assert "function ConclusionVersionHistory" in source
    assert "Immutable version history" in source
    assert "Current · v{currentVersion}" in source
    assert "Array.isArray(source.version_history)" in source
    assert "<ConclusionVersionHistory versions={source.version_history}" in source
    assert "Current version" in source
    assert "Supersedes" in source
    assert "Show immutable payload hash" in source
