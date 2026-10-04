"""
TTL - Real IBKR Demo GatewayConnector integration test.

This test uses the actual local IB Gateway/TWS API socket.

Pipeline tested:

    Real IBKR Gateway
        -> IBKRGatewayAdapter
        -> GatewayConnector
        -> GatewaySynchronizer
        -> GatewayNormalizationManager
        -> GatewayTranslatorManager
        -> GatewayEvidencePackageValidator
        -> GatewayEvidencePackage

No mock provider is used.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter import (
    IBKRGatewayAdapter,
)
from app.services.evidence_acquisition.gateway_engine.connectors import (
    ConnectorConfiguration,
)
from app.services.evidence_acquisition.gateway_engine.gateway_connector import (
    GatewayConnector,
)
from app.services.evidence_acquisition.gateway_engine.normalizer import (
    create_normalization_manager,
)
from app.services.evidence_acquisition.gateway_engine.raw_evidence_adapter import (
    GatewayPackageRawEvidenceAdapter,
)
from app.services.evidence_acquisition.gateway_engine.synchronizer import (
    GatewaySynchronizer,
)
from app.services.evidence_acquisition.gateway_engine.translators import (
    create_translation_manager,
)
from app.services.evidence_acquisition.gateway_engine.validators import (
    GatewayEvidencePackageValidator,
)


HOST = "127.0.0.1"
PORT = 4002
CLIENT_ID = 1
WORKSPACE_ID = 1


def safe(value: Any) -> Any:
    """JSON-safe serializer that also supports slotted dataclasses."""
    if value is None:
        return None

    if isinstance(value, (str, int, float, bool)):
        return value

    if isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, Enum):
        return value.value

    if is_dataclass(value):
        return {
            field.name: safe(getattr(value, field.name))
            for field in fields(value)
        }

    if isinstance(value, dict):
        return {
            str(key): safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple, set)):
        return [safe(item) for item in value]

    if hasattr(value, "__dict__"):
        return {
            str(key): safe(item)
            for key, item in vars(value).items()
        }

    return str(value)


def print_header(title: str) -> None:
    print()
    print("=" * 80)
    print(title)
    print("=" * 80)


def assert_true(
    condition: bool,
    message: str,
    failures: list[str],
) -> None:
    if not condition:
        failures.append(message)


def main() -> int:
    adapter = IBKRGatewayAdapter(
        host=HOST,
        port=PORT,
        client_id=CLIENT_ID,
    )

    synchronizer = GatewaySynchronizer()
    normalization_manager = create_normalization_manager()
    translator_manager = create_translation_manager()
    validator = GatewayEvidencePackageValidator()
    raw_adapter = GatewayPackageRawEvidenceAdapter()

    configuration = ConnectorConfiguration(
        provider_name="interactive_brokers",
        gateway_type="ibkr_gateway",
        timeout_seconds=30,
        reconnect_attempts=3,
        reconnect_delay_seconds=5.0,
        auto_reconnect=True,
        validate_evidence=True,
        translate_evidence=True,
        metadata={
            "workspace_id": WORKSPACE_ID,
            "test_mode": "real_ibkr_demo",
        },
        settings={
            "host": HOST,
            "port": PORT,
            "client_id": CLIENT_ID,
            "workspace_id": WORKSPACE_ID,
        },
    )

    connector = GatewayConnector(
        configuration,
        adapter=adapter,
        synchronizer=synchronizer,
        translator_manager=translator_manager,
        validator=validator,
    )

    failures: list[str] = []

    try:
        print_header("REAL IBKR CONNECTION")

        connector.initialize()

        print(
            f"CONNECTOR STATE        = {connector.state.value}"
        )

        connector.connect()

        print(
            f"CONNECTED              = {connector.is_connected}"
        )

        print(
            f"ADAPTER STATE          = {adapter.state.value}"
        )

        assert_true(
            connector.is_connected,
            "GatewayConnector is not connected after connect().",
            failures,
        )

        assert_true(
            adapter.is_connected,
            "IBKRGatewayAdapter is not connected after connector.connect().",
            failures,
        )

        print_header("GATEWAY CONNECTOR SYNCHRONIZATION")

        package = connector.synchronize()
        counts = package.evidence_counts()

        print(
            f"PACKAGE SUCCESSFUL     = {package.successful}"
        )
        print(
            f"PROVIDER               = {package.provider_name}"
        )
        print(
            f"PROVIDER VERSION       = {package.provider_version}"
        )
        print(
            f"GATEWAY TYPE           = {safe(package.summary.gateway_type)}"
        )
        print(
            f"SYNCHRONIZATION ID     = {package.synchronization_id}"
        )
        print(
            f"EVIDENCE COUNT         = {package.evidence_count}"
        )

        print()
        print("EVIDENCE COUNTS")
        print(
            json.dumps(
                counts,
                indent=2,
                default=safe,
            )
        )

        print()
        print("CONNECTOR STATUS")
        print(
            json.dumps(
                safe(connector.status()),
                indent=2,
                default=safe,
            )
        )

        print()
        print("CONNECTOR HEALTH")
        print(
            json.dumps(
                safe(connector.health()),
                indent=2,
                default=safe,
            )
        )

        print_header("CANONICAL PACKAGE VALIDATION")

        validation = validator.validate(package)

        print(
            f"VALID                  = {validation.valid}"
        )
        print("ERRORS")
        print(
            json.dumps(
                validation.errors,
                indent=2,
            )
        )
        print("WARNINGS")
        print(
            json.dumps(
                validation.warnings,
                indent=2,
            )
        )

        print_header("RAW EVIDENCE BOUNDARY")

        raw_evidence = raw_adapter.adapt(
            package,
            workspace_id=WORKSPACE_ID,
        )

        raw_type_counts = Counter(
            str(
                getattr(
                    item.evidence_type,
                    "value",
                    item.evidence_type,
                )
            )
            for item in raw_evidence
        )

        print(
            f"RAW EVIDENCE COUNT     = {len(raw_evidence)}"
        )
        print("RAW EVIDENCE TYPES")
        print(
            json.dumps(
                dict(raw_type_counts),
                indent=2,
            )
        )

        print_header("CONNECTOR ACCEPTANCE CHECKS")

        summary = package.summary

        assert_true(
            package.successful,
            "GatewayEvidencePackage.successful is False.",
            failures,
        )

        assert_true(
            validation.valid,
            "GatewayEvidencePackageValidator returned invalid.",
            failures,
        )

        assert_true(
            connector.statistics.synchronizations == 1,
            (
                "Connector synchronization count should be 1; "
                f"received {connector.statistics.synchronizations}."
            ),
            failures,
        )

        assert_true(
            connector.statistics.successful_synchronizations == 1,
            (
                "Connector successful synchronization count should be 1; "
                f"received {connector.statistics.successful_synchronizations}."
            ),
            failures,
        )

        assert_true(
            connector.statistics.failed_synchronizations == 0,
            (
                "Connector failed synchronization count should be 0; "
                f"received {connector.statistics.failed_synchronizations}."
            ),
            failures,
        )

        for category in (
            "gateways",
            "sessions",
            "connections",
            "accounts",
            "orders",
            "positions",
        ):
            assert_true(
                counts.get(category, 0) >= 1,
                f"No canonical {category} evidence was produced.",
                failures,
            )

        assert_true(
            len(raw_evidence) >= 1,
            "No RawEvidence objects were produced.",
            failures,
        )

        assert_true(
            summary.synchronization_id is not None,
            "Package synchronization ID is missing.",
            failures,
        )

        assert_true(
            summary.provider_name == "interactive_brokers",
            (
                "Package provider_name mismatch: "
                f"{summary.provider_name!r}."
            ),
            failures,
        )

        assert_true(
            getattr(
                summary.gateway_type,
                "value",
                summary.gateway_type,
            ) == "ibkr_gateway",
            (
                "Package gateway_type mismatch: "
                f"{summary.gateway_type!r}."
            ),
            failures,
        )

        assert_true(
            package.gateway.identity.provider_name == "interactive_brokers",
            "Gateway evidence provider identity is incorrect.",
            failures,
        )

        assert_true(
            getattr(
                package.gateway.identity.gateway_type,
                "value",
                package.gateway.identity.gateway_type,
            ) == "ibkr_gateway",
            "Gateway evidence gateway identity is incorrect.",
            failures,
        )

        assert_true(
            package.session.session_id == f"interactive_brokers:{CLIENT_ID}",
            (
                "Session evidence session_id is incorrect: "
                f"{package.session.session_id!r}."
            ),
            failures,
        )

        assert_true(
            package.account.account_id is not None,
            "Account evidence account_id is missing.",
            failures,
        )

        print_header("CONNECTOR DISCONNECT")

        connector.disconnect()

        print(
            f"STATE AFTER DISCONNECT = {connector.state.value}"
        )

        assert_true(
            not connector.is_connected,
            "GatewayConnector remained connected after disconnect().",
            failures,
        )

        print_header("FINAL RESULT")

        if failures:
            print("CONNECTOR RESULT       = FAILED")
            for reason in failures:
                print(f"- {reason}")
            return 1

        print("CONNECTOR RESULT       = PASSED")
        return 0

    except Exception as exc:
        print_header("CONNECTOR TEST EXCEPTION")
        print(f"{type(exc).__name__}: {exc}")
        return 1

    finally:
        try:
            connector.close()
        except Exception as exc:
            print(
                f"WARNING: connector cleanup failed: {exc}",
                file=sys.stderr,
            )

        try:
            adapter.close()
        except Exception as exc:
            print(
                f"WARNING: adapter cleanup failed: {exc}",
                file=sys.stderr,
            )


if __name__ == "__main__":
    raise SystemExit(main())
