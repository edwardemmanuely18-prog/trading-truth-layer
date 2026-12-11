from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


_BACKEND = Path(__file__).resolve().parents[2]
_TOOL = _BACKEND / "tools" / "artifact_integrity" / "provision_cloudflare_signing_key.py"
_SPEC = importlib.util.spec_from_file_location("ttl_b2_cf_signing_provisioner_test", _TOOL)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None

    def execute(self, statement):
        self.statement = str(statement)
        return _Rows(self.rows)


def test_empty_artifact_registry_has_no_legacy_provider_references(capsys):
    session = _Session([])
    assert _MODULE._list_artifact_storage_providers(session) == 0
    output = capsys.readouterr().out
    assert "artifact_integrity_records: 0" in output
    assert "migration_required: false" in output
    assert "public.ttl_artifact_integrity_records_v2" in session.statement


def test_b2_only_provider_references_do_not_require_migration(capsys):
    session = _Session([
        {"reference_type": "original", "provider": "BACKBLAZE_B2_OBJECT_LOCK_V1", "record_count": 3},
        {"reference_type": "canonical_snapshot", "provider": "BACKBLAZE_B2_OBJECT_LOCK_V1", "record_count": 3},
    ])
    assert _MODULE._list_artifact_storage_providers(session) == 0
    output = capsys.readouterr().out
    assert "non_b2_provider_reference_count: 0" in output
    assert "migration_required: false" in output


def test_legacy_original_or_snapshot_provider_requires_migration(capsys):
    session = _Session([
        {"reference_type": "record_column", "provider": "BACKBLAZE_B2_OBJECT_LOCK_V1", "record_count": 1},
        {"reference_type": "original_manifest", "provider": "TTL_CAS_FS_V1", "record_count": 1},
        {"reference_type": "canonical_snapshot", "provider": "BACKBLAZE_B2_OBJECT_LOCK_V1", "record_count": 1},
    ])
    assert _MODULE._list_artifact_storage_providers(session) == 0
    output = capsys.readouterr().out
    assert "original_manifest_provider[TTL_CAS_FS_V1]: 1" in output
    assert "non_b2_provider_reference_count: 1" in output
    assert "migration_required: true" in output
