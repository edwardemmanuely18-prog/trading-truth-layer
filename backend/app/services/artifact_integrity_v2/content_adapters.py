"""Deterministic content adapters for TTL V2 artifact preservation.

Adapters extract bounded canonical text/structure and component fingerprints.
They never modify input bytes and never execute embedded content, formulas,
macros, scripts, links, or archive members.
"""
from __future__ import annotations

import csv
import io
import json
import re
import stat
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, fields
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Any, Iterable, Mapping, Sequence

from .canonical import canonical_json_bytes, sha256_hex
from .contracts import ComponentFingerprint


class ContentAdapterError(ValueError):
    """Input cannot be safely or deterministically inspected by an adapter."""


class UnsupportedContentType(ContentAdapterError):
    """No registered adapter supports the supplied media type and extension."""


class ContentSecurityError(ContentAdapterError):
    """The input violates archive, document, size, or parser safety limits."""


@dataclass(frozen=True, slots=True)
class AdapterLimits:
    max_input_bytes: int = 512 * 1024 * 1024
    max_components: int = 50_000
    max_text_characters: int = 20_000_000
    max_archive_members: int = 10_000
    max_archive_member_bytes: int = 128 * 1024 * 1024
    max_archive_total_uncompressed_bytes: int = 512 * 1024 * 1024
    max_compression_ratio: int = 1_000
    max_json_depth: int = 96
    max_json_nodes: int = 50_000
    max_spreadsheet_cells: int = 250_000

    def __post_init__(self) -> None:
        for item in fields(self):
            name, value = item.name, getattr(self, item.name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class ContentInspection:
    adapter_id: str
    adapter_version: str
    format_family: str
    source_media_type: str
    canonical_snapshot_bytes: bytes
    components: tuple[ComponentFingerprint, ...]
    coverage_complete: bool
    coverage_warnings: tuple[str, ...] = ()
    extracted_text_characters: int = 0
    page_count: int | None = None
    archive_member_count: int | None = None
    semantic_comparison: str = "STRUCTURAL_AND_EXACT_BYTE"

    @property
    def canonical_snapshot_sha256(self) -> str:
        return sha256_hex(self.canonical_snapshot_bytes)

    @property
    def canonical_snapshot_byte_length(self) -> int:
        return len(self.canonical_snapshot_bytes)


def _media_type(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9!#$&^_.+-]+/[a-z0-9!#$&^_.+-]+", normalized):
        raise ContentAdapterError("media_type must be a valid type/subtype")
    return normalized


def _text(value: Any, *, maximum: int = 2_000_000) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        try:
            result = value.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise ContentAdapterError("text content is not valid UTF-8") from exc
    else:
        result = str(value)
    if len(result) > maximum:
        raise ContentSecurityError("extracted text exceeds configured character limit")
    try:
        result.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ContentAdapterError("text contains invalid Unicode scalar values") from exc
    return result


def _safe_json_value(value: Any) -> Any:
    """Normalize parser values to the established TTL-CJSON-1 value domain."""
    if value is None or isinstance(value, (str, bool, int, Decimal)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ContentAdapterError("non-finite numeric values are not supported")
        return Decimal(str(value))
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _safe_json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_safe_json_value(item) for item in value]
    raise ContentAdapterError(f"unsupported canonical value type: {type(value).__name__}")


def _parse_xml_secure(content: bytes, label: str) -> ET.Element:
    if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
        raise ContentSecurityError(f"{label} contains a forbidden DTD or entity declaration")
    try:
        return ET.fromstring(content)
    except ET.ParseError as exc:
        raise ContentAdapterError(f"{label} XML is malformed") from exc


def _bounded_component_path(value: str) -> str:
    value = str(value)
    if len(value) <= 1000:
        return value
    return "/_path_sha256/" + sha256(value.encode("utf-8")).hexdigest()


def _component(
    *, ordinal: int, component_type: str, path: str, raw_content: bytes,
    canonical_value: Any, media_type: str | None = None, metadata: Mapping[str, Any] | None = None,
) -> ComponentFingerprint:
    canonical_bytes = canonical_json_bytes(_safe_json_value(canonical_value))
    return ComponentFingerprint(
        component_id=f"cmp-{ordinal:07d}",
        component_type=component_type,
        component_path=path,
        ordinal=ordinal,
        byte_length=len(raw_content),
        content_sha256=sha256_hex(raw_content),
        canonical_sha256=sha256_hex(canonical_bytes),
        media_type=media_type,
        metadata=dict(metadata or {}),
    )


def _snapshot(
    *, adapter_id: str, format_family: str, source_media_type: str,
    content: Mapping[str, Any], components: Sequence[ComponentFingerprint],
    schema_id: str = "ttl.artifact-integrity.content-snapshot",
) -> bytes:
    component_rows = [
        {
            "component_id": c.component_id,
            "component_type": c.component_type,
            "component_path": c.component_path,
            "ordinal": c.ordinal,
            "byte_length": c.byte_length,
            "content_sha256": c.content_sha256,
            "canonical_sha256": c.canonical_sha256,
            "media_type": c.media_type,
            "metadata": dict(c.metadata),
        }
        for c in components
    ]
    value = {
        "schema_id": schema_id,
        "schema_version": 1,
        "canonicalization_id": "TTL-CJSON-1",
        "adapter_id": adapter_id,
        "format_family": format_family,
        "source_media_type": source_media_type,
        "content": _safe_json_value(content),
        "components": component_rows,
    }
    encoded = canonical_json_bytes(value)
    if len(encoded) > 512 * 1024 * 1024:
        raise ContentSecurityError("canonical content snapshot exceeds configured byte limit")
    return encoded


def _base_inspection(
    *, adapter_id: str, format_family: str, media_type: str,
    content: Mapping[str, Any], components: Sequence[ComponentFingerprint],
    text_characters: int = 0, page_count: int | None = None,
    archive_member_count: int | None = None, warnings: Sequence[str] = (),
    coverage_complete: bool = True, semantic_comparison: str = "STRUCTURAL_AND_EXACT_BYTE",
) -> ContentInspection:
    return ContentInspection(
        adapter_id=adapter_id,
        adapter_version="1.0.0",
        format_family=format_family,
        source_media_type=media_type,
        canonical_snapshot_bytes=_snapshot(
            adapter_id=adapter_id, format_family=format_family,
            source_media_type=media_type, content=content, components=components,
        ),
        components=tuple(components),
        coverage_complete=coverage_complete,
        coverage_warnings=tuple(warnings),
        extracted_text_characters=text_characters,
        page_count=page_count,
        archive_member_count=archive_member_count,
        semantic_comparison=semantic_comparison,
    )


def _check_input(content: bytes, limits: AdapterLimits) -> None:
    if not isinstance(content, bytes) or not content:
        raise ContentAdapterError("artifact content must be non-empty bytes")
    if len(content) > limits.max_input_bytes:
        raise ContentSecurityError("artifact exceeds configured input byte limit")


class PdfAdapter:
    adapter_id = "TTL_PDF_ADAPTER"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        if not content.startswith(b"%PDF-"):
            raise ContentAdapterError("PDF media type does not match the PDF file signature")
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ContentAdapterError("pypdf==5.9.0 is required for PDF inspection") from exc
        try:
            reader = PdfReader(io.BytesIO(content), strict=True)
            if reader.is_encrypted:
                raise ContentSecurityError("encrypted PDFs are not accepted by the PDF adapter")
            pages = reader.pages
            if len(pages) > self.limits.max_components:
                raise ContentSecurityError("PDF page count exceeds configured component limit")
        except ContentAdapterError:
            raise
        except Exception as exc:
            raise ContentAdapterError("PDF parser rejected the artifact") from exc

        warnings: list[str] = []
        components: list[ComponentFingerprint] = []
        page_snapshots: list[dict[str, Any]] = []
        text_total = 0
        ordinal = 0
        metadata = {}
        if reader.metadata:
            for key in ("/Title", "/Author", "/Subject", "/Creator", "/Producer", "/CreationDate", "/ModDate", "/Keywords"):
                value = reader.metadata.get(key)
                if value is not None:
                    metadata[key.lstrip("/").lower()] = _text(value, maximum=20_000)

        for page_index, page in enumerate(pages, start=1):
            try:
                page_text = _text(page.extract_text() or "", maximum=self.limits.max_text_characters)
            except ContentSecurityError:
                raise
            except Exception as exc:
                warnings.append(f"page_{page_index}_text_extraction_failed")
                page_text = ""
            text_total += len(page_text)
            if text_total > self.limits.max_text_characters:
                raise ContentSecurityError("PDF extracted text exceeds configured character limit")

            content_stream = b""
            try:
                contents = page.get_contents()
                if contents is not None:
                    content_stream = contents.get_data()
            except Exception:
                warnings.append(f"page_{page_index}_content_stream_unavailable")
            rotation = int(page.get("/Rotate", 0) or 0)
            box = page.mediabox
            geometry = {
                "left": str(box.left), "bottom": str(box.bottom),
                "right": str(box.right), "top": str(box.top),
                "rotation": rotation,
            }
            annotations: list[dict[str, str]] = []
            try:
                for annotation_ref in page.get("/Annots", []) or []:
                    annotation = annotation_ref.get_object()
                    row = {"subtype": str(annotation.get("/Subtype", ""))}
                    action = annotation.get("/A")
                    if action:
                        action_obj = action.get_object() if hasattr(action, "get_object") else action
                        row["action_type"] = str(action_obj.get("/S", ""))
                        if action_obj.get("/URI") is not None:
                            row["uri"] = _text(action_obj.get("/URI"), maximum=8_000)
                    annotations.append(row)
            except Exception:
                warnings.append(f"page_{page_index}_annotations_partially_unavailable")

            page_canonical = {
                "page_number": page_index,
                "text": page_text,
                "geometry": geometry,
                "annotations": annotations,
            }
            components.append(_component(
                ordinal=ordinal, component_type="PDF_PAGE", path=f"pages/{page_index}",
                raw_content=content_stream, canonical_value=page_canonical,
                media_type="application/pdf",
                metadata={"page_number": page_index, "text_characters": len(page_text), "rotation": rotation},
            ))
            ordinal += 1

            image_rows: list[dict[str, Any]] = []
            try:
                images = list(getattr(page, "images", []) or [])
                for image_index, image in enumerate(images, start=1):
                    image_data = image.data
                    if len(image_data) > self.limits.max_archive_member_bytes:
                        raise ContentSecurityError("PDF embedded image exceeds configured component byte limit")
                    image_name = str(getattr(image, "name", f"image-{image_index}"))
                    image_row = {
                        "image_index": image_index,
                        "name": image_name,
                        "byte_length": len(image_data),
                        "sha256": sha256_hex(image_data),
                    }
                    image_rows.append(image_row)
                    components.append(_component(
                        ordinal=ordinal, component_type="PDF_IMAGE", path=f"pages/{page_index}/images/{image_index}",
                        raw_content=image_data, canonical_value=image_row,
                        media_type=None, metadata={"page_number": page_index, "image_index": image_index},
                    ))
                    ordinal += 1
            except ContentSecurityError:
                raise
            except Exception:
                warnings.append(f"page_{page_index}_image_extraction_incomplete")

            page_snapshots.append({
                "page_number": page_index,
                "text": page_text,
                "geometry": geometry,
                "annotations": annotations,
                "images": image_rows,
                "content_stream_sha256": sha256_hex(content_stream),
            })
            if len(components) > self.limits.max_components:
                raise ContentSecurityError("PDF component count exceeds configured limit")

        try:
            attachments = getattr(reader, "attachments", {}) or {}
            for attachment_name, attachment_values in attachments.items():
                values = attachment_values if isinstance(attachment_values, list) else [attachment_values]
                for attachment_index, attachment in enumerate(values, start=1):
                    attachment_bytes = bytes(attachment)
                    if len(attachment_bytes) > self.limits.max_archive_member_bytes:
                        raise ContentSecurityError("PDF embedded attachment exceeds configured component byte limit")
                    row = {"name": _text(attachment_name, maximum=500), "index": attachment_index,
                           "byte_length": len(attachment_bytes), "sha256": sha256_hex(attachment_bytes)}
                    components.append(_component(
                        ordinal=ordinal, component_type="PDF_ATTACHMENT",
                        path=f"attachments/{attachment_name}/{attachment_index}",
                        raw_content=attachment_bytes, canonical_value=row,
                        metadata={"attachment_index": attachment_index},
                    ))
                    ordinal += 1
        except ContentSecurityError:
            raise
        except Exception:
            warnings.append("embedded_attachment_extraction_incomplete")

        if len(components) > self.limits.max_components:
            raise ContentSecurityError("PDF component count exceeds configured limit")

        try:
            fields = reader.get_fields() or {}
            field_rows = []
            for name, field in sorted(fields.items(), key=lambda item: str(item[0])):
                field_rows.append({"name": _text(name, maximum=500), "value": _text(field.get("/V"), maximum=10_000),
                                   "field_type": str(field.get("/FT", ""))})
        except Exception:
            field_rows = []
            warnings.append("form_field_extraction_incomplete")

        return _base_inspection(
            adapter_id=self.adapter_id, format_family="PDF", media_type=media_type,
            content={"file_name": file_name, "metadata": metadata, "pages": page_snapshots, "form_fields": field_rows},
            components=components, text_characters=text_total, page_count=len(pages),
            warnings=warnings, coverage_complete=not warnings,
        )


@dataclass(frozen=True, slots=True)
class _ArchiveEntry:
    name: str
    data: bytes
    is_directory: bool
    compression: int
    compressed_size: int
    crc32: int
    modified: tuple[int, int, int, int, int, int]
    external_attr: int


def _safe_archive_name(name: str) -> str:
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise ContentSecurityError("archive contains an invalid member path")
    if len(name) > 1000:
        raise ContentSecurityError("archive member path exceeds configured length limit")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise ContentSecurityError("archive contains an absolute member path")
    path = PurePosixPath(name)
    if any(part in {"", ".", ".."} for part in name.split("/")):
        raise ContentSecurityError("archive contains a traversal or empty path segment")
    if path.is_absolute():
        raise ContentSecurityError("archive contains an absolute member path")
    return name


def _read_archive(content: bytes, limits: AdapterLimits) -> list[_ArchiveEntry]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content), "r")
    except Exception as exc:
        raise ContentAdapterError("ZIP parser rejected the artifact") from exc
    entries: list[_ArchiveEntry] = []
    names: set[str] = set()
    total = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > min(limits.max_archive_members, limits.max_components):
            raise ContentSecurityError("ZIP member count exceeds configured component limit")
        for info in infos:
            name = _safe_archive_name(info.filename.rstrip("/") if info.is_dir() else info.filename)
            if name in names:
                raise ContentSecurityError("ZIP archive contains duplicate member paths")
            names.add(name)
            if info.flag_bits & 0x1:
                raise ContentSecurityError("encrypted ZIP members are not accepted")
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ContentSecurityError("symbolic-link ZIP members are not accepted")
            if info.file_size > limits.max_archive_member_bytes:
                raise ContentSecurityError("ZIP member exceeds configured uncompressed byte limit")
            total += info.file_size
            if total > limits.max_archive_total_uncompressed_bytes:
                raise ContentSecurityError("ZIP total uncompressed size exceeds configured limit")
            if not info.is_dir() and info.file_size > 0:
                ratio = info.file_size / max(info.compress_size, 1)
                if ratio > limits.max_compression_ratio:
                    raise ContentSecurityError("ZIP member compression ratio exceeds configured limit")
            try:
                data = b"" if info.is_dir() else archive.read(info)
            except Exception as exc:
                raise ContentAdapterError("ZIP member failed CRC or decompression validation") from exc
            entries.append(_ArchiveEntry(
                name=name, data=data, is_directory=info.is_dir(), compression=int(info.compress_type),
                compressed_size=int(info.compress_size), crc32=int(info.CRC),
                modified=tuple(info.date_time), external_attr=int(info.external_attr),
            ))
    return entries


class ZipAdapter:
    adapter_id = "TTL_ZIP_ADAPTER"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        if len(content) < 4 or content[:2] != b"PK":
            raise ContentAdapterError("ZIP media type does not match the ZIP file signature")
        entries = _read_archive(content, self.limits)
        components: list[ComponentFingerprint] = []
        member_rows: list[dict[str, Any]] = []
        for ordinal, entry in enumerate(entries):
            row = {
                "name": entry.name, "is_directory": entry.is_directory,
                "byte_length": len(entry.data), "sha256": sha256_hex(entry.data),
                "compression": entry.compression, "compressed_size": entry.compressed_size,
                "crc32": entry.crc32, "modified": [int(x) for x in entry.modified],
                "external_attr": entry.external_attr,
            }
            member_rows.append(row)
            components.append(_component(
                ordinal=ordinal, component_type="ZIP_DIRECTORY" if entry.is_directory else "ZIP_MEMBER",
                path=entry.name, raw_content=entry.data, canonical_value=row,
                metadata={"compressed_size": entry.compressed_size, "crc32": entry.crc32},
            ))
        return _base_inspection(
            adapter_id=self.adapter_id, format_family="ZIP", media_type=media_type,
            content={"file_name": file_name, "member_count": len(entries), "members": member_rows},
            components=components, archive_member_count=len(entries),
        )


class JsonAdapter:
    adapter_id = "TTL_JSON_ADAPTER"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        try:
            decoded = content.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as exc:
            raise ContentAdapterError("JSON must be UTF-8 encoded") from exc
        pairs_seen = 0

        def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            nonlocal pairs_seen
            result: dict[str, Any] = {}
            for key, value in pairs:
                pairs_seen += 1
                if key in result:
                    raise ContentAdapterError("JSON contains duplicate object keys")
                result[key] = value
            return result

        def reject_constant(value: str) -> Any:
            raise ContentAdapterError(f"non-standard JSON numeric constant is not accepted: {value}")

        try:
            root = json.loads(decoded, parse_float=Decimal, parse_int=int,
                              object_pairs_hook=object_pairs, parse_constant=reject_constant)
        except ContentAdapterError:
            raise
        except (json.JSONDecodeError, InvalidOperation, ValueError, RecursionError) as exc:
            raise ContentAdapterError("JSON parser rejected the artifact") from exc
        if pairs_seen > self.limits.max_json_nodes:
            raise ContentSecurityError("JSON object member count exceeds configured node limit")
        components: list[ComponentFingerprint] = []
        nodes = 0

        def visit(value: Any, path: str, depth: int) -> Any:
            nonlocal nodes
            nodes += 1
            if nodes > min(self.limits.max_json_nodes, self.limits.max_components):
                raise ContentSecurityError("JSON node count exceeds configured limit")
            if depth > self.limits.max_json_depth:
                raise ContentSecurityError("JSON nesting depth exceeds configured limit")
            normalized = _safe_json_value(value)
            if isinstance(value, dict):
                # JSON object keys may be arbitrary Unicode strings. Represent
                # entries as an array of {key,value} records so TTL-CJSON-1's
                # strict internal object-key grammar does not discard source keys.
                entries = []
                for key, item in sorted(value.items(), key=lambda pair: pair[0]):
                    child_path = _bounded_component_path(f"{path}/{key}")
                    entries.append({"key": key, "value": visit(item, child_path, depth + 1)})
                kind = "JSON_OBJECT"
                semantic_value = {"node_type": "OBJECT", "entries": entries}
            elif isinstance(value, list):
                children = [visit(item, f"{path}/{index}", depth + 1) for index, item in enumerate(value)]
                kind = "JSON_ARRAY"
                semantic_value = {"node_type": "ARRAY", "items": children}
            else:
                kind = "JSON_SCALAR"
                semantic_value = {"node_type": "SCALAR", "value": normalized}
            component_bytes = canonical_json_bytes(semantic_value)
            components.append(_component(
                ordinal=len(components), component_type=kind, path=_bounded_component_path(path or "/"),
                raw_content=component_bytes, canonical_value=semantic_value,
                metadata={"depth": depth},
            ))
            return semantic_value

        normalized_root = visit(root, "", 0)
        return _base_inspection(
            adapter_id=self.adapter_id, format_family="JSON", media_type=media_type,
            content={"file_name": file_name, "value": normalized_root}, components=components,
        )


class CsvAdapter:
    adapter_id = "TTL_CSV_ADAPTER"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        try:
            decoded = content.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as exc:
            raise ContentAdapterError("CSV must be UTF-8 encoded") from exc
        components: list[ComponentFingerprint] = []
        rows: list[list[str]] = []
        text_count = 0
        try:
            reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
            for row_number, row in enumerate(reader, start=1):
                if row_number > self.limits.max_components:
                    raise ContentSecurityError("CSV row count exceeds configured component limit")
                text_count += sum(len(cell) for cell in row)
                if text_count > self.limits.max_text_characters:
                    raise ContentSecurityError("CSV extracted text exceeds configured limit")
                canonical_row = list(row)
                row_bytes = canonical_json_bytes(canonical_row)
                components.append(_component(
                    ordinal=row_number - 1, component_type="CSV_ROW", path=f"rows/{row_number}",
                    raw_content=row_bytes, canonical_value=canonical_row,
                    metadata={"row_number": row_number, "column_count": len(row)},
                ))
                rows.append(canonical_row)
        except ContentAdapterError:
            raise
        except csv.Error as exc:
            raise ContentAdapterError("CSV parser rejected the artifact") from exc
        return _base_inspection(
            adapter_id=self.adapter_id, format_family="CSV", media_type=media_type,
            content={"file_name": file_name, "row_count": len(rows), "rows": rows},
            components=components, text_characters=text_count,
        )


class XmlAdapter:
    """Structured XML adapter with explicit DTD/entity rejection."""
    adapter_id = "TTL_XML_ADAPTER"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        root = _parse_xml_secure(content, "XML document")
        components: list[ComponentFingerprint] = []
        text_total = 0
        nodes = 0

        def encode_element(element: ET.Element, path: str, depth: int) -> dict[str, Any]:
            nonlocal nodes, text_total
            nodes += 1
            if nodes > self.limits.max_components:
                raise ContentSecurityError("XML element count exceeds configured component limit")
            if depth > self.limits.max_json_depth:
                raise ContentSecurityError("XML nesting depth exceeds configured limit")
            text_value = element.text or ""
            tail_value = element.tail or ""
            text_total += len(text_value) + len(tail_value)
            if text_total > self.limits.max_text_characters:
                raise ContentSecurityError("XML extracted text exceeds configured character limit")
            attributes = [{"name": key, "value": value} for key, value in sorted(element.attrib.items())]
            children = [encode_element(child, f"{path}/{index}", depth + 1) for index, child in enumerate(list(element))]
            value = {
                "tag": element.tag,
                "attributes": attributes,
                "text": text_value,
                "children": children,
                "tail": tail_value,
            }
            raw = canonical_json_bytes(value)
            components.append(_component(
                ordinal=len(components), component_type="XML_ELEMENT",
                path=_bounded_component_path(path or "/"), raw_content=raw,
                canonical_value=value, metadata={"depth": depth},
            ))
            return value

        tree = encode_element(root, "", 0)
        return _base_inspection(
            adapter_id=self.adapter_id, format_family="XML", media_type=media_type,
            content={"file_name": file_name, "document": tree}, components=components,
            text_characters=text_total,
        )


class DocxAdapter:
    """OOXML Word adapter using stdlib XML parsing plus package-member hashes."""
    adapter_id = "TTL_DOCX_ADAPTER"
    _W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    @classmethod
    def _paragraph_text(cls, element: ET.Element) -> str:
        return "".join((node.text or "") for node in element.iter(cls._W_NS + "t"))

    @classmethod
    def _table_rows(cls, element: ET.Element) -> list[list[str]]:
        rows = []
        for row in element.findall(".//" + cls._W_NS + "tr"):
            cells = []
            for cell in row.findall("./" + cls._W_NS + "tc"):
                cells.append("".join(cls._paragraph_text(p) for p in cell.findall(".//" + cls._W_NS + "p")))
            rows.append(cells)
        return rows

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        entries = _read_archive(content, self.limits)
        entry_map = {entry.name: entry for entry in entries}
        main = entry_map.get("word/document.xml")
        if main is None:
            raise ContentAdapterError("DOCX package is missing word/document.xml")
        components: list[ComponentFingerprint] = []
        member_rows: list[dict[str, Any]] = []
        for entry in entries:
            member_row = {"name": entry.name, "byte_length": len(entry.data), "sha256": sha256_hex(entry.data),
                          "is_directory": entry.is_directory}
            member_rows.append(member_row)
            components.append(_component(
                ordinal=len(components), component_type="OOXML_MEMBER",
                path=f"package/{entry.name}", raw_content=entry.data,
                canonical_value=member_row,
            ))
        root = _parse_xml_secure(main.data, "DOCX main document")
        body = root.find(".//" + self._W_NS + "body")
        if body is None:
            raise ContentAdapterError("DOCX main document has no WordprocessingML body")
        blocks: list[dict[str, Any]] = []
        for child in list(body):
            local = child.tag.rsplit("}", 1)[-1]
            if local == "p":
                blocks.append({"type": "paragraph", "text": self._paragraph_text(child)})
            elif local == "tbl":
                blocks.append({"type": "table", "rows": self._table_rows(child)})
        supplemental_parts: list[dict[str, Any]] = []
        for entry in entries:
            if re.fullmatch(r"word/(header|footer|footnotes|endnotes|comments)\d*\.xml", entry.name):
                part = _parse_xml_secure(entry.data, f"DOCX part {entry.name}")
                supplemental_parts.append({
                    "part": entry.name,
                    "paragraphs": [self._paragraph_text(p) for p in part.findall(".//" + self._W_NS + "p")],
                    "tables": [self._table_rows(t) for t in part.findall(".//" + self._W_NS + "tbl")],
                    "instruction_text": [node.text or "" for tag in ("instrText", "delText", "delInstrText") for node in part.iter(self._W_NS + tag)],
                })
        text_count = 0
        for block in blocks:
            if block["type"] == "paragraph":
                text_count += len(block.get("text", ""))
            elif block["type"] == "table":
                text_count += sum(len(cell) for row in block["rows"] for cell in row)
        text_count += sum(len(p) for part in supplemental_parts for p in part["paragraphs"])
        text_count += sum(len(cell) for part in supplemental_parts for table in part["tables"] for row in table for cell in row)
        text_count += sum(len(text) for part in supplemental_parts for text in part["instruction_text"])
        if text_count > self.limits.max_text_characters:
            raise ContentSecurityError("DOCX extracted text exceeds configured character limit")
        if len(components) > self.limits.max_components:
            raise ContentSecurityError("DOCX component count exceeds configured limit")
        return _base_inspection(
            adapter_id=self.adapter_id, format_family="DOCX", media_type=media_type,
            content={"file_name": file_name, "blocks": blocks, "supplemental_parts": supplemental_parts,
                     "package_members": member_rows},
            components=components, text_characters=text_count, archive_member_count=len(entries),
        )


class XlsxAdapter:
    """XLSX adapter preserving worksheet values/formulas and all package member bytes."""
    adapter_id = "TTL_XLSX_ADAPTER"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        entries = _read_archive(content, self.limits)
        entry_map = {entry.name: entry for entry in entries}
        if "xl/workbook.xml" not in entry_map:
            raise ContentAdapterError("XLSX package is missing xl/workbook.xml")
        try:
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(content), read_only=False, data_only=False, keep_links=True)
        except ImportError as exc:
            raise ContentAdapterError("openpyxl==3.1.5 is required for XLSX inspection") from exc
        except Exception as exc:
            raise ContentAdapterError("XLSX parser rejected the artifact") from exc
        components: list[ComponentFingerprint] = []
        member_rows: list[dict[str, Any]] = []
        for entry in entries:
            member_row = {"name": entry.name, "byte_length": len(entry.data), "sha256": sha256_hex(entry.data),
                          "is_directory": entry.is_directory}
            member_rows.append(member_row)
            components.append(_component(
                ordinal=len(components), component_type="OOXML_MEMBER", path=f"package/{entry.name}",
                raw_content=entry.data, canonical_value=member_row,
            ))
        worksheets: list[dict[str, Any]] = []
        cell_count = 0
        text_count = 0
        try:
            for sheet in workbook.worksheets:
                declared_cells = int(sheet.max_row or 0) * int(sheet.max_column or 0)
                if declared_cells > self.limits.max_spreadsheet_cells * 10:
                    raise ContentSecurityError("XLSX declared worksheet dimensions exceed configured inspection limit")
                cells = []
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.value is None:
                            continue
                        cell_count += 1
                        if cell_count > self.limits.max_spreadsheet_cells:
                            raise ContentSecurityError("XLSX populated cell count exceeds configured limit")
                        value = cell.value
                        if isinstance(value, float):
                            normalized = Decimal(str(value))
                        elif isinstance(value, (datetime, date, time)):
                            normalized = value.isoformat()
                        elif isinstance(value, (str, int, bool)) or value is None:
                            normalized = value
                        else:
                            normalized = str(value)
                        if isinstance(normalized, str):
                            text_count += len(normalized)
                        cells.append({"coordinate": cell.coordinate, "data_type": cell.data_type, "value": normalized})
                if text_count > self.limits.max_text_characters:
                    raise ContentSecurityError("XLSX extracted text exceeds configured character limit")
                merged = sorted(str(item) for item in sheet.merged_cells.ranges)
                row_payload = {
                    "title": sheet.title, "state": sheet.sheet_state,
                    "max_row": int(sheet.max_row or 0), "max_column": int(sheet.max_column or 0),
                    "merged_ranges": merged, "cells": cells,
                }
                row_bytes = canonical_json_bytes(_safe_json_value(row_payload))
                components.append(_component(
                    ordinal=len(components), component_type="XLSX_WORKSHEET",
                    path=f"worksheets/{sheet.title}", raw_content=row_bytes,
                    canonical_value=row_payload,
                    metadata={"populated_cells": len(cells), "sheet_state": sheet.sheet_state},
                ))
                worksheets.append(row_payload)
        finally:
            workbook.close()
        if len(components) > self.limits.max_components:
            raise ContentSecurityError("XLSX component count exceeds configured limit")
        return _base_inspection(
            adapter_id=self.adapter_id, format_family="XLSX", media_type=media_type,
            content={"file_name": file_name, "worksheets": worksheets, "package_members": member_rows},
            components=components, text_characters=text_count, archive_member_count=len(entries),
        )


class OpaqueBinaryAdapter:
    """Hash-only inspection for operational binaries with no safe parser."""
    adapter_id = "TTL_OPAQUE_BINARY_ADAPTER"

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        self.limits = limits or AdapterLimits()

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        _check_input(content, self.limits)
        if content.startswith(b"%PDF-") or content.startswith(b"PK\x03\x04"):
            raise ContentAdapterError("recognized PDF/ZIP content must use its format-specific media type")
        digest = sha256_hex(content)
        canonical = {"file_name": file_name, "media_type": media_type, "byte_length": len(content),
                     "content_sha256": digest, "inspection_mode": "EXACT_BYTE_ONLY"}
        component = _component(
            ordinal=0, component_type="OPAQUE_BINARY_PAYLOAD", path="payload",
            raw_content=content, canonical_value=canonical, media_type=media_type,
            metadata={"inspection_mode": "EXACT_BYTE_ONLY"},
        )
        return _base_inspection(
            adapter_id=self.adapter_id, format_family="OPAQUE_BINARY", media_type=media_type,
            content=canonical, components=[component], semantic_comparison="EXACT_BYTE_ONLY",
        )


__all__ = [
    "AdapterLimits", "ContentAdapterError", "ContentInspection", "ContentSecurityError",
    "CsvAdapter", "DocxAdapter", "JsonAdapter", "OpaqueBinaryAdapter", "PdfAdapter",
    "UnsupportedContentType", "XlsxAdapter", "XmlAdapter", "ZipAdapter",
]
