import uuid

import pytest

from ttl_local_provider_connector.contracts.worker_protocol import (
    MAX_FRAME_BYTES,
    WorkerProtocolError,
    WorkerRequest,
    WorkerResponse,
    decode_frame,
    encode_frame,
)


def sample_request(**changes):
    data = {
        "request_id": str(uuid.uuid4()),
        "provider_id": "ibkr",
        "operation": "verify",
        "connection_ref": "connection-ref-1",
        "environment": "demo",
        "credential_refs": ("ibkr.connection.paper",),
        "account_ref": "account-ref-1",
        "evidence_categories": ("accounts", "balances"),
        "parameters": {"socket_profile": "paper-local"},
    }
    data.update(changes)
    return WorkerRequest(**data)


def test_request_round_trips_through_bounded_json_lines_frame():
    request = sample_request()
    frame = encode_frame(request)
    parsed = decode_frame(frame)

    assert frame.endswith(b"\n")
    assert parsed["message_type"] == "worker.request"
    assert parsed["request_id"] == request.request_id
    assert parsed["credential_refs"] == ["ibkr.connection.paper"]


def test_response_is_correlated_to_request_and_verification_is_explicit():
    request = sample_request()
    response = WorkerResponse.successful(
        request,
        verified=True,
        evidence_refs=("evidence-batch-1",),
        result={"account_count": 2},
    )
    parsed = decode_frame(encode_frame(response))

    assert parsed["request_id"] == request.request_id
    assert parsed["provider_id"] == request.provider_id
    assert parsed["verified"] is True
    assert parsed["evidence_refs"] == ["evidence-batch-1"]


def test_worker_request_rejects_mutating_or_arbitrary_operations():
    with pytest.raises(WorkerProtocolError, match="read-only allowlist"):
        sample_request(operation="place_order")
    with pytest.raises(WorkerProtocolError, match="read-only allowlist"):
        sample_request(operation="shell")


def test_worker_request_never_carries_raw_credentials():
    with pytest.raises(WorkerProtocolError, match="Raw credential field"):
        sample_request(parameters={"broker_password": "secret"})
    with pytest.raises(WorkerProtocolError, match="Raw credential field"):
        sample_request(parameters={"nested": [{"accessToken": "secret"}]})
    with pytest.raises(WorkerProtocolError, match="Raw credential field"):
        sample_request(parameters={"MfaCode": "123456"})


def test_worker_response_rejects_raw_credentials_and_invalid_verification():
    request = sample_request()
    with pytest.raises(WorkerProtocolError, match="Raw credential field"):
        WorkerResponse.successful(request, result={"refresh_token": "secret"})
    with pytest.raises(WorkerProtocolError, match="cannot be verified"):
        WorkerResponse(
            request_id=request.request_id,
            provider_id=request.provider_id,
            operation=request.operation,
            outcome="failed",
            completed_at="2027-01-01T00:00:00+00:00",
            verified=True,
        )


def test_decoded_worker_frames_are_semantically_validated():
    frame = (
        b'{"schema_version":1,"message_type":"worker.request",'
        b'"request_id":"not-a-uuid","provider_id":"ibkr","operation":"verify",'
        b'"connection_ref":"connection-1","environment":"demo"}\n'
    )
    with pytest.raises(WorkerProtocolError, match="request_id"):
        decode_frame(frame)


def test_worker_frame_rejects_wrong_schema_multi_frame_and_oversize():
    valid = encode_frame(sample_request())
    with pytest.raises(WorkerProtocolError, match="schema version"):
        decode_frame(b'{"schema_version":2,"message_type":"worker.request"}\n')
    with pytest.raises(WorkerProtocolError, match="exactly one newline"):
        decode_frame(valid + valid)
    with pytest.raises(WorkerProtocolError, match="size limit"):
        decode_frame(b"x" * (MAX_FRAME_BYTES + 1))
