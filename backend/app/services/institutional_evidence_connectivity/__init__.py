"""TTL Institutional Evidence Connectivity (IEC), contract version 1.0."""
from .contracts.common import CONTRACT_NAME, CONTRACT_VERSION
from .services.service import InstitutionalEvidenceConnectivityService

__all__ = ["CONTRACT_NAME", "CONTRACT_VERSION", "InstitutionalEvidenceConnectivityService"]
