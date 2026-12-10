from app.services.claim_operations_v2 import (
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimType,
)


class TypedPersistence:
    def __init__(self, claim):
        self.claim = claim
        self.typed_calls = []
        self.untyped_calls = 0

    def get_claim_for_type(self, *, workspace_id, claim_id, claim_type):
        self.typed_calls.append((workspace_id, claim_id, claim_type))
        if (
            self.claim.specification.identity.workspace_id == workspace_id
            and self.claim.specification.identity.claim_id == claim_id
            and self.claim.specification.claim_type is claim_type
        ):
            return self.claim
        return None

    def get_claim(self, *, workspace_id, claim_id):
        self.untyped_calls += 1
        return self.claim


def _claim(claim_type):
    engine = ClaimOperationsEngine()
    specification = engine.build_specification(
        workspace_id=1,
        claim_type=claim_type,
        name=f"{claim_type.value.title()} Claim",
        claim_id=7,
    )
    return engine.create_claim(specification).claim


def test_explicit_claim_type_uses_typed_persistence_lookup():
    claim = _claim(ClaimType.TRADING)
    persistence = TypedPersistence(claim)
    service = ClaimOperationsService(persistence=persistence)

    result = service.load_claim_state(
        workspace_id=1,
        claim_id=7,
        version_number=1,
        claim_type=ClaimType.TRADING,
        load_snapshot=False,
    )

    assert result.found is True
    assert result.claim.specification.claim_type is ClaimType.TRADING
    assert persistence.typed_calls == [(1, 7, ClaimType.TRADING)]
    assert persistence.untyped_calls == 0


def test_cached_claim_of_another_type_does_not_satisfy_typed_lookup():
    claim = _claim(ClaimType.TRADING)
    persistence = TypedPersistence(claim)
    service = ClaimOperationsService(persistence=persistence)

    first = service.load_claim_state(
        workspace_id=1,
        claim_id=7,
        version_number=1,
        claim_type=ClaimType.TRADING,
        load_snapshot=False,
    )
    second = service.load_claim_state(
        workspace_id=1,
        claim_id=7,
        version_number=1,
        claim_type=ClaimType.RISK,
        load_snapshot=False,
    )

    assert first.found is True
    assert second.found is False
    assert persistence.typed_calls == [
        (1, 7, ClaimType.TRADING),
        (1, 7, ClaimType.RISK),
    ]
    assert persistence.untyped_calls == 0
