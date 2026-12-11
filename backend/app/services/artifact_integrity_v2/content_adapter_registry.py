"""Strict media-type dispatch for TTL V2 content adapters."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from .content_adapters import (
    AdapterLimits,
    ContentAdapterError,
    ContentInspection,
    CsvAdapter,
    DocxAdapter,
    JsonAdapter,
    OpaqueBinaryAdapter,
    PdfAdapter,
    UnsupportedContentType,
    XlsxAdapter,
    XmlAdapter,
    ZipAdapter,
)


@dataclass(frozen=True, slots=True)
class _AdapterBinding:
    adapter: Any
    media_types: frozenset[str]
    extensions: frozenset[str]
    family: str


class ContentAdapterRegistry:
    """Select exactly one adapter from explicit MIME type and filename metadata.

    The registry deliberately does not fall back to opaque mode for unknown
    structured/document media types. Callers must explicitly identify an
    operational binary as application/octet-stream or TTL's operational type.
    """

    def __init__(self, limits: AdapterLimits | None = None) -> None:
        effective = limits or AdapterLimits()
        self._bindings = (
            _AdapterBinding(PdfAdapter(effective), frozenset({"application/pdf"}), frozenset({".pdf"}), "PDF"),
            _AdapterBinding(ZipAdapter(effective), frozenset({"application/zip", "application/x-zip-compressed"}), frozenset({".zip"}), "ZIP"),
            _AdapterBinding(JsonAdapter(effective), frozenset({"application/json"}), frozenset({".json"}), "JSON"),
            _AdapterBinding(CsvAdapter(effective), frozenset({"text/csv"}), frozenset({".csv"}), "CSV"),
            _AdapterBinding(XmlAdapter(effective), frozenset({"application/xml", "text/xml"}), frozenset({".xml"}), "XML"),
            _AdapterBinding(
                DocxAdapter(effective),
                frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
                frozenset({".docx"}), "DOCX",
            ),
            _AdapterBinding(
                XlsxAdapter(effective),
                frozenset({"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}),
                frozenset({".xlsx"}), "XLSX",
            ),
            _AdapterBinding(
                OpaqueBinaryAdapter(effective),
                frozenset({"application/octet-stream", "application/x-ttl-operational-binary", "application/vnd.ttl.operational-binary"}),
                frozenset({".bin", ".dat", ".dll", ".ex4", ".ex5", ".mq4", ".mq5", ".set"}),
                "OPAQUE_BINARY",
            ),
        )

    def inspect(self, content: bytes, media_type: str, file_name: str) -> ContentInspection:
        normalized_media = str(media_type or "").strip().lower()
        if ";" in normalized_media:
            normalized_media = normalized_media.split(";", 1)[0].strip()
        if "/" not in normalized_media:
            raise ContentAdapterError("media_type must be supplied as type/subtype")
        normalized_name = str(file_name or "").strip()
        if not normalized_name or normalized_name in {".", ".."} or "/" in normalized_name or "\\" in normalized_name:
            raise ContentAdapterError("file_name must be a safe leaf filename")
        extension = PurePosixPath(normalized_name).suffix.lower()

        by_media = [binding for binding in self._bindings if normalized_media in binding.media_types]
        if not by_media and normalized_media.startswith("application/") and normalized_media.endswith("+json"):
            by_media = [binding for binding in self._bindings if binding.family == "JSON"]
        if not by_media and normalized_media.startswith("application/") and normalized_media.endswith("+xml"):
            by_media = [binding for binding in self._bindings if binding.family == "XML"]
        by_extension = [binding for binding in self._bindings if extension and extension in binding.extensions]

        if len(by_media) > 1 or len(by_extension) > 1:
            raise ContentAdapterError("adapter registry contains ambiguous media type or extension bindings")
        if by_media and by_extension and by_media[0] is not by_extension[0]:
            raise ContentAdapterError("file extension conflicts with the declared media type")
        binding = by_media[0] if by_media else (by_extension[0] if by_extension else None)
        if binding is None:
            raise UnsupportedContentType(f"no content adapter is registered for media type {normalized_media!r}")
        dynamic_json = binding.family == "JSON" and normalized_media.startswith("application/") and normalized_media.endswith("+json")
        dynamic_xml = binding.family == "XML" and normalized_media.startswith("application/") and normalized_media.endswith("+xml")
        if normalized_media not in binding.media_types and not (dynamic_json or dynamic_xml):
            raise ContentAdapterError("declared media type does not match the selected filename adapter")
        if extension and extension in {ext for candidate in self._bindings if candidate is not binding for ext in candidate.extensions}:
            raise ContentAdapterError("file extension conflicts with the selected adapter")
        return binding.adapter.inspect(content, normalized_media, normalized_name)


__all__ = ["ContentAdapterRegistry"]
