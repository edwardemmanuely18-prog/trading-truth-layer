"""
Trading Truth Layer (TTL)

Gateway Engine

Canonical Validators

Institutional validation utilities for Gateway Engine evidence.

Validators are provider-independent and operate only on canonical
Gateway Engine models.

Validation is structural and contractual. It does not calculate trust,
verification scores, or provider-specific business outcomes.
"""

from __future__ import annotations

from typing import List
from typing import Optional

from .exceptions import InvalidEvidenceError
from .models import (
    AccountEvidence,
    AuthenticationEvidence,
    ConnectionEvidence,
    EndpointEvidence,
    ExecutionEvidence,
    Evidence,
    GatewayEvidence,
    GatewayEvidencePackage,
    GatewayType,
    InstrumentEvidence,
    MarketDataEvidence,
    OrderEvidence,
    PositionEvidence,
    ProvenanceLevel,
    QuoteEvidence,
    SessionEvidence,
    SynchronizationStatus,
    TradeEvidence,
)


# ============================================================================
# Validation Result
# ============================================================================


class ValidationResult:
    """
    Result of validating one or more canonical evidence objects.
    """

    def __init__(self) -> None:
        self.errors: List[str] = []
        self.warnings: List[str] = []

    @property
    def valid(self) -> bool:
        return len(self.errors) == 0

    def add_error(
        self,
        message: str,
    ) -> None:
        self.errors.append(
            str(message)
        )

    def add_warning(
        self,
        message: str,
    ) -> None:
        self.warnings.append(
            str(message)
        )

    def extend(
        self,
        other: "ValidationResult",
    ) -> None:
        self.errors.extend(
            other.errors
        )
        self.warnings.extend(
            other.warnings
        )

    def raise_if_invalid(self) -> None:
        if self.errors:
            raise InvalidEvidenceError(
                "\n".join(
                    self.errors
                )
            )

    def __bool__(self) -> bool:
        return self.valid


# ============================================================================
# Base Validator
# ============================================================================


class BaseValidator:
    """
    Base validator shared by every Gateway validator.
    """

    def validate(
        self,
        evidence,
    ) -> ValidationResult:
        raise NotImplementedError


# ============================================================================
# Common Validation Helpers
# ============================================================================


def require(
    result: ValidationResult,
    value,
    field_name: str,
) -> None:
    """
    Require a field to exist.

    Empty strings are treated as missing only by require_string().
    """
    if value is None:
        result.add_error(
            f"Missing required field: {field_name}"
        )


def require_string(
    result: ValidationResult,
    value: Optional[str],
    field_name: str,
) -> None:
    if value is None:
        result.add_error(
            f"Missing required field: {field_name}"
        )
        return

    if not str(value).strip():
        result.add_error(
            f"Missing required field: {field_name}"
        )


def validate_identity(
    result: ValidationResult,
    evidence: Evidence,
) -> None:
    """
    Validate the minimum canonical evidence identity contract.
    """
    identity = getattr(
        evidence,
        "identity",
        None,
    )

    require(
        result,
        identity,
        "identity",
    )

    if identity is None:
        return

    require_string(
        result,
        identity.provider_name,
        "identity.provider_name",
    )

    gateway_type = getattr(
        identity,
        "gateway_type",
        GatewayType.UNKNOWN,
    )

    if gateway_type == GatewayType.UNKNOWN:
        result.add_error(
            "Invalid required field: identity.gateway_type "
            "must not be unknown."
        )

    require_string(
        result,
        identity.gateway_version,
        "identity.gateway_version",
    )


def validate_synchronization_metadata(
    result: ValidationResult,
    evidence: Evidence,
    *,
    expected_synchronization_id: Optional[str],
    expected_gateway_type: Optional[GatewayType],
    expected_provider_name: Optional[str],
    require_completed: bool,
) -> None:
    """
    Validate synchronization metadata on an individual canonical object.

    Package-level consistency is checked against the package summary.
    """

    identity = getattr(
        evidence,
        "identity",
        None,
    )

    metadata = getattr(
        evidence,
        "metadata",
        None,
    )

    if identity is None:
        return

    if expected_provider_name is not None:
        if identity.provider_name != expected_provider_name:
            result.add_error(
                "Evidence provider identity mismatch: "
                f"expected {expected_provider_name!r}, "
                f"received {identity.provider_name!r}."
            )

    if expected_gateway_type is not None:
        actual_gateway_type = getattr(
            identity,
            "gateway_type",
            GatewayType.UNKNOWN,
        )

        if actual_gateway_type != expected_gateway_type:
            result.add_error(
                "Evidence gateway identity mismatch: "
                f"expected {expected_gateway_type!r}, "
                f"received {actual_gateway_type!r}."
            )

    if expected_synchronization_id is not None:
        synchronization_id = (
            getattr(
                metadata,
                "synchronization_id",
                None,
            )
            if metadata is not None
            else None
        )

        if synchronization_id != expected_synchronization_id:
            result.add_error(
                "Evidence synchronization ID mismatch: "
                f"expected {expected_synchronization_id!r}, "
                f"received {synchronization_id!r}."
            )

    if metadata is None:
        result.add_error(
            "Missing required field: metadata"
        )
        return

    synchronization_status = getattr(
        metadata,
        "synchronization_status",
        SynchronizationStatus.PENDING,
    )

    if require_completed:
        if synchronization_status != SynchronizationStatus.COMPLETED:
            result.add_error(
                "Evidence synchronization status must be "
                f"{SynchronizationStatus.COMPLETED.value!r}; "
                f"received {getattr(synchronization_status, 'value', synchronization_status)!r}."
            )

        if getattr(
            metadata,
            "synchronized_at",
            None,
        ) is None:
            result.add_error(
                "Missing required field: metadata.synchronized_at"
            )


def validate_package_summary(
    result: ValidationResult,
    package: GatewayEvidencePackage,
) -> tuple[
    Optional[str],
    Optional[str],
    Optional[GatewayType],
    bool,
]:
    """
    Validate the package's synchronization summary.

    Returns:

        synchronization_id
        provider_name
        gateway_type
        successful
    """

    summary = getattr(
        package,
        "summary",
        None,
    )

    require(
        result,
        summary,
        "summary",
    )

    if summary is None:
        return (
            None,
            None,
            None,
            False,
        )

    synchronization_id = getattr(
        summary,
        "synchronization_id",
        None,
    )

    provider_name = getattr(
        summary,
        "provider_name",
        None,
    )

    gateway_type = getattr(
        summary,
        "gateway_type",
        GatewayType.UNKNOWN,
    )

    successful = bool(
        getattr(
            summary,
            "successful",
            False,
        )
    )

    require_string(
        result,
        synchronization_id,
        "summary.synchronization_id",
    )

    require_string(
        result,
        provider_name,
        "summary.provider_name",
    )

    if gateway_type == GatewayType.UNKNOWN:
        result.add_error(
            "Invalid required field: summary.gateway_type "
            "must not be unknown."
        )

    started_at = getattr(
        summary,
        "started_at",
        None,
    )

    completed_at = getattr(
        summary,
        "completed_at",
        None,
    )

    require(
        result,
        started_at,
        "summary.started_at",
    )

    require(
        result,
        completed_at,
        "summary.completed_at",
    )

    if successful and completed_at is None:
        result.add_error(
            "Successful synchronization requires "
            "summary.completed_at."
        )

    return (
        synchronization_id,
        provider_name,
        gateway_type,
        successful,
    )


# ============================================================================
# Individual Validators
# ============================================================================


class GatewayValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: GatewayEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.gateway_name,
            "gateway_name",
        )

        require_string(
            result,
            evidence.gateway_id,
            "gateway_id",
        )

        if evidence.gateway_type == GatewayType.UNKNOWN:
            result.add_error(
                "Invalid required field: gateway_type "
                "must not be unknown."
            )

        require_string(
            result,
            evidence.gateway_version,
            "gateway_version",
        )

        return result


class SessionValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: SessionEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.session_id,
            "session_id",
        )

        return result


class AuthenticationValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: AuthenticationEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.authentication_method,
            "authentication_method",
        )

        if not evidence.authenticated:
            result.add_warning(
                "Authentication evidence is present but "
                "authenticated=False."
            )

        return result


class EndpointValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: EndpointEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.endpoint_id,
            "endpoint_id",
        )

        require_string(
            result,
            evidence.host,
            "host",
        )

        require(
            result,
            evidence.port,
            "port",
        )

        require_string(
            result,
            evidence.protocol,
            "protocol",
        )

        return result


class ConnectionValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: ConnectionEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.connection_id,
            "connection_id",
        )

        require_string(
            result,
            evidence.provider_connection_id,
            "provider_connection_id",
        )

        require(
            result,
            evidence.connection_status,
            "connection_status",
        )

        return result


class AccountValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: AccountEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.account_id,
            "account_id",
        )

        require_string(
            result,
            evidence.account_name,
            "account_name",
        )

        return result


class InstrumentValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: InstrumentEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.instrument_id,
            "instrument_id",
        )

        require_string(
            result,
            evidence.symbol,
            "symbol",
        )

        return result


class MarketDataValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: MarketDataEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.symbol,
            "symbol",
        )

        return result


class QuoteValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: QuoteEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.symbol,
            "symbol",
        )

        return result


class OrderValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: OrderEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.order_id,
            "order_id",
        )

        require_string(
            result,
            evidence.symbol,
            "symbol",
        )

        require_string(
            result,
            evidence.side,
            "side",
        )

        require_string(
            result,
            evidence.order_type,
            "order_type",
        )

        return result


class ExecutionValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: ExecutionEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.execution_id,
            "execution_id",
        )

        require_string(
            result,
            evidence.symbol,
            "symbol",
        )

        return result


class PositionValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: PositionEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.position_id,
            "position_id",
        )

        require_string(
            result,
            evidence.symbol,
            "symbol",
        )

        return result


class TradeValidator(
    BaseValidator
):
    def validate(
        self,
        evidence: TradeEvidence,
    ) -> ValidationResult:

        result = ValidationResult()

        validate_identity(
            result,
            evidence,
        )

        require_string(
            result,
            evidence.trade_id,
            "trade_id",
        )

        require_string(
            result,
            evidence.symbol,
            "symbol",
        )

        return result


# ============================================================================
# Package Validator
# ============================================================================


class GatewayEvidencePackageValidator(
    BaseValidator
):
    """
    Validates an entire GatewayEvidencePackage.

    Validation is intentionally provider-independent.

    The validator enforces:
        - package synchronization identity
        - package provider/gateway identity
        - canonical evidence identity
        - synchronization metadata consistency
        - required identifiers on evidence types
        - structural consistency between package and children

    It does not:
        - calculate trust
        - calculate verification scores
        - perform provider I/O
        - invent missing evidence
        - require optional evidence categories to be populated
    """

    _VALIDATORS = {
        GatewayEvidence: GatewayValidator(),
        SessionEvidence: SessionValidator(),
        AuthenticationEvidence: AuthenticationValidator(),
        EndpointEvidence: EndpointValidator(),
        ConnectionEvidence: ConnectionValidator(),
        AccountEvidence: AccountValidator(),
        InstrumentEvidence: InstrumentValidator(),
        MarketDataEvidence: MarketDataValidator(),
        QuoteEvidence: QuoteValidator(),
        OrderEvidence: OrderValidator(),
        ExecutionEvidence: ExecutionValidator(),
        PositionEvidence: PositionValidator(),
        TradeEvidence: TradeValidator(),
    }

    def validate(
        self,
        package: GatewayEvidencePackage,
    ) -> ValidationResult:

        result = ValidationResult()

        if package is None:
            result.add_error(
                "GatewayEvidencePackage cannot be None."
            )
            return result

        (
            synchronization_id,
            provider_name,
            gateway_type,
            successful,
        ) = validate_package_summary(
            result,
            package,
        )

        # ---------------------------------------------------------
        # Validate package evidence objects.
        # ---------------------------------------------------------

        def validate_object(
            obj: Optional[Evidence],
            *,
            path: str,
        ) -> None:

            if obj is None:
                return

            validator = self._VALIDATORS.get(
                type(obj)
            )

            if validator is None:
                result.add_warning(
                    f"No validator registered for "
                    f"{type(obj).__name__} at {path}."
                )
                return

            object_result = validator.validate(
                obj
            )

            for error in object_result.errors:
                result.add_error(
                    f"{path}: {error}"
                )

            for warning in object_result.warnings:
                result.add_warning(
                    f"{path}: {warning}"
                )

            validate_synchronization_metadata(
                result,
                obj,
                expected_synchronization_id=(
                    synchronization_id
                ),
                expected_gateway_type=(
                    gateway_type
                ),
                expected_provider_name=(
                    provider_name
                ),
                require_completed=successful,
            )

        validate_object(
            package.gateway,
            path="gateway",
        )

        validate_object(
            package.session,
            path="session",
        )

        validate_object(
            package.authentication,
            path="authentication",
        )

        validate_object(
            package.endpoint,
            path="endpoint",
        )

        validate_object(
            package.connection,
            path="connection",
        )

        validate_object(
            package.account,
            path="account",
        )

        collections = (
            (
                "instruments",
                package.instruments,
            ),
            (
                "market_data",
                package.market_data,
            ),
            (
                "quotes",
                package.quotes,
            ),
            (
                "orders",
                package.orders,
            ),
            (
                "executions",
                package.executions,
            ),
            (
                "positions",
                package.positions,
            ),
            (
                "trades",
                package.trades,
            ),
        )

        for collection_name, collection in collections:
            for index, obj in enumerate(
                collection
            ):
                validate_object(
                    obj,
                    path=(
                        f"{collection_name}[{index}]"
                    ),
                )

        # ---------------------------------------------------------
        # Cross-object identity checks.
        # ---------------------------------------------------------

        evidence_objects: list[Evidence] = []

        singleton_objects = (
            package.gateway,
            package.session,
            package.authentication,
            package.endpoint,
            package.connection,
            package.account,
        )

        evidence_objects.extend(
            obj
            for obj in singleton_objects
            if obj is not None
        )

        for collection in (
            package.instruments,
            package.market_data,
            package.quotes,
            package.orders,
            package.executions,
            package.positions,
            package.trades,
        ):
            evidence_objects.extend(
                collection
            )

        for index, evidence in enumerate(
            evidence_objects
        ):
            identity = getattr(
                evidence,
                "identity",
                None,
            )

            if identity is None:
                continue

            if (
                provider_name
                and identity.provider_name
                != provider_name
            ):
                result.add_error(
                    "Evidence identity provider_name mismatch "
                    f"at evidence index {index}."
                )

            if (
                gateway_type
                and identity.gateway_type
                != gateway_type
            ):
                result.add_error(
                    "Evidence identity gateway_type mismatch "
                    f"at evidence index {index}."
                )

        return result


# ============================================================================
# Public Exports
# ============================================================================


__all__ = [
    "ValidationResult",
    "BaseValidator",
    "GatewayValidator",
    "SessionValidator",
    "AuthenticationValidator",
    "EndpointValidator",
    "ConnectionValidator",
    "AccountValidator",
    "InstrumentValidator",
    "MarketDataValidator",
    "QuoteValidator",
    "OrderValidator",
    "ExecutionValidator",
    "PositionValidator",
    "TradeValidator",
    "GatewayEvidencePackageValidator",
]
