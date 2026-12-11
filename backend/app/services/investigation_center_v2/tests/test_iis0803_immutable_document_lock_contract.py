"""Regression contract for append-only IIS report-document reads."""

import ast
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[5]
REPOSITORY_PATH = (
    PROJECT_ROOT
    / "backend"
    / "app"
    / "services"
    / "investigation_center_v2"
    / "repositories"
    / "report_assembly_repository.py"
)
ASSEMBLY_PATH = (
    PROJECT_ROOT
    / "backend"
    / "app"
    / "services"
    / "investigation_center_v2"
    / "services"
    / "report_assembly.py"
)


def _method(source: str, class_name: str, method_name: str) -> ast.FunctionDef:
    module = ast.parse(source)
    klass = next(
        node for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == class_name
    )
    return next(
        node for node in klass.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == method_name
    )


def test_immutable_document_repository_reader_does_not_expose_row_lock():
    source = REPOSITORY_PATH.read_text(encoding="utf-8")
    method = _method(source, "ReportAssemblyRepository", "get_document")

    argument_names = [arg.arg for arg in method.args.args + method.args.kwonlyargs]
    assert "for_update" not in argument_names
    assert not any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and "FOR UPDATE" in node.value.upper()
        for node in ast.walk(method)
    )


def test_pdf_rendering_reads_immutable_document_without_update_lock():
    source = ASSEMBLY_PATH.read_text(encoding="utf-8")
    method = _method(source, "ReportAssemblyService", "render_pdf")

    document_reads = [
        node for node in ast.walk(method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get_document"
    ]
    assert document_reads, "render_pdf must continue loading the assembled document"
    assert all(
        not any(keyword.arg == "for_update" for keyword in call.keywords)
        for call in document_reads
    )


def test_governed_report_version_lock_is_preserved():
    source = ASSEMBLY_PATH.read_text(encoding="utf-8")
    method = _method(source, "ReportAssemblyService", "_load_version")

    version_reads = [
        node for node in ast.walk(method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get_version"
    ]
    assert version_reads
    assert any(
        any(keyword.arg == "for_update" and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is True for keyword in call.keywords)
        for call in version_reads
    ), "the report-version lifecycle lock must remain in place"
