from __future__ import annotations

import io
import zipfile

import pytest
from openpyxl import Workbook

from app.services.artifact_integrity_v2.content_adapters import ContentAdapterError, DocxAdapter, XlsxAdapter


def _docx():
    document_xml = b'''<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>Approved scope</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Control</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Passed</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      </w:body>
    </w:document>'''
    content_types = b'''<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>'''
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("word/document.xml", document_xml)
        archive.writestr("word/media/image1.bin", b"asset")
    return output.getvalue()


def _xlsx():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Claims"
    sheet["A1"] = "Claim ID"
    sheet["B1"] = "Status"
    sheet["A2"] = "CLM-001"
    sheet["B2"] = "VERIFIED"
    sheet["C2"] = "=COUNTA(A2:A2)"
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def test_docx_adapter_extracts_paragraphs_tables_and_package_assets():
    result = DocxAdapter().inspect(
        _docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "scope.docx"
    )
    assert result.format_family == "DOCX"
    assert b"Approved scope" in result.canonical_snapshot_bytes
    assert b"Passed" in result.canonical_snapshot_bytes
    assert any(c.component_path == "package/word/media/image1.bin" for c in result.components)


def test_docx_adapter_rejects_missing_main_document():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")
    with pytest.raises(ContentAdapterError, match="word/document.xml"):
        DocxAdapter().inspect(output.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "empty.docx")


def test_xlsx_adapter_preserves_sheet_cells_formulas_and_xml_assets():
    result = XlsxAdapter().inspect(
        _xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "claims.xlsx"
    )
    assert result.format_family == "XLSX"
    assert b"CLM-001" in result.canonical_snapshot_bytes
    assert b"=COUNTA(A2:A2)" in result.canonical_snapshot_bytes
    assert any(c.component_type == "XLSX_WORKSHEET" for c in result.components)
    assert any(c.component_path.startswith("package/xl/worksheets/") for c in result.components)


def test_xlsx_adapter_rejects_zip_without_workbook_part():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("not-workbook.xml", b"<data/>")
    with pytest.raises(ContentAdapterError, match="xl/workbook.xml"):
        XlsxAdapter().inspect(output.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "fake.xlsx")


def test_docx_adapter_rejects_dtd_and_entity_declarations():
    malicious_xml = b'<!DOCTYPE w:document [<!ENTITY x "expanded">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:body></w:document>'
    content_types = b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("word/document.xml", malicious_xml)
    from app.services.artifact_integrity_v2.content_adapters import ContentSecurityError
    with pytest.raises(ContentSecurityError, match="DTD or entity"):
        DocxAdapter().inspect(output.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "evil.docx")
