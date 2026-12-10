"""Request-scoped bridge to the existing MT5 desktop adapter (DEAL only).

This is a bounded binding, not a new acquisition engine or provider adapter.
It rejects unsupported scopes and must be explicitly registered with
``EngineDispatch`` under the adapter reference selected by the deployment.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from ..contracts.authorization import AuthorizationGrant
from ..contracts.common import (
    AcquisitionPurpose,
    AuthorizationDenied,
    ContractValidationError,
    TransportOutcome,
    utc_now,
)
from ..contracts.request import EvidenceAcquisitionRequest, EvidenceRequirement, TimeScope
from ..contracts.route import AcquisitionRoute
from ..services.engine_dispatch import EngineAcquisitionPayload
from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import (
    DesktopPackageRawEvidenceAdapter,
)
from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import (
    raw_metadata_builder,
)

# Canonical fields on Desktop Trading Engine DealEvidence. These are the only
# source-record fields this first bounded MT5 binding can retain in UEA.
MT5_DEAL_FIELDS = frozenset({
    "deal_id", "execution_id", "order_id", "position_id", "deal_type", "side",
    "symbol", "asset_class", "exchange", "market", "quantity", "price", "value",
    "created_at", "updated_at", "closed_at", "realized_pnl", "commission", "swap",
    "fee", "deal_time", "external_reference",
})

# Needed to identify, time-bound and de-duplicate an acquired record even when
# the claim's domain-specific field list does not explicitly name these fields.
MT5_DEAL_LINEAGE_FIELDS = frozenset({"deal_id", "deal_time", "symbol"})


class ScopedMT5DealAcquisitionHandler:
    """Callable EngineDispatch handler for one authorized MT5 history window.

    Supported in this proof slice:
      * one existing Provider Connection bound to one PSC;
      * exactly one authorized MT5 account;
      * required start and end times;
      * DEAL records only;
      * known canonical deal fields only;
      * optional exact-symbol filtering;
      * field projection before evidence crosses into UEA.

    Everything else is rejected instead of falling back to broad legacy sync.
    """

    ENGINE_NAME = "desktop_trading_engine"
    DEFAULT_ADAPTER_REF = "mt5-scoped-deals-v1"

    def __init__(
        self,
        *,
        connection_resolver: Callable[[int, str], Any],
        adapter_ref: str = DEFAULT_ADAPTER_REF,
        raw_evidence_adapter: Any | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not callable(connection_resolver):
            raise TypeError("connection_resolver must be callable")
        if not isinstance(adapter_ref, str) or not adapter_ref.strip():
            raise ValueError("adapter_ref must be explicitly configured")
        self.connection_resolver = connection_resolver
        self.adapter_ref = adapter_ref.strip()
        self.raw_evidence_adapter = raw_evidence_adapter or DesktopPackageRawEvidenceAdapter()
        self.clock = clock or utc_now

    @classmethod
    def from_provider_connections_service(
        cls,
        provider_connections_service: Any,
        *,
        adapter_ref: str = DEFAULT_ADAPTER_REF,
        raw_evidence_adapter: Any | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> "ScopedMT5DealAcquisitionHandler":
        """Build a resolver using the existing workspace-scoped PC service.

        The existing service loads exactly one connection and establishes its
        provider connection. It does not invoke the legacy wide synchronization
        method. Private service method use is localized to this binding so the
        app can replace it with a public scoped-runtime lookup later.
        """
        loader = getattr(provider_connections_service, "_load_connection", None)
        if not callable(loader):
            raise TypeError("Provider Connections service must expose the scoped _load_connection contract")

        def resolve(workspace_id: int, connection_id: str) -> Any:
            return loader(
                workspace_id=workspace_id,
                connection_id=connection_id,
                connect=True,
            )

        return cls(
            connection_resolver=resolve,
            adapter_ref=adapter_ref,
            raw_evidence_adapter=raw_evidence_adapter,
            clock=clock,
        )

    def __call__(
        self,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        grant: AuthorizationGrant,
    ) -> EngineAcquisitionPayload:
        started_at = self.clock()
        requirement = self._requirement_for_route(request, route)
        account_id = self._exact_account_scope(request, requirement)
        start_time, end_time = self._bounded_time_scope(requirement)
        required_fields, projected_fields, limitations = self._validate_scope(
            request=request,
            route=route,
            grant=grant,
            requirement=requirement,
            account_id=account_id,
            start_time=start_time,
            end_time=end_time,
        )

        runtime = self.connection_resolver(request.workspace_id, route.connection_id or "")
        connection = getattr(runtime, "connection", None)
        provider = getattr(runtime, "provider", None)
        if connection is None or provider is None:
            raise ContractValidationError("Provider Connections did not return a runtime connection")
        if int(getattr(connection, "workspace_id", 0) or 0) != request.workspace_id:
            raise AuthorizationDenied("Provider Connection belongs to a different workspace")
        if str(getattr(connection, "id", "")) != str(route.connection_id):
            raise AuthorizationDenied("Provider Connections returned a different connection than the route selected")
        configuration = getattr(connection, "configuration", None) or {}
        if configuration.get("provider_source_context_id") != route.psc_id:
            raise AuthorizationDenied("Provider Connection PSC does not match the selected IEC route")

        connector = getattr(provider, "connector", None)
        adapter = getattr(connector, "adapter", None) if connector is not None else None
        if connector is None or adapter is None:
            raise ContractValidationError("Selected connection does not expose a Desktop Trading adapter")
        if str(getattr(adapter, "provider_name", "")).strip().lower() != "metatrader 5":
            raise ContractValidationError("The scoped DEAL binding only supports the existing MetaTrader 5 adapter")
        if not callable(getattr(adapter, "acquire_scoped_deals", None)):
            raise ContractValidationError("MT5 adapter does not expose the required bounded deal-acquisition method")
        is_connected = getattr(provider, "connected", None)
        if is_connected is False:
            raise ContractValidationError("Provider Connection did not establish the MT5 terminal connection")

        try:
            native_payload = adapter.acquire_scoped_deals(
                account_id=account_id,
                start_time=start_time,
                end_time=end_time,
            )
            # Reuse the canonical Desktop Trading translation and raw-adapter
            # boundaries. The broad provider.acquire()/legacy synchronize path
            # is never invoked here.
            package = connector.pipeline.run(native_payload)
            raw_evidence = self.raw_evidence_adapter.adapt(
                package,
                workspace_id=request.workspace_id,
                provider_source_context_id=route.psc_id,
            )
        except PermissionError as exc:
            raise AuthorizationDenied("MT5 account identity did not match the authorized request scope") from exc
        except (ContractValidationError, AuthorizationDenied):
            raise
        except Exception as exc:
            # Do not expose SDK exception messages in a public contract result.
            completed_at = self.clock()
            return EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.FAILED,
                availability_state="EXTRACTION_FAILED",
                requested_scope=self._scope_summary(request, requirement, account_id),
                returned_scope={},
                registration_payload=None,
                returned_time_scope=None,
                limitations=tuple(limitations),
                errors=({"stage": "MT5_SCOPED_ACQUISITION", "reason": "SOURCE_ADAPTER_FAILED", "error_type": type(exc).__name__},),
                started_at=started_at,
                completed_at=completed_at,
                metadata={"adapter_ref": self.adapter_ref, "source_record_type": "DEAL"},
            )

        allowed_symbols = self._requested_instruments(request, requirement)
        retained: list[Any] = []
        rejected_missing_fields = 0
        rejected_out_of_window = 0
        for evidence in raw_evidence:
            evidence_type = getattr(getattr(evidence, "evidence_type", None), "value", getattr(evidence, "evidence_type", None))
            if str(evidence_type).upper() != "DEAL":
                # The Desktop package may also derive TRADE or identity and
                # account records. They must never leak into this DEAL request.
                continue
            actual_workspace = getattr(getattr(getattr(evidence, "metadata", None), "workspace", None), "workspace_id", None)
            if actual_workspace != request.workspace_id:
                raise AuthorizationDenied("Raw evidence crossed the requested workspace boundary")
            actual_account = getattr(getattr(getattr(evidence, "metadata", None), "account", None), "broker_account_id", None)
            if str(actual_account or "") != account_id:
                raise AuthorizationDenied("Raw evidence account does not match the authorized account scope")
            custom = getattr(evidence, "custom_fields", None) or {}
            if custom.get("provider_source_context_id") != route.psc_id:
                raise AuthorizationDenied("Raw evidence PSC lineage does not match the selected route")

            symbol = getattr(getattr(evidence, "instrument", None), "symbol", None)
            if allowed_symbols and symbol not in allowed_symbols:
                continue
            event_time = getattr(getattr(evidence, "timing", None), "executed_at", None)
            if not isinstance(event_time, datetime) or event_time.tzinfo is None or event_time.utcoffset() is None:
                rejected_out_of_window += 1
                continue
            event_time = event_time.astimezone(timezone.utc)
            if event_time < start_time or event_time > end_time:
                rejected_out_of_window += 1
                continue

            source_payload = getattr(evidence, "raw_payload", None) or {}
            missing = [name for name in required_fields if source_payload.get(name) is None]
            missing.extend(name for name in MT5_DEAL_LINEAGE_FIELDS if source_payload.get(name) is None and name not in missing)
            if missing:
                rejected_missing_fields += 1
                continue

            # Keep only fields covered by both the explicit requirement and
            # current grant. Required fields and minimum lineage fields have
            # already been separately authorized. This payload is hashed again
            # after projection; no unrequested deal field reaches UEA.
            projected = {
                name: source_payload.get(name)
                for name in sorted(projected_fields)
                if name in source_payload
            }
            evidence.raw_payload = projected
            evidence.metadata.transport.payload_hash = raw_metadata_builder.hash_payload(projected)
            evidence.metadata.transport.evidence_hash = evidence.metadata.transport.payload_hash
            evidence.metadata.transport.payload_size = raw_metadata_builder.payload_size(projected)
            evidence.custom_fields["iec_request_id"] = request.request_id
            evidence.custom_fields["iec_requirement_id"] = requirement.requirement_id
            evidence.custom_fields["iec_scope_kind"] = "ACCOUNT_BOUNDED_DEAL_HISTORY"
            retained.append(evidence)

        completed_at = self.clock()
        if rejected_missing_fields:
            limitations.append("RECORDS_WITH_MISSING_REQUIRED_OR_LINEAGE_FIELDS_OMITTED")
        if rejected_out_of_window:
            limitations.append("RECORDS_WITHOUT_VALID_IN_WINDOW_EVENT_TIME_OMITTED")
        if not retained:
            availability_state = "NOT_OBSERVED" if not rejected_missing_fields and not rejected_out_of_window else "NOT_PROVIDED"
        else:
            availability_state = "AVAILABLE"
        transport_outcome = (
            TransportOutcome.PARTIAL
            if (rejected_missing_fields or rejected_out_of_window or "OPTIONAL_FIELDS_NOT_AUTHORIZED_OMITTED" in limitations)
            else TransportOutcome.SUCCEEDED
        )
        returned_symbols = sorted({str(item.instrument.symbol) for item in retained if getattr(item.instrument, "symbol", None)})
        return EngineAcquisitionPayload(
            transport_outcome=transport_outcome,
            availability_state=availability_state,
            requested_scope=self._scope_summary(request, requirement, account_id),
            returned_scope={
                "account_ids": [account_id],
                "instrument_ids": returned_symbols,
                "record_types": ["DEAL"],
                "record_count": len(retained),
                "field_names": sorted(projected_fields),
            },
            registration_payload=tuple(retained),
            returned_time_scope=(
                TimeScope(
                    start=min(item.timing.executed_at.astimezone(timezone.utc) for item in retained),
                    end=max(item.timing.executed_at.astimezone(timezone.utc) for item in retained),
                ) if retained else None
            ),
            limitations=tuple(sorted(set(limitations))),
            errors=tuple(
                ([{"stage": "MT5_SCOPED_ACQUISITION", "reason": "RECORDS_MISSING_REQUIRED_FIELDS", "count": rejected_missing_fields}] if rejected_missing_fields else [])
                + ([{"stage": "MT5_SCOPED_ACQUISITION", "reason": "RECORDS_OUTSIDE_OR_WITHOUT_TIME", "count": rejected_out_of_window}] if rejected_out_of_window else [])
            ),
            started_at=started_at,
            completed_at=completed_at,
            metadata={
                "adapter_ref": self.adapter_ref,
                "source_record_type": "DEAL",
                "account_scope_verified": True,
                "field_projection_applied": True,
            },
        )

    def _requirement_for_route(self, request: EvidenceAcquisitionRequest, route: AcquisitionRoute) -> EvidenceRequirement:
        if route.engine_name != self.ENGINE_NAME:
            raise ContractValidationError("MT5 deal binding cannot serve a different acquisition engine")
        if route.adapter_ref != self.adapter_ref:
            raise ContractValidationError("route adapter_ref does not match the configured MT5 scoped binding")
        if route.request_id != request.request_id or route.workspace_id != request.workspace_id:
            raise AuthorizationDenied("route request or workspace identity mismatch")
        if route.institutional_profile_id != request.institutional_profile_id:
            raise AuthorizationDenied("route institutional profile mismatch")
        if not route.connection_id or not route.psc_id or not route.source_node_id:
            raise ContractValidationError("scoped MT5 acquisition requires connection, PSC and source-node references")
        if request.purpose not in {
            AcquisitionPurpose.CLAIM_EVIDENCE,
            AcquisitionPurpose.REVALIDATION,
            AcquisitionPurpose.APPROVED_BACKFILL,
            AcquisitionPurpose.SCHEDULED_REFRESH,
        }:
            raise ContractValidationError("this purpose is not permitted to execute a scoped source read")
        matched = [item for item in request.requirements if item.requirement_id == route.requirement_id]
        if len(matched) != 1:
            raise ContractValidationError("route must reference exactly one requirement in the UEC request")
        requirement = matched[0]
        requested_record_types = {str(item).strip().upper() for item in requirement.record_types}
        route_record_types = {str(item).strip().upper() for item in route.requested_record_types}
        if requested_record_types != {"DEAL"} or route_record_types != {"DEAL"}:
            raise ContractValidationError("this first scoped MT5 binding supports explicitly requested DEAL records only")
        if requirement.source_metric_policy.value != "RAW_EVIDENCE_REQUIRED":
            raise ContractValidationError("this MT5 binding supplies raw DEAL records only; source-metric alternatives are not implemented")
        if not requirement.source_acquisition_required:
            raise ContractValidationError("the selected requirement does not authorize source acquisition")
        return requirement

    @staticmethod
    def _effective_scope_values(
        request_values: tuple[str, ...],
        requirement_values: tuple[str, ...],
        *,
        dimension: str,
    ) -> tuple[str, ...]:
        """Resolve a narrow requirement scope inside the outer request scope.

        A requirement may narrow a multi-account/request-wide envelope, but it
        cannot introduce any population not present in that outer envelope.
        """
        request_ids = {str(value).strip() for value in request_values if str(value).strip()}
        requirement_ids = {str(value).strip() for value in requirement_values if str(value).strip()}
        if request_ids and requirement_ids and not requirement_ids.issubset(request_ids):
            raise ContractValidationError(
                f"requirement {dimension} scope expands beyond the outer request scope"
            )
        effective = requirement_ids or request_ids
        return tuple(sorted(effective))

    @classmethod
    def _exact_account_scope(cls, request: EvidenceAcquisitionRequest, requirement: EvidenceRequirement) -> str:
        ids = cls._effective_scope_values(
            tuple(request.scope.account_ids or ()),
            tuple(requirement.scope.account_ids or ()),
            dimension="account",
        )
        if len(ids) != 1 or "*" in ids:
            raise ContractValidationError("scoped MT5 deal acquisition requires exactly one explicit account ID")
        return ids[0]

    def _bounded_time_scope(self, requirement: EvidenceRequirement) -> tuple[datetime, datetime]:
        start = requirement.time_scope.start
        end = requirement.time_scope.end
        if start is None or end is None:
            raise ContractValidationError("scoped MT5 deal acquisition requires explicit start and end times")
        if start.tzinfo is None or start.utcoffset() is None or end.tzinfo is None or end.utcoffset() is None:
            raise ContractValidationError("scoped MT5 deal acquisition requires timezone-aware bounds")
        start = start.astimezone(timezone.utc)
        end = end.astimezone(timezone.utc)
        if start > end:
            raise ContractValidationError("time-scope start cannot be after end")
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ContractValidationError("IEC clock must return a timezone-aware timestamp")
        if end > now.astimezone(timezone.utc):
            raise ContractValidationError("scoped MT5 deal acquisition cannot include future time")
        return start, end

    def _validate_scope(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        grant: AuthorizationGrant,
        requirement: EvidenceRequirement,
        account_id: str,
        start_time: datetime,
        end_time: datetime,
    ) -> tuple[set[str], set[str], list[str]]:
        now = self.clock()
        if grant.workspace_id != request.workspace_id or grant.institutional_profile_id != request.institutional_profile_id:
            raise AuthorizationDenied("authorization grant tenant/profile does not match the request")
        if route.source_node_id not in grant.source_node_ids and route.psc_id not in grant.psc_ids:
            raise AuthorizationDenied("authorization grant does not include the selected IEC source")
        if route.requested_record_types != ("DEAL",):
            raise ContractValidationError("route requested record types must be exactly DEAL")
        route_fields = {str(item).strip() for item in route.requested_fields if str(item).strip()}
        requirement_fields = set(requirement.required_fields) | set(requirement.optional_fields)
        if not set(requirement.required_fields).issubset(route_fields):
            raise AuthorizationDenied("route omits one or more required UEC fields")
        if not route_fields.issubset(requirement_fields):
            raise AuthorizationDenied("route requests fields outside the UEC requirement")
        if route.requested_time_scope != requirement.time_scope:
            raise AuthorizationDenied("route time scope does not match the UEC requirement")
        if grant.state.upper() != "ACTIVE" or not grant.read_only:
            raise AuthorizationDenied("an active read-only grant is required")
        if grant.revoked_at is not None and now >= grant.revoked_at:
            raise AuthorizationDenied("authorization grant has been revoked")
        if now < grant.effective_from:
            raise AuthorizationDenied("authorization grant is not yet effective")
        if grant.expires_at is not None and now >= grant.expires_at:
            raise AuthorizationDenied("authorization grant has expired")
        if not (set(grant.operations) & {"READ_EVIDENCE", "ACQUIRE_EVIDENCE"}):
            raise AuthorizationDenied("grant does not permit evidence reads")
        if requirement.evidence_family not in grant.evidence_families:
            raise AuthorizationDenied("grant does not authorize the requested evidence family")

        grant_records = {str(v).upper() for v in grant.record_types}
        if "DEAL" not in grant_records and not bool(grant.metadata.get("allow_all_record_types", False)):
            raise AuthorizationDenied("grant does not authorize DEAL records")
        requested_start = grant.authorized_time_scope.start
        requested_end = grant.authorized_time_scope.end
        if requested_start is not None and start_time < requested_start:
            raise AuthorizationDenied("requested history begins before the grant's time scope")
        if requested_end is not None and end_time > requested_end:
            raise AuthorizationDenied("requested history ends after the grant's time scope")
        allowed_accounts = set(str(v) for v in grant.authorized_scope.get("account_ids", ()) or ())
        if "*" not in allowed_accounts and account_id not in allowed_accounts:
            raise AuthorizationDenied("grant does not authorize the requested account")

        requested_symbols = set(self._requested_instruments(request, requirement))
        grant_symbols = set(str(v) for v in grant.authorized_scope.get("instrument_ids", ()) or ())
        if grant_symbols and "*" not in grant_symbols:
            if not requested_symbols:
                raise AuthorizationDenied(
                    "grant is instrument-restricted; the request must explicitly select authorized instruments"
                )
            if not requested_symbols.issubset(grant_symbols):
                raise AuthorizationDenied("requested instruments exceed the grant's instrument scope")

        unsupported_scopes: list[str] = []
        for scope in (request.scope, requirement.scope):
            for key in ("entity_ids", "portfolio_ids", "vehicle_ids", "strategy_ids", "jurisdictions", "currencies"):
                if getattr(scope, key, ()):
                    unsupported_scopes.append(key)
        if unsupported_scopes:
            raise ContractValidationError("MT5 DEAL binding cannot enforce these scopes: " + ", ".join(sorted(set(unsupported_scopes))))

        required = {str(item).strip() for item in requirement.required_fields if str(item).strip()}
        optional = {str(item).strip() for item in requirement.optional_fields if str(item).strip()}
        unknown = (required | optional) - MT5_DEAL_FIELDS
        if unknown:
            raise ContractValidationError("unsupported canonical DEAL fields: " + ", ".join(sorted(unknown)))
        if not required:
            raise ContractValidationError("scoped MT5 DEAL requests must specify at least one required field")
        if not MT5_DEAL_LINEAGE_FIELDS.issubset(MT5_DEAL_FIELDS):  # defensive invariant
            raise RuntimeError("MT5 deal lineage field set is invalid")

        grant_fields = {str(item).strip() for item in grant.fields if str(item).strip()}
        all_fields_allowed = "*" in grant_fields or bool(grant.metadata.get("allow_all_fields", False))
        if not all_fields_allowed and (not required.issubset(grant_fields) or not MT5_DEAL_LINEAGE_FIELDS.issubset(grant_fields)):
            raise AuthorizationDenied("grant must authorize required fields and the minimum DEAL identity/time lineage fields")
        route_fields = {str(item).strip() for item in route.requested_fields if str(item).strip()}
        route_optional = optional & route_fields
        permitted_optional = route_optional if all_fields_allowed else route_optional & grant_fields
        permitted_requested = required | permitted_optional
        projected = permitted_requested | MT5_DEAL_LINEAGE_FIELDS
        limitations: list[str] = []
        if optional - route_optional:
            limitations.append("OPTIONAL_FIELDS_NOT_SUPPORTED_OR_NOT_AUTHORIZED_BY_SELECTED_ROUTE_OMITTED")
        if route_optional - permitted_optional:
            limitations.append("OPTIONAL_FIELDS_NOT_AUTHORIZED_OMITTED")
        return required, projected, limitations

    @classmethod
    def _requested_instruments(cls, request: EvidenceAcquisitionRequest, requirement: EvidenceRequirement) -> set[str]:
        return set(cls._effective_scope_values(
            tuple(request.scope.instrument_ids or ()),
            tuple(requirement.scope.instrument_ids or ()),
            dimension="instrument",
        ))

    @staticmethod
    def _scope_summary(request: EvidenceAcquisitionRequest, requirement: EvidenceRequirement, account_id: str) -> dict[str, Any]:
        return {
            "account_ids": [account_id],
            "instrument_ids": sorted(ScopedMT5DealAcquisitionHandler._requested_instruments(request, requirement)),
            "record_types": ["DEAL"],
            "start": requirement.time_scope.start.isoformat() if requirement.time_scope.start else None,
            "end": requirement.time_scope.end.isoformat() if requirement.time_scope.end else None,
        }
