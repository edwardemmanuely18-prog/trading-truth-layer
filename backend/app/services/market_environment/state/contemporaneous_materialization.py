"""Contemporaneous and scope-aware dimension-state materialization."""
from __future__ import annotations

from datetime import datetime, time, timezone
from uuid import uuid4

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.services.market_environment.context.market_scope import scope_identity
from app.services.market_environment.models import (
    MarketEnvironmentDimension,
    MarketEnvironmentState,
    MarketEnvironmentStateScopeProfile,
    MarketEnvironmentAuditEvent,
)
from app.services.market_environment.state.snapshot_service import EnvironmentSnapshotService

DEFAULT_SCHEDULED_TIME_UTC = time(23, 30)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class ContemporaneousDimensionStateMaterializer:
    """Registers canonical claim scopes and materializes a current-day state snapshot.

    The same daily scope is idempotent. A later day always creates a new immutable
    snapshot. Historical as-of dates are deliberately unavailable through this service.
    """

    def __init__(self, db):
        self.db = db
        self.snapshot_service = EnvironmentSnapshotService(db)

    def register_claim_scope(self, claim_context, dimension_codes, *, created_by_user_id=None):
        scope_code, descriptor = scope_identity(claim_context)
        normalized_dimensions = sorted({str(code).strip().upper() for code in dimension_codes if str(code).strip()})
        if not normalized_dimensions:
            raise ValueError("The canonical claim did not resolve any market dimensions for state materialization.")

        profile = self.db.execute(
            select(MarketEnvironmentStateScopeProfile)
            .where(MarketEnvironmentStateScopeProfile.scope_code == scope_code)
            .with_for_update()
        ).scalar_one_or_none()
        created = profile is None
        if profile is None:
            candidate = MarketEnvironmentStateScopeProfile(
                id=str(uuid4()),
                scope_code=scope_code,
                scope_definition=descriptor,
                dimension_codes=normalized_dimensions,
                enabled=True,
                cadence_code="DAILY",
                scheduled_time_utc=DEFAULT_SCHEDULED_TIME_UTC,
                last_status="NOT_RUN",
                created_by_user_id=created_by_user_id,
            )
            try:
                # The unique scope key serializes concurrent first registrations.
                # A savepoint lets the losing request reload the winner's profile
                # without rolling back unrelated request state.
                with self.db.begin_nested():
                    self.db.add(candidate)
                    self.db.flush()
                profile = candidate
            except IntegrityError:
                profile = self.db.execute(
                    select(MarketEnvironmentStateScopeProfile)
                    .where(MarketEnvironmentStateScopeProfile.scope_code == scope_code)
                    .with_for_update()
                ).scalar_one_or_none()
                if profile is None:
                    raise
                created = False
        profile.scope_definition = descriptor
        profile.dimension_codes = sorted(set(profile.dimension_codes or []).union(normalized_dimensions))
        profile.enabled = True
        profile.cadence_code = "DAILY"
        self.db.flush()
        return profile, created

    def _existing_today(self, scope_code: str, as_of_date):
        return self.db.execute(
            select(MarketEnvironmentState)
            .where(
                MarketEnvironmentState.scope_code == scope_code,
                MarketEnvironmentState.as_of_date == as_of_date,
            )
            .order_by(MarketEnvironmentState.generated_at.desc(), MarketEnvironmentState.snapshot_id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def materialize_profile(self, profile, *, now=None, force_refresh=False):
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        current_time = current_time.astimezone(timezone.utc)
        today = current_time.date()

        scheduled_time = profile.scheduled_time_utc or DEFAULT_SCHEDULED_TIME_UTC
        scheduled_cutoff = datetime.combine(today, scheduled_time, tzinfo=timezone.utc)

        # GLOBAL is a platform-wide catalogue snapshot, not a claim-selected
        # subset. Older registrations may have captured only the dimensions
        # active when the profile was first created. Reconcile the profile to
        # the live enabled catalogue before checking idempotency so a partial
        # same-day snapshot cannot be reported as complete.
        if profile.scope_code == "GLOBAL":
            required_dimension_codes = [
                str(code)
                for code in self.db.execute(
                    select(MarketEnvironmentDimension.dimension_code)
                    .where(MarketEnvironmentDimension.enabled.is_(True))
                    .order_by(
                        MarketEnvironmentDimension.display_order,
                        MarketEnvironmentDimension.dimension_code,
                    )
                ).scalars().all()
            ]
            if not required_dimension_codes:
                raise ValueError("No enabled canonical Market Environment dimensions are available for GLOBAL materialization.")
            profile.dimension_codes = required_dimension_codes
        else:
            required_dimension_codes = sorted({
                str(code).strip().upper()
                for code in (profile.dimension_codes or [])
                if str(code).strip()
            })

        required_dimensions = set(required_dimension_codes)
        existing = self._existing_today(profile.scope_code, today)
        existing_snapshot_rows = []
        if existing is not None and not force_refresh:
            existing_generated_at = _as_utc(existing.generated_at)
            # A manual preview before the daily cutoff is idempotent during the
            # day, but the scheduled run must refresh it after provider collection.
            if current_time >= scheduled_cutoff and (
                existing_generated_at is None or existing_generated_at < scheduled_cutoff
            ):
                force_refresh = True
            # A canonical scope can accumulate additional relevant dimensions
            # when a later claim with the same scope is registered. Never report
            # ALREADY_MATERIALIZED when today's snapshot predates that expanded
            # dimension set; create a new immutable snapshot instead.
            if not force_refresh:
                existing_snapshot_rows = self.db.execute(
                    select(MarketEnvironmentState).where(
                        MarketEnvironmentState.snapshot_id == existing.snapshot_id
                    )
                ).scalars().all()
                existing_dimensions = {row.dimension_code for row in existing_snapshot_rows}
                # Snapshots created before scope-aware materialization do not carry
                # the immutable scope descriptor or per-dimension applicability
                # record. Reusing one would make the new resolver appear current
                # while silently omitting the evidence needed to audit scope.
                has_scope_lineage = bool(existing_snapshot_rows) and all(
                    isinstance(getattr(row, "state_payload", None), dict)
                    and (getattr(row, "state_payload", None) or {}).get("scope_descriptor") is not None
                    and (getattr(row, "state_payload", None) or {}).get("scope_mapping") is not None
                    for row in existing_snapshot_rows
                )
                if not has_scope_lineage or not required_dimensions.issubset(existing_dimensions):
                    force_refresh = True
        if existing is not None and not force_refresh:
            snapshot_rows = existing_snapshot_rows or self.db.execute(
                select(MarketEnvironmentState).where(
                    MarketEnvironmentState.snapshot_id == existing.snapshot_id
                )
            ).scalars().all()
            profile.last_materialized_date = today
            profile.last_materialized_at = _as_utc(existing.generated_at)
            profile.last_snapshot_id = existing.snapshot_id
            profile.last_status = "ALREADY_MATERIALIZED"
            profile.last_error = None
            self.db.flush()
            first_payload = (getattr(snapshot_rows[0], "state_payload", None) or {}) if snapshot_rows else {}
            temporal_eligibility = first_payload.get("temporal_eligibility")
            mapping_rows = [
                (getattr(row, "state_payload", None) or {}).get("scope_mapping", {}) for row in snapshot_rows
            ]
            mapping_summary = {
                "dimensions_total": len(snapshot_rows),
                "dimensions_with_applicable_series": sum(1 for item in mapping_rows if item.get("applicable_series_count", 0) > 0),
                "dimensions_without_applicable_series": sum(1 for item in mapping_rows if item.get("applicable_series_count", 0) == 0),
                "applicable_series_total": sum(int(item.get("applicable_series_count", 0)) for item in mapping_rows),
            }
            return {
                "status": "ALREADY_MATERIALIZED",
                "already_materialized": True,
                "snapshot_id": existing.snapshot_id,
                "scope_code": profile.scope_code,
                "scope_descriptor": profile.scope_definition,
                "as_of_date": today.isoformat(),
                "generated_at": existing.generated_at.isoformat() if existing.generated_at else None,
                "dimension_count": len(snapshot_rows),
                "state_record_count": len(snapshot_rows),
                "temporal_eligibility": temporal_eligibility,
                "scope_mapping_summary": mapping_summary,
                "scheduled_time_utc": scheduled_time.isoformat(),
            }

        try:
            result = self.snapshot_service.create_snapshot(
                scope_code=profile.scope_code,
                as_of_date=today,
                scope_descriptor=profile.scope_definition,
                dimension_codes=required_dimension_codes,
                contemporaneous=True,
            )
        except ValueError as exc:
            profile.last_status = "BLOCKED_SCOPE_MAPPING" if "explicit market-scope" in str(exc) else "BLOCKED"
            profile.last_error = str(exc)[:2000]
            self.db.flush()
            return {
                "status": profile.last_status,
                "already_materialized": False,
                "snapshot_id": None,
                "scope_code": profile.scope_code,
                "scope_descriptor": profile.scope_definition,
                "as_of_date": today.isoformat(),
                "generated_at": current_time.isoformat(),
                "dimension_count": 0,
                "state_record_count": 0,
                "scheduled_time_utc": scheduled_time.isoformat(),
                "limitation": profile.last_error,
            }

        actual_generated_at = _as_utc(
            datetime.fromisoformat(result["generated_at"].replace("Z", "+00:00"))
        ) if result.get("generated_at") else current_time
        profile.last_materialized_date = today
        profile.last_materialized_at = actual_generated_at
        profile.last_snapshot_id = result["snapshot_id"]
        profile.last_status = "MATERIALIZED"
        profile.last_error = None
        self.db.flush()
        return {
            "status": "MATERIALIZED",
            "already_materialized": False,
            "snapshot_id": result["snapshot_id"],
            "scope_code": profile.scope_code,
            "scope_descriptor": profile.scope_definition,
            "as_of_date": today.isoformat(),
            "generated_at": result["generated_at"],
            "dimension_count": result["dimension_count"],
            "state_record_count": result["state_record_count"],
            "temporal_eligibility": result["temporal_eligibility"],
            "scope_mapping_summary": result.get("scope_mapping_summary"),
            "scheduled_time_utc": scheduled_time.isoformat(),
            "methodology_version": result["methodology_version"],
        }

    def materialize_for_claim(self, claim_context, dimension_codes, *, created_by_user_id=None, now=None):
        profile, created = self.register_claim_scope(
            claim_context, dimension_codes, created_by_user_id=created_by_user_id
        )
        result = self.materialize_profile(profile, now=now)
        result["scope_profile_created"] = created
        result["daily_schedule_enabled"] = bool(profile.enabled and profile.cadence_code == "DAILY")
        result["claim_id"] = claim_context.claim_id
        result["claim_version_number"] = claim_context.version_number
        result["claim_period_end"] = claim_context.period_end.isoformat() if claim_context.period_end else None
        if claim_context.period_end and result.get("generated_at"):
            claim_cutoff = datetime.combine(claim_context.period_end, time.max, tzinfo=timezone.utc)
            generated_at = _as_utc(datetime.fromisoformat(result["generated_at"].replace("Z", "+00:00")))
            result["eligible_for_claim_period"] = bool(generated_at and generated_at <= claim_cutoff)
        else:
            result["eligible_for_claim_period"] = False
        result["schedule_note"] = (
            "Daily materialization is due at 23:30 UTC. A generated state is only resolvable for claims whose period cutoff includes its actual generation timestamp."
        )
        return result

    def materialize_due_profiles(self, *, now=None, limit=50):
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        current_time = current_time.astimezone(timezone.utc)
        today = current_time.date()
        results = []
        safe_limit = min(max(int(limit), 1), 200)

        candidate_codes = self.db.execute(
            select(MarketEnvironmentStateScopeProfile.scope_code)
            .where(
                MarketEnvironmentStateScopeProfile.enabled.is_(True),
                MarketEnvironmentStateScopeProfile.cadence_code == "DAILY",
                MarketEnvironmentStateScopeProfile.scheduled_time_utc <= current_time.time().replace(tzinfo=None),
                or_(
                    MarketEnvironmentStateScopeProfile.last_materialized_date.is_(None),
                    MarketEnvironmentStateScopeProfile.last_materialized_date <= today,
                ),
            )
            .order_by(MarketEnvironmentStateScopeProfile.scheduled_time_utc, MarketEnvironmentStateScopeProfile.scope_code)
            .limit(safe_limit)
        ).all()

        # Lock one profile at a time. A manual preview made before the configured
        # daily cutoff is refreshed once by the scheduled worker after ingestion.
        for candidate in candidate_codes:
            scope_code = candidate[0]
            profile = self.db.execute(
                select(MarketEnvironmentStateScopeProfile)
                .where(MarketEnvironmentStateScopeProfile.scope_code == scope_code)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if profile is None or not profile.enabled or profile.cadence_code != "DAILY":
                continue
            scheduled_time = profile.scheduled_time_utc or DEFAULT_SCHEDULED_TIME_UTC
            scheduled_cutoff = datetime.combine(today, scheduled_time, tzinfo=timezone.utc)
            if scheduled_time > current_time.time().replace(tzinfo=None):
                continue
            if profile.last_materialized_date is not None and profile.last_materialized_date > today:
                continue
            last_materialized_at = _as_utc(profile.last_materialized_at)
            if profile.last_materialized_date == today and last_materialized_at and last_materialized_at >= scheduled_cutoff:
                continue

            # Also inspect persisted rows: an older manual snapshot may exist
            # even when profile bookkeeping was not completed by an older client.
            existing_today = self._existing_today(scope_code, today)
            existing_generated_at = _as_utc(existing_today.generated_at) if existing_today else None
            force_refresh = bool(
                current_time >= scheduled_cutoff
                and existing_today is not None
                and (existing_generated_at is None or existing_generated_at < scheduled_cutoff)
            )
            if profile.last_materialized_date == today and current_time >= scheduled_cutoff:
                force_refresh = True

            try:
                outcome = self.materialize_profile(
                    profile, now=current_time, force_refresh=force_refresh
                )
                self.db.add(MarketEnvironmentAuditEvent(
                    workspace_id=None,
                    provenance_scope="PLATFORM",
                    actor_user_id=None,
                    event_type="ENVIRONMENT_STATE_SCHEDULED_MATERIALIZATION",
                    entity_type="STATE_SNAPSHOT" if outcome.get("snapshot_id") else "STATE_SCOPE_PROFILE",
                    entity_id=str(outcome.get("snapshot_id") or profile.id)[:64],
                    event_payload={
                        "scope_code": scope_code,
                        "status": outcome.get("status"),
                        "snapshot_id": outcome.get("snapshot_id"),
                        "as_of_date": outcome.get("as_of_date"),
                        "generated_at": outcome.get("generated_at"),
                        "dimension_count": outcome.get("dimension_count", 0),
                        "force_refresh": force_refresh,
                        "limitation": outcome.get("limitation"),
                        "scheduler_time_utc": current_time.isoformat(),
                    },
                ))
                self.db.commit()
                results.append(outcome)
            except Exception as exc:
                self.db.rollback()
                failed_profile = self.db.execute(
                    select(MarketEnvironmentStateScopeProfile).where(
                        MarketEnvironmentStateScopeProfile.scope_code == scope_code
                    )
                ).scalar_one_or_none()
                if failed_profile is not None:
                    failed_profile.last_status = "FAILED"
                    failed_profile.last_error = str(exc)[:2000]
                    self.db.add(MarketEnvironmentAuditEvent(
                        workspace_id=None,
                        provenance_scope="PLATFORM",
                        actor_user_id=None,
                        event_type="ENVIRONMENT_STATE_SCHEDULED_MATERIALIZATION_FAILED",
                        entity_type="STATE_SCOPE_PROFILE",
                        entity_id=str(failed_profile.id)[:64],
                        event_payload={
                            "scope_code": scope_code,
                            "error": str(exc)[:1000],
                            "scheduler_time_utc": current_time.isoformat(),
                        },
                    ))
                    self.db.commit()
                results.append({
                    "status": "FAILED",
                    "scope_code": scope_code,
                    "limitation": str(exc)[:2000],
                })
        return results
