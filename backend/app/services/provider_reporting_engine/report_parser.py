from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from typing import Any, Callable

from .exceptions import ParsingError
from .models import ArtifactFormat, ParsedReport, ReportArtifact


class _HTMLTableParser(HTMLParser):
    """Small dependency-free HTML table/header extractor."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[dict[str, Any]] = []
        self._cells: list[dict[str, Any]] = []
        self._cell: dict[str, Any] | None = None
        self._row_attrs: dict[str, str] = {}
        self._in_row = False
        self._table_depth = 0
        self._current_section: str | None = None
        self._last_headers: tuple[str, ...] = ()
        self._pending_bold_text: list[str] = []

    @staticmethod
    def _attrs_dict(attrs) -> dict[str, str]:
        return {str(k).lower(): str(v or "") for k, v in attrs}

    @staticmethod
    def _text(cell: dict[str, Any]) -> str:
        return re.sub(r"\s+", " ", " ".join(cell.get("text", []))).strip()

    @staticmethod
    def _hidden(attrs: dict[str, str]) -> bool:
        cls = attrs.get("class", "").lower().split()
        return "hidden" in cls or "display:none" in attrs.get("style", "").replace(" ", "").lower()

    @staticmethod
    def _is_headerish(text: str) -> bool:
        normalized = text.strip().lower()
        return normalized in {
            "time", "position", "symbol", "type", "volume", "price", "s / l", "t / p",
            "commission", "swap", "profit", "order", "state", "comment", "open time", "close time",
            "deal", "direction", "entry", "reason", "magic", "fee", "balance", "credit", "fee", "deal",
        }

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        attrs_d = self._attrs_dict(attrs)
        if tag == "table":
            self._table_depth += 1
        elif tag == "tr":
            self._in_row = True
            self._cells = []
            self._row_attrs = attrs_d
        elif tag in {"td", "th"} and self._in_row:
            self._cell = {
                "tag": tag,
                "attrs": attrs_d,
                "hidden": self._hidden(attrs_d),
                "text": [],
            }
        elif tag in {"b", "strong"}:
            self._pending_bold_text = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell["text"].append(data)
        elif self._pending_bold_text is not None:
            self._pending_bold_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"td", "th"} and self._cell is not None:
            self._cells.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._in_row:
            self._finish_row()
            self._in_row = False
            self._cells = []
        elif tag == "table":
            self._table_depth = max(0, self._table_depth - 1)

    def _finish_row(self) -> None:
        visible = [c for c in self._cells if not c.get("hidden")]
        raw_texts = [self._text(c) for c in visible]
        nonempty = [t for t in raw_texts if t != ""]
        if not nonempty:
            return

        # MT5 puts section labels in a single cell spanning the whole table.
        if len(nonempty) == 1:
            text = nonempty[0].replace("\xa0", " ").strip()
            if len(text) <= 80 and not self._is_headerish(text) and not re.match(r"^\d{4}[./-]\d{2}[./-]\d{2}", text):
                self._current_section = text
                self.rows.append({
                    "record_type": "section",
                    "section": text,
                    "value": text,
                })
                return

        tags = [c["tag"] for c in visible]
        headerish_count = sum(1 for text in nonempty if self._is_headerish(text))
        if visible and (all(tag == "th" for tag in visible) or headerish_count >= max(3, len(nonempty) // 2)):
            self._last_headers = tuple(_dedupe_headers(_normalize_header(t) for t in nonempty))
            return

        # A key/value header row: Name/Account/Company/Date and similar.
        if len(nonempty) == 2 and nonempty[0].rstrip(":").lower() in {
            "name", "account", "company", "date", "server", "currency", "environment", "type", "login",
        }:
            self.rows.append({
                "record_type": "html_key_value",
                "section": self._current_section,
                "field": nonempty[0].rstrip(":"),
                "value": nonempty[1],
            })
            return

        # If the row follows a table header, map the cells to those headers.
        if self._last_headers and len(raw_texts) >= 2:
            mapped: dict[str, Any] = {
                "record_type": "table_row",
                "section": self._current_section,
                "raw_cells": raw_texts,
            }
            for i, value in enumerate(raw_texts):
                if i < len(self._last_headers):
                    mapped[self._last_headers[i]] = value
            self.rows.append(mapped)
            return

        # Generic multi-cell table row.
        self.rows.append({
            "record_type": "table_row",
            "section": self._current_section,
            "raw_cells": raw_texts,
            **{f"column_{i}": value for i, value in enumerate(raw_texts)},
        })


def _normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_") or "column"


def _dedupe_headers(values):
    counts: dict[str, int] = {}
    result: list[str] = []
    for value in values:
        counts[value] = counts.get(value, 0) + 1
        result.append(value if counts[value] == 1 else f"{value}_{counts[value]}")
    return result


def _expand_structured_payload(payload: dict[str, Any]) -> tuple[tuple[str, ...], list[dict[str, Any]]]:
    """Expand the common Desktop Trading Engine payload into typed rows."""
    rows: list[dict[str, Any]] = []
    ordered = (
        ("gateways", "GATEWAY"),
        ("accounts", "ACCOUNT"),
        ("account", "ACCOUNT"),
        ("financial", "FINANCIAL_SNAPSHOT"),
        ("instruments", "INSTRUMENT"),
        ("prices", "PRICE"),
        ("quotes", "QUOTE"),
        ("market_data", "MARKET_DATA"),
        ("positions", "POSITION"),
        ("orders", "ORDER"),
        ("history", "ORDER"),
        ("deals", "DEAL"),
        ("executions", "EXECUTION"),
        ("trades", "TRADE"),
        ("activity", "ACTIVITY"),
    )
    for key, record_type in ordered:
        value = payload.get(key)
        if value is None:
            continue
        values = value if isinstance(value, list) else [value]
        for item in values:
            row = _coerce_mapping(item)
            row["record_type"] = record_type
            row["source_collection"] = key
            rows.append(row)
    if not rows:
        return tuple(sorted(payload.keys())), [dict(payload)]
    columns = tuple(sorted({k for row in rows for k in row.keys()}))
    return columns, rows


def _coerce_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "_asdict"):
        return dict(value._asdict())
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    return {"value": value}


class ReportParser:
    """Format-dispatch parser. Provider semantics are delegated to adapters."""

    def __init__(self) -> None:
        self._parsers: dict[str, Callable[[bytes], tuple[tuple[str, ...], list[dict]]]] = {
            ArtifactFormat.CSV.value: self._parse_csv,
            ArtifactFormat.JSON.value: self._parse_json,
            ArtifactFormat.XML.value: self._parse_xml,
            ArtifactFormat.TEXT.value: self._parse_text,
            ArtifactFormat.HTML.value: self._parse_html,
            ArtifactFormat.PDF.value: self._parse_pdf,
            ArtifactFormat.ZIP.value: self._parse_zip,
            ArtifactFormat.XLSX.value: self._parse_xlsx,
        }

    def parse(self, artifact: ReportArtifact) -> ParsedReport:
        parser = self._parsers.get(artifact.mime_type)
        if parser is None:
            raise ParsingError(f"No parser registered for MIME type {artifact.mime_type}")
        try:
            columns, rows = parser(artifact.content)
        except Exception as exc:
            raise ParsingError(f"Failed to parse {artifact.filename}: {exc}") from exc
        return ParsedReport(
            artifact_id=artifact.artifact_id,
            provider_id=artifact.provider_id,
            report_id=artifact.report_id,
            mime_type=artifact.mime_type,
            columns=columns,
            rows=rows,
            metadata={"filename": artifact.filename},
        )

    @staticmethod
    def _parse_csv(content: bytes):
        text = content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        rows = [dict(row) for row in reader]
        return tuple(reader.fieldnames or ()), rows

    @staticmethod
    def _parse_json(content: bytes):
        value = json.loads(content.decode("utf-8"))
        if isinstance(value, list):
            rows = [_coerce_mapping(item) for item in value]
            columns = tuple(sorted({key for row in rows for key in row.keys()}))
            return columns, rows
        if isinstance(value, dict):
            # Provider runtime wrapper: payload contains the Desktop Engine surface.
            payload = value.get("payload")
            if isinstance(payload, dict):
                columns, rows = _expand_structured_payload(payload)
                transport = {
                    key: value[key]
                    for key in (
                        "schema", "provider_id", "report_id", "connection_id",
                        "source_kind", "source_authority", "requested_at",
                        "period_start", "period_end", "endpoint",
                    )
                    if key in value
                }
                for row in rows:
                    row.update({f"transport_{k}": v for k, v in transport.items()})
                return columns + tuple(sorted({f"transport_{k}" for k in transport})), rows
            candidate = value.get("rows") or value.get("data")
            if isinstance(candidate, list):
                rows = [_coerce_mapping(item) for item in candidate]
                return tuple(sorted({key for row in rows for key in row.keys()})), rows
            return tuple(sorted(value.keys())), [dict(value)]
        return ("value",), [{"value": value}]

    @staticmethod
    def _parse_xml(content: bytes):
        root = ET.fromstring(content)
        rows: list[dict] = []
        for child in root:
            row = {sub.tag: sub.text for sub in child}
            if row:
                rows.append(row)
        if not rows:
            rows = [{root.tag: root.text}]
        return tuple(sorted({key for row in rows for key in row.keys()})), rows

    @staticmethod
    def _parse_text(content: bytes):
        text = content.decode("utf-8", errors="replace")
        rows = [{"record_type": "text_line", "line": index + 1, "text": line}
                for index, line in enumerate(text.splitlines()) if line.strip()]
        return ("record_type", "line", "text"), rows

    @staticmethod
    def _parse_html(content: bytes):
        parser = _HTMLTableParser()
        parser.feed(content.decode("utf-8", errors="replace"))
        columns = tuple(sorted({key for row in parser.rows for key in row.keys()}))
        return columns, parser.rows

    @staticmethod
    def _parse_pdf(content: bytes):
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ParsingError("pypdf is required for PDF reporting artifacts.") from exc
        reader = PdfReader(io.BytesIO(content))
        rows = []
        for page_no, page in enumerate(reader.pages, start=1):
            rows.append({"record_type": "pdf_page", "page": page_no, "text": page.extract_text() or ""})
        return ("record_type", "page", "text"), rows

    @staticmethod
    def _parse_zip(content: bytes):
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = [n for n in archive.namelist() if not n.endswith("/")]
            if not names:
                return (), []
            priority = (".csv", ".xml", ".json", ".xlsx", ".html", ".htm", ".txt")
            selected = next((n for suffix in priority for n in names if n.lower().endswith(suffix)), names[0])
            data = archive.read(selected)
            lower = selected.lower()
            if lower.endswith(".csv"):
                return ReportParser._parse_csv(data)
            if lower.endswith(".xml"):
                return ReportParser._parse_xml(data)
            if lower.endswith(".json"):
                return ReportParser._parse_json(data)
            if lower.endswith(".xlsx"):
                return ReportParser._parse_xlsx(data)
            if lower.endswith((".html", ".htm")):
                return ReportParser._parse_html(data)
            return ReportParser._parse_text(data)

    @staticmethod
    def _parse_xlsx(content: bytes):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ParsingError("openpyxl is required for XLSX reporting artifacts.") from exc
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        rows: list[dict] = []
        columns: tuple[str, ...] = ()
        for worksheet in workbook.worksheets:
            values = list(worksheet.iter_rows(values_only=True))
            if not values:
                continue
            header = [str(v).strip() if v is not None else f"column_{i}" for i, v in enumerate(values[0])]
            columns = tuple(header)
            for value_row in values[1:]:
                rows.append({header[i]: value_row[i] if i < len(value_row) else None for i in range(len(header))})
        return columns, rows
