"""
Trading Truth Layer (TTL)

Evidence Acquisition

Bootstrap

Canonical composition root for the
Evidence Acquisition subsystem.

Responsibilities
----------------
• Construct the application service
• Wire the runtime
• Wire the acquisition bridge
• Register acquisition engines
• Initialize subsystem lifecycle

This module intentionally contains
no acquisition business logic.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict

from .acquisition_bridge import (
    AcquisitionBridge,
    AcquisitionEngineType,
)

from .base_engine import AcquisitionEngine

from .desktop_trading_engine.engine import (
    desktop_trading_engine,
)

from .financial_engine.engine import (
    financial_engine,
)

from .runtime import (
    EvidenceAcquisitionRuntime,
)

from .service import (
    EvidenceAcquisitionService,
)


# ============================================================================
# Bootstrap State
# ============================================================================


class BootstrapState(str, Enum):

    CREATED = "created"

    INITIALIZED = "initialized"

    RUNNING = "running"

    STOPPED = "stopped"

    FAILED = "failed"


# ============================================================================
# Evidence Acquisition Bootstrap
# ============================================================================


class EvidenceAcquisitionBootstrap:
    """
    Canonical composition root for the
    Evidence Acquisition subsystem.

    The bootstrap owns composition only.

    Engine business logic remains inside
    the individual acquisition engines.
    """

    def __init__(self) -> None:

        # ------------------------------------------------------------------
        # Bootstrap State
        # ------------------------------------------------------------------

        self.state = BootstrapState.CREATED

        # ------------------------------------------------------------------
        # Core Runtime
        # ------------------------------------------------------------------

        self.runtime = EvidenceAcquisitionRuntime()

        # ------------------------------------------------------------------
        # Acquisition Bridge
        # ------------------------------------------------------------------

        self.bridge = AcquisitionBridge()

        # ------------------------------------------------------------------
        # Application Service
        # ------------------------------------------------------------------

        self.service = EvidenceAcquisitionService(

            runtime=self.runtime,

            bridge=self.bridge,

        )

        # ------------------------------------------------------------------
        # Production Engine Registration
        # ------------------------------------------------------------------

        self._register_default_engines()

        # ------------------------------------------------------------------
        # Complete Subsystem Bootstrap
        # ------------------------------------------------------------------

        self._bootstrap_subsystem()

    # ======================================================================
    # Engine Registration
    # ======================================================================

    def register_engine(
        self,
        name: str,
        engine_type: AcquisitionEngineType,
        engine: AcquisitionEngine,
    ) -> None:
        """
        Register one acquisition engine with both:

        1. The canonical Evidence Acquisition Runtime
        2. The canonical Acquisition Bridge

        The same engine instance is registered in both locations.
        """

        # ------------------------------------------------------------------
        # Runtime Registration
        # ------------------------------------------------------------------

        self.runtime.register_engine(
            name,
            engine,
        )

        # ------------------------------------------------------------------
        # Bridge Registration
        # ------------------------------------------------------------------

        self.bridge.register_engine(
            engine_type,
            engine,
        )

    # ======================================================================

    @property
    def engines(
        self,
    ) -> Dict[str, AcquisitionEngine]:
        """
        Return all acquisition engines registered
        with the canonical runtime.
        """

        return self.runtime.engines

    # ======================================================================
    # Default Production Engines
    # ======================================================================

    def _register_default_engines(
        self,
    ) -> None:
        """
        Register the acquisition engines that currently
        participate in the canonical TTL Evidence Acquisition
        workflow.

        Current engines
        ---------------

        Desktop Trading Engine
        Financial Infrastructure Engine

        Gateway registration remains intentionally deferred
        until its canonical runtime integration is enabled
        here as well.
        """

        # ------------------------------------------------------------------
        # Desktop Trading Engine
        # ------------------------------------------------------------------

        self.register_engine(

            name=desktop_trading_engine.name,

            engine_type=AcquisitionEngineType.DESKTOP,

            engine=desktop_trading_engine,

        )

        # ------------------------------------------------------------------
        # Financial Infrastructure Engine
        # ------------------------------------------------------------------

        self.register_engine(

            name=financial_engine.name,

            engine_type=AcquisitionEngineType.FINANCIAL,

            engine=financial_engine,

        )

    # ======================================================================
    # Bootstrap Lifecycle
    # ======================================================================

    def _bootstrap_subsystem(
        self,
    ) -> None:
        """
        Complete the canonical startup sequence.

        Sequence
        --------

            Register Engines
                    ↓
            Initialize Runtime
                    ↓
            Discover Providers
                    ↓
            Start Runtime
                    ↓
            Start Engines
        """

        self.initialize()

        self.start()

    # ======================================================================
    # Initialize
    # ======================================================================

    def initialize(
        self,
    ) -> None:
        """
        Initialize the Evidence Acquisition runtime.

        Initialization is idempotent at the bootstrap level.
        """

        if self.state != BootstrapState.CREATED:
            return

        try:

            self.runtime.initialize()

            self.state = BootstrapState.INITIALIZED

        except Exception:

            self.state = BootstrapState.FAILED

            raise

    # ======================================================================
    # Start
    # ======================================================================

    def start(
        self,
    ) -> None:
        """
        Start the Evidence Acquisition runtime
        and all registered acquisition engines.
        """

        if self.state == BootstrapState.RUNNING:
            return

        if self.state == BootstrapState.FAILED:
            raise RuntimeError(
                "Evidence Acquisition bootstrap "
                "is in FAILED state."
            )

        if self.state == BootstrapState.CREATED:

            self.initialize()

        try:

            self.runtime.start()

            self.state = BootstrapState.RUNNING

        except Exception:

            self.state = BootstrapState.FAILED

            raise

    # ======================================================================
    # Stop
    # ======================================================================

    def stop(
        self,
    ) -> None:
        """
        Gracefully stop the Evidence Acquisition runtime.
        """

        if self.state != BootstrapState.RUNNING:
            return

        self.runtime.stop()

        self.state = BootstrapState.STOPPED

    # ======================================================================
    # Restart
    # ======================================================================

    def restart(
        self,
    ) -> None:
        """
        Restart the complete Evidence Acquisition subsystem.
        """

        self.runtime.restart()

        self.state = BootstrapState.RUNNING

    # ======================================================================
    # Health
    # ======================================================================

    def health(self) -> dict:
        """
        Return aggregated runtime and bridge health.
        """

        return {
            "bootstrap_state": self.state.value,

            "runtime": {
                "state": (
                    self.runtime
                    .information
                    .state
                    .value
                ),
            },

            "bridge": {
                "healthy": (
                    self.bridge
                    .health()
                    .healthy
                ),
            },

            "engines": {
                name: engine.health()
                for name, engine
                in self.runtime.engines.items()
            },
        }

    # ======================================================================
    # Statistics
    # ======================================================================

    def statistics(self) -> dict:
        """
        Return aggregated runtime and bridge statistics.
        """

        runtime_statistics = self.runtime.statistics

        bridge_statistics = (
            self.bridge.statistics()
        )

        return {

            "bootstrap_state":
                self.state.value,

            "runtime": {
                "registered_engines":
                    runtime_statistics.registered_engines,

                "registered_providers":
                    runtime_statistics.registered_providers,

                "certified_providers":
                    runtime_statistics.certified_providers,

                "running_engines":
                    runtime_statistics.running_engines,

                "failed_engines":
                    runtime_statistics.failed_engines,

                "synchronization_jobs":
                    runtime_statistics.synchronization_jobs,

                "active_connections":
                    runtime_statistics.active_connections,

            },

            "bridge": {

                "registered_engines":
                    bridge_statistics.registered_engines,

                "desktop_registered":
                    bridge_statistics.desktop_registered,

                "financial_registered":
                    bridge_statistics.financial_registered,

                "gateway_registered":
                    bridge_statistics.gateway_registered,

                "reporting_registered":
                    bridge_statistics.reporting_registered,

            },

        }


# ============================================================================
# Canonical Bootstrap Instance
# ============================================================================

bootstrap = EvidenceAcquisitionBootstrap()


# ============================================================================
# Public Exports
# ============================================================================

__all__ = [

    "BootstrapState",

    "EvidenceAcquisitionBootstrap",

    "bootstrap",

]