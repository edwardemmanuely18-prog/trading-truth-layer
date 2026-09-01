from __future__ import annotations

from typing import Any

from .verification_context import build_verification_context
from .verification_engine import TradingVerificationEngine
from .verification_models import (
    VerificationCertificate,
    VerificationScope,
)


class TVSService:
    """
    Canonical public TVS V2 service.

    Claim Operations/UCS supplies verification scope and the Registry supplies
    canonical evidence context. TVS returns the canonical verification
    certificate envelope.

    This service contains no provider acquisition or SQL logic.
    """

    VERSION = "2.0"

    def __init__(
        self,
        engine: TradingVerificationEngine | None = None,
    ) -> None:
        self._engine = engine or TradingVerificationEngine()

    def verify_claim(
        self,
        *,
        scope: VerificationScope,
        registry_context: Any,
        claim: Any = None,
        workspace: Any = None,
        tps_performance: Any = None,
    ) -> VerificationCertificate:
        context = build_verification_context(
            scope=scope,
            registry_context=registry_context,
            claim=claim,
            workspace=workspace,
            tps_performance=tps_performance,
        )

        return self._engine.compute_verification_certificate(
            context
        )
