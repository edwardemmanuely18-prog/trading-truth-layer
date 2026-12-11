import unittest

from institutional_evidence_connectivity.contracts.events import ConnectionEvent
from institutional_evidence_connectivity.services.event_publisher import IECEventPublisher


class RecordingSink:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


class EventPublisherTests(unittest.TestCase):
    def test_material_change_is_forwarded_to_existing_event_sink(self):
        sink = RecordingSink()
        publisher = IECEventPublisher(sink)
        event = ConnectionEvent(
            event_id="connection-event-1", workspace_id=5, institutional_profile_id="institution-5",
            event_type="CAPABILITY_CHANGED", reason="Risk report capability changed",
        )
        publisher.publish_material_change(event)
        self.assertEqual(sink.events, [event])

    def test_missing_event_sink_does_not_silently_drop_material_change(self):
        publisher = IECEventPublisher(None)
        event = ConnectionEvent(
            event_id="connection-event-2", workspace_id=5, institutional_profile_id="institution-5",
            event_type="AUTHORIZATION_REVOKED",
        )
        with self.assertRaises(RuntimeError):
            publisher.publish_material_change(event)


if __name__ == "__main__":
    unittest.main()
