"""
Trading Truth Layer (TTL)

Gateway Engine

Canonical provider-neutral synchronization pipeline:

    acquire -> normalize -> translate -> assemble

Provider-specific acquisition stays inside adapters and optional bridges.
Evidence Registry publication stays outside this module.
"""

from __future__ import annotations

from abc import ABC
from datetime import datetime
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional

from uuid import uuid4

from .models import (
    AccountEvidence,
    BalanceEvidence,
    EquityEvidence,
    MarginEvidence,
    AuthenticationEvidence,
    ConnectionEvidence,
    EndpointEvidence,
    ExecutionEvidence,
    GatewayEvidence,
    GatewayEvidencePackage,
    GatewayType,
    InstrumentEvidence,
    MarketDataEvidence,
    OrderEvidence,
    PositionEvidence,
    QuoteEvidence,
    SessionEvidence,
    SynchronizationStatistics,
    SynchronizationSummary,
    TradeEvidence,
)

from .normalizer import GatewayNormalizationManager
from .translators import GatewayTranslatorManager


EVIDENCE_CLASS_MAP = {
    "gateways": GatewayEvidence,
    "sessions": SessionEvidence,
    "authentications": AuthenticationEvidence,
    "endpoints": EndpointEvidence,
    "connections": ConnectionEvidence,
    "accounts": AccountEvidence,
    "balances": BalanceEvidence,
    "equities": EquityEvidence,
    "margins": MarginEvidence,
    "instruments": InstrumentEvidence,
    "market_data": MarketDataEvidence,
    "quotes": QuoteEvidence,
    "orders": OrderEvidence,
    "executions": ExecutionEvidence,
    "positions": PositionEvidence,
    "trades": TradeEvidence,
}

EVIDENCE_CATEGORIES = tuple(
    EVIDENCE_CLASS_MAP.keys()
)

# IBKR market-data permission/availability messages affect only the optional
# market-data stage. They are retained as warnings and must not invalidate an
# otherwise successful Gateway synchronization.
NON_FATAL_ACQUISITION_ERROR_CODES = frozenset(
    {
        354,
        10089,
        10186,
        10197,
    }
)

ALIASES = {
    "gateway": "gateways",
    "gateways": "gateways",
    "session": "sessions",
    "sessions": "sessions",
    "authentication": "authentications",
    "auth": "authentications",
    "authentications": "authentications",
    "endpoint": "endpoints",
    "endpoints": "endpoints",
    "connection": "connections",
    "connections": "connections",
    "account": "accounts",
    "accounts": "accounts",
    "balance": "balances",
    "balances": "balances",
    "equity": "equities",
    "equities": "equities",
    "margin": "margins",
    "margins": "margins",
    "instrument": "instruments",
    "instruments": "instruments",
    "market_data": "market_data",
    "marketdata": "market_data",
    "quote": "quotes",
    "quotes": "quotes",
    "order": "orders",
    "orders": "orders",
    "execution": "executions",
    "executions": "executions",
    "position": "positions",
    "positions": "positions",
    "trade": "trades",
    "trades": "trades",
}


def _canonical(value: Any) -> str:
    raw = getattr(
        value,
        "value",
        value,
    )

    key = (
        str(raw)
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )

    return ALIASES.get(
        key,
        key,
    )


def _read(
    obj: Any,
    key: str,
) -> Any:
    if isinstance(
        obj,
        Mapping,
    ):
        return obj.get(
            key
        )

    return getattr(
        obj,
        key,
        None,
    )


def _collection(
    value: Any,
) -> list[Any]:
    if value is None:
        return []

    if isinstance(
        value,
        list,
    ):
        return value

    if isinstance(
        value,
        tuple,
    ):
        return list(value)

    if isinstance(
        value,
        (str, bytes),
    ):
        return [value]

    if isinstance(
        value,
        Iterable,
    ):
        return list(value)

    return [value]


def _dedupe_acquired_category_objects(
    objects: list[Any],
) -> list[Any]:
    """
    Remove exact duplicate objects from one acquired category only.

    This is a structural guard against providers returning the same native
    object more than once in one snapshot. It does not merge records, invent
    identities, or deduplicate across synchronization cycles. The UEA remains
    responsible for registry-level duplicate handling.
    """
    output: list[Any] = []
    seen: set[str] = set()

    for obj in objects:
        if isinstance(obj, Mapping):
            try:
                key = repr(sorted(obj.items(), key=lambda item: str(item[0])))
            except Exception:
                key = repr(obj)
        else:
            key = repr(obj)

        if key in seen:
            continue
        seen.add(key)
        output.append(obj)

    return output


class SynchronizationContext:

    def __init__(self) -> None:
        self.started_at = datetime.utcnow()

        self.completed_at: Optional[
            datetime
        ] = None

        self.raw_objects: List[Any] = []

        self.normalized_objects: List[Any] = []

        self.translated_objects: List[Any] = []

        self.statistics = (
            SynchronizationStatistics()
        )

        self.metadata: Dict[str, Any] = {}

    def complete(self) -> None:
        self.completed_at = datetime.utcnow()


class BaseGatewaySynchronizer(ABC):

    def initialize(self) -> None:
        pass

    def close(self) -> None:
        pass


class GatewaySynchronizer(
    BaseGatewaySynchronizer
):
    """
    Canonical Gateway synchronization orchestrator.
    """

    def __init__(
        self,
    ) -> None:
        self.created_at = datetime.utcnow()

    # ------------------------------------------------------------------
    # Acquisition
    # ------------------------------------------------------------------

    def acquire(
        self,
        *,
        adapter: Any,
        context: SynchronizationContext,
    ) -> Any:
        acquired = adapter.acquire()

        context.raw_objects.append(
            acquired
        )

        acquisition_errors = _collection(
            _read(
                acquired,
                "errors",
            )
        )

        acquisition_warnings = _collection(
            _read(
                acquired,
                "warnings",
            )
        )

        status_messages = _collection(
            _read(
                acquired,
                "status_messages",
            )
        )

        # Classify provider acquisition errors before writing synchronization
        # metadata. Only fatal errors belong in ``acquisition_errors``.
        # Optional/non-fatal provider messages are retained as warnings and
        # must never make the Gateway package unsuccessful.
        acquisition_warnings = _collection(
            _read(
                acquired,
                "warnings",
            )
        )

        status_messages = _collection(
            _read(
                acquired,
                "status_messages",
            )
        )

        fatal_errors: list[Any] = []
        non_fatal_errors: list[Any] = []

        for error in acquisition_errors:
            code = _read(error, "code")

            try:
                code_int = int(code)
            except (TypeError, ValueError):
                code_int = None

            request_id = _read(error, "request_id")
            market_data_scoped = False
            try:
                market_data_scoped = int(request_id) >= 10000
            except (TypeError, ValueError):
                pass

            if (
                code_int in NON_FATAL_ACQUISITION_ERROR_CODES
                or market_data_scoped
            ):
                non_fatal_errors.append(error)
            else:
                fatal_errors.append(error)

        # Always overwrite the classification, including an empty fatal list.
        # This is the critical fix: a previous raw error list must not survive
        # classification simply because fatal_errors is empty.
        context.metadata[
            "acquisition_errors"
        ] = fatal_errors

        context.metadata[
            "acquisition_warnings"
        ] = [
            *non_fatal_errors,
            *acquisition_warnings,
        ]

        context.metadata[
            "provider_status_messages"
        ] = status_messages

        context.statistics.warnings = (
            len(
                context.metadata[
                    "acquisition_warnings"
                ]
            )
            + len(status_messages)
        )

        return acquired

    # ------------------------------------------------------------------
    # Category extraction
    # ------------------------------------------------------------------

    @classmethod
    def extract_categories(
        cls,
        acquired: Any,
    ) -> Dict[str, list[Any]]:

        if isinstance(
            acquired,
            GatewayEvidencePackage,
        ):
            return acquired.evidence_by_type()

        result = {
            category: []
            for category in EVIDENCE_CATEGORIES
        }

        for category in EVIDENCE_CATEGORIES:
            value = _read(
                acquired,
                category,
            )

            if value is None and category.endswith(
                "s"
            ):
                value = _read(
                    acquired,
                    category[:-1],
                )

            result[category] = _dedupe_acquired_category_objects(
                _collection(value)
            )

        return result

    # ------------------------------------------------------------------
    # Normalization
    # ------------------------------------------------------------------

    def normalize(
        self,
        *,
        normalization_manager:
            GatewayNormalizationManager,
        acquired: Any,
        context: SynchronizationContext,
    ) -> Dict[str, Any]:

        normalized: Dict[str, Any] = {}

        categories = self.extract_categories(
            acquired
        )

        for evidence_type, objects in categories.items():

            items: list[Any] = []

            for obj in objects:

                result = (
                    normalization_manager.normalize(
                        evidence_type=evidence_type,
                        obj=obj,
                    )
                )

                if not result.successful:
                    context.statistics.validation_errors += 1

                    context.metadata.setdefault(
                        "normalization_errors",
                        [],
                    ).extend(
                        result.errors
                    )

                    continue

                if result.warnings:
                    context.metadata.setdefault(
                        "normalization_warnings",
                        [],
                    ).extend(
                        result.warnings
                    )

                items.append(
                    result
                )

                context.normalized_objects.append(
                    result
                )

            normalized[
                evidence_type
            ] = items

        context.statistics.evidence_objects = sum(
            len(objects)
            for objects in categories.values()
        )

        context.statistics.infrastructure_objects = sum(
            len(
                categories.get(
                    name,
                    (),
                )
            )
            for name in (
                "gateways",
                "sessions",
                "authentications",
                "endpoints",
                "connections",
                "accounts",
            )
        )

        context.statistics.financial_objects = sum(
            len(
                categories.get(
                    name,
                    (),
                )
            )
            for name in (
                "balances",
                "equities",
                "margins",
            )
        )

        context.statistics.market_objects = sum(
            len(
                categories.get(
                    name,
                    (),
                )
            )
            for name in (
                "instruments",
                "market_data",
                "quotes",
            )
        )

        return normalized

    # ------------------------------------------------------------------
    # Evidence class
    # ------------------------------------------------------------------

    @staticmethod
    def evidence_class(
        evidence_type: str,
    ) -> type[Any]:

        key = _canonical(
            evidence_type
        )

        try:
            return EVIDENCE_CLASS_MAP[
                key
            ]

        except KeyError as exc:
            raise KeyError(
                "Unknown Gateway evidence category: "
                f"{evidence_type!r}"
            ) from exc

    # ------------------------------------------------------------------
    # Translation
    # ------------------------------------------------------------------

    def translate(
        self,
        *,
        translator_manager:
            GatewayTranslatorManager,
        normalized: Dict[str, Any],
        context: SynchronizationContext,
    ) -> Dict[str, Any]:

        translated: Dict[str, Any] = {}

        for evidence_type, objects in normalized.items():
            items: list[Any] = []

            for obj in objects:
                try:
                    native_object = obj

                    # NormalizationResult is intentionally preserved as the
                    # translator input. The canonical synchronization context is
                    # carried alongside the normalized payload rather than mixed
                    # into provider-specific fields.
                    if isinstance(
                        obj,
                        dict,
                    ):
                        native_object = {
                            **obj,
                            "_gateway_context": {
                                **context.metadata,
                            },
                        }

                    translation_context = {
                        **context.metadata,
                        "synchronization_status": "completed",
                        "synchronized_at": (
                            context.completed_at
                            or datetime.utcnow()
                        ),
                    }

                    try:
                        canonical = translator_manager.translate(
                            evidence_type=self.evidence_class(
                                evidence_type
                            ),
                            native_object=native_object,
                            context=translation_context,
                        )
                    except TypeError as exc:
                        # Backward-compatible bridge for translator managers
                        # that still expose the legacy two-argument contract.
                        if "unexpected keyword argument 'context'" not in str(exc):
                            raise

                        canonical = translator_manager.translate(
                            evidence_type=self.evidence_class(
                                evidence_type
                            ),
                            native_object=native_object,
                        )

                except Exception as exc:

                    context.statistics.translation_errors += 1

                    context.metadata.setdefault(
                        "translation_errors",
                        [],
                    ).append(
                        str(exc)
                    )

                    continue

                items.append(
                    canonical
                )

                context.translated_objects.append(
                    canonical
                )

            translated[
                evidence_type
            ] = items

        context.statistics.translated_objects = (
            len(
                context.translated_objects
            )
        )

        return translated

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _first(
        values: Any,
    ) -> Any:
        return (
            values[0]
            if values
            else None
        )

    @staticmethod
    def _gateway_type(
        value: Any,
    ) -> GatewayType:

        if isinstance(
            value,
            GatewayType,
        ):
            return value

        try:
            return GatewayType(
                str(value)
            )
        except (
            TypeError,
            ValueError,
        ):
            return GatewayType.UNKNOWN

    # ------------------------------------------------------------------
    # Assembly
    # ------------------------------------------------------------------

    def assemble(
        self,
        *,
        translated: Dict[str, Any],
        context: SynchronizationContext,
    ) -> GatewayEvidencePackage:

        acquisition_errors = _collection(
            context.metadata.get(
                "acquisition_errors"
            )
        )

        acquisition_warnings = _collection(
            context.metadata.get(
                "acquisition_warnings"
            )
        )

        # Synchronization warnings are diagnostic only. Successful means
        # there are no fatal acquisition, validation, or translation errors.
        successful = (
            len(acquisition_errors) == 0
            and context.statistics.validation_errors == 0
            and context.statistics.translation_errors == 0
        )

        # Absence of optional provider observations is not itself a failure.
        # Market-data/quote availability is retained as a warning condition.
        market_data_count = len(
            _collection(
                translated.get("market_data")
            )
        )
        quote_count = len(
            _collection(
                translated.get("quotes")
            )
        )

        if market_data_count == 0:
            context.metadata.setdefault(
                "acquisition_warnings",
                [],
            ).append(
                {
                    "warning_type": "market_data_unavailable",
                    "message": (
                        "No MARKET_DATA observation was returned by the provider."
                    ),
                }
            )

        if quote_count == 0:
            context.metadata.setdefault(
                "acquisition_warnings",
                [],
            ).append(
                {
                    "warning_type": "quote_unavailable",
                    "message": (
                        "No QUOTE observation was returned by the provider."
                    ),
                }
            )

        if acquisition_warnings:
            context.statistics.warnings = len(
                acquisition_warnings
            )

        # Warnings and provider status notifications are explicitly non-fatal.
        # They remain attached to synchronization metadata for auditability.
        context.statistics.warnings = (
            len(
                _collection(
                    context.metadata.get(
                        "acquisition_warnings"
                    )
                )
            )
            + len(
                _collection(
                    context.metadata.get(
                        "provider_status_messages"
                    )
                )
            )
            + len(
                _collection(
                    context.metadata.get(
                        "normalization_warnings"
                    )
                )
            )
        )

        gateway_type = self._gateway_type(
            context.metadata.get(
                "gateway_type"
            )
        )

        summary = SynchronizationSummary(
            synchronization_id=context.metadata.get(
                "synchronization_id"
            ),
            provider_name=context.metadata.get(
                "provider_name"
            ),
            provider_version=context.metadata.get(
                "provider_version"
            ),
            gateway_type=gateway_type,
            started_at=context.started_at,
            completed_at=datetime.utcnow(),
            successful=successful,
            message=(
                "Gateway synchronization completed."
                if successful
                else
                "Gateway synchronization completed with errors."
            ),
            statistics=context.statistics,
        )

        metadata = {
            **context.metadata,
            "synchronization_completed_at":
                datetime.utcnow().isoformat(),
        }

        return GatewayEvidencePackage(
            summary=summary,

            gateway=self._first(
                translated.get(
                    "gateways"
                )
            ),

            session=self._first(
                translated.get(
                    "sessions"
                )
            ),

            authentication=self._first(
                translated.get(
                    "authentications"
                )
            ),

            endpoint=self._first(
                translated.get(
                    "endpoints"
                )
            ),

            connection=self._first(
                translated.get(
                    "connections"
                )
            ),

            account=self._first(
                translated.get(
                    "accounts"
                )
            ),

            balances=list(
                translated.get(
                    "balances",
                    [],
                )
            ),

            equities=list(
                translated.get(
                    "equities",
                    [],
                )
            ),

            margins=list(
                translated.get(
                    "margins",
                    [],
                )
            ),

            instruments=list(
                translated.get(
                    "instruments",
                    [],
                )
            ),

            market_data=list(
                translated.get(
                    "market_data",
                    [],
                )
            ),

            quotes=list(
                translated.get(
                    "quotes",
                    [],
                )
            ),

            orders=list(
                translated.get(
                    "orders",
                    [],
                )
            ),

            executions=list(
                translated.get(
                    "executions",
                    [],
                )
            ),

            positions=list(
                translated.get(
                    "positions",
                    [],
                )
            ),

            trades=list(
                translated.get(
                    "trades",
                    [],
                )
            ),

            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Full synchronization
    # ------------------------------------------------------------------

    def synchronize(
        self,
        *,
        adapter: Any,
        normalization_manager:
            GatewayNormalizationManager,
        translator_manager:
            GatewayTranslatorManager,
    ) -> GatewayEvidencePackage:

        context = SynchronizationContext()

        provider_name = getattr(
            adapter,
            "provider_name",
            "",
        )

        provider_version = getattr(
            adapter,
            "provider_version",
            getattr(
                adapter,
                "version",
                "",
            ),
        )

        gateway_type = getattr(
            adapter,
            "gateway_type",
            None,
        )

        context.metadata.update(
            {
                "synchronization_id": str(
                    uuid4()
                ),
                "provider_name": provider_name,
                "provider_version": provider_version,
                "gateway_type": gateway_type,
            }
        )

        acquired = self.acquire(
            adapter=adapter,
            context=context,
        )

        if isinstance(
            acquired,
            GatewayEvidencePackage,
        ):
            counts = acquired.evidence_counts()

            context.metadata.update(
                {
                    "canonical_package_input": True,
                    "evidence_counts": counts,
                }
            )

            context.statistics.evidence_objects = sum(
                counts.values()
            )

            context.statistics.translated_objects = (
                context.statistics.evidence_objects
            )

            context.complete()

            return acquired

        normalized = self.normalize(
            normalization_manager=(
                normalization_manager
            ),
            acquired=acquired,
            context=context,
        )

        translated = self.translate(
            translator_manager=(
                translator_manager
            ),
            normalized=normalized,
            context=context,
        )

        package = self.assemble(
            translated=translated,
            context=context,
        )

        context.complete()

        return package

    # ------------------------------------------------------------------
    # Runtime
    # ------------------------------------------------------------------

    @property
    def uptime(self):
        return (
            datetime.utcnow()
            - self.created_at
        )

    def statistics(self) -> dict:
        return {
            "created_at": self.created_at,
            "uptime_seconds": (
                self.uptime.total_seconds()
            ),
        }

    def health(self) -> dict:
        return {
            "status": "healthy",
            "created_at": self.created_at,
            "uptime_seconds": (
                self.uptime.total_seconds()
            ),
        }

    def diagnostics(self) -> dict:
        return {
            "class": self.__class__.__name__,
            "statistics": self.statistics(),
            "health": self.health(),
        }

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"created_at={self.created_at.isoformat()})"
        )


__all__ = [
    "SynchronizationContext",
    "BaseGatewaySynchronizer",
    "GatewaySynchronizer",
]