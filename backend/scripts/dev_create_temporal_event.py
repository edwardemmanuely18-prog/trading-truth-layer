
from datetime import datetime, timezone

from app.core.db import get_db
from app.services.temporal_trust_v2.service import TemporalTrustService


db_generator = get_db()
db = next(db_generator)

try:
    service = TemporalTrustService(db)

    result = service.record_event(
        workspace_id=1,
        event_type="ANALYTICAL_OUTPUT_CHANGE_TEST",
        source_type="DAS",
        dependency_key="calc:calc:f54f4ccbcec6404d9d99fa15438ac838",
        materiality="NON_MATERIAL",
        effective_at=datetime.now(timezone.utc),
        source_reference="dev-test:revalidation-register:claim-34",
        actor_id="DEV_TEST",
        before_state={
            "test_fixture_state": "before",
        },
        after_state={
            "test_fixture_state": "after",
        },
        metadata={
            "test_fixture": True,
            "test_only": True,
            "affected_pillars": ["RISK"],
            "reason": "Development-only UI integration test",
        },
    )

    print("Event ID:", result.event.event_id)
    print("Event type:", result.event.event_type)
    print("Materiality:", result.event.materiality)
    print("Revalidation triggered:",
          result.materiality_requires_revalidation)
    print("Requests created:", len(result.affected_claims))

finally:
    db_generator.close()
