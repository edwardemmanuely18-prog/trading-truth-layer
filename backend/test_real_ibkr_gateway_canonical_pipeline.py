"""
TTL - Real IBKR Demo Gateway canonical pipeline test.

This test uses the actual local IB Gateway/TWS API socket.

Pipeline tested:

    Real IBKR Gateway
        -> IBKRGatewayAdapter
        -> GatewaySynchronizer
        -> GatewayNormalizationManager
        -> GatewayTranslatorManager
        -> GatewayEvidencePackage
        -> GatewayPackageRawEvidenceAdapter
        -> RawEvidence

No mock provider is used.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from typing import Any

from app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter import (
    IBKRGatewayAdapter,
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


HOST = "127.0.0.1"
PORT = 4002
CLIENT_ID = 1
WORKSPACE_ID = 1


def safe(value: Any) -> Any:
    """Convert common runtime values to JSON-safe structures."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if isinstance(value, dict):
        return {str(k): safe(v) for k, v in value.items()}

    if isinstance(value, (list, tuple, set)):
        return [safe(v) for v in value]

    if hasattr(value, "value"):
        return safe(value.value)

    if hasattr(value, "isoformat"):
        return value.isoformat()

    if hasattr(value, "__dict__"):
        return {
            str(k): safe(v)
            for k, v in vars(value).items()
        }

    return str(value)


def print_header(title: str) -> None:
    print()
    print("=" * 80)
    print(title)
    print("=" * 80)


def main() -> int:
    adapter = IBKRGatewayAdapter(
        host=HOST,
        port=PORT,
        client_id=CLIENT_ID,
    )

    synchronizer = GatewaySynchronizer()
    normalization_manager = create_normalization_manager()
    translator_manager = create_translation_manager()
    raw_adapter = GatewayPackageRawEvidenceAdapter()

    try:
        print_header("REAL IBKR CONNECTION")

        adapter.initialize()
        adapter.connect()

        print(f"CONNECTED              = {adapter.is_connected}")
        print(f"ADAPTER STATE          = {adapter.state.value}")

        print_header("CANONICAL GATEWAY SYNCHRONIZATION")

        package = synchronizer.synchronize(
            adapter=adapter,
            normalization_manager=normalization_manager,
            translator_manager=translator_manager,
        )

        counts = package.evidence_counts()

        print(f"SUCCESSFUL             = {package.successful}")
        print(f"PROVIDER               = {package.provider_name}")
        print(f"PROVIDER VERSION       = {package.provider_version}")
        print(f"GATEWAY TYPE           = {safe(package.summary.gateway_type)}")
        print(f"SYNCHRONIZATION ID     = {package.synchronization_id}")
        print(f"EVIDENCE COUNT         = {package.evidence_count}")
        print()

        print("EVIDENCE COUNTS")
        print(json.dumps(counts, indent=2, default=safe))

        print()
        print("SYNCHRONIZATION STATISTICS")
        print(
            json.dumps(
                safe(package.summary.statistics),
                indent=2,
                default=safe,
            )
        )

        print()
        print("PACKAGE METADATA")
        print(
            json.dumps(
                safe(package.metadata),
                indent=2,
                default=safe,
            )
        )

        print_header("SELECTED CANONICAL EVIDENCE")

        print("GATEWAY")
        print(json.dumps(safe(package.gateway), indent=2, default=safe))

        print()
        print("SESSION")
        print(json.dumps(safe(package.session), indent=2, default=safe))

        print()
        print("AUTHENTICATION")
        print(
            json.dumps(
                safe(package.authentication),
                indent=2,
                default=safe,
            )
        )

        print()
        print("ENDPOINT")
        print(json.dumps(safe(package.endpoint), indent=2, default=safe))

        print()
        print("CONNECTION")
        print(json.dumps(safe(package.connection), indent=2, default=safe))

        print()
        print("ACCOUNT")
        print(json.dumps(safe(package.account), indent=2, default=safe))

        print()
        print("INSTRUMENTS")
        print(json.dumps(safe(package.instruments), indent=2, default=safe))

        print()
        print("ORDERS")
        print(json.dumps(safe(package.orders), indent=2, default=safe))

        print()
        print("EXECUTIONS")
        print(json.dumps(safe(package.executions), indent=2, default=safe))

        print()
        print("POSITIONS")
        print(json.dumps(safe(package.positions), indent=2, default=safe))

        print()
        print("TRADES")
        print(json.dumps(safe(package.trades), indent=2, default=safe))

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

        print(f"RAW EVIDENCE COUNT     = {len(raw_evidence)}")
        print(
            "RAW EVIDENCE TYPES"
        )
        print(
            json.dumps(
                dict(raw_type_counts),
                indent=2,
            )
        )

        print()
        print("RAW EVIDENCE SAMPLES")

        for index, item in enumerate(
            raw_evidence[:10],
            start=1,
        ):
            print()
            print(f"--- RAW #{index} ---")
            print(
                json.dumps(
                    {
                        "evidence_type": safe(
                            item.evidence_type
                        ),
                        "provider_ids": safe(
                            item.provider_ids
                        ),
                        "instrument": safe(
                            item.instrument
                        ),
                        "trading": safe(
                            item.trading
                        ),
                        "timing": safe(
                            item.timing
                        ),
                        "custom_fields": safe(
                            item.custom_fields
                        ),
                    },
                    indent=2,
                    default=safe,
                )
            )

        print_header("FINAL RESULT")

        failure_reasons: list[str] = []

        if not package.successful:
            failure_reasons.append(
                "GatewayEvidencePackage.successful is False."
            )

        if counts.get("gateways", 0) < 1:
            failure_reasons.append(
                "No canonical GatewayEvidence object."
            )

        if counts.get("sessions", 0) < 1:
            failure_reasons.append(
                "No canonical SessionEvidence object."
            )

        if counts.get("connections", 0) < 1:
            failure_reasons.append(
                "No canonical ConnectionEvidence object."
            )

        if counts.get("accounts", 0) < 1:
            failure_reasons.append(
                "No canonical AccountEvidence object."
            )

        if counts.get("orders", 0) < 1:
            failure_reasons.append(
                "No canonical orders were produced."
            )

        if counts.get("positions", 0) < 1:
            failure_reasons.append(
                "No canonical positions were produced."
            )

        if len(raw_evidence) < 1:
            failure_reasons.append(
                "No RawEvidence objects were produced."
            )

        if failure_reasons:
            print("PIPELINE RESULT       = FAILED")
            print()
            for reason in failure_reasons:
                print(f"- {reason}")
            return 1

        print("PIPELINE RESULT       = PASSED")
        return 0

    except Exception as exc:
        print_header("PIPELINE EXCEPTION")
        print(f"{type(exc).__name__}: {exc}")
        return 1

    finally:
        try:
            adapter.close()
        except Exception as exc:
            print(
                f"WARNING: adapter cleanup failed: {exc}",
                file=sys.stderr,
            )


if __name__ == "__main__":
    raise SystemExit(main())
