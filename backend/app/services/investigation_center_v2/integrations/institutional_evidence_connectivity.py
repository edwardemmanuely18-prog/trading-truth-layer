from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from uuid import uuid4
from app.services.investigation_center_v2.domain.evidence import IECGeneralAcquisitionIntent

_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][-A-Za-z0-9._:]{2,127}$")


class IECRequestValidationError(ValueError):
    pass


class InstitutionalEvidenceConnectivityAdapter:
    """Builds a narrowly scoped intent for the existing IEC general acquisition route.

    IIS does not dispatch an acquisition engine or construct source requirements. IEC
    resolves its server-approved source contract, grants, capabilities and route at execution.
    """

    @staticmethod
    def prepare_general_acquisition(*, workspace_id: int, profile_id: str,
                                    system_connection_id: str, correlation_id: str | None = None,
                                    idempotency_key: str | None = None) -> IECGeneralAcquisitionIntent:
        if workspace_id <= 0:
            raise IECRequestValidationError("workspace_id must be positive")
        for name, value in (("profile_id", profile_id), ("system_connection_id", system_connection_id)):
            if not isinstance(value, str) or not _SAFE_SEGMENT.fullmatch(value.strip()):
                raise IECRequestValidationError(f"{name} is not a safe IEC route identifier")
        correlation = correlation_id or f"iis04-corr:{uuid4()}"
        idempotency = idempotency_key or f"iis04-iec:{uuid4()}"
        for name, value in (("correlation_id", correlation), ("idempotency_key", idempotency)):
            if not _SAFE_SEGMENT.fullmatch(value):
                raise IECRequestValidationError(f"{name} is not a valid opaque token")
        path = (
            f"/api/workspaces/{workspace_id}/institutional-evidence-connectivity"
            f"/profiles/{profile_id}/institutional-sources/{system_connection_id}/general-acquisitions"
        )
        return IECGeneralAcquisitionIntent(
            method="POST",
            endpoint_path=path,
            request_body={"idempotency_key": idempotency, "correlation_id": correlation},
        )

    @staticmethod
    def expected_general_acquisition_response_identity(
        *, workspace_id: int, profile_id: str, system_connection_id: str,
        client_idempotency_key: str,
    ) -> dict[str, str]:
        """Mirror IEC's documented stable-ID derivation; never dispatches acquisition.

        IEC scopes the caller key to the workspace/profile/connection, then derives
        its durable request ID from that scoped key. Keeping the derivation here lets
        IIS verify the response belongs to the exact prepared intent before linking
        canonical Registry references. IEC remains authoritative for execution.
        """
        if workspace_id <= 0:
            raise IECRequestValidationError("workspace_id must be positive")
        for name, value in (("profile_id", profile_id), ("system_connection_id", system_connection_id)):
            if not isinstance(value, str) or not _SAFE_SEGMENT.fullmatch(value.strip()):
                raise IECRequestValidationError(f"{name} is not a safe IEC identity segment")
        if not isinstance(client_idempotency_key, str) or not _SAFE_SEGMENT.fullmatch(client_idempotency_key.strip()):
            raise IECRequestValidationError("client_idempotency_key is not a valid IEC token")
        material = "\0".join((str(workspace_id), profile_id, system_connection_id, client_idempotency_key.strip()))
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
        scoped_key = "iec-source-" + digest
        request_id = "iec-source-request:" + hashlib.sha256(("request\0" + scoped_key).encode()).hexdigest()[:32]
        return {"idempotency_key": scoped_key, "request_id": request_id}

    @classmethod
    def validate_general_acquisition_response_identity(
        cls, *, response: Mapping[str, object], workspace_id: int, profile_id: str,
        system_connection_id: str, client_idempotency_key: str, correlation_id: str,
    ) -> dict[str, str]:
        """Fail closed unless an IEC v1.1 response is bound to the prepared request."""
        expected = cls.expected_general_acquisition_response_identity(
            workspace_id=workspace_id, profile_id=profile_id,
            system_connection_id=system_connection_id,
            client_idempotency_key=client_idempotency_key,
        )
        if response.get("contract") != "TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE":
            raise IECRequestValidationError("IEC response contract is not TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE")
        if str(response.get("contract_version") or "") != "1.1":
            raise IECRequestValidationError("Only IEC General Source Acquisition Response contract version 1.1 is supported")
        exact = {
            "workspace_id": (response.get("workspace_id"), workspace_id),
            "institutional_profile_id": (response.get("institutional_profile_id"), profile_id),
            "system_connection_id": (response.get("system_connection_id"), system_connection_id),
            "idempotency_key": (response.get("idempotency_key"), expected["idempotency_key"]),
            "request_id": (response.get("request_id"), expected["request_id"]),
            "correlation_id": (response.get("correlation_id"), correlation_id),
        }
        for field, (actual, wanted) in exact.items():
            if str(actual) != str(wanted):
                raise IECRequestValidationError(f"IEC response {field} does not match the prepared IIS request")
        return expected


__all__ = ["InstitutionalEvidenceConnectivityAdapter", "IECRequestValidationError"]
