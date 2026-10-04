from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any


class ParseError(ValueError):
    pass


def parse_bytes(
    *,
    filename: str,
    content_type: str,
    data: bytes,
) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    extension = Path(filename).suffix.lower()

    if extension in {".csv", ".tsv"} or "csv" in content_type or "tab-separated" in content_type:
        decoded = data.decode("utf-8-sig")
        reader = csv.DictReader(
            io.StringIO(decoded),
            dialect="excel-tab" if extension == ".tsv" else "excel",
        )
        headers = [str(value) for value in (reader.fieldnames or []) if value is not None]
        rows = [dict(row) for row in reader]
        return headers, rows, {
            "format": "TSV" if extension == ".tsv" else "CSV",
            "row_count": len(rows),
        }

    if extension == ".json" or "json" in content_type:
        payload = json.loads(data.decode("utf-8-sig"))
        if isinstance(payload, list):
            rows = [item for item in payload if isinstance(item, dict)]
        elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
            rows = [item for item in payload["data"] if isinstance(item, dict)]
        elif isinstance(payload, dict):
            rows = [payload]
        else:
            raise ParseError("JSON payload is not an object/list of objects")
        headers = sorted({str(key) for row in rows for key in row.keys()})
        return headers, rows, {"format": "JSON", "row_count": len(rows)}

    raise ParseError(
        f"Controlled Import Center parser does not support "
        f"{extension or content_type or 'this format'} in V2 P1."
    )
