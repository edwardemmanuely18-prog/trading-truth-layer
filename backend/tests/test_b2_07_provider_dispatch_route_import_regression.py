from __future__ import annotations

import ast
from pathlib import Path


def test_iec_general_acquisition_reconciliation_model_imports_all_pydantic_symbols():
    backend_root = Path(__file__).resolve().parents[1]
    route_path = backend_root / "app/api/routes/iec_general_acquisition.py"
    source = route_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(route_path))

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "pydantic":
            imported.update(alias.asname or alias.name for alias in node.names)

    assert {"BaseModel", "ConfigDict", "Field"}.issubset(imported)

    model = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "ProviderDispatchReconciliationRequest"
    )
    assert any(
        (isinstance(base, ast.Name) and base.id == "BaseModel")
        for base in model.bases
    )

    names_used = {
        node.id for node in ast.walk(model) if isinstance(node, ast.Name)
    }
    assert {"ConfigDict", "Field"}.issubset(names_used)
