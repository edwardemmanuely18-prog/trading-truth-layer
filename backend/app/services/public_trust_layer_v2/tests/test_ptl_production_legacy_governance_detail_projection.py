from pathlib import Path
import re


BACKEND_ROOT = Path(__file__).resolve().parents[4]
SERVICE_PATH = (
    BACKEND_ROOT
    / "app/services/public_trust_layer_v2/services/publication_governance_service.py"
)


def test_publication_governance_detail_uses_legacy_compatible_explicit_projections():
    source = SERVICE_PATH.read_text(encoding="utf-8")
    start = source.index("def get_publication_governance(")
    tail = source[start:]
    next_function = re.search(r"(?m)^def [A-Za-z_][A-Za-z0-9_]*\(", tail[1:])
    body = tail[: next_function.start() + 1] if next_function else tail

    assert "db.query(PTLRecipientGrantV2)" not in body
    assert "db.query(PTLRecipientAccessEventV2)" not in body

    for required in (
        "PTLRecipientGrantV2.grant_id",
        "PTLRecipientGrantV2.publication_version",
        "PTLRecipientGrantV2.audience_class",
        "PTLRecipientGrantV2.purpose_code",
        "PTLRecipientGrantV2.recipient_reference_sha256",
        "PTLRecipientGrantV2.issued_by_user_id",
        "PTLRecipientGrantV2.created_at",
        "PTLRecipientGrantV2.expires_at",
        "PTLRecipientAccessEventV2.event_id",
        "PTLRecipientAccessEventV2.grant_id",
        "PTLRecipientAccessEventV2.disclosure_snapshot_id",
        "PTLRecipientAccessEventV2.publication_version",
        "PTLRecipientAccessEventV2.audience_class",
        "PTLRecipientAccessEventV2.purpose_code",
        "PTLRecipientAccessEventV2.recipient_reference_sha256",
        "PTLRecipientAccessEventV2.accessed_at",
    ):
        assert required in body

    assert ".limit(100).all()" in body