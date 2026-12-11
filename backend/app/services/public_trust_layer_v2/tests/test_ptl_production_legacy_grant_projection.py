from inspect import getsource

from app.services.public_trust_layer_v2.services.publication_governance_service import (
    _serialize_publication,
)


def test_publication_serializer_projects_only_legacy_grant_key():
    source = getsource(_serialize_publication)
    assert "db.query(PTLRecipientGrantV2.grant_id)" in source
    assert "db.query(PTLRecipientGrantV2).filter(" not in source
    assert "PTLRecipientGrantEventV2.grant_id == grant_id" in source
    assert "active_grants.append(grant_id)" in source