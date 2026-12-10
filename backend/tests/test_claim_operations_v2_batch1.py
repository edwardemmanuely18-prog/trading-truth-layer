from app.services.claim_operations_v2 import (
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimType,
    ClaimVisibility,
)
def test_taxonomy():
    assert len(ClaimType)==12
def test_lifecycle():
    e=ClaimOperationsEngine()
    s=e.build_specification(workspace_id=1,claim_type=ClaimType.TRADING,name="Trading")
    c=e.create_claim(s).claim
    assert c.lifecycle.lifecycle==ClaimLifecycle.DRAFT and c.lifecycle.visibility==ClaimVisibility.PRIVATE
    c=e.transition(c,ClaimLifecycle.VERIFIED).claim
    c=e.transition(c,ClaimLifecycle.PUBLISHED).claim
    c=e.transition(c,ClaimLifecycle.LOCKED).claim
    assert c.lifecycle.visibility==ClaimVisibility.PUBLIC and c.lifecycle.terminal
def test_revision():
    e=ClaimOperationsEngine()
    s=e.build_specification(workspace_id=1,claim_type=ClaimType.RISK,name="Risk",claim_id=4,root_claim_id=4)
    c=e.create_claim(s).claim
    for state in (ClaimLifecycle.VERIFIED,ClaimLifecycle.PUBLISHED,ClaimLifecycle.LOCKED): c=e.transition(c,state).claim
    r=e.revise(c).claim
    assert r.specification.identity.parent_claim_id==4 and r.specification.identity.version_number==2
