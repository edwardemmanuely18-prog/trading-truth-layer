from sqlalchemy import inspect

from app.models.workspace_access_profile import WorkspaceAccessProfile
from app.models.workspace_access_profile_version import WorkspaceAccessProfileVersion


def test_workspace_access_profile_maps_batch3_archive_metadata():
    mapped = set(inspect(WorkspaceAccessProfile).columns.keys())
    assert {
        "archived_at",
        "archived_by_user_id",
        "archive_reason",
    }.issubset(mapped)


def test_workspace_access_profile_version_maps_publish_and_retirement_metadata():
    mapped = set(inspect(WorkspaceAccessProfileVersion).columns.keys())
    assert {
        "published_by_user_id",
        "retired_at",
        "retired_by_user_id",
        "retired_reason",
    }.issubset(mapped)
    # Approval provenance and publication provenance are separate fields.
    assert "approved_by_user_id" in mapped
    assert "published_by_user_id" in mapped
