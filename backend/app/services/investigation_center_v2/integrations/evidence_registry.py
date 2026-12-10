from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from time import perf_counter
from contextlib import nullcontext
from typing import Any, Mapping

from app.services.investigation_center_v2.domain.evidence import RegistryEvidenceIdentity
from app.core.rls_context import verified_workspace_rls_scope


logger = logging.getLogger(__name__)


class EvidenceRegistryUnavailable(RuntimeError):
    pass


class EvidenceRegistryAdapter:
    """Read-only adapter to the canonical V2 Evidence Registry."""

    # IIS asks for at most 25 eligible records at a time. Adaptive DB batches
    # reduce query round-trips when conservative SQL prefilters admit records
    # that authoritative Python lineage/relevance checks later reject, while
    # avoiding large over-fetches when candidate density is high.
    DISCOVERY_DB_BATCH_SIZE_INITIAL = 100
    DISCOVERY_DB_BATCH_SIZE_MIN = 50
    DISCOVERY_DB_BATCH_SIZE_MAX = 400
    DISCOVERY_DB_LOW_YIELD_THRESHOLD = 0.15
    DISCOVERY_DB_HIGH_YIELD_THRESHOLD = 0.60

    _SOURCE_KEYS = (
        "source_adapter_family", "dispatch_family", "acquisition_type",
        "institutional_source_environment", "institutional_profile_id", "source_node_id",
        "psc_id", "institutional_source_connection_id", "institutional_source_system_id",
        "institutional_source_record_type", "source_schema_version", "source_metric_key",
    )

    def __init__(self, lookup=None, search=None, *, db=None, source_parent_catalogue=None, discovery_page=None) -> None:
        self._default_lookup = lookup is None
        self._default_search = search is None
        if lookup is None:
            # Defer loading the full canonical Registry runtime until an adapter
            # is constructed. Contract tests and other IIS modules can import
            # the adapter without eagerly loading the entire source adapter graph.
            from app.services.evidence_registry_v2_service import get_v2_evidence_record
            lookup = get_v2_evidence_record
        self.lookup = lookup
        if search is None:
            from app.services.evidence_registry_v2_service import search_v2_evidence_registry
            search = search_v2_evidence_registry
        self.search = search
        self.discovery_page = discovery_page
        self._default_discovery_page = discovery_page is None and self._default_search
        # The authenticated request Session carries a verified user/workspace
        # RLS context. Registry and source-domain persistence adapters use
        # independent SessionLocal sessions; the verified scope below safely
        # propagates only that exact user/workspace pair into those sessions.
        self.db = db
        # Injectable only for deterministic contract tests. Production resolves
        # parents from the authoritative source-domain catalogues below.
        self.source_parent_catalogue = source_parent_catalogue

    def _workspace_scope(self, workspace_id: int, *, required: bool = False):
        if self.db is None:
            if required:
                raise RuntimeError("VERIFIED_WORKSPACE_RLS_REQUEST_SESSION_REQUIRED")
            # An unscoped adapter is permitted only when both Registry readers
            # and any source-parent catalogue are explicitly injected (tests).
            # Production persistence readers must never open independent DB
            # sessions without a verified request workspace context.
            return nullcontext()
        return verified_workspace_rls_scope(self.db, workspace_id=workspace_id)

    def get_identity(self, *, workspace_id: int, canonical_evidence_id: str,
                     expected_version: int | None = None) -> RegistryEvidenceIdentity:
        try:
            with self._workspace_scope(workspace_id, required=self._default_lookup):
                record = self.lookup(workspace_id, canonical_evidence_id)
        except Exception as exc:
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry lookup failed") from exc
        if not isinstance(record, Mapping):
            raise KeyError("Canonical evidence record was not found in this workspace")
        actual_workspace = int(record.get("workspace_id") or -1)
        if actual_workspace != int(workspace_id):
            raise KeyError("Canonical evidence record does not belong to this workspace")
        canonical_id = str(record.get("canonical_evidence_id") or "")
        if canonical_id != canonical_evidence_id:
            raise EvidenceRegistryUnavailable("Registry returned an unexpected canonical evidence identity")
        version = int(record.get("evidence_version") or 0)
        if version < 1 or (expected_version is not None and version != expected_version):
            raise ValueError("Canonical evidence version does not match the requested version")
        evidence_hash = str(record.get("evidence_hash") or "").lower()
        if len(evidence_hash) != 64 or any(c not in "0123456789abcdef" for c in evidence_hash):
            raise EvidenceRegistryUnavailable("Canonical evidence record has no valid SHA-256 identity hash")
        lifecycle = str(record.get("lifecycle") or "UNKNOWN").upper()
        provider = record.get("provider") if isinstance(record.get("provider"), Mapping) else {}
        metadata = record.get("metadata") if isinstance(record.get("metadata"), Mapping) else {}
        source_context: dict[str, Any] = {}
        for key in self._SOURCE_KEYS:
            value = metadata.get(key)
            if isinstance(value, str) and value.strip():
                source_context[key] = value.strip()[:512]
            elif isinstance(value, int) and not isinstance(value, bool):
                source_context[key] = value
        if record.get("provider_id") is not None:
            source_context["provider_id"] = str(record.get("provider_id"))[:256]

        # The full Registry record may contain account names/IDs, ticket IDs,
        # original order/deal identifiers and the canonical artifact itself.
        # IIS retains only source/provider identity descriptors, never those
        # record-level identifiers or source payloads.
        safe_provider = {
            key: provider[key]
            for key in ("provider_name", "provider_platform", "broker_server")
            if provider.get(key) is not None
        }
        provenance_payload = record.get("provenance_payload") if isinstance(record.get("provenance_payload"), Mapping) else {}
        provenance_hash = hashlib.sha256(
            json.dumps(provenance_payload, sort_keys=True, default=str, separators=(",", ":")).encode()
        ).hexdigest()
        raw_source_refs = provenance_payload.get("source_references", [])
        source_references: list[Any] = []
        # Preserve only typed canonical Registry references and stable source
        # descriptors. Raw strings and provider/native/source-record identifiers
        # are intentionally omitted because their semantics may be account-,
        # order-, deal-, ticket- or record-level identifiers.
        reference_keys = {
            "canonical_evidence_id", "source_kind", "source_system",
            "record_type", "provider_id",
        }
        if isinstance(raw_source_refs, (list, tuple)):
            for item in raw_source_refs[:100]:
                if isinstance(item, Mapping):
                    minimal = {str(k): str(v)[:256] for k, v in item.items()
                               if str(k) in reference_keys and v is not None
                               and isinstance(v, (str, int)) and not isinstance(v, bool)}
                    if minimal:
                        source_references.append(minimal)
        provenance_identity = {
            "provenance_hash": provenance_hash,
            "source_references": source_references,
            "acquisition_route": (provenance_payload.get("acquisition") or {}).get("route") if isinstance(provenance_payload.get("acquisition"), Mapping) else None,
            "registered_at": record.get("registered_at"),
        }
        # Do not serialize canonical_payload, provenance_payload, account IDs,
        # trade ticket IDs or source record payloads into IIS tables.
        return RegistryEvidenceIdentity(
            canonical_evidence_id=canonical_id,
            workspace_id=actual_workspace,
            evidence_type=str(record.get("evidence_type") or "UNKNOWN").upper(),
            evidence_version=version,
            evidence_hash=evidence_hash,
            lifecycle=lifecycle,
            registered_at=str(record.get("registered_at") or "") or None,
            provider=safe_provider,
            source_context=source_context,
            provenance_reference=provenance_identity,
        )

    def assess_identity_relevance(
        self, *, workspace_id: int, canonical_evidence_id: str,
        requirement: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Recompute relevance from the canonical Registry during link mutation.

        The browser's discovery projection is not trusted as an audit input. This
        method re-reads the canonical record inside the verified workspace RLS
        scope so the link event records a server-derived assessment snapshot.
        """
        try:
            with self._workspace_scope(workspace_id, required=self._default_lookup):
                record = self.lookup(workspace_id, canonical_evidence_id)
        except Exception as exc:
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry relevance lookup failed") from exc
        if not isinstance(record, Mapping):
            raise KeyError("Canonical evidence record was not found in this workspace")
        if int(record.get("workspace_id") or -1) != int(workspace_id):
            raise KeyError("Canonical evidence record does not belong to this workspace")
        if str(record.get("canonical_evidence_id") or "") != canonical_evidence_id:
            raise EvidenceRegistryUnavailable("Registry returned an unexpected canonical evidence identity")
        return self._assess_relevance_detail(record, requirement)

    def search_candidates(
        self, *, workspace_id: int, query: str, evidence_type: str | None = None,
        exclude_evidence_type: str | None = None, limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Return a minimal, workspace-scoped Registry candidate projection for IIS.

        The canonical Registry search may inspect provider identifiers and payload metadata
        internally. IIS never serializes those values into its response: each result is
        re-resolved through ``get_identity`` and projected to safe canonical identity fields.
        """
        normalized_query = str(query or "").strip()
        if len(normalized_query) < 2 or len(normalized_query) > 120:
            raise ValueError("Registry search query must contain 2 to 120 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 25:
            raise ValueError("Registry candidate limit must be between 1 and 25")
        wanted_type = str(evidence_type or "").strip().upper() or None
        excluded_type = str(exclude_evidence_type or "").strip().upper() or None
        if wanted_type and excluded_type and wanted_type == excluded_type:
            raise ValueError("evidence_type and exclude_evidence_type cannot be the same")
        try:
            with self._workspace_scope(workspace_id, required=self._default_search):
                records = self.search(int(workspace_id), normalized_query)
        except Exception as exc:
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry search failed") from exc
        if not isinstance(records, (list, tuple)):
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry returned an invalid search result")

        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        for record in records:
            if not isinstance(record, Mapping):
                continue
            canonical_id = str(record.get("canonical_evidence_id") or "").strip()
            if not canonical_id or canonical_id in seen:
                continue
            raw_type = str(record.get("evidence_type") or "UNKNOWN").upper()
            if wanted_type and raw_type != wanted_type:
                continue
            if excluded_type and raw_type == excluded_type:
                continue
            # search_v2_evidence_registry already returns the canonical Registry
            # serialization for this workspace. Validate its workspace, identity,
            # version, hash and lifecycle directly to avoid an N+1 Registry lookup
            # for every search result. The eventual link mutation still performs
            # the full authoritative get_identity + lifecycle checks.
            try:
                record_workspace = int(record.get("workspace_id") or -1)
                version = int(record.get("evidence_version") or 0)
            except (TypeError, ValueError):
                continue
            if record_workspace != int(workspace_id) or version < 1:
                continue
            evidence_hash = str(record.get("evidence_hash") or "").lower()
            if len(evidence_hash) != 64 or any(char not in "0123456789abcdef" for char in evidence_hash):
                continue
            lifecycle = str(record.get("lifecycle") or "UNKNOWN").upper()
            # Archived records remain searchable in the canonical Registry, but
            # are not offered as selectable IIS evidence links.
            if lifecycle == "ARCHIVED":
                continue
            provider = record.get("provider") if isinstance(record.get("provider"), Mapping) else {}
            candidates.append({
                "canonical_evidence_id": canonical_id,
                "evidence_type": raw_type,
                "evidence_version": version,
                "lifecycle": lifecycle,
                "registered_at": str(record.get("registered_at") or "") or None,
                "provider_name": provider.get("provider_name"),
                "provider_platform": provider.get("provider_platform"),
                "broker_server": provider.get("broker_server"),
            })
            seen.add(canonical_id)
            if len(candidates) >= limit:
                break
        return candidates

    @staticmethod
    def _record_sections(record: Mapping[str, Any]) -> tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]]:
        """Return read-only section mappings without cloning their top level.

        Discovery evaluates the same immutable Registry projection through
        several predicates. Copying each JSON object here repeatedly created
        avoidable allocations for every candidate and every predicate. These
        callers only read the mappings; no Registry payload is mutated.
        """
        provider = record.get("provider") if isinstance(record.get("provider"), Mapping) else {}
        metadata = record.get("metadata") if isinstance(record.get("metadata"), Mapping) else {}
        canonical = record.get("canonical_payload") if isinstance(record.get("canonical_payload"), Mapping) else {}
        provenance = record.get("provenance_payload") if isinstance(record.get("provenance_payload"), Mapping) else {}
        return provider, metadata, canonical, provenance

    @staticmethod
    def _find_named_groups(
        sections: tuple[Mapping[str, Any], ...],
        groups: Mapping[str, tuple[str, ...]],
        *,
        max_depth: int = 4,
        max_visited: int = 600,
    ) -> dict[str, Any]:
        """Resolve several named descriptor groups in one bounded traversal.

        Parent matching previously walked metadata/canonical/provenance once
        for every individual identity field. For a large candidate stream that
        multiplied Python work substantially. This helper preserves the
        existing depth, breadth and first-encountered semantics while scanning
        each nested descriptor graph once per candidate.
        """
        aliases: dict[str, list[str]] = {}
        for group_name, names in groups.items():
            for name in names:
                aliases.setdefault(str(name).strip().lower(), []).append(group_name)

        found: dict[str, Any] = {}
        stack: list[tuple[Mapping[str, Any], int]] = [(section, 0) for section in sections]
        visited = 0
        while stack and visited < max_visited and len(found) < len(groups):
            current, depth = stack.pop()
            visited += 1
            for key, value in current.items():
                for group_name in aliases.get(str(key).lower(), ()):
                    if group_name not in found and value not in (None, "", [], {}):
                        found[group_name] = value
                if depth < max_depth and isinstance(value, Mapping):
                    stack.append((value, depth + 1))
                elif depth < max_depth and isinstance(value, (list, tuple)):
                    for item in value[:50]:
                        if isinstance(item, Mapping):
                            stack.append((item, depth + 1))
        return found

    @staticmethod
    def _find_named_value(sections: tuple[Mapping[str, Any], ...], names: tuple[str, ...]) -> Any:
        wanted = {name.lower() for name in names}
        stack: list[tuple[Mapping[str, Any], int]] = [(section, 0) for section in sections]
        visited = 0
        while stack and visited < 600:
            current, depth = stack.pop()
            visited += 1
            for key, value in current.items():
                if str(key).lower() in wanted and value not in (None, "", [], {}):
                    return value
                if depth < 4 and isinstance(value, Mapping):
                    stack.append((value, depth + 1))
                elif depth < 4 and isinstance(value, (list, tuple)):
                    for item in value[:50]:
                        if isinstance(item, Mapping):
                            stack.append((item, depth + 1))
        return None

    @staticmethod
    def _collect_named_values(
        sections: tuple[Mapping[str, Any], ...],
        names: tuple[str, ...],
        *,
        max_depth: int = 5,
        max_visited: int = 800,
    ) -> list[Any]:
        """Collect bounded scalar values for exact, semantically named keys."""
        wanted = {str(name).strip().lower() for name in names}
        values: list[Any] = []
        stack: list[tuple[Any, int]] = [(section, 0) for section in sections]
        visited = 0
        while stack and visited < max_visited:
            current, depth = stack.pop()
            visited += 1
            if isinstance(current, Mapping):
                for key, value in current.items():
                    key_name = str(key).strip().lower()
                    if key_name in wanted and isinstance(value, (str, int, float)) and not isinstance(value, bool):
                        if str(value).strip():
                            values.append(value)
                    if depth < max_depth and isinstance(value, Mapping):
                        stack.append((value, depth + 1))
                    elif depth < max_depth and isinstance(value, (list, tuple)):
                        for item in value[:50]:
                            if isinstance(item, (Mapping, list, tuple)):
                                stack.append((item, depth + 1))
            elif isinstance(current, (list, tuple)):
                for item in current[:50]:
                    if isinstance(item, (Mapping, list, tuple)):
                        stack.append((item, depth + 1))
        return values

    @staticmethod
    def _normal_token(value: Any) -> str:
        return "".join(character for character in str(value or "").lower() if character.isalnum())

    @classmethod
    def _matches_registry_query(cls, record: Mapping[str, Any], query: str) -> bool:
        """Search canonical identity plus registered provider/metadata/provenance descriptors.

        Raw canonical evidence payload contents are intentionally excluded. The
        search is for registered evidence identity and descriptive metadata, not
        transaction/document content. Matching runs server-side and only the
        safe projection is returned to IIS.
        """
        normalized = str(query or "").strip().lower()
        token = cls._normal_token(normalized)
        if not normalized:
            return True
        provider, metadata, _canonical, provenance = cls._record_sections(record)
        values: list[str] = [
            str(record.get("canonical_evidence_id") or ""),
            str(record.get("evidence_type") or ""),
            str(record.get("evidence_hash") or ""),
            str(record.get("provider_id") or ""),
            str(provider.get("provider_name") or ""),
            str(provider.get("provider_platform") or ""),
            str(provider.get("broker_server") or ""),
            str(provider.get("broker_account_id") or ""),
            str(provider.get("broker_account_name") or ""),
        ]
        stack: list[tuple[Any, int]] = [(metadata, 0), (provenance, 0)]
        visited = 0
        while stack and visited < 1000:
            value, depth = stack.pop()
            visited += 1
            if isinstance(value, Mapping):
                for key, child in value.items():
                    values.append(str(key))
                    if isinstance(child, (str, int, float)) and not isinstance(child, bool):
                        values.append(str(child))
                    elif depth < 6 and isinstance(child, Mapping):
                        stack.append((child, depth + 1))
                    elif depth < 6 and isinstance(child, (list, tuple)):
                        for item in child[:50]:
                            if isinstance(item, (Mapping, list, tuple)):
                                stack.append((item, depth + 1))
                            elif isinstance(item, (str, int, float)) and not isinstance(item, bool):
                                values.append(str(item))
            elif isinstance(value, (list, tuple)):
                for item in value[:50]:
                    if isinstance(item, (Mapping, list, tuple)):
                        stack.append((item, depth + 1))
                    elif isinstance(item, (str, int, float)) and not isinstance(item, bool):
                        values.append(str(item))
        searchable = " ".join(values).lower()
        if normalized in searchable:
            return True
        return bool(token and token in cls._normal_token(searchable))

    @staticmethod
    def _eligible_record(record: Mapping[str, Any], workspace_id: int) -> tuple[bool, str | None]:
        canonical_id = str(record.get("canonical_evidence_id") or "").strip()
        if not canonical_id:
            return False, "Canonical identity is missing."
        try:
            record_workspace = int(record.get("workspace_id") or -1)
            version = int(record.get("evidence_version") or 0)
        except (TypeError, ValueError):
            return False, "Workspace or evidence version is invalid."
        if record_workspace != int(workspace_id):
            return False, "Record is outside the current workspace."
        if version < 1:
            return False, "Evidence version is invalid."
        evidence_hash = str(record.get("evidence_hash") or "").lower()
        if len(evidence_hash) != 64 or any(char not in "0123456789abcdef" for char in evidence_hash):
            return False, "Registry identity hash is missing or invalid."
        if str(record.get("lifecycle") or "UNKNOWN").upper() == "ARCHIVED":
            return False, "Archived evidence cannot be linked to a new investigation."
        return True, None

    @classmethod
    def _source_category(cls, record: Mapping[str, Any]) -> str:
        provider, metadata, canonical, provenance = cls._record_sections(record)
        sections = (metadata, canonical, provenance)
        adapter = str(cls._find_named_value(sections, ("source_adapter_family", "dispatch_family", "source_system", "source_engine")) or "").upper()
        acquisition = str(cls._find_named_value(sections, ("acquisition_type", "evidence_origin", "origin")) or "").upper()
        institutional_profile = cls._find_named_value(sections, ("institutional_profile_id", "iec_profile_id"))
        institutional_connection = cls._find_named_value(sections, ("institutional_source_connection_id", "system_connection_id", "institutional_source_system_id"))
        if (
            "INSTITUTIONAL_SOURCE" in adapter
            or acquisition == "INSTITUTIONAL_SOURCE"
            or institutional_profile is not None
            or institutional_connection is not None
        ):
            return "IEC"

        report_markers = (
            "report_id", "provider_report_id", "report_acquisition_id",
            "reporting_connection_id", "report_type", "report_name",
        )
        report_value = cls._find_named_value(sections, report_markers)
        if "REPORT" in adapter or "REPORT" in acquisition or report_value is not None:
            return "BROKER_REPORTS"

        if provider.get("broker_account_id") or provider.get("broker_account_name") or provider.get("broker_server"):
            return "BROKER_ACCOUNTS"
        return "OTHER"

    @classmethod
    def _source_parent_key(cls, record: Mapping[str, Any], category: str) -> tuple[str, ...] | None:
        provider, metadata, canonical, provenance = cls._record_sections(record)
        sections = (metadata, canonical, provenance)
        provider_id = str(record.get("provider_id") or "").strip()
        if category == "BROKER_ACCOUNTS":
            values = (
                provider_id,
                str(provider.get("broker_account_id") or "").strip(),
                str(provider.get("broker_server") or "").strip(),
                str(provider.get("broker_account_name") or "").strip(),
            )
        elif category == "BROKER_REPORTS":
            values = (
                provider_id,
                str(cls._find_named_value(sections, ("reporting_connection_id", "provider_report_id", "report_id", "report_acquisition_id")) or "").strip(),
                str(cls._find_named_value(sections, ("synchronization_batch", "report_batch_id")) or record.get("synchronization_batch") or "").strip(),
                str(cls._find_named_value(sections, ("synchronization_session", "report_session_id")) or record.get("synchronization_session") or "").strip(),
            )
        elif category == "IEC":
            values = (
                str(cls._find_named_value(sections, ("institutional_profile_id", "iec_profile_id")) or "").strip(),
                str(cls._find_named_value(sections, ("source_node_id", "psc_id")) or "").strip(),
                str(cls._find_named_value(sections, ("institutional_source_connection_id", "system_connection_id")) or "").strip(),
                str(cls._find_named_value(sections, ("institutional_source_system_id",)) or "").strip(),
            )
        else:
            return None
        if not any(values):
            return None
        return tuple(values)

    @classmethod
    def _source_parent_label(cls, record: Mapping[str, Any], category: str) -> str:
        provider, metadata, canonical, provenance = cls._record_sections(record)
        sections = (metadata, canonical, provenance)
        provider_name = str(provider.get("provider_name") or record.get("provider_name") or "Source provider").strip()
        platform = str(provider.get("provider_platform") or "").strip()
        if category == "BROKER_ACCOUNTS":
            account_name = str(provider.get("broker_account_name") or "").strip()
            server = str(provider.get("broker_server") or "").strip()
            label = account_name or (f"Account on {server}" if server else "Broker account")
            return " · ".join(part for part in (provider_name, label, platform) if part)[:180]
        if category == "BROKER_REPORTS":
            report_name = cls._find_named_value(sections, ("report_name", "report_title", "report_type", "provider_report_name"))
            period = cls._find_named_value(sections, ("period_start", "report_period_start"))
            label = str(report_name or "Broker report collection").strip()
            if period:
                label = f"{label} · {str(period)[:32]}"
            return " · ".join(part for part in (provider_name, label, platform) if part)[:180]
        if category == "IEC":
            system_name = cls._find_named_value(sections, ("institutional_source_system_name", "source_system_label", "institutional_profile_name", "source_node_name"))
            environment = cls._find_named_value(sections, ("institutional_source_environment_label", "institutional_source_environment"))
            label = str(system_name or "Institutional source connection").strip()
            return " · ".join(part for part in (provider_name, label, str(environment or "").strip()) if part)[:180]
        return provider_name[:180]

    @classmethod
    def _summary_fields(cls, record: Mapping[str, Any]) -> dict[str, Any]:
        provider, metadata, canonical, provenance = cls._record_sections(record)
        sections = (metadata, canonical, provenance)
        summary = cls._find_named_value(sections, ("evidence_summary", "summary", "description", "report_summary", "record_description"))
        title = cls._find_named_value(sections, ("title", "display_name", "report_name", "document_name", "file_name"))
        period_start = cls._find_named_value(sections, ("period_start", "report_period_start", "statement_period_start", "from_date", "start_date"))
        period_end = cls._find_named_value(sections, ("period_end", "report_period_end", "statement_period_end", "to_date", "end_date"))
        record_count = cls._find_named_value(sections, ("record_count", "row_count", "transaction_count", "item_count"))
        return {
            "title": str(title)[:240] if isinstance(title, (str, int, float)) else None,
            "summary": str(summary)[:700] if isinstance(summary, (str, int, float)) else None,
            "period_start": str(period_start)[:64] if period_start is not None else None,
            "period_end": str(period_end)[:64] if period_end is not None else None,
            "record_count": int(record_count) if isinstance(record_count, int) and not isinstance(record_count, bool) and record_count >= 0 else None,
            "provider_name": str(provider.get("provider_name") or record.get("provider_name") or "")[:160] or None,
            "provider_platform": str(provider.get("provider_platform") or "")[:120] or None,
            "broker_server": str(provider.get("broker_server") or "")[:120] or None,
        }

    @classmethod
    def _available_field_names(cls, record: Mapping[str, Any]) -> set[str]:
        provider, metadata, canonical, provenance = cls._record_sections(record)
        found: set[str] = set()
        stack: list[tuple[Any, int]] = [(section, 0) for section in (metadata, canonical, provenance)]
        visited = 0
        while stack and visited < 500:
            value, depth = stack.pop()
            visited += 1
            if isinstance(value, Mapping):
                for key, child in value.items():
                    normalized = cls._normal_token(key)
                    if normalized and len(normalized) < 80:
                        found.add(normalized)
                    if depth < 5 and isinstance(child, Mapping):
                        stack.append((child, depth + 1))
                    elif depth < 5 and isinstance(child, (list, tuple)):
                        for item in child[:20]:
                            if isinstance(item, Mapping):
                                stack.append((item, depth + 1))
        return found

    @classmethod
    def _assess_relevance_detail(
        cls, record: Mapping[str, Any], requirement: Mapping[str, Any],
        *, source_category: str | None = None,
    ) -> dict[str, Any]:
        """Return the versioned, dimension-level IIS relevance assessment."""
        from app.services.investigation_center_v2.services.evidence_relevance import assess_evidence_relevance

        return assess_evidence_relevance(
            record,
            requirement,
            source_category=source_category or cls._source_category(record),
        )

    @classmethod
    def _assess_relevance(cls, record: Mapping[str, Any], requirement: Mapping[str, Any]) -> tuple[str, list[str]]:
        """Backward-compatible tuple projection for existing internal callers."""
        assessment = cls._assess_relevance_detail(record, requirement)
        return str(assessment["state"]), list(assessment["reasons"])

    @staticmethod
    def _opaque_parent_ref(workspace_id: int, category: str, parent_key: Any) -> str:
        """Create a stable, non-descriptive browser reference for a source parent.

        This reference is a locator, not an authorization token. Every use is
        resolved again from the caller's authorized workspace catalogue.
        """
        stable = json.dumps(
            [int(workspace_id), str(category).upper(), parent_key],
            sort_keys=True, separators=(",", ":"), default=str,
        )
        digest = hashlib.sha256(stable.encode("utf-8")).hexdigest()[:40].upper()
        return f"SRC-{digest}"

    @staticmethod
    def _credential_value(configuration: Mapping[str, Any], names: tuple[str, ...]) -> str | None:
        credentials = configuration.get("credentials")
        if not isinstance(credentials, Mapping):
            credentials = {}
        for container in (credentials, configuration):
            for name in names:
                value = container.get(name)
                if value not in (None, "") and isinstance(value, (str, int)):
                    return str(value).strip()
        return None

    def _load_authoritative_source_parents(self, workspace_id: int, category: str) -> list[dict[str, Any]]:
        """Read parent sources from their owning TTL domains, never from Registry rows.

        Values in ``match`` and ``parent_key`` are server-only. The caller
        projects only an opaque reference and safe label to the browser.
        The surrounding verified workspace scope is inherited by the domain
        persistence repositories' independent SQLAlchemy sessions.
        """
        if self.source_parent_catalogue is not None:
            supplied = self.source_parent_catalogue(int(workspace_id), category)
            return [dict(item) for item in supplied or () if isinstance(item, Mapping)]

        parents: list[dict[str, Any]] = []
        if category == "BROKER_ACCOUNTS":
            from app.services.provider_connections.service import provider_connections_service

            # Read only the durable Provider Connection catalogue. Do not call
            # discover_account_identities(): that service may inspect runtimes
            # and persist a refreshed discovery snapshot. IIS discovery must
            # never connect, synchronize, mutate a connection or trigger acquisition.
            persistence = provider_connections_service.persistence
            # Use a narrow catalogue projection when the SQL persistence layer
            # supports it. The legacy domain-object reader also loads statistics
            # and converts every ORM row; IIS needs only connection identity and
            # the persisted account-discovery snapshot.
            catalogue_reader = getattr(persistence, "workspace_source_catalogue", None)
            connections = (
                catalogue_reader(int(workspace_id))
                if callable(catalogue_reader)
                else persistence.workspace_connections(int(workspace_id))
            )

            def connection_value(connection: Any, key: str, default: Any = None) -> Any:
                if isinstance(connection, Mapping):
                    return connection.get(key, default)
                return getattr(connection, key, default)

            for connection in connections:
                if int(connection_value(connection, "workspace_id", -1)) != int(workspace_id):
                    continue
                configuration = connection_value(connection, "configuration", {})
                if not isinstance(configuration, Mapping):
                    configuration = {}
                provider = str(connection_value(connection, "provider", "") or "Provider").strip()
                engine = str(connection_value(connection, "engine", "") or "").strip()
                environment = connection_value(connection, "environment", "")
                environment = str(getattr(environment, "value", environment) or "").strip()
                connection_name = str(connection_value(connection, "connection_name", "") or "Broker connection").strip()
                connection_id = str(connection_value(connection, "id", "") or "").strip()
                if not connection_id:
                    continue
                psc_id = str(configuration.get("provider_source_context_id") or "").strip() or None
                broker_server = self._credential_value(configuration, ("server", "broker_server", "trade_server"))

                discovered_accounts = configuration.get("discovered_accounts")
                account_rows: list[Mapping[str, Any]] = []
                if isinstance(discovered_accounts, (list, tuple)):
                    account_rows = [item for item in discovered_accounts if isinstance(item, Mapping)]

                # Provider Connections may also persist a single account identity
                # directly in its non-secret connection configuration. Treat it
                # as a fallback only when no discovered-account snapshot exists.
                if not account_rows:
                    credentials = configuration.get("credentials")
                    if not isinstance(credentials, Mapping):
                        credentials = {}
                    account_id = self._credential_value(
                        configuration,
                        ("account_id", "account", "login", "account_number", "user", "ctid_trader_account_id", "ctidTraderAccountId"),
                    )
                    if account_id:
                        account_rows = [{
                            "account_id": account_id,
                            "account_name": configuration.get("account_name") or connection_name,
                            "account_type": configuration.get("account_type"),
                            "currency": configuration.get("account_currency") or configuration.get("currency"),
                            "platform": configuration.get("provider_platform") or engine,
                        }]

                # Normalize the persisted snapshot before determining whether
                # the connection has account-level parents. Malformed rows and
                # duplicate identities must not hide a connection-only parent
                # or inflate its account count.
                normalized_accounts: list[tuple[Mapping[str, Any], str]] = []
                seen_account_ids: set[str] = set()
                for account in account_rows:
                    account_id = str(account.get("account_id") or account.get("account_number") or account.get("login") or "").strip()
                    normalized_id = account_id.casefold()
                    if not account_id or normalized_id in seen_account_ids:
                        continue
                    seen_account_ids.add(normalized_id)
                    normalized_accounts.append((account, account_id))

                # Keep one connection-only parent when no provider account has
                # ever been discovered. This distinguishes a configured source
                # with no account identity from a workspace with no source.
                if not normalized_accounts:
                    safe_name = connection_name
                    for private_value in (connection_id,):
                        if len(private_value) >= 3:
                            safe_name = re.sub(re.escape(private_value), "[redacted]", safe_name, flags=re.IGNORECASE)
                    safe_name = re.sub(
                        r"(?<![A-Za-z0-9])\d{5,}(?![A-Za-z0-9])",
                        lambda match: "••••" + match.group(0)[-4:],
                        safe_name,
                    )
                    label = " · ".join(part for part in (provider, safe_name, engine, environment, "account identity not discovered") if part)[:180]
                    parents.append({
                        "source_category": category,
                        "parent_key": ["provider_connection", connection_id],
                        "label": label or "Broker connection — account identity not discovered",
                        "provider_name": provider or None,
                        "match": {
                            "provider_connection_id": connection_id,
                            "provider_source_context_id": psc_id,
                            "broker_account_id": None,
                            "broker_server": broker_server,
                            "provider_id": provider,
                            "connection_account_count": 0,
                        },
                    })
                    continue

                # A single Provider Connection may control several broker
                # accounts. Each discovered account is a distinct parent so
                # investigators cannot accidentally select another account's
                # evidence merely because the connection is shared.
                account_count = len(normalized_accounts)
                for account, account_id in normalized_accounts:
                    account_name = str(account.get("account_name") or account.get("name") or connection_name or "Broker account").strip()
                    account_type = str(account.get("account_type") or "").strip()
                    currency = str(account.get("currency") or account.get("account_currency") or "").strip()
                    platform = str(account.get("platform") or engine or "").strip()
                    safe_name = account_name
                    for private_value in (account_id, connection_id):
                        if len(private_value) >= 3:
                            safe_name = re.sub(re.escape(private_value), "[redacted]", safe_name, flags=re.IGNORECASE)
                    safe_name = re.sub(
                        r"(?<![A-Za-z0-9])\d{5,}(?![A-Za-z0-9])",
                        lambda match: "••••" + match.group(0)[-4:],
                        safe_name,
                    )
                    safe_suffix = "••••" + account_id[-4:] if len(account_id) >= 4 else "••••"
                    label = " · ".join(part for part in (
                        provider, safe_name, platform, environment,
                        account_type, currency, safe_suffix,
                    ) if part)[:180]
                    parents.append({
                        "source_category": category,
                        "parent_key": ["provider_account", connection_id, account_id],
                        "label": label or "Broker account",
                        "provider_name": provider or None,
                        "match": {
                            "provider_connection_id": connection_id,
                            "provider_source_context_id": psc_id,
                            "broker_account_id": account_id,
                            "broker_server": broker_server,
                            "provider_id": provider,
                            "connection_account_count": account_count,
                        },
                    })
            # Account identifiers are not globally unique. Record how many
            # Provider Connection parents expose each account identity so a
            # Registry record without connection/PSC provenance cannot be
            # ambiguously linked to multiple parents.
            account_identity_counts: dict[str, int] = {}
            for parent in parents:
                parent_match = parent.get("match") if isinstance(parent.get("match"), Mapping) else {}
                account_identity = str(parent_match.get("broker_account_id") or "").strip().casefold()
                if account_identity:
                    account_identity_counts[account_identity] = account_identity_counts.get(account_identity, 0) + 1
            for parent in parents:
                parent_match = parent.get("match") if isinstance(parent.get("match"), dict) else None
                if parent_match is not None:
                    account_identity = str(parent_match.get("broker_account_id") or "").strip().casefold()
                    parent_match["workspace_account_identity_count"] = account_identity_counts.get(account_identity, 0)
            return parents

        if category == "BROKER_REPORTS":
            from app.services.provider_connections.service import provider_connections_service

            # Provider Reporting connections are governed projections inside the
            # canonical Provider Connection configuration. Prefer the same narrow
            # workspace catalogue used by Broker Accounts, avoiding hydration of
            # full connection domain objects/statistics for this selector.
            persistence = provider_connections_service.persistence
            catalogue_reader = getattr(persistence, "workspace_source_catalogue", None)
            if callable(catalogue_reader):
                reporting_connections: list[dict[str, Any]] = []
                source_connections = catalogue_reader(int(workspace_id))
                for connection in source_connections:
                    if not isinstance(connection, Mapping):
                        continue
                    if int(connection.get("workspace_id") or -1) != int(workspace_id):
                        continue
                    configuration = connection.get("configuration")
                    if not isinstance(configuration, Mapping):
                        continue
                    reporting_state = configuration.get("provider_reporting")
                    if not isinstance(reporting_state, Mapping):
                        continue
                    configured = reporting_state.get("connections")
                    if not isinstance(configured, Mapping):
                        continue
                    provider_connection_id = str(connection.get("id") or "").strip()
                    for reporting_connection_id, item in configured.items():
                        if not isinstance(item, Mapping):
                            continue
                        reporting_connections.append({
                            **dict(item),
                            "connection_id": str(item.get("connection_id") or reporting_connection_id),
                            "provider_connection_id": provider_connection_id,
                            "workspace_id": int(workspace_id),
                        })
            else:
                # Compatibility for in-memory/legacy persistence implementations.
                from app.services.provider_reporting_engine.connection_service import ProviderReportingConnectionService
                reporting_connections = ProviderReportingConnectionService().list(workspace_id=int(workspace_id))

            for reporting in reporting_connections:
                if int(reporting.get("workspace_id") or -1) != int(workspace_id):
                    continue
                reporting_id = str(reporting.get("connection_id") or "").strip()
                provider_connection_id = str(reporting.get("provider_connection_id") or "").strip()
                if not reporting_id or not provider_connection_id:
                    continue
                provider_id = str(reporting.get("provider_id") or "Provider").strip()
                account_id = str(reporting.get("provider_account_id") or "").strip() or None
                status = str(reporting.get("status") or "").strip()
                health = str(reporting.get("health") or "").strip()
                label = " · ".join(part for part in (provider_id, "Reporting connection", status, health) if part)[:180]
                parents.append({
                    "source_category": category,
                    "parent_key": ["provider_reporting_connection", reporting_id],
                    "label": label or "Broker reporting connection",
                    "provider_name": provider_id or None,
                    "match": {
                        "reporting_connection_id": reporting_id,
                        "provider_connection_id": provider_connection_id,
                        "provider_account_id": account_id,
                        "provider_id": provider_id,
                    },
                })
            # Provider Reporting may expose more than one reporting connection
            # for the same Provider Connection. A report that has no explicit
            # reporting-connection identity may fall back to the provider
            # connection only when that source maps to exactly one parent.
            reporting_parent_counts: dict[str, int] = {}
            for parent in parents:
                parent_match = parent.get("match") if isinstance(parent.get("match"), Mapping) else {}
                connection_identity = str(parent_match.get("provider_connection_id") or "").strip().casefold()
                if connection_identity:
                    reporting_parent_counts[connection_identity] = reporting_parent_counts.get(connection_identity, 0) + 1
            for parent in parents:
                parent_match = parent.get("match") if isinstance(parent.get("match"), dict) else None
                if parent_match is not None:
                    connection_identity = str(parent_match.get("provider_connection_id") or "").strip().casefold()
                    parent_match["provider_connection_reporting_parent_count"] = reporting_parent_counts.get(connection_identity, 0)
            return parents

        if category == "IEC":
            from app.services.institutional_evidence_connectivity.persistence import SQLAlchemyTopologyRepository
            from app.services.institutional_evidence_connectivity.institutional_system_repository import IECInstitutionalSystemRepository

            topology = SQLAlchemyTopologyRepository()
            system_repository = IECInstitutionalSystemRepository()
            profiles = topology.list_profiles(int(workspace_id))
            # Avoid one topology-node query and one system-connection query per
            # profile. The batched readers preserve workspace scoping and use
            # the same request-propagated RLS context as the legacy readers.
            all_nodes_reader = getattr(topology, "list_nodes_for_workspace", None)
            all_systems_reader = getattr(system_repository, "list_for_workspace", None)
            all_nodes = all_nodes_reader(int(workspace_id)) if callable(all_nodes_reader) else None
            all_systems = all_systems_reader(int(workspace_id)) if callable(all_systems_reader) else None
            nodes_by_profile: dict[str, list[Any]] = {}
            systems_by_profile: dict[str, list[Any]] = {}
            if all_nodes is not None:
                for node in all_nodes:
                    node_profile_id = str(getattr(node, "institutional_profile_id", "") or "").strip()
                    if node_profile_id:
                        nodes_by_profile.setdefault(node_profile_id, []).append(node)
            if all_systems is not None:
                for system in all_systems:
                    system_profile_id = str(system.get("institutional_profile_id") or "").strip() if isinstance(system, Mapping) else str(getattr(system, "institutional_profile_id", "") or "").strip()
                    if system_profile_id:
                        systems_by_profile.setdefault(system_profile_id, []).append(system)

            for profile in profiles:
                profile_id = str(getattr(profile, "institutional_profile_id", "") or "").strip()
                if not profile_id or int(getattr(profile, "workspace_id", -1)) != int(workspace_id):
                    continue
                profile_name = str(getattr(profile, "legal_name", "") or "Institution").strip()
                nodes = nodes_by_profile.get(profile_id, []) if all_nodes is not None else topology.list_nodes(int(workspace_id), profile_id)
                node_by_id = {
                    str(getattr(node, "source_node_id", "")): node
                    for node in nodes
                }
                systems = systems_by_profile.get(profile_id, []) if all_systems is not None else system_repository.list(int(workspace_id), profile_id)
                for system in systems:
                    if isinstance(system, Mapping):
                        system_value = system.get
                    else:
                        system_value = lambda key, default=None: getattr(system, key, default)
                    system_id = str(system_value("system_connection_id") or "").strip()
                    node_id = str(system_value("source_node_id") or "").strip()
                    if not system_id or not node_id:
                        continue
                    node = node_by_id.get(node_id)
                    if node is None:
                        continue
                    psc_id = str(system_value("psc_id") or getattr(node, "psc_id", "") or "").strip() or None
                    node_label = str(getattr(node, "source_label", "") or getattr(node, "source_category", "Source node")).strip()
                    system_name = str(system_value("system_name") or "Institutional system").strip()
                    vendor = str(system_value("vendor_name") or "").strip()
                    state = str(system_value("state") or "").strip()
                    label = " · ".join(part for part in (profile_name, node_label, system_name, vendor, state) if part)[:180]
                    parents.append({
                        "source_category": category,
                        "parent_key": ["iec_system_connection", profile_id, node_id, system_id],
                        "label": label or "Institutional system connection",
                        "provider_name": profile_name or None,
                        "match": {
                            "institutional_profile_id": profile_id,
                            "source_node_id": node_id,
                            "psc_id": psc_id,
                            "system_connection_id": system_id,
                        },
                    })
            return parents

        raise ValueError("Source category must be BROKER_ACCOUNTS, BROKER_REPORTS or IEC")

    @classmethod
    def _record_matches_parent(cls, record: Mapping[str, Any], parent: Mapping[str, Any], category: str) -> bool:
        provider, metadata, canonical, provenance = cls._record_sections(record)
        sections = (metadata, canonical, provenance)
        match = parent.get("match") if isinstance(parent.get("match"), Mapping) else {}

        if category == "BROKER_ACCOUNTS":
            named_values = cls._find_named_groups(sections, {
                "connection": ("provider_connection_id", "source_connection_id", "connection_id"),
                "psc": ("provider_source_context_id", "psc_id", "source_context_id"),
                "account": ("broker_account_id", "account_id", "account_number", "provider_account_id"),
                "server": ("broker_server", "server", "trade_server"),
            })
            named = lambda key: named_values.get(key)
            connection_id = str(match.get("provider_connection_id") or "")
            psc_id = str(match.get("provider_source_context_id") or "")
            account_id = str(match.get("broker_account_id") or "")
            broker_server = str(match.get("broker_server") or "")
            account_count = int(match.get("connection_account_count") or 0)
            workspace_account_identity_count = int(match.get("workspace_account_identity_count") or 1)
            explicit_connection = str(named("connection") or "").strip()
            explicit_psc = str(named("psc") or "").strip()
            record_account = str(provider.get("broker_account_id") or "").strip()
            if not record_account:
                record_account = str(named("account") or "").strip()
            record_server = str(provider.get("broker_server") or "").strip() or str(named("server") or "").strip()

            if account_id:
                # Account-specific parents must match the actual account and
                # must not contradict any available connection/source context.
                # Account numbers are not globally unique across brokers or
                # connections, so an identical login from another connection
                # must never be cross-linked into this parent.
                if record_account:
                    if record_account.casefold() != account_id.casefold():
                        return False
                    if connection_id and explicit_connection and explicit_connection.casefold() != connection_id.casefold():
                        return False
                    if psc_id and explicit_psc and explicit_psc.casefold() != psc_id.casefold():
                        return False
                    if broker_server and record_server and record_server.casefold() != broker_server.casefold():
                        return False
                    if workspace_account_identity_count > 1:
                        has_exact_connection = bool(
                            connection_id and explicit_connection
                            and explicit_connection.casefold() == connection_id.casefold()
                        )
                        has_exact_psc = bool(
                            psc_id and explicit_psc and explicit_psc.casefold() == psc_id.casefold()
                        )
                        if not (has_exact_connection or has_exact_psc):
                            return False
                    return True
                # Compatibility fallback is safe only when the parent is the
                # sole discovered account on that Provider Connection.
                if account_count == 1:
                    return bool(
                        (connection_id and explicit_connection == connection_id)
                        or (psc_id and explicit_psc == psc_id)
                    )
                return False

            # Connection-only parent means no provider account identity has
            # been discovered. It can match connection-level evidence only.
            return bool(
                (connection_id and explicit_connection == connection_id)
                or (psc_id and explicit_psc == psc_id)
            )

        if category == "BROKER_REPORTS":
            named_values = cls._find_named_groups(sections, {
                "reporting": ("reporting_connection_id", "provider_reporting_connection_id", "report_connection_id"),
                "provider_connection": ("provider_connection_id", "source_provider_connection_id"),
                "account": ("broker_account_id", "account_id", "provider_account_id"),
                "report_identity": ("report_id", "provider_report_id", "report_acquisition_id", "report_type", "report_name"),
                "adapter_family": ("source_adapter_family", "dispatch_family", "acquisition_type"),
            })
            named = lambda key: named_values.get(key)
            reporting_id = str(match.get("reporting_connection_id") or "")
            provider_connection_id = str(match.get("provider_connection_id") or "")
            account_id = str(match.get("provider_account_id") or "")
            explicit_reporting = str(named("reporting") or "").strip()
            explicit_provider_connection = str(named("provider_connection") or "").strip()
            explicit_account = str(provider.get("broker_account_id") or "").strip() or str(named("account") or "").strip()
            if explicit_reporting:
                if reporting_id and explicit_reporting.casefold() != reporting_id.casefold():
                    return False
                if provider_connection_id and explicit_provider_connection and explicit_provider_connection.casefold() != provider_connection_id.casefold():
                    return False
                if account_id and explicit_account and explicit_account.casefold() != account_id.casefold():
                    return False
                if reporting_id and explicit_reporting.casefold() == reporting_id.casefold():
                    return True
            has_report_identity = bool(named("report_identity")) or "REPORT" in str(named("adapter_family") or "").upper()
            provider_connection_reporting_parent_count = int(
                match.get("provider_connection_reporting_parent_count") or 1
            )
            if (
                provider_connection_id
                and explicit_provider_connection
                and explicit_provider_connection.casefold() == provider_connection_id.casefold()
                and has_report_identity
                and provider_connection_reporting_parent_count == 1
            ):
                return True
            # Account identity alone cannot establish which reporting connection
            # produced a report. Require a reporting-connection ID or an
            # unambiguous, exact Provider Connection association.
            return False

        if category == "IEC":
            named_values = cls._find_named_groups(sections, {
                "profile": ("institutional_profile_id", "iec_profile_id"),
                "system": ("institutional_source_connection_id", "system_connection_id", "institutional_source_system_id"),
                "node": ("source_node_id", "institutional_source_node_id"),
                "psc": ("psc_id", "provider_source_context_id"),
            })
            profile_id = str(match.get("institutional_profile_id") or "")
            node_id = str(match.get("source_node_id") or "")
            psc_id = str(match.get("psc_id") or "")
            system_id = str(match.get("system_connection_id") or "")
            record_profile = str(named_values.get("profile") or "").strip()
            if record_profile and profile_id and record_profile != profile_id:
                return False
            record_system = str(named_values.get("system") or "").strip()
            record_node = str(named_values.get("node") or "").strip()
            record_psc = str(named_values.get("psc") or "").strip()
            # Refuse contradictory topology descriptors even when one other
            # identifier happens to match. This prevents same-named or stale
            # nodes/systems from crossing institutional profile boundaries.
            if node_id and record_node and record_node != node_id:
                return False
            if psc_id and record_psc and record_psc != psc_id:
                return False
            if system_id and record_system == system_id:
                return True
            return bool((node_id and record_node == node_id) or (psc_id and record_psc == psc_id))

        return False

    def _source_parent_options_scoped(self, workspace_id: int, category: str, limit: int) -> list[dict[str, Any]]:
        parents = self._load_authoritative_source_parents(workspace_id, category)

        # Validate and de-duplicate the owning-domain catalogue before touching
        # the Evidence Registry. When no eligible parent exists, a Registry
        # scan cannot add a selectable source: it only hydrates every Registry
        # row in the workspace and was the cause of avoidable source-selector
        # latency for empty Broker Accounts / IEC catalogues.
        eligible_parents: list[Mapping[str, Any]] = []
        seen: set[str] = set()
        for parent in parents:
            if not isinstance(parent, Mapping):
                continue
            parent_category = str(parent.get("source_category") or category).upper()
            parent_key = parent.get("parent_key")
            if parent_category != category or parent_key in (None, "", []):
                continue
            parent_ref = self._opaque_parent_ref(workspace_id, category, parent_key)
            if parent_ref in seen:
                continue
            eligible_parents.append(parent)
            seen.add(parent_ref)

        if not eligible_parents:
            logger.info(
                "IIS_SOURCE_PARENT_DISCOVERY_EMPTY workspace_id=%s source_category=%s registry_scan=skipped",
                workspace_id,
                category,
            )
            return []

        # Parent discovery belongs to the owning source catalogues. It must not
        # hydrate or scan canonical Registry rows merely to decorate a dropdown.
        # Exact evidence counts are not returned here because calculating them
        # requires the same potentially expensive per-record lineage matching
        # that the Registry search endpoint performs. Counts are established by
        # the filtered search result instead.
        options: list[dict[str, Any]] = []
        for parent in eligible_parents:
            parent_key = parent.get("parent_key")
            parent_ref = self._opaque_parent_ref(workspace_id, category, parent_key)
            options.append({
                "parent_ref": parent_ref,
                "label": str(parent.get("label") or "Evidence source")[:180],
                "source_category": category,
                "provider_name": str(parent.get("provider_name") or "")[:160] or None,
                "record_count": None,
                "latest_registered_at": None,
            })

        options.sort(key=lambda item: (str(item.get("label") or "").casefold(), str(item.get("parent_ref") or "")))
        return options[:limit]

    def list_source_parents(self, *, workspace_id: int, source_category: str, limit: int = 100) -> list[dict[str, Any]]:
        category = str(source_category or "").strip().upper()
        if category not in {"BROKER_ACCOUNTS", "BROKER_REPORTS", "IEC"}:
            raise ValueError("Source category must be BROKER_ACCOUNTS, BROKER_REPORTS or IEC")
        if isinstance(limit, bool) or not 1 <= int(limit) <= 200:
            raise ValueError("Source parent limit must be between 1 and 200")
        started = perf_counter()
        try:
            with self._workspace_scope(
                workspace_id,
                required=(self.source_parent_catalogue is None or self._default_search),
            ):
                options = self._source_parent_options_scoped(int(workspace_id), category, int(limit))
                logger.info(
                    "TTL_PERF event=iis_source_parent_catalogue workspace_id=%s category=%s parent_count=%d elapsed_ms=%.3f",
                    workspace_id, category, len(options), (perf_counter() - started) * 1000.0,
                )
                return options
        except (ValueError, EvidenceRegistryUnavailable):
            raise
        except Exception as exc:
            logger.exception(
                "IIS_SOURCE_PARENT_CATALOGUE_FAILED workspace_id=%s source_category=%s",
                workspace_id,
                category,
            )
            raise EvidenceRegistryUnavailable("TTL source-parent catalogue could not be loaded") from exc

    def search_discovery_candidates(
        self, *, workspace_id: int, query: str = "", evidence_type: str | None = None,
        exclude_evidence_type: str | None = None, source_category: str = "ALL",
        parent_source_ref: str | None = None, requirement: Mapping[str, Any] | None = None,
        limit: int = 25, offset: int = 0, cursor: str | None = None,
        direction: str = "next",
    ) -> dict[str, Any]:
        """Run Registry discovery inside the authenticated request's verified RLS scope."""
        normalized_query = str(query or "").strip()
        exact_id_query = bool(
            normalized_query
            and (normalized_query.upper().startswith("CE-") or normalized_query.lower().startswith("ttl-evidence:"))
        )
        requires_verified_scope = (
            (self._default_lookup if exact_id_query else self._default_search)
            or (bool(parent_source_ref) and self.source_parent_catalogue is None)
        )
        try:
            with self._workspace_scope(workspace_id, required=requires_verified_scope):
                normalized_query = str(query or "").strip()
                exact_id_query = bool(
                    normalized_query
                    and (normalized_query.upper().startswith("CE-") or normalized_query.lower().startswith("ttl-evidence:"))
                )
                # Exact ID reads remain direct workspace+primary-key lookups.
                # The cursor path is used for normal discovery when the adapter
                # is backed by the production Registry persistence reader.
                if not exact_id_query and (self._default_discovery_page or self.discovery_page is not None):
                    return self._search_discovery_candidates_cursor_scoped(
                        workspace_id=workspace_id, query=query, evidence_type=evidence_type,
                        exclude_evidence_type=exclude_evidence_type, source_category=source_category,
                        parent_source_ref=parent_source_ref, requirement=requirement,
                        limit=limit, offset=offset, cursor=cursor, direction=direction,
                    )
                legacy_result = self._search_discovery_candidates_scoped(
                    workspace_id=workspace_id, query=query, evidence_type=evidence_type,
                    exclude_evidence_type=exclude_evidence_type, source_category=source_category,
                    parent_source_ref=parent_source_ref, requirement=requirement,
                    limit=limit, offset=offset,
                )
                legacy_pagination = legacy_result.get("pagination")
                if isinstance(legacy_pagination, dict) and "has_next" not in legacy_pagination:
                    has_next = bool(legacy_pagination.get("has_more"))
                    legacy_pagination.update({
                        "has_next": has_next,
                        "has_previous": bool(offset > 0),
                        "next_cursor": None,
                        "previous_cursor": None,
                    })
                return legacy_result
        except (ValueError, EvidenceRegistryUnavailable):
            raise
        except Exception as exc:
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry discovery failed") from exc

    @staticmethod
    def _discovery_filter_fingerprint(
        *, workspace_id: int, query: str, evidence_type: str | None,
        exclude_evidence_type: str | None, source_category: str,
        parent_source_ref: str | None, requirement: Mapping[str, Any] | None,
        limit: int,
    ) -> str:
        material = {
            "workspace_id": int(workspace_id),
            "query": str(query or "").strip(),
            "evidence_type": str(evidence_type or "").strip().upper(),
            "exclude_evidence_type": str(exclude_evidence_type or "").strip().upper(),
            "source_category": str(source_category or "ALL").strip().upper(),
            "parent_source_ref": str(parent_source_ref or ""),
            "requirement": requirement or {},
            "limit": int(limit),
        }
        canonical = json.dumps(material, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _encode_discovery_cursor(
        *, workspace_id: int, filter_fingerprint: str, record: Mapping[str, Any],
    ) -> str:
        registered_at = record.get("registered_at")
        if isinstance(registered_at, datetime):
            registered_at_value = registered_at.isoformat()
        else:
            registered_at_value = str(registered_at or "")
        canonical_id = str(record.get("canonical_evidence_id") or "").strip()
        if not registered_at_value or not canonical_id:
            raise EvidenceRegistryUnavailable("Registry returned an incomplete keyset pagination identity")
        payload = {
            "v": 1,
            "workspace_id": int(workspace_id),
            "filter": filter_fingerprint,
            "registered_at": registered_at_value,
            "canonical_evidence_id": canonical_id,
        }
        encoded = base64.urlsafe_b64encode(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        return encoded.rstrip("=")

    @staticmethod
    def _decode_discovery_cursor(
        token: str, *, workspace_id: int, filter_fingerprint: str,
    ) -> tuple[datetime, str]:
        if not isinstance(token, str) or not token or len(token) > 2048:
            raise ValueError("Registry pagination cursor is invalid")
        try:
            padded = token + ("=" * (-len(token) % 4))
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if (
                not isinstance(payload, Mapping)
                or payload.get("v") != 1
                or int(payload.get("workspace_id") or -1) != int(workspace_id)
                or payload.get("filter") != filter_fingerprint
            ):
                raise ValueError("Registry pagination cursor does not match the current workspace or filters")
            registered_at = datetime.fromisoformat(str(payload.get("registered_at") or ""))
            if registered_at.tzinfo is None or registered_at.utcoffset() is None:
                registered_at = registered_at.replace(tzinfo=timezone.utc)
            canonical_id = str(payload.get("canonical_evidence_id") or "").strip()
            if not canonical_id or len(canonical_id) > 256:
                raise ValueError("Registry pagination cursor has an invalid evidence identity")
            return registered_at, canonical_id
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Registry pagination cursor is malformed") from exc

    def _read_registry_discovery_page(self, **kwargs: Any) -> list[dict[str, Any]]:
        if self.discovery_page is not None:
            result = self.discovery_page(**kwargs)
        else:
            from app.services.evidence_registry_v2.persistence.database import (
                database_evidence_registry_persistence,
            )
            result = database_evidence_registry_persistence.workspace_discovery_records_page(**kwargs)
        if not isinstance(result, (list, tuple)):
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry returned an invalid discovery page")
        return [dict(item) for item in result if isinstance(item, Mapping)]

    def _search_discovery_candidates_cursor_scoped(
        self, *, workspace_id: int, query: str = "", evidence_type: str | None = None,
        exclude_evidence_type: str | None = None, source_category: str = "ALL",
        parent_source_ref: str | None = None, requirement: Mapping[str, Any] | None = None,
        limit: int = 25, offset: int = 0, cursor: str | None = None,
        direction: str = "next",
    ) -> dict[str, Any]:
        """Filter in bounded Registry DB pages and return an opaque keyset page.

        The database applies workspace, lifecycle, identity, category, parent and
        searchable-descriptor prefilters. The existing Python eligibility,
        parent-lineage and requirement-relevance rules remain authoritative and
        are applied before a result is admitted to the requested page.
        """
        normalized_query = str(query or "").strip()
        if len(normalized_query) > 120 or (normalized_query and len(normalized_query) < 2):
            raise ValueError("Registry search query must be empty or contain 2 to 120 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 25:
            raise ValueError("Registry candidate limit must be between 1 and 25")
        if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 5000:
            raise ValueError("Registry candidate offset must be between 0 and 5000")
        if direction not in {"next", "previous"}:
            raise ValueError("Registry pagination direction must be next or previous")
        if cursor and offset:
            raise ValueError("Registry cursor pagination cannot be combined with a non-zero offset")
        if direction == "previous" and not cursor:
            raise ValueError("A previous-page request requires a Registry cursor")

        category = str(source_category or "ALL").strip().upper()
        if category not in {"ALL", "BROKER_ACCOUNTS", "BROKER_REPORTS", "IEC"}:
            raise ValueError("Unsupported Registry source category")
        wanted_type = str(evidence_type or "").strip().upper() or None
        excluded_type = str(exclude_evidence_type or "").strip().upper() or None
        if wanted_type and excluded_type and wanted_type == excluded_type:
            raise ValueError("evidence_type and exclude_evidence_type cannot be the same")

        selected_parent: Mapping[str, Any] | None = None
        if parent_source_ref:
            if category == "ALL":
                raise ValueError("A parent source can only be used with its matching source category.")
            parents = self._load_authoritative_source_parents(int(workspace_id), category)
            selected_parent = next((
                parent for parent in parents
                if isinstance(parent, Mapping)
                and self._opaque_parent_ref(workspace_id, category, parent.get("parent_key")) == str(parent_source_ref)
            ), None)
            if selected_parent is None:
                raise ValueError("Selected parent source is no longer available to this workspace. Refresh the source list.")

        fingerprint = self._discovery_filter_fingerprint(
            workspace_id=workspace_id,
            query=normalized_query,
            evidence_type=wanted_type,
            exclude_evidence_type=excluded_type,
            source_category=category,
            parent_source_ref=parent_source_ref,
            requirement=requirement,
            limit=limit,
        )
        cursor_registered_at: datetime | None = None
        cursor_evidence_id: str | None = None
        if cursor:
            cursor_registered_at, cursor_evidence_id = self._decode_discovery_cursor(
                cursor, workspace_id=workspace_id, filter_fingerprint=fingerprint,
            )

        parent_match = selected_parent.get("match") if isinstance(selected_parent, Mapping) else None
        parent_values: list[str] = []
        if isinstance(parent_match, Mapping):
            # Restrict the SQL candidate prefilter to the actual parent identity
            # fields. Broad display descriptors such as provider_name/provider_id
            # would match most of a broker's Registry and defeat source scoping.
            parent_identity_keys = {
                "BROKER_ACCOUNTS": (
                    "provider_connection_id", "provider_source_context_id",
                    "broker_account_id", "broker_server",
                ),
                "BROKER_REPORTS": (
                    "reporting_connection_id", "provider_connection_id",
                    "provider_account_id",
                ),
                "IEC": (
                    "institutional_profile_id", "source_node_id", "psc_id",
                    "system_connection_id", "provider_source_context_id",
                ),
            }.get(category, ())
            for key in parent_identity_keys:
                value = parent_match.get(key)
                if isinstance(value, str) and value.strip():
                    parent_values.append(value.strip())
        parent_values = list(dict.fromkeys(parent_values))

        batch_size = self.DISCOVERY_DB_BATCH_SIZE_INITIAL
        max_batch_size_used = batch_size
        scan_started = perf_counter()
        scanned_rows = 0
        db_rows_fetched = 0
        eligible_matches_seen = 0
        db_page_count = 0
        db_fetch_seconds = 0.0
        rejection_counts = {
            "invalid_or_duplicate": 0,
            "ineligible": 0,
            "query_mismatch": 0,
            "parent_mismatch": 0,
            "category_mismatch": 0,
            "evidence_type_mismatch": 0,
            "requirement_mismatch": 0,
        }
        seen: set[str] = set()
        matches: list[dict[str, Any]] = []
        extra_match_found = False
        exhausted = False
        exact_filtered_reason: str | None = None

        while True:
            page_fetch_started = perf_counter()
            try:
                batch = self._read_registry_discovery_page(
                    workspace_id=int(workspace_id),
                    limit=batch_size,
                    cursor_registered_at=cursor_registered_at,
                    cursor_evidence_id=cursor_evidence_id,
                    direction=direction,
                    evidence_type=wanted_type,
                    exclude_evidence_type=excluded_type,
                    source_category=category,
                    search_query=normalized_query,
                    parent_match_values=parent_values,
                )
            except Exception as exc:
                logger.exception(
                    "IIS_REGISTRY_DISCOVERY_DB_PAGE_FAILED workspace_id=%s source_category=%s direction=%s",
                    workspace_id, category, direction,
                )
                raise EvidenceRegistryUnavailable("Canonical Evidence Registry filtered discovery failed") from exc
            finally:
                db_page_count += 1
                db_fetch_seconds += perf_counter() - page_fetch_started

            if not batch:
                exhausted = True
                break
            db_rows_fetched += len(batch)

            eligible_before_batch = eligible_matches_seen
            for record in batch:
                scanned_rows += 1
                cursor_registered_at = record.get("registered_at")
                if isinstance(cursor_registered_at, str):
                    try:
                        cursor_registered_at = datetime.fromisoformat(cursor_registered_at.replace("Z", "+00:00"))
                    except ValueError:
                        cursor_registered_at = None
                cursor_evidence_id = str(record.get("canonical_evidence_id") or "").strip()

                if not cursor_evidence_id or cursor_evidence_id in seen:
                    rejection_counts["invalid_or_duplicate"] += 1
                    continue
                eligible, _eligibility_reason = self._eligible_record(record, workspace_id)
                if not eligible:
                    rejection_counts["ineligible"] += 1
                    continue
                if normalized_query and not self._matches_registry_query(record, normalized_query):
                    rejection_counts["query_mismatch"] += 1
                    continue

                raw_type = str(record.get("evidence_type") or "UNKNOWN").upper()
                if selected_parent is not None:
                    if not self._record_matches_parent(record, selected_parent, category):
                        rejection_counts["parent_mismatch"] += 1
                        continue
                    # An exact authoritative parent relationship takes
                    # precedence over optional display-category inference.
                    # Avoid walking the same JSON descriptor graph a second
                    # time just to derive a category that is already known.
                    record_category = category
                else:
                    record_category = self._source_category(record)
                    if category != "ALL" and record_category != category:
                        rejection_counts["category_mismatch"] += 1
                        continue

                if wanted_type and raw_type != wanted_type:
                    rejection_counts["evidence_type_mismatch"] += 1
                    continue
                if excluded_type and raw_type == excluded_type:
                    rejection_counts["evidence_type_mismatch"] += 1
                    continue
                if category != "ALL" and record_category != category:
                    rejection_counts["category_mismatch"] += 1
                    continue

                summary = self._summary_fields(record)
                if requirement is not None:
                    relevance_assessment = self._assess_relevance_detail(record, requirement, source_category=record_category)
                    relevance_state = str(relevance_assessment["state"])
                    relevance_reasons = list(relevance_assessment["reasons"])
                    if relevance_state == "NOT_MATCH":
                        rejection_counts["requirement_mismatch"] += 1
                        continue
                else:
                    relevance_assessment = None
                    relevance_state, relevance_reasons = "NOT_EVALUATED", [
                        "No evidence requirement was supplied for this lookup."
                    ]

                candidate = {
                    "canonical_evidence_id": cursor_evidence_id,
                    "evidence_type": raw_type,
                    "evidence_version": int(record.get("evidence_version") or 0),
                    "lifecycle": str(record.get("lifecycle") or "UNKNOWN").upper(),
                    "registered_at": str(record.get("registered_at") or "") or None,
                    "provider_name": summary["provider_name"],
                    "provider_platform": summary["provider_platform"],
                    "broker_server": summary["broker_server"],
                    "source_category": record_category,
                    "source_label": self._source_parent_label(record, record_category) if record_category != "OTHER" else (summary["provider_name"] or "Other registered source"),
                    "title": summary["title"],
                    "summary": summary["summary"] or f"{raw_type.replace('_', ' ').title()} registered by {summary['provider_name'] or 'an authorized source'}.",
                    "period_start": summary["period_start"],
                    "period_end": summary["period_end"],
                    "record_count": summary["record_count"],
                    "relevance_state": relevance_state,
                    "relevance_reasons": relevance_reasons,
                    "relevance_assessment": relevance_assessment,
                    "can_select": True,
                }

                seen.add(cursor_evidence_id)
                if eligible_matches_seen < offset:
                    # Compatibility for older offset-based callers. New UI
                    # requests use opaque cursors and do not pay this skip cost.
                    eligible_matches_seen += 1
                    continue
                eligible_matches_seen += 1
                matches.append(candidate)
                if len(matches) > limit:
                    extra_match_found = True
                    break

            if extra_match_found:
                break
            if len(batch) < batch_size:
                exhausted = True
                break

            # A complete batch that yields few eligible candidates is a sign
            # that the next bounded read should be larger. Conversely, a
            # dense batch should shrink the next read to avoid hydrating many
            # unused JSON descriptors. Adaptive limits affect only the DB
            # read size; cursor identity, eligibility semantics and the 25-row
            # user-facing page remain unchanged.
            batch_eligible = eligible_matches_seen - eligible_before_batch
            candidate_yield = batch_eligible / max(1, len(batch))
            if candidate_yield < self.DISCOVERY_DB_LOW_YIELD_THRESHOLD:
                batch_size = min(self.DISCOVERY_DB_BATCH_SIZE_MAX, batch_size * 2)
            elif candidate_yield > self.DISCOVERY_DB_HIGH_YIELD_THRESHOLD:
                batch_size = max(self.DISCOVERY_DB_BATCH_SIZE_MIN, batch_size // 2)
            max_batch_size_used = max(max_batch_size_used, batch_size)

        page_records = matches[:limit]
        # Previous-page database scans are returned oldest-to-newest so their
        # limit selects the nearest preceding page. Restore the UI's stable
        # newest-first order before building the page cursors.
        if direction == "previous":
            page_records.reverse()
        has_previous = (bool(cursor) or offset > 0) if direction == "next" else extra_match_found
        has_next = extra_match_found if direction == "next" else bool(cursor)
        if not page_records:
            has_previous = False
            has_next = False

        previous_cursor = None
        next_cursor = None
        if page_records and has_previous:
            previous_cursor = self._encode_discovery_cursor(
                workspace_id=workspace_id,
                filter_fingerprint=fingerprint,
                record={
                    "registered_at": page_records[0]["registered_at"],
                    "canonical_evidence_id": page_records[0]["canonical_evidence_id"],
                },
            )
        if page_records and has_next:
            next_cursor = self._encode_discovery_cursor(
                workspace_id=workspace_id,
                filter_fingerprint=fingerprint,
                record={
                    "registered_at": page_records[-1]["registered_at"],
                    "canonical_evidence_id": page_records[-1]["canonical_evidence_id"],
                },
            )

        total_elapsed_seconds = perf_counter() - scan_started
        elapsed_ms = total_elapsed_seconds * 1000.0
        db_fetch_ms = db_fetch_seconds * 1000.0
        application_ms = max(0.0, (total_elapsed_seconds - db_fetch_seconds) * 1000.0)
        candidate_yield_pct = (eligible_matches_seen / db_rows_fetched * 100.0) if db_rows_fetched else 0.0
        unused_db_rows = max(0, db_rows_fetched - scanned_rows)
        logger.info(
            "TTL_PERF event=iis_registry_discovery_page workspace_id=%s category=%s direction=%s "
            "db_pages=%d db_fetch_ms=%.3f application_filter_ms=%.3f db_rows_fetched=%d "
            "scanned_rows=%d unused_db_rows=%d max_db_batch_size=%d "
            "candidate_yield_pct=%.2f eligible_seen=%d returned=%d extra_candidate=%s "
            "reject_invalid_or_duplicate=%d reject_ineligible=%d reject_query=%d "
            "reject_parent=%d reject_category=%d reject_type=%d reject_requirement=%d "
            "elapsed_ms=%.3f exhausted=%s",
            workspace_id, category, direction, db_page_count, db_fetch_ms, application_ms,
            db_rows_fetched, scanned_rows, unused_db_rows, max_batch_size_used,
            candidate_yield_pct, eligible_matches_seen, len(page_records),
            extra_match_found, rejection_counts["invalid_or_duplicate"],
            rejection_counts["ineligible"], rejection_counts["query_mismatch"],
            rejection_counts["parent_mismatch"], rejection_counts["category_mismatch"],
            rejection_counts["evidence_type_mismatch"], rejection_counts["requirement_mismatch"],
            elapsed_ms, exhausted,
        )
        return {
            "records": page_records,
            "pagination": {
                "offset": offset if not cursor else None,
                "limit": limit,
                "total_records": None,
                "has_more": has_next,
                "has_next": has_next,
                "has_previous": has_previous,
                "next_cursor": next_cursor,
                "previous_cursor": previous_cursor,
                "scanned_rows": scanned_rows,
            },
            "search_status": "SUCCESS" if page_records else "NO_MATCHES",
            "exact_id_status": None,
            "exact_id_message": exact_filtered_reason,
            "source_category": category,
        }

    def _search_discovery_candidates_scoped(
        self, *, workspace_id: int, query: str = "", evidence_type: str | None = None,
        exclude_evidence_type: str | None = None, source_category: str = "ALL",
        parent_source_ref: str | None = None, requirement: Mapping[str, Any] | None = None,
        limit: int = 25, offset: int = 0,
    ) -> dict[str, Any]:
        normalized_query = str(query or "").strip()
        if len(normalized_query) > 120 or (normalized_query and len(normalized_query) < 2):
            raise ValueError("Registry search query must be empty or contain 2 to 120 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 25:
            raise ValueError("Registry candidate limit must be between 1 and 25")
        if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 5000:
            raise ValueError("Registry candidate offset must be between 0 and 5000")
        category = str(source_category or "ALL").strip().upper()
        if category not in {"ALL", "BROKER_ACCOUNTS", "BROKER_REPORTS", "IEC"}:
            raise ValueError("Unsupported Registry source category")
        wanted_type = str(evidence_type or "").strip().upper() or None
        excluded_type = str(exclude_evidence_type or "").strip().upper() or None
        if wanted_type and excluded_type and wanted_type == excluded_type:
            raise ValueError("evidence_type and exclude_evidence_type cannot be the same")

        exact_id_query = bool(
            normalized_query
            and (normalized_query.upper().startswith("CE-") or normalized_query.lower().startswith("ttl-evidence:"))
        )
        exact_record: Mapping[str, Any] | None = None
        exact_record_found = False
        exact_record_reason: str | None = None

        # Exact identity uses the Registry's direct workspace+primary-key read
        # first. It must not depend on the text-search projection or load every
        # workspace record merely to find a known canonical ID.
        if exact_id_query:
            direct_ids = list(dict.fromkeys((normalized_query, normalized_query.upper(), normalized_query.lower())))
            try:
                for direct_id in direct_ids:
                    exact_record = self.lookup(int(workspace_id), direct_id)
                    if isinstance(exact_record, Mapping):
                        break
            except Exception as exc:
                raise EvidenceRegistryUnavailable("Canonical Evidence Registry exact identity lookup failed") from exc
            if isinstance(exact_record, Mapping):
                exact_record_found = True
                exact_eligible, exact_record_reason = self._eligible_record(exact_record, workspace_id)
                if not exact_eligible:
                    exact_record_reason = exact_record_reason or "The exact Registry record is not eligible for a new IIS link."

        try:
            if exact_id_query:
                records = [exact_record] if isinstance(exact_record, Mapping) else []
                # Do not turn a direct not-found result into a text search. The
                # canonical workspace+ID read is the authoritative answer.
            else:
                # The legacy Registry text search only inspects a flat subset of
                # provider and metadata values. Fetch the current workspace's
                # Registry records and apply recursive descriptor/provenance
                # matching here; the payload itself is never returned to IIS.
                workspace_records = list(self.search(int(workspace_id), ""))
                records = [
                    record for record in workspace_records
                    if isinstance(record, Mapping) and self._matches_registry_query(record, normalized_query)
                ] if normalized_query else workspace_records
        except Exception as exc:
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry search failed") from exc
        if not isinstance(records, list):
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry returned an invalid search result")

        selected_parent: Mapping[str, Any] | None = None
        if parent_source_ref:
            if category == "ALL":
                raise ValueError("A parent source can only be used with its matching source category.")
            parents = self._load_authoritative_source_parents(int(workspace_id), category)
            selected_parent = next((
                parent for parent in parents
                if isinstance(parent, Mapping)
                and self._opaque_parent_ref(workspace_id, category, parent.get("parent_key")) == str(parent_source_ref)
            ), None)
            if selected_parent is None:
                raise ValueError("Selected parent source is no longer available to this workspace. Refresh the source list.")

        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        exact_filtered_reason: str | None = None
        for record in records:
            if not isinstance(record, Mapping):
                continue
            canonical_id = str(record.get("canonical_evidence_id") or "").strip()
            if not canonical_id or canonical_id in seen:
                continue
            eligible, eligibility_reason = self._eligible_record(record, workspace_id)
            if not eligible:
                if exact_id_query:
                    exact_record_reason = eligibility_reason
                continue
            raw_type = str(record.get("evidence_type") or "UNKNOWN").upper()
            record_category = self._source_category(record)
            if selected_parent is not None:
                parent_matches = self._record_matches_parent(record, selected_parent, category)
                if not parent_matches:
                    if exact_id_query:
                        exact_filtered_reason = "The exact record exists, but it is not associated with the selected authoritative parent source."
                    continue
                # Parent lineage from the owning source catalogue is stronger
                # than the optional Registry display-category projection.
                record_category = category
            elif category != "ALL" and record_category != category:
                if exact_id_query:
                    exact_filtered_reason = "The exact record exists, but it is outside the selected source category."
                continue
            if wanted_type and raw_type != wanted_type:
                if exact_id_query:
                    exact_filtered_reason = "The exact record exists but does not match the selected evidence-type filter."
                continue
            if excluded_type and raw_type == excluded_type:
                if exact_id_query:
                    exact_filtered_reason = "The exact record exists but is excluded by the selected evidence-type filter."
                continue
            if category != "ALL" and record_category != category:
                if exact_id_query:
                    exact_filtered_reason = "The exact record exists, but it is outside the selected source category."
                continue
            summary = self._summary_fields(record)
            if requirement is not None:
                relevance_assessment = self._assess_relevance_detail(record, requirement, source_category=record_category)
                relevance_state = str(relevance_assessment["state"])
                relevance_reasons = list(relevance_assessment["reasons"])
                if relevance_state == "NOT_MATCH":
                    if exact_id_query:
                        exact_filtered_reason = "The exact record exists, but its Registry metadata does not match the selected evidence requirement."
                    continue
            else:
                relevance_assessment = None
                relevance_state, relevance_reasons = "NOT_EVALUATED", ["No evidence requirement was supplied for this lookup."]
            candidate = {
                "canonical_evidence_id": canonical_id,
                "evidence_type": raw_type,
                "evidence_version": int(record.get("evidence_version") or 0),
                "lifecycle": str(record.get("lifecycle") or "UNKNOWN").upper(),
                "registered_at": str(record.get("registered_at") or "") or None,
                "provider_name": summary["provider_name"],
                "provider_platform": summary["provider_platform"],
                "broker_server": summary["broker_server"],
                "source_category": record_category,
                "source_label": self._source_parent_label(record, record_category) if record_category != "OTHER" else (summary["provider_name"] or "Other registered source"),
                "title": summary["title"],
                "summary": summary["summary"] or f"{raw_type.replace('_', ' ').title()} registered by {summary['provider_name'] or 'an authorized source'}.",
                "period_start": summary["period_start"],
                "period_end": summary["period_end"],
                "record_count": summary["record_count"],
                "relevance_state": relevance_state,
                "relevance_reasons": relevance_reasons,
                "relevance_assessment": relevance_assessment,
                "can_select": True,
            }
            candidates.append(candidate)
            seen.add(canonical_id)

        candidates.sort(key=lambda item: str(item.get("registered_at") or ""), reverse=True)
        total = len(candidates)
        page_records = candidates[offset:offset + limit]
        exact_status = None
        exact_message = exact_record_reason
        if exact_id_query:
            if any(item["canonical_evidence_id"].lower() == normalized_query.lower() for item in candidates):
                exact_status = "FOUND"
            elif exact_record_found and exact_record_reason:
                exact_status = "FOUND_BUT_NOT_ELIGIBLE"
            elif exact_record_found:
                exact_status = "FOUND_BUT_FILTERED"
                exact_message = exact_filtered_reason or "The exact record exists but does not match the current discovery filters."
            else:
                exact_status = "NOT_FOUND_IN_WORKSPACE"
                exact_message = "No exact canonical record with this ID was found in the current workspace's V2 Evidence Registry."
        return {
            "records": page_records,
            "pagination": {"offset": offset, "limit": limit, "total_records": total, "has_more": offset + len(page_records) < total},
            "search_status": "SUCCESS" if page_records else "NO_MATCHES",
            "exact_id_status": exact_status,
            "exact_id_message": exact_message,
            "source_category": category,
        }

    @staticmethod
    def _lineage_strings(value: Any, *, parent_key: str = "") -> set[str]:
        """Collect identifiers only from provenance fields explicitly describing lineage."""
        lineage_tokens = ("source", "input", "reference", "evidence", "derived", "lineage", "parent", "upstream")
        found: set[str] = set()
        if isinstance(value, Mapping):
            for key, child in value.items():
                key_text = str(key).lower()
                if any(token in key_text for token in lineage_tokens):
                    found.update(EvidenceRegistryAdapter._lineage_strings(child, parent_key=key_text))
                elif isinstance(child, (Mapping, list, tuple)):
                    found.update(EvidenceRegistryAdapter._lineage_strings(child, parent_key=parent_key))
        elif isinstance(value, (list, tuple)):
            for child in value:
                found.update(EvidenceRegistryAdapter._lineage_strings(child, parent_key=parent_key))
        elif isinstance(value, str) and any(token in parent_key for token in lineage_tokens):
            found.add(value.strip())
        return found

    def validate_derived_lineage(self, *, workspace_id: int, canonical_evidence_id: str,
                                 expected_version: int | None, required_input_ids: set[str]) -> RegistryEvidenceIdentity:
        """Verify a derived Registry artifact's own provenance names every declared input.

        The full source payload is inspected transiently and is never persisted in IIS.
        A missing lineage declaration fails closed; IIS does not manufacture lineage.
        """
        try:
            with self._workspace_scope(workspace_id, required=self._default_lookup):
                record = self.lookup(workspace_id, canonical_evidence_id)
        except Exception as exc:
            raise EvidenceRegistryUnavailable("Canonical Evidence Registry lookup failed") from exc
        if not isinstance(record, Mapping):
            raise KeyError("Canonical derived evidence record was not found in this workspace")
        provenance = record.get("provenance_payload") if isinstance(record.get("provenance_payload"), Mapping) else {}
        canonical = record.get("canonical_payload") if isinstance(record.get("canonical_payload"), Mapping) else {}
        metadata = record.get("metadata") if isinstance(record.get("metadata"), Mapping) else {}
        available = self._lineage_strings(provenance) | self._lineage_strings(canonical) | self._lineage_strings(metadata)
        missing = set(required_input_ids) - available
        if missing:
            raise EvidenceRegistryUnavailable(
                "Registry-derived artifact provenance does not identify every declared IIS input evidence ID"
            )
        return self.get_identity(workspace_id=workspace_id, canonical_evidence_id=canonical_evidence_id,
                                 expected_version=expected_version)


__all__ = ["EvidenceRegistryAdapter", "EvidenceRegistryUnavailable"]
