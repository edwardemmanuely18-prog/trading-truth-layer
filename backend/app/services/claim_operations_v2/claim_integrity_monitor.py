from __future__ import annotations

"""TTL V2 claim-scoped integrity monitoring.

This module is deliberately separate from IIS.  It performs deterministic,
claim-version-scoped integrity observation over already materialized canonical
Evidence Registry projections.  It does not open investigations, adjudicate
findings, or persist workspace-level scanner state.

Ownership boundary:
    Evidence Registry -> canonical evidence facts
    ClaimIntegrityMonitorV2 -> claim-scoped integrity observations
    DAS -> analytical interpretation of those observations
    TVS -> verification interpretation
    IIS -> future institutional investigation/adjudication
"""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Iterable, Mapping


class ClaimIntegrityMonitorV2:
    """Deterministic integrity observer for one canonical claim version."""

    VERSION = "2.0"
    SOURCE_ENGINE = "INTEGRITY_MONITOR_V2"
    SOURCE_SYSTEM = "TTL_CLAIM_INTEGRITY_MONITOR_V2"

    HIGH_OR_CRITICAL = {"HIGH", "CRITICAL", "FATAL"}

    def scan(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        claim_type: str,
        registry_snapshot_id: str | None,
        scope: Any | None = None,
        evidence_records: Iterable[Any] = (),
        provenance_records: Iterable[Any] = (),
        hash_records: Iterable[Any] = (),
        generated_at: str | None = None,
    ) -> dict[str, Any]:
        """Scan the already projected Registry evidence for one claim/version.

        No provider/database access is performed here.  Every observation is
        derived only from the supplied canonical semantic projections.
        """
        started = datetime.now(timezone.utc)
        raw_evidence = tuple(evidence_records or ())
        raw_provenance = tuple(provenance_records or ())
        raw_hashes = tuple(hash_records or ())

        scoped_evidence = tuple(item for item in raw_evidence if self._within_scope(item, scope))
        scoped_ids = set(self._identities(scoped_evidence))
        evidence = scoped_evidence
        provenance = tuple(item for item in raw_provenance if self._identity(item) in scoped_ids or self._identity(item) is None)
        hashes = tuple(item for item in raw_hashes if self._identity(item) in scoped_ids or self._identity(item) is None)
        scope_excluded_record_count = max(0, len(raw_evidence) - len(evidence))

        evidence_ids = self._identities(evidence)
        provenance_ids = self._identities(provenance)
        hash_ids = self._identities(hashes)

        evidence_id_counter = Counter(evidence_ids)
        provenance_id_counter = Counter(provenance_ids)
        hash_id_counter = Counter(hash_ids)

        # Keep the raw projection shape visible to the scanner. The monitor
        # must distinguish a missing identifier from a merely missing
        # provenance/hash relationship.
        missing_evidence_identifier_count = max(0, len(evidence) - len(evidence_ids))

        evidence_id_set = set(evidence_id_counter)
        provenance_id_set = set(provenance_id_counter)
        hash_id_set = set(hash_id_counter)

        total = len(evidence)
        identifiable = len([item for item in evidence_ids if item])
        with_provenance = len(evidence_id_set & provenance_id_set)
        with_hash = len(evidence_id_set & hash_id_set)
        with_both = len((evidence_id_set & provenance_id_set) & hash_id_set)

        source_attributed_ids = {
            identity
            for item, identity in zip(evidence, evidence_ids)
            if identity and self._source_present(item)
        }

        duplicate_evidence_ids = {
            identity: count
            for identity, count in evidence_id_counter.items()
            if identity and count > 1
        }
        duplicate_provenance_ids = {
            identity: count
            for identity, count in provenance_id_counter.items()
            if identity and count > 1
        }
        duplicate_hash_ids = {
            identity: count
            for identity, count in hash_id_counter.items()
            if identity and count > 1
        }

        hash_to_evidence_ids: dict[str, set[str]] = defaultdict(set)
        identity_to_hashes: dict[str, set[str]] = defaultdict(set)
        evidence_hash_values: dict[str, set[str]] = defaultdict(set)
        for item in evidence:
            identity = self._identity(item)
            digest = self._text(item, "evidence_hash", "hash")
            if identity and digest:
                evidence_hash_values[identity].add(digest)

        empty_hash_projection_ids: list[str] = []
        for item in hashes:
            identity = self._identity(item)
            digest = self._text(item, "hash", "evidence_hash")
            if identity and digest:
                hash_to_evidence_ids[digest].add(identity)
                identity_to_hashes[identity].add(digest)
            elif identity and not digest:
                empty_hash_projection_ids.append(identity)

        reused_hashes = {
            digest: tuple(sorted(ids))
            for digest, ids in hash_to_evidence_ids.items()
            if len(ids) > 1
        }

        # A hash projection is meaningful only when its value agrees with the
        # hash already carried by the canonical evidence projection. A pure
        # identity match is insufficient for an integrity conclusion.
        hash_projection_mismatches = sorted(
            identity
            for identity, projected_hashes in identity_to_hashes.items()
            if evidence_hash_values.get(identity)
            and projected_hashes.isdisjoint(evidence_hash_values[identity])
        )
        multiple_hash_values_per_identity = {
            identity: tuple(sorted(values))
            for identity, values in identity_to_hashes.items()
            if len(values) > 1
        }

        missing_provenance_ids = sorted(evidence_id_set - provenance_id_set)
        missing_hash_ids = sorted(evidence_id_set - hash_id_set)
        orphan_provenance_ids = sorted(provenance_id_set - evidence_id_set)
        orphan_hash_ids = sorted(hash_id_set - evidence_id_set)

        alerts: list[dict[str, Any]] = []
        self._append_alert(
            alerts,
            code="MISSING_EVIDENCE_IDENTIFIER",
            severity="HIGH",
            message=f"{missing_evidence_identifier_count} evidence projection(s) do not expose a canonical evidence identifier.",
            evidence_ids=[],
            enabled=missing_evidence_identifier_count > 0,
        )
        self._append_alert(
            alerts,
            code="PROVENANCE_GAP",
            severity="HIGH",
            message=f"{len(missing_provenance_ids)} evidence record(s) lack an explicit provenance projection.",
            evidence_ids=missing_provenance_ids,
            enabled=bool(missing_provenance_ids),
        )
        self._append_alert(
            alerts,
            code="HASH_GAP",
            severity="HIGH",
            message=f"{len(missing_hash_ids)} evidence record(s) lack an explicit hash projection.",
            evidence_ids=missing_hash_ids,
            enabled=bool(missing_hash_ids),
        )
        self._append_alert(
            alerts,
            code="ORPHAN_PROVENANCE",
            severity="WARNING",
            message=f"{len(orphan_provenance_ids)} provenance object(s) do not resolve to a canonical evidence identity in this claim scope.",
            evidence_ids=orphan_provenance_ids,
            enabled=bool(orphan_provenance_ids),
        )
        self._append_alert(
            alerts,
            code="ORPHAN_HASH",
            severity="WARNING",
            message=f"{len(orphan_hash_ids)} hash object(s) do not resolve to a canonical evidence identity in this claim scope.",
            evidence_ids=orphan_hash_ids,
            enabled=bool(orphan_hash_ids),
        )
        duplicate_ids = sorted(duplicate_evidence_ids)
        self._append_alert(
            alerts,
            code="DUPLICATE_EVIDENCE_ID",
            severity="HIGH",
            message=f"{len(duplicate_ids)} canonical evidence identifier(s) occur more than once in the claim projection.",
            evidence_ids=duplicate_ids,
            enabled=bool(duplicate_ids),
        )
        duplicate_provenance = sorted(duplicate_provenance_ids)
        self._append_alert(
            alerts,
            code="DUPLICATE_PROVENANCE_IDENTIFIER",
            severity="WARNING",
            message=f"{len(duplicate_provenance)} canonical evidence identifier(s) have multiple provenance projections in the claim scope.",
            evidence_ids=duplicate_provenance,
            enabled=bool(duplicate_provenance),
        )
        duplicate_hash = sorted(duplicate_hash_ids)
        self._append_alert(
            alerts,
            code="DUPLICATE_HASH_IDENTIFIER",
            severity="WARNING",
            message=f"{len(duplicate_hash)} canonical evidence identifier(s) have multiple hash projections in the claim scope.",
            evidence_ids=duplicate_hash,
            enabled=bool(duplicate_hash),
        )
        empty_hash_ids = sorted(set(empty_hash_projection_ids))
        self._append_alert(
            alerts,
            code="EMPTY_HASH_VALUE",
            severity="HIGH",
            message=f"{len(empty_hash_ids)} hash projection(s) have an evidence identity but no hash value.",
            evidence_ids=empty_hash_ids,
            enabled=bool(empty_hash_ids),
        )
        mismatch_ids = sorted(set(hash_projection_mismatches))
        self._append_alert(
            alerts,
            code="HASH_PROJECTION_MISMATCH",
            severity="FATAL",
            message=f"{len(mismatch_ids)} evidence identifier(s) have a hash projection that disagrees with the canonical evidence hash.",
            evidence_ids=mismatch_ids,
            enabled=bool(mismatch_ids),
        )
        multiple_hash_ids = sorted(multiple_hash_values_per_identity)
        self._append_alert(
            alerts,
            code="MULTIPLE_HASH_VALUES_PER_IDENTITY",
            severity="HIGH",
            message=f"{len(multiple_hash_ids)} evidence identifier(s) have multiple distinct hash values in the claim projection.",
            evidence_ids=multiple_hash_ids,
            enabled=bool(multiple_hash_ids),
        )
        reused_hash_values = sorted(reused_hashes)
        self._append_alert(
            alerts,
            code="HASH_REUSE_ACROSS_IDENTITIES",
            severity="WARNING",
            message=f"{len(reused_hash_values)} hash value(s) are associated with multiple evidence identities; contextual review is required.",
            evidence_ids=[identity for digest in reused_hash_values for identity in reused_hashes[digest]],
            enabled=bool(reused_hash_values),
        )
        untracked_sources = sorted(evidence_id_set - source_attributed_ids)
        self._append_alert(
            alerts,
            code="SOURCE_ATTRIBUTION_GAP",
            severity="WARNING",
            message=f"{len(untracked_sources)} evidence record(s) do not expose an explicit source/provider attribution field in the canonical projection.",
            evidence_ids=untracked_sources,
            enabled=bool(untracked_sources),
        )

        severity_counts = Counter(str(item["severity"]).upper() for item in alerts)
        high_or_critical = sum(
            severity_counts.get(level, 0) for level in self.HIGH_OR_CRITICAL
        )
        if not total:
            status = "UNKNOWN"
        elif high_or_critical:
            status = "COMPROMISED"
        elif alerts:
            status = "WARNING"
        else:
            status = "VALID"

        scan_id = self._scan_id(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=claim_type,
            registry_snapshot_id=registry_snapshot_id,
        )

        finished = datetime.now(timezone.utc)
        return {
            # Evidence Eligibility consumes the scan as a canonical
            # SUBSYSTEM_DERIVED evidence object. Keep the evidence semantics
            # explicit so the required INTEGRITY_SCAN obligation can match the
            # producer without any special-case lifecycle bypass.
            "evidence_type": "integrity_scan",
            "origin": "SUBSYSTEM_DERIVED",
            "evidence_id": f"integrity-scan:{scan_id}",
            "canonical_evidence_id": f"integrity-scan:{scan_id}",
            "scan_id": scan_id,
            "version": self.VERSION,
            "status": status,
            "claim_type": str(claim_type),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "registry_snapshot_id": registry_snapshot_id,
            "source_engine": self.SOURCE_ENGINE,
            "source_system": self.SOURCE_SYSTEM,
            "owner": self.SOURCE_ENGINE,
            "methodology_version": f"INTEGRITY-MONITOR-V2.{self.VERSION}",
            "started_at": generated_at or started.isoformat(),
            "completed_at": finished.isoformat(),
            "elapsed_seconds": round((finished - started).total_seconds(), 6),
            "scanned_record_count": total,
            "checks": {
                "evidence_identity_coverage": self._ratio(identifiable, total),
                "provenance_coverage": self._ratio(with_provenance, total),
                "hash_coverage": self._ratio(with_hash, total),
                "provenance_hash_alignment": self._ratio(with_both, total),
                "source_attribution_coverage": self._ratio(len(source_attributed_ids), total),
                "missing_evidence_identifier_count": missing_evidence_identifier_count,
                "missing_provenance_count": len(missing_provenance_ids),
                "missing_hash_count": len(missing_hash_ids),
                "orphan_provenance_count": len(orphan_provenance_ids),
                "orphan_hash_count": len(orphan_hash_ids),
                "duplicate_evidence_identifier_count": len(duplicate_evidence_ids),
                "duplicate_provenance_identifier_count": len(duplicate_provenance_ids),
                "duplicate_hash_identifier_count": len(duplicate_hash_ids),
                "empty_hash_value_count": len(empty_hash_ids),
                "hash_projection_mismatch_count": len(hash_projection_mismatches),
                "multiple_hash_values_per_identity_count": len(multiple_hash_values_per_identity),
                "reused_hash_value_count": len(reused_hashes),
                "scope_excluded_record_count": scope_excluded_record_count,
            },
            "coverage_profile": {
                "scope": "CLAIM_VERSION_CANONICAL_PROJECTION",
                "claim_type": str(claim_type),
                "records_scanned": total,
                "controls_executed": (
                    "evidence_identity",
                    "provenance_alignment",
                    "hash_alignment",
                    "hash_value_alignment",
                    "duplicate_identity",
                    "duplicate_provenance_projection",
                    "duplicate_hash_projection",
                    "hash_reuse_across_identities",
                    "source_attribution",
                ),
                "not_covered_by_this_claim_scan": (
                    "raw_payload_rehash",
                    "post_lock_database_mutation_history",
                    "provider_server_side_reconciliation",
                    "cross_workspace_integrity",
                    "Evidence_Graph_reconciliation",
                ),
            },
            "alert_counts": {
                "total": len(alerts),
                "warning": severity_counts.get("WARNING", 0),
                "high": severity_counts.get("HIGH", 0),
                "critical": severity_counts.get("CRITICAL", 0),
                "fatal": severity_counts.get("FATAL", 0),
            },
            "alerts": tuple(alerts),
            "investigation_boundary": {
                "owned_by": "CLAIM_INTEGRITY_MONITOR_V2",
                "iis_invocation": False,
                "iis_status": "DEFERRED_UNTIL_IIS_INTEGRATION",
                "purpose": "Observation and integrity-state monitoring only; no investigation/adjudication is opened here.",
            },
        }

    @staticmethod
    def _field(obj: Any, name: str, default: Any = None) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @classmethod
    def _text(cls, obj: Any, *names: str) -> str | None:
        for name in names:
            value = cls._field(obj, name)
            if value is not None:
                text = str(value).strip()
                if text:
                    return text
        return None

    @classmethod
    def _identity(cls, obj: Any) -> str | None:
        value = cls._text(
            obj,
            "canonical_evidence_id",
            "registry_evidence_id",
            "evidence_id",
            "id",
            "object_id",
        )
        if value and ":" in value:
            prefix, candidate = value.split(":", 1)
            if prefix.lower() in {"evidence-record", "provenance", "hash"} and candidate:
                return candidate.strip()
        return value

    @classmethod
    def _identities(cls, objects: Iterable[Any]) -> tuple[str, ...]:
        return tuple(identity for identity in (cls._identity(item) for item in objects) if identity)

    @classmethod
    def _source_present(cls, obj: Any) -> bool:
        return bool(
            cls._text(
                obj,
                "source_id",
                "source_name",
                "provider",
                "provider_name",
                "provider_source_context_id",
            )
        )

    @classmethod
    def _within_scope(cls, obj: Any, scope: Any | None) -> bool:
        """Apply the claim scope without importing the eligibility resolver."""
        if scope is None:
            return True

        def value(*names: str) -> Any:
            for name in names:
                item = cls._field(obj, name)
                if item is not None:
                    return item
            for container_name in ("metadata", "scope", "identity", "provider"):
                container = cls._field(obj, container_name)
                if container is None:
                    continue
                for name in names:
                    item = cls._field(container, name)
                    if item is not None:
                        return item
            return None

        def normalize(v: Any) -> str:
            return str(v).strip().casefold()

        def allowed(name: str) -> tuple[Any, ...]:
            raw = getattr(scope, name, ()) or ()
            return tuple(raw) if not isinstance(raw, str) else (raw,)

        # Temporal scope belongs to the evidence observation, not the time at
        # which the Integrity Monitor itself executes. Missing timestamps are
        # therefore retained but will be represented through the monitor's
        # source evidence limitations rather than silently moved into scope.
        timestamp = value("timestamp", "observed_at", "registered_at", "captured_at", "occurred_at", "created_at")
        period_start = getattr(scope, "period_start", None)
        period_end = getattr(scope, "period_end", None)
        if timestamp is not None and (period_start is not None or period_end is not None):
            parsed = cls._parse_datetime(timestamp)
            if parsed is None:
                return False
            if period_start is not None:
                start = cls._parse_datetime(period_start)
                if start is not None and parsed < start:
                    return False
            if period_end is not None:
                end = cls._parse_datetime(period_end)
                if end is not None and parsed > end:
                    return False

        for scope_name, field_names in (
            ("account_ids", ("account_id", "provider_account_id", "broker_account_id", "account_number")),
            ("member_ids", ("member_id",)),
            ("symbols", ("symbol", "instrument", "asset")),
            ("strategies", ("strategy", "strategy_tag", "strategy_name")),
            ("currencies", ("currency", "account_currency", "base_currency", "quote_currency")),
            ("jurisdictions", ("jurisdiction", "country", "region")),
        ):
            accepted = {normalize(item) for item in allowed(scope_name) if str(item).strip()}
            if not accepted:
                continue
            candidate = value(*field_names)
            if candidate is None:
                return False
            if normalize(candidate) not in accepted:
                return False

        return True

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        text = str(value or "").strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)

    @staticmethod
    def _ratio(numerator: int, denominator: int) -> float | None:
        if denominator <= 0:
            return None
        return round(float(numerator) / float(denominator), 6)

    @staticmethod
    def _append_alert(
        alerts: list[dict[str, Any]],
        *,
        code: str,
        severity: str,
        message: str,
        evidence_ids: list[str],
        enabled: bool,
    ) -> None:
        if not enabled:
            return
        digest = sha256(
            f"{code}|{severity}|{message}|{','.join(sorted(evidence_ids))}".encode("utf-8")
        ).hexdigest()[:16]
        alerts.append(
            {
                "id": f"integrity:{code.lower()}:{digest}",
                "code": code,
                "severity": severity,
                "message": message,
                "evidence_ids": tuple(sorted(set(evidence_ids))),
                "owner": "CLAIM_INTEGRITY_MONITOR_V2",
                "investigation_required": severity in {"HIGH", "CRITICAL", "FATAL"},
            }
        )

    @classmethod
    def _scan_id(
        cls,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        claim_type: str,
        registry_snapshot_id: str | None,
    ) -> str:
        raw = "|".join(
            (
                str(workspace_id),
                str(claim_id),
                str(version_number),
                str(claim_type).strip().upper(),
                str(registry_snapshot_id or "NO_REGISTRY_SNAPSHOT"),
                cls.VERSION,
            )
        )
        return f"cimv2:{sha256(raw.encode('utf-8')).hexdigest()}"
