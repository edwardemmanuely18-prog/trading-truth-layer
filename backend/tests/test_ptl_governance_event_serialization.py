from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

from app.models.public_trust_layer_v2 import PTLPublicationGovernanceEventV2
from app.services.public_trust_layer_v2.services import publication_governance_service as service


class _Query:
    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        return None


class _Session:
    def __init__(self):
        self.added = []

    def query(self, model):
        assert model is PTLPublicationGovernanceEventV2
        return _Query()

    def add(self, row):
        self.added.append(row)

    def flush(self):
        # A real SQLAlchemy JSON/JSONB flush rejects raw datetime objects.
        # The fake session lets this test inspect the exact ORM payload before I/O.
        return None


def test_append_event_normalizes_datetime_payload_and_preserves_event_hash(monkeypatch):
    monkeypatch.setattr(service, "_publication", lambda *args, **kwargs: SimpleNamespace())
    db = _Session()
    publication_id = UUID("b81418b3-ab6e-4acc-8bd4-f7f086fb102c")
    valid_from = datetime(2026, 12, 5, 18, 35, tzinfo=timezone.utc)
    valid_to = datetime(2027, 3, 5, 18, 35, tzinfo=timezone.utc)

    row = service._append_event(
        db,
        workspace_id=1,
        publication_id=publication_id,
        actor_user_id=4,
        event_type="PUBLICATION_PUBLISHED",
        payload={
            "transition": "PUBLISH",
            "reason": "Regression-test publication event serialization.",
            "valid_from": valid_from,
            "valid_to": valid_to,
        },
    )

    assert len(db.added) == 1
    assert db.added[0] is row
    assert row.event_payload == {
        "transition": "PUBLISH",
        "reason": "Regression-test publication event serialization.",
        "valid_from": valid_from.isoformat(),
        "valid_to": valid_to.isoformat(),
    }
    assert service._verify_event_chain([row]) is True