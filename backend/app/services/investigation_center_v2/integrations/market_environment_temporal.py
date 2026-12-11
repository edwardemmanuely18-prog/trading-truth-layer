from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import Any, Mapping

from sqlalchemy import select, text

from app.services.market_environment.models import (
    MarketEnvironmentAnalyticsBatch,
    MarketEnvironmentAnalyticsResult,
    MarketEnvironmentClaimContextSnapshot,
    MarketEnvironmentObservation,
    MarketEnvironmentRelease,
    MarketEnvironmentState,
)
from app.services.investigation_center_v2.contracts.temporal import (
    classify_availability, parse_aware_datetime, parse_explicit_publication_timestamp,
)


class MarketEnvironmentTemporalUnavailable(RuntimeError):
    pass


class MarketEnvironmentTemporalAdapter:
    """Read-only adapter over canonical Market Environment records.

    IIS persists identifiers, exact versions/hashes and temporal eligibility. It does
    not copy observation values, state payloads, raw source payloads or analytics outputs.
    """

    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _aware_or_none(value: Any) -> datetime | None:
        # Source metadata without an explicit offset is not assigned the server timezone.
        return parse_aware_datetime(value)

    @staticmethod
    def _as_date(value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        return date.fromisoformat(str(value))

    def require_case_context_snapshot(self, *, case: Mapping[str, Any], snapshot_id: str) -> dict[str, Any]:
        if case.get("claim_id") is None or case.get("version_number") is None:
            raise MarketEnvironmentTemporalUnavailable(
                "Market Environment claim-context snapshots can only be used by an exact claim-linked case"
            )
        row = self.db.execute(
            select(MarketEnvironmentClaimContextSnapshot).where(
                MarketEnvironmentClaimContextSnapshot.id == snapshot_id,
                MarketEnvironmentClaimContextSnapshot.workspace_id == int(case["workspace_id"]),
                MarketEnvironmentClaimContextSnapshot.claim_id == int(case["claim_id"]),
                MarketEnvironmentClaimContextSnapshot.version_number == int(case["version_number"]),
            )
        ).scalar_one_or_none()
        if row is None:
            raise MarketEnvironmentTemporalUnavailable(
                "Market Environment snapshot does not match the case workspace, exact claim and claim version"
            )
        observation_ids = set()
        for item in row.observation_references or []:
            if isinstance(item, Mapping) and item.get("observation_id") is not None:
                observation_ids.add(int(item["observation_id"]))
        state_keys = set()
        for item in row.environment_state_references or []:
            if isinstance(item, Mapping) and item.get("snapshot_id"):
                state_keys.add(str(item["snapshot_id"]))
        return {
            "snapshot_id": str(row.id),
            "workspace_id": int(row.workspace_id),
            "claim_id": int(row.claim_id),
            "version_number": int(row.version_number),
            "snapshot_version": int(row.snapshot_version),
            "snapshot_hash": str(row.snapshot_hash),
            "created_at": row.created_at,
            "observation_ids": observation_ids,
            "state_snapshot_ids": state_keys,
            "context_status": str(row.context_status),
            "market_scope_code": str(row.market_scope_code),
        }

    def classify_observations(
        self, *, case: Mapping[str, Any], snapshot: Mapping[str, Any], observation_ids: list[int],
        cutoff: datetime, cutoff_granularity: str, cutoff_timezone: str, knowledge_basis: str,
    ) -> list[dict[str, Any]]:
        requested = set(int(item) for item in observation_ids)
        allowed = set(snapshot["observation_ids"])
        if not requested.issubset(allowed):
            raise MarketEnvironmentTemporalUnavailable(
                "Every Market Environment observation must be referenced by the exact case-linked claim-context snapshot"
            )
        if not requested:
            return []
        rows = self.db.execute(
            select(MarketEnvironmentObservation).where(MarketEnvironmentObservation.id.in_(requested))
        ).scalars().all()
        by_id = {int(row.id): row for row in rows}
        missing = requested - set(by_id)
        if missing:
            raise MarketEnvironmentTemporalUnavailable("One or more canonical Market Environment observations no longer exist")
        release_ids = {str(row.release_id) for row in rows if row.release_id}
        releases = {}
        if release_ids:
            release_rows = self.db.execute(
                select(MarketEnvironmentRelease).where(MarketEnvironmentRelease.id.in_(release_ids))
            ).scalars().all()
            releases = {str(row.id): row for row in release_rows}

        result = []
        for observation_id in sorted(requested):
            row = by_id[observation_id]
            release = releases.get(str(row.release_id)) if row.release_id else None
            published_at = self._aware_or_none(row.released_at) or self._aware_or_none(release.published_at if release else None)
            vintage_date = self._as_date(row.vintage_date) or self._as_date(release.vintage_date if release else None)
            availability_basis = str(row.temporal_availability_basis or "UNKNOWN").upper()
            if vintage_date is not None and availability_basis == "UNKNOWN":
                availability_basis = "SOURCE_VINTAGE"
            classification = classify_availability(
                knowledge_basis=knowledge_basis, cutoff=cutoff, cutoff_granularity=cutoff_granularity,
                cutoff_timezone=cutoff_timezone, source_published_at=published_at,
                source_vintage_date=vintage_date, ingested_at=row.ingested_at,
                availability_basis=availability_basis,
            )
            result.append({
                "input_type": "MARKET_ENVIRONMENT_OBSERVATION",
                "source_id": str(observation_id),
                "source_version": int(row.revision_number),
                "source_hash": str(row.source_value_hash),
                "canonical_observation_key": str(row.canonical_observation_key),
                "observation_period_start": row.observation_period_start.isoformat() if row.observation_period_start else None,
                "observation_period_end": row.observation_period_end.isoformat() if row.observation_period_end else None,
                "observed_at": row.observed_at.isoformat() if row.observed_at else None,
                "released_at": published_at.isoformat() if published_at else None,
                "vintage_date": vintage_date.isoformat() if vintage_date else None,
                "temporal_availability_basis": availability_basis,
                "revision_number": int(row.revision_number),
                "is_current_canonical_revision": bool(row.is_current),
                "ingested_at": row.ingested_at.isoformat() if row.ingested_at else None,
                **classification,
            })
        # When several selected revisions share a canonical key, only the most recent
        # revision eligible at the cutoff is a replay candidate. Later revisions remain
        # in the snapshot as excluded history and are never substituted into the past.
        eligible_by_key: dict[str, list[dict[str, Any]]] = {}
        for item in result:
            if item["eligibility"].startswith("ELIGIBLE"):
                eligible_by_key.setdefault(item["canonical_observation_key"], []).append(item)
        for key, items in eligible_by_key.items():
            selected = max(items, key=lambda item: (int(item["revision_number"]), str(item["source_id"])))
            for item in items:
                if item is not selected:
                    item["eligibility"] = "SUPERSEDED_BY_LATER_ELIGIBLE_VINTAGE"
                    item["reason"] = "A higher revision of the same canonical observation was eligible at the cutoff"
        return result

    def classify_states(
        self, *, snapshot: Mapping[str, Any], state_snapshot_ids: list[str], cutoff: datetime,
        cutoff_granularity: str, cutoff_timezone: str, knowledge_basis: str,
    ) -> list[dict[str, Any]]:
        requested = set(map(str, state_snapshot_ids))
        if not requested.issubset(set(snapshot["state_snapshot_ids"])):
            raise MarketEnvironmentTemporalUnavailable(
                "Every Market Environment state snapshot must be referenced by the exact case-linked claim-context snapshot"
            )
        if not requested:
            return []
        rows = self.db.execute(
            select(MarketEnvironmentState).where(MarketEnvironmentState.snapshot_id.in_(requested))
        ).scalars().all()
        found = {str(row.snapshot_id) for row in rows}
        if requested - found:
            raise MarketEnvironmentTemporalUnavailable("One or more canonical Market Environment state snapshots do not exist")
        result = []
        cutoff_local_date = cutoff.astimezone(ZoneInfo(cutoff_timezone)).date()
        for row in rows:
            generated = self._aware_or_none(row.generated_at)
            if generated is None:
                eligibility, reason = "UNRESOLVED", "STATE_GENERATION_TIME_MISSING_OR_TIMEZONE_UNSPECIFIED"
            elif generated > cutoff.astimezone(generated.tzinfo):
                eligibility, reason = "NOT_YET_AVAILABLE", "STATE_GENERATED_AFTER_CUTOFF"
            elif row.as_of_date > cutoff_local_date:
                eligibility, reason = "NOT_YET_AVAILABLE", "STATE_AS_OF_DATE_AFTER_CUTOFF"
            else:
                lineage = row.lineage if isinstance(row.lineage, Mapping) else {}
                if knowledge_basis == "PUBLIC_RELEASE":
                    published_at = self._aware_or_none(lineage.get("publicly_released_at") or lineage.get("published_at"))
                    if published_at is None:
                        eligibility, reason = "UNRESOLVED", "STATE_HAS_NO_PUBLIC_RELEASE_TIMESTAMP"
                    elif published_at > cutoff.astimezone(published_at.tzinfo):
                        eligibility, reason = "NOT_YET_AVAILABLE", "STATE_PUBLICATION_AFTER_CUTOFF"
                    elif str(lineage.get("point_in_time_eligibility") or "").upper() != "ELIGIBLE":
                        eligibility, reason = "UNRESOLVED", "STATE_LINEAGE_DOES_NOT_ESTABLISH_POINT_IN_TIME_ELIGIBILITY"
                    else:
                        eligibility, reason = "ELIGIBLE", "STATE_PUBLIC_RELEASE_AND_LINEAGE_DECLARED_POINT_IN_TIME_ELIGIBLE"
                elif str(lineage.get("point_in_time_eligibility") or "").upper() == "ELIGIBLE":
                    eligibility, reason = "ELIGIBLE", "STATE_GENERATED_AND_LINEAGE_DECLARED_POINT_IN_TIME_ELIGIBLE"
                else:
                    eligibility, reason = "UNRESOLVED", "STATE_LINEAGE_DOES_NOT_ESTABLISH_POINT_IN_TIME_ELIGIBILITY"
            result.append({
                "input_type": "MARKET_ENVIRONMENT_STATE",
                "source_id": str(row.snapshot_id),
                "dimension_code": str(row.dimension_code),
                "as_of_date": row.as_of_date.isoformat(),
                "generated_at": generated.isoformat() if generated else None,
                "methodology_version": str(row.methodology_version),
                "source_hash": None,
                "eligibility": eligibility,
                "reason": reason,
                "available_at": generated.isoformat() if generated else None,
                "precision": "EXACT" if generated else "UNKNOWN",
            })
        return result

    def classify_analytics_results(
        self, *, case: Mapping[str, Any], snapshot: Mapping[str, Any], result_ids: list[int], cutoff: datetime,
        cutoff_granularity: str, cutoff_timezone: str, knowledge_basis: str,
    ) -> list[dict[str, Any]]:
        requested = set(int(item) for item in result_ids)
        if not requested:
            return []
        results = self.db.execute(
            select(MarketEnvironmentAnalyticsResult).where(MarketEnvironmentAnalyticsResult.id.in_(requested))
        ).scalars().all()
        by_id = {int(row.id): row for row in results}
        if requested - set(by_id):
            raise MarketEnvironmentTemporalUnavailable("One or more canonical Market Environment analytics results do not exist")
        batch_ids = {str(row.batch_id) for row in results}
        batches = self.db.execute(
            select(MarketEnvironmentAnalyticsBatch).where(MarketEnvironmentAnalyticsBatch.id.in_(batch_ids))
        ).scalars().all()
        batch_by_id = {str(row.id): row for row in batches}
        if set(batch_by_id) != batch_ids:
            raise MarketEnvironmentTemporalUnavailable("One or more Market Environment analytics batches do not exist")
        result = []
        allowed_observations = set(snapshot["observation_ids"])
        for result_id in sorted(requested):
            row = by_id[result_id]
            batch = batch_by_id.get(str(row.batch_id))
            if batch is None or int(batch.workspace_id) != int(case["workspace_id"]):
                raise MarketEnvironmentTemporalUnavailable("Analytics batch is outside the exact case workspace")
            input_ids = set(int(value) for value in (row.input_observation_ids or []))
            if not input_ids or not input_ids.issubset(allowed_observations):
                raise MarketEnvironmentTemporalUnavailable("Analytics result must reference non-empty inputs inside the exact case-linked Market Environment snapshot")
            metadata = row.methodology_metadata if isinstance(row.methodology_metadata, Mapping) else {}
            declared = str(metadata.get("point_in_time_eligibility") or "NOT_ASSESSED").upper()
            calculation_basis = str(metadata.get("calculation_basis") or "UNKNOWN").upper()
            input_classifications = self.classify_observations(
                case=case, snapshot=snapshot, observation_ids=sorted(input_ids), cutoff=cutoff,
                cutoff_granularity=cutoff_granularity, cutoff_timezone=cutoff_timezone,
                knowledge_basis=knowledge_basis,
            )
            input_ineligible = [item for item in input_classifications
                                if item.get("eligibility") not in {"ELIGIBLE", "ELIGIBLE_DATE_PRECISION"}]
            if declared != "ELIGIBLE" or calculation_basis == "CURRENT_CANONICAL_HISTORY":
                classification = {
                    "eligibility": "NOT_POINT_IN_TIME_ELIGIBLE",
                    "reason": "ANALYTICS_METHOD_OR_CALCULATION_BASIS_DOES_NOT_ESTABLISH_POINT_IN_TIME_ELIGIBILITY",
                    "available_at": row.calculated_at.isoformat() if self._aware_or_none(row.calculated_at) else None,
                    "precision": "EXACT" if self._aware_or_none(row.calculated_at) else "UNKNOWN",
                }
            elif input_ineligible:
                classification = {
                    "eligibility": "UNRESOLVED",
                    "reason": "ONE_OR_MORE_ANALYTICS_INPUT_OBSERVATIONS_ARE_NOT_ESTABLISHED_AS_AVAILABLE_AT_CUTOFF",
                    "available_at": None,
                    "precision": "UNKNOWN",
                }
            elif knowledge_basis == "PUBLIC_RELEASE":
                # Calculation time proves when an engine produced a result, not when a
                # public recipient could access it. Require an explicit publication timestamp.
                publication_at = parse_explicit_publication_timestamp(metadata)
                if publication_at is None:
                    classification = {
                        "eligibility": "UNRESOLVED",
                        "reason": "ANALYTICS_RESULT_HAS_NO_EXPLICIT_PUBLIC_RELEASE_TIMESTAMP",
                        "available_at": None,
                        "precision": "UNKNOWN",
                    }
                else:
                    classification = classify_availability(
                        knowledge_basis="PUBLIC_RELEASE", cutoff=cutoff, cutoff_granularity=cutoff_granularity,
                        cutoff_timezone=cutoff_timezone, source_published_at=publication_at,
                        availability_basis="EXPLICIT_ANALYTICS_PUBLIC_RELEASE",
                    )
            else:
                calculated_at = self._aware_or_none(row.calculated_at)
                classification = classify_availability(
                    knowledge_basis="INSTITUTIONAL_ACQUISITION", cutoff=cutoff, cutoff_granularity=cutoff_granularity,
                    cutoff_timezone=cutoff_timezone, acquired_at=calculated_at,
                    availability_basis="ANALYTICS_RUN_TIMESTAMP",
                )
            result.append({
                "input_type": "MARKET_ENVIRONMENT_ANALYTICS_RESULT",
                "source_id": str(result_id),
                "source_version": str(metadata.get("methodology_version") or "UNKNOWN"),
                "source_hash": None,
                "batch_id": str(row.batch_id),
                "input_observation_ids": sorted(input_ids),
                "input_observation_count": len(input_ids),
                "methodology_name": str(metadata.get("methodology_name") or "UNKNOWN"),
                "methodology_version": str(metadata.get("methodology_version") or "UNKNOWN"),
                "engine_version": str(metadata.get("execution_engine_version") or "UNKNOWN"),
                "calculation_basis": calculation_basis,
                "declared_point_in_time_eligibility": declared,
                "calculated_at": self._aware_or_none(row.calculated_at).isoformat() if self._aware_or_none(row.calculated_at) else None,
                "batch_created_at": batch.created_at.isoformat() if batch and batch.created_at else None,
                **classification,
                "limitations": [str(metadata.get("point_in_time_limitation") or "Canonical analytics must establish point-in-time input eligibility.")],
            })
        return result


__all__ = ["MarketEnvironmentTemporalAdapter", "MarketEnvironmentTemporalUnavailable"]
