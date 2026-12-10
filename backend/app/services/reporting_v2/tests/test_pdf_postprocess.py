from io import BytesIO

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ContentStream
from pypdf.generic import DictionaryObject, NameObject, TextStringObject
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.services.reporting_v2.renderers.pdf_postprocess import add_contents_page_references, add_page_frames, add_pdf_metadata


def _pdf_with_contents_link():
    buffer = BytesIO()
    page = canvas.Canvas(buffer, pagesize=A4)
    page.drawString(55, 810, "Contents")
    page.drawString(55, 780, "Executive Summary")
    page.linkRect("Executive Summary", "exec_summary", (52, 768, 540, 792), relative=0, thickness=0)
    page.showPage()
    page.bookmarkPage("exec_summary")
    page.drawString(55, 810, "Executive Summary")
    page.showPage()
    page.save()
    return buffer.getvalue()


def _pdf_with_named_contents_link(
    *,
    action_destination: bool = False,
    destination_name: str = "exec_summary",
    pdf_name_object: bool = False,
):
    reader = PdfReader(BytesIO(_pdf_with_contents_link()), strict=True)
    writer = PdfWriter()
    writer.clone_document_from_reader(reader)

    annotation = writer.pages[0]["/Annots"][0].get_object()
    if "/Dest" in annotation:
        del annotation[NameObject("/Dest")]

    named_value = NameObject("/" + destination_name) if pdf_name_object else TextStringObject(destination_name)
    if action_destination:
        annotation[NameObject("/A")] = DictionaryObject(
            {
                NameObject("/S"): NameObject("/GoTo"),
                NameObject("/D"): named_value,
            }
        )
    else:
        annotation[NameObject("/Dest")] = named_value

    if destination_name == "exec_summary":
        writer.add_named_destination("exec_summary", 1)

    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_contents_links_receive_actual_destination_page_number():
    original = _pdf_with_contents_link()
    processed = add_contents_page_references(original, contents_start_page=0)
    assert processed.startswith(b"%PDF-")
    reader = PdfReader(BytesIO(processed), strict=True)
    assert len(reader.pages) == 2
    assert "p. 2" in (reader.pages[0].extract_text() or "")
    assert reader.pages[0].get("/Annots")


def test_named_dest_string_in_dest_is_resolved_to_actual_page_number():
    original = _pdf_with_named_contents_link()
    processed = add_contents_page_references(original, contents_start_page=0)
    reader = PdfReader(BytesIO(processed), strict=True)
    assert "p. 2" in (reader.pages[0].extract_text() or "")


def test_named_dest_pdf_name_object_is_resolved_to_actual_page_number():
    original = _pdf_with_named_contents_link(pdf_name_object=True)
    processed = add_contents_page_references(original, contents_start_page=0)
    reader = PdfReader(BytesIO(processed), strict=True)
    assert "p. 2" in (reader.pages[0].extract_text() or "")


def test_named_dest_string_in_goto_action_is_resolved_to_actual_page_number():
    original = _pdf_with_named_contents_link(action_destination=True)
    processed = add_contents_page_references(original, contents_start_page=0)
    reader = PdfReader(BytesIO(processed), strict=True)
    assert "p. 2" in (reader.pages[0].extract_text() or "")


def test_named_dest_pdf_name_in_goto_action_is_resolved_to_actual_page_number():
    original = _pdf_with_named_contents_link(action_destination=True, pdf_name_object=True)
    processed = add_contents_page_references(original, contents_start_page=0)
    reader = PdfReader(BytesIO(processed), strict=True)
    assert "p. 2" in (reader.pages[0].extract_text() or "")


def test_unknown_named_destination_is_ignored_without_crashing():
    original = _pdf_with_named_contents_link(destination_name="missing_section")
    processed = add_contents_page_references(original, contents_start_page=0)
    assert processed == original


def test_pdf_metadata_is_written_to_document_information():
    original = _pdf_with_contents_link()
    processed = add_pdf_metadata(
        original,
        title="Governance Control Assessment",
        author="Trading Truth Layer",
        subject="Institutional investigation report",
        keywords="TTL, IIS, CONFIDENTIAL",
    )
    reader = PdfReader(BytesIO(processed), strict=True)
    metadata = reader.metadata
    assert metadata.title == "Governance Control Assessment"
    assert metadata.author == "Trading Truth Layer"
    assert metadata.subject == "Institutional investigation report"
    assert "CONFIDENTIAL" in metadata.get("/Keywords", "")


def test_page_frames_are_applied_to_every_page_without_changing_page_geometry_or_links():
    original = _pdf_with_contents_link()
    original_reader = PdfReader(BytesIO(original), strict=True)
    processed = add_page_frames(original)
    reader = PdfReader(BytesIO(processed), strict=True)

    assert len(reader.pages) == len(original_reader.pages) == 2
    assert reader.pages[0].mediabox == original_reader.pages[0].mediabox
    assert reader.pages[1].mediabox == original_reader.pages[1].mediabox
    assert reader.pages[0].get("/Annots")
    for original_page, framed_page in zip(original_reader.pages, reader.pages):
        original_content = original_page.get_contents().get_data()
        framed_content = framed_page.get_contents().get_data()
        assert len(framed_content) > len(original_content)
        assert b" RG" in framed_content or b" rg" in framed_content or b" w" in framed_content

        # The frame keeps its original 20 pt left/right inset while receiving
        # only 2 pt additional clearance at the top and bottom (22 pt total).
        stream = ContentStream(framed_page.get_contents(), reader)
        path_coordinates = []
        for operands, operator in stream.operations:
            if operator in (b"m", b"l", b"c"):
                path_coordinates.extend(float(value) for value in operands)
        assert path_coordinates
        x_coordinates = path_coordinates[0::2]
        y_coordinates = path_coordinates[1::2]
        width = float(framed_page.mediabox.width)
        height = float(framed_page.mediabox.height)
        assert min(x_coordinates) == 20.0
        assert max(x_coordinates) == width - 20.0
        assert min(y_coordinates) == 22.0
        assert max(y_coordinates) == height - 22.0


def test_page_frames_reject_invalid_geometry():
    import pytest

    with pytest.raises(ValueError, match="geometry values are invalid"):
        add_page_frames(_pdf_with_contents_link(), inset_points=-1)

    with pytest.raises(ValueError, match="geometry values are invalid"):
        add_page_frames(_pdf_with_contents_link(), vertical_clearance_points=-0.1)
