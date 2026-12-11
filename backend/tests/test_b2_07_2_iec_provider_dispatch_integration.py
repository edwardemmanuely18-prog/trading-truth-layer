"""Offline B2-07.2 acceptance for actual IEC POST metering lifecycle wiring."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.api_clients_v2 import provider_dispatch as dispatch
from app.services.api_clients_v2 import provider_dispatch_lifecycle as lifecycle


WORKSPACE_ID = 41
OUTBOX_ID = "6a95f094-eeb4-4dc7-9bca-9c2e7d9f4cc1"
ATTEMPT_ID = "63a95f094-eeb4-4dc7-9bca-9c2e7d9f4cc2"
RESERVATION_ID = "73a95f094-eeb4-4dc7-9bca-9c2e7d9f4cc3"
USAGE_EVENT_ID = "83a95f094-eeb4-4dc7-9bca-9c2e7d9f4cc4"


class _Mappings:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _Result:
    def __init__(self, row=None):
        self._row = row
        self.rowcount = 1 if row is not None else 0

    def mappings(self):
        return _Mappings(self._row)


class _FakeSession:
    def __init__(self, state):
        self.calls = []
        self.commit_count = 0
        self.rollback_count = 0
        self.close_count = 0
        self.state = state

    def execute(self, statement, params=None):
        marker = str(statement)
        self.calls.append((marker, dict(params or {})))
        if "provider_lifecycle:load_attempt" in marker:
            return _Result({
                "attempt_status": self.state["attempt_status"],
                "metering_status": self.state["metering_status"],
                "usage_reservation_id": self.state.get("usage_reservation_id"),
                "usage_event_id": None,
                "provider_status_code": None,
            })
        if "provider_lifecycle:reserve_attempt" in marker:
            self.state["metering_status"] = "reserved"
            self.state["usage_reservation_id"] = params.get("reservation_id")
            return _Result({"dispatch_attempt_id": ATTEMPT_ID})
        if "provider_lifecycle:start_attempt" in marker:
            self.state["attempt_status"] = "dispatch_started"
            self.state["metering_status"] = "reserved"
            return _Result({"dispatch_attempt_id": ATTEMPT_ID})
        if "provider_lifecycle:unknown_attempt" in marker:
            self.state["attempt_status"] = "unknown_after_send"
            self.state["metering_status"] = "reconciliation_hold"
            return _Result({"dispatch_attempt_id": ATTEMPT_ID})
        if "provider_lifecycle:failed_attempt" in marker:
            self.state["attempt_status"] = "failed_pre_dispatch"
            self.state["metering_status"] = "released"
            return _Result({"dispatch_attempt_id": ATTEMPT_ID})
        if "provider_lifecycle:insert_event" in marker:
            return _Result({"dispatch_attempt_event_id": "93a95f094-eeb4-4dc7-9bca-9c2e7d9f4cc5"})
        if "SELECT 1" in marker:
            return _Result({"one": 1})
        return _Result({"ok": True})

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1

    def close(self):
        self.close_count += 1


def _prepared(*, attempt_status="prepared", metering_status="pending_catalogue", dispatch_status="pending", reservation_id=None):
    return dispatch.PreparedProviderDispatch(
        workspace_id=WORKSPACE_ID,
        outbox_event_id=OUTBOX_ID,
        dispatch_status=dispatch_status,
        dispatch_idempotent_replay=False,
        dispatch_attempt_id=ATTEMPT_ID,
        attempt_number=1,
        attempt_status=attempt_status,
        metering_status=metering_status,
        attempt_idempotent_replay=False,
    )


def _args():
    return {
        "workspace_id": WORKSPACE_ID,
        "provider_key": "institutional_source_0123456789abcdef01234567",
        "idempotency_key": "iec-page-idempotency-0001",
        "payload_sha256": "a" * 64,
        "source_reference": "source-connection-01",
        "operation_key": "iec.general_acquisition.create",
        "dispatch_metadata": {
            "adapter_ref": "institutional-https-json-v1",
            "request_id": "request-01",
            "route_id": "route-01",
            "profile_id": "profile-01",
            "source_node_id": "node-01",
            "psc_id": "psc-01",
            "page_number": 1,
        },
        "attempt_metadata": {
            "adapter_ref": "institutional-https-json-v1",
            "transport": "https_json",
            "method": "POST",
            "page_number": 1,
        },
    }


def _allow_validated_mapping(*_args, **_kwargs):
    return None


def _session_factory(sessions):
    state = {
        "attempt_status": "prepared",
        "metering_status": "pending_catalogue",
        "usage_reservation_id": None,
    }

    def create():
        item = _FakeSession(state)
        sessions.append(item)
        return item

    return create


def test_iec_dispatch_reserves_before_it_can_start_and_commits_after_response(monkeypatch):
    monkeypatch.setattr(lifecycle, "require_validated_resource_mapping", _allow_validated_mapping)
    sessions = []
    order = []
    monkeypatch.setattr(lifecycle, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "user_id": "17", "api_client_id": ""})
    monkeypatch.setattr(lifecycle, "prepare_provider_dispatch", lambda _db, **_kwargs: (order.append("prepare") or _prepared()))

    def reserve(_db, **kwargs):
        order.append("reserve")
        assert kwargs["quota_key"] == "quota.external_requests.monthly"
        assert kwargs["requested_quantity"] == 1
        assert kwargs["idempotency_key"] == f"provider-dispatch:{ATTEMPT_ID}:reserve"
        return {"usage_reservation_id": RESERVATION_ID, "reservation_status": "reserved"}

    def reserve_and_persist(_db, **kwargs):
        result = reserve(_db, **kwargs)
        return result

    monkeypatch.setattr(lifecycle, "reserve_quota", reserve_and_persist)
    monkeypatch.setattr(lifecycle, "commit_quota_reservation", lambda _db, **_kwargs: (order.append("commit_usage") or {"usage_event_id": USAGE_EVENT_ID}))
    monkeypatch.setattr(lifecycle, "release_quota_reservation", lambda *_args, **_kwargs: pytest.fail("sent attempt must not release quota"))

    controller = lifecycle.ProviderDispatchLifecycle(_session_factory(sessions))
    identity = controller.prepare(**_args())
    assert controller.state == "prepared"
    assert identity.usage_reservation_id == RESERVATION_ID
    assert order == ["prepare", "reserve"]
    assert sessions[0].commit_count == 1
    assert sessions[0].rollback_count == 0
    assert "SELECT 1" in sessions[0].calls[0][0]

    controller.mark_dispatch_started()
    assert controller.state == "dispatch_started"
    assert sessions[1].commit_count == 1

    controller.mark_provider_response(200)
    assert controller.state == "sent"
    assert order == ["prepare", "reserve", "commit_usage"]
    assert sessions[2].commit_count == 1
    assert sessions[2].rollback_count == 0



def test_non_success_http_response_still_commits_the_sent_request_unit(monkeypatch):
    monkeypatch.setattr(lifecycle, "require_validated_resource_mapping", _allow_validated_mapping)
    sessions = []
    committed = []
    monkeypatch.setattr(lifecycle, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "user_id": "17", "api_client_id": ""})
    monkeypatch.setattr(lifecycle, "prepare_provider_dispatch", lambda _db, **_kwargs: _prepared())
    monkeypatch.setattr(lifecycle, "reserve_quota", lambda *_args, **_kwargs: {"usage_reservation_id": RESERVATION_ID, "reservation_status": "reserved"})

    def commit(_db, **kwargs):
        committed.append(kwargs)
        return {"usage_event_id": USAGE_EVENT_ID}

    monkeypatch.setattr(lifecycle, "commit_quota_reservation", commit)
    controller = lifecycle.ProviderDispatchLifecycle(_session_factory(sessions))
    controller.prepare(**_args())
    controller.mark_dispatch_started()
    controller.mark_provider_response(503)

    assert controller.state == "sent_provider_error"
    assert len(committed) == 1
    event = next(params for marker, params in sessions[-1].calls if "insert_event" in marker)
    assert event["event_type"] == "sent_provider_error"
    assert event["event_metadata"] == '{"http_status":503}'



def test_unknown_after_send_holds_reservation_and_never_releases(monkeypatch):
    monkeypatch.setattr(lifecycle, "require_validated_resource_mapping", _allow_validated_mapping)
    sessions = []
    monkeypatch.setattr(lifecycle, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "user_id": "17", "api_client_id": ""})
    monkeypatch.setattr(lifecycle, "prepare_provider_dispatch", lambda _db, **_kwargs: _prepared())
    monkeypatch.setattr(lifecycle, "reserve_quota", lambda *_args, **_kwargs: {"usage_reservation_id": RESERVATION_ID, "reservation_status": "reserved"})
    monkeypatch.setattr(lifecycle, "commit_quota_reservation", lambda *_args, **_kwargs: pytest.fail("unknown send must not commit without provider confirmation"))
    monkeypatch.setattr(lifecycle, "release_quota_reservation", lambda *_args, **_kwargs: pytest.fail("unknown send must hold, not release"))

    controller = lifecycle.ProviderDispatchLifecycle(_session_factory(sessions))
    controller.prepare(**_args())
    controller.mark_dispatch_started()
    controller.handle_transport_exception(TimeoutError("do not persist this text"))

    assert controller.state == "unknown_after_send"
    update_calls = [marker for marker, _ in sessions[-1].calls]
    assert any("unknown_attempt" in marker for marker in update_calls)
    assert any("reconciliation_outbox" in marker for marker in update_calls)
    event = next(params for marker, params in sessions[-1].calls if "insert_event" in marker)
    assert event["event_type"] == "unknown_after_send"
    assert event["event_metadata"] == '{"transport_error_code":"timeouterror"}'


def test_proven_pre_dispatch_failure_releases_reserved_unit(monkeypatch):
    monkeypatch.setattr(lifecycle, "require_validated_resource_mapping", _allow_validated_mapping)
    sessions = []
    events = []
    monkeypatch.setattr(lifecycle, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "user_id": "17", "api_client_id": ""})
    monkeypatch.setattr(lifecycle, "prepare_provider_dispatch", lambda _db, **_kwargs: _prepared())
    monkeypatch.setattr(lifecycle, "reserve_quota", lambda *_args, **_kwargs: {"usage_reservation_id": RESERVATION_ID, "reservation_status": "reserved"})
    monkeypatch.setattr(lifecycle, "commit_quota_reservation", lambda *_args, **_kwargs: pytest.fail("pre-dispatch failure must not commit"))

    def release(_db, **_kwargs):
        events.append("released")
        return {"reservation_status": "released"}

    monkeypatch.setattr(lifecycle, "release_quota_reservation", release)
    controller = lifecycle.ProviderDispatchLifecycle(_session_factory(sessions))
    controller.prepare(**_args())
    controller.handle_transport_exception(ValueError("validation failed before POST"))

    assert controller.state == "failed_pre_dispatch"
    assert events == ["released"]
    assert any("failed_attempt" in marker for marker, _ in sessions[-1].calls)
    assert any("failed_outbox" in marker for marker, _ in sessions[-1].calls)


def test_missing_quota_mapping_fails_closed_before_dispatch(monkeypatch):
    sessions = []
    monkeypatch.setattr(lifecycle, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "user_id": "17", "api_client_id": ""})
    monkeypatch.setattr(lifecycle, "prepare_provider_dispatch", lambda _db, **_kwargs: _prepared())

    def no_mapping(*_args, **_kwargs):
        raise RuntimeError("quota mapping not validated")

    monkeypatch.setattr(lifecycle, "require_validated_resource_mapping", no_mapping)
    monkeypatch.setattr(
        lifecycle,
        "reserve_quota",
        lambda *_args, **_kwargs: pytest.fail("reservation must not begin before mapping validation"),
    )
    controller = lifecycle.ProviderDispatchLifecycle(_session_factory(sessions))
    with pytest.raises(RuntimeError, match="quota mapping not validated"):
        controller.prepare(**_args())
    assert controller.state == "new"
    assert sessions[0].commit_count == 0
    assert sessions[0].rollback_count == 1


def test_terminal_or_uncertain_idempotent_replay_is_never_resent(monkeypatch):
    monkeypatch.setattr(lifecycle, "require_validated_resource_mapping", _allow_validated_mapping)
    sessions = []
    monkeypatch.setattr(lifecycle, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "user_id": "17", "api_client_id": ""})
    monkeypatch.setattr(
        lifecycle,
        "prepare_provider_dispatch",
        lambda _db, **_kwargs: _prepared(attempt_status="unknown_after_send", metering_status="reconciliation_hold", dispatch_status="reconciliation_required", reservation_id=RESERVATION_ID),
    )
    controller = lifecycle.ProviderDispatchLifecycle(_session_factory(sessions))
    with pytest.raises(lifecycle.ProviderDispatchReplayBlocked):
        controller.prepare(**_args())
    assert controller.state == "new"
    assert sessions[0].rollback_count == 1


def test_generic_dispatch_integration_rejects_secret_bearing_metadata_keys():
    with pytest.raises(ValueError, match="outside the operational metadata allowlist"):
        lifecycle._validate_metadata(
            {"adapter_ref": "institutional-https-json-v1", "authorization_header": "Bearer do-not-store"},
            allowed_keys=lifecycle._DISPATCH_METADATA_KEYS,
            field_name="dispatch_metadata",
        )



def test_institutional_handler_prepares_meter_before_passing_transport_callbacks():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[1]
        / "app/services/institutional_evidence_connectivity/integrations/institutional_source_acquisition.py"
    )
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    handler = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "InstitutionalSourceAcquisitionHandler"
    )
    call = next(
        node for node in ast.walk(handler)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "acquire_fn"
    )
    method = next(
        node for node in handler.body
        if isinstance(node, ast.FunctionDef) and node.name == "__call__"
    )
    prepare_call = next(
        node for node in ast.walk(method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "prepare"
    )
    assert prepare_call.lineno < call.lineno
    callback_names = {kw.arg for kw in call.keywords}
    assert "on_dispatch_started" in source
    assert "on_response_received" in source
    assert "handle_transport_exception" in source
    assert "provider_dispatch_metering_exempt" in source


def test_both_iec_application_entry_points_supply_verified_session_factory_and_fixture_only_exemption():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    general = (root / "app/services/institutional_evidence_connectivity/general_acquisition_use_case.py").read_text(encoding="utf-8")
    claim = (root / "app/api/routes/iec_claim_acquisition.py").read_text(encoding="utf-8")
    assert "institutional_provider_dispatch_session_factory=request_scoped_session_factory(db)" in general
    assert "institutional_provider_dispatch_metering_exempt=(local_sample or local_test_http)" in general
    assert "institutional_provider_dispatch_session_factory=request_scoped_session_factory(db)" in claim
    assert "institutional_provider_dispatch_metering_exempt=True" in claim


def test_dispatch_transport_is_hooked_only_at_actual_post_boundary():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[1]
        / "app/services/institutional_evidence_connectivity/integrations/institutional_api.py"
    )
    module_source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(module_source)
    functions = {
        node.name: ast.get_source_segment(module_source, node)
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    acquisition = functions["acquire_institutional_evidence"]
    signature = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "acquire_institutional_evidence"
    )
    parameters = {item.arg for item in signature.args.args + signature.args.kwonlyargs}
    assert "on_dispatch_started" in parameters
    assert "on_response_received" in parameters
    assert acquisition.index("on_dispatch_started()") < acquisition.index('client.stream("POST"')
    assert acquisition.index("on_response_received(int(status))") < acquisition.index("_read_bounded_error_code(response)")
    # Health and discovery remain separate GET paths and are not routed through this callback.
    assert "on_dispatch_started" not in functions["check_health"]
    assert "on_dispatch_started" not in functions["discover_capabilities"]
