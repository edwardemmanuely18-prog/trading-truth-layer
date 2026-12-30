from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.services.administration_v2.access_catalog import (
    DOMAIN_KEYS,
    WORKSPACE_OWNER_V1_DOMAIN_ACCESS,
)
from app.services.administration_v2.access_profiles import (
    ELEVATED_PERMISSION_RULES,
    OPERATING_ACTIONS_BY_DOMAIN,
    SYSTEM_ACCESS_PROFILE_TEMPLATES,
    LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES,
    normalize_profile_domain_access,
    require_complete_profile_domain_matrix,
    permission_architecture,
    profile_content_hash,
)


def test_eight_active_system_profiles_are_defined_once_and_have_nine_domains():
    assert len(SYSTEM_ACCESS_PROFILE_TEMPLATES) == 8
    assert len({item["profile_code"] for item in SYSTEM_ACCESS_PROFILE_TEMPLATES}) == 8
    assert "reviewer_approver" not in {item["profile_code"] for item in SYSTEM_ACCESS_PROFILE_TEMPLATES}
    assert len(LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES) == 1
    assert LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES[0]["profile_code"] == "reviewer_approver"
    for profile in (*SYSTEM_ACCESS_PROFILE_TEMPLATES, *LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES):
        assert set(profile["domain_access"]) == set(DOMAIN_KEYS)
        assert len(profile["domain_access"]) == 9


def test_new_domain_entries_default_to_no_access():
    matrix = normalize_profile_domain_access([
        {"domain": "evidence_registry", "access_level": "read_only"},
    ])
    assert matrix["evidence_registry"] == "read_only"
    assert all(matrix[key] == "no_access" for key in DOMAIN_KEYS if key != "evidence_registry")


def test_profile_matrix_rejects_duplicate_domain_entries():
    with pytest.raises(HTTPException) as error:
        normalize_profile_domain_access([
            {"domain": "dashboard", "access_level": "read_only"},
            {"domain": "dashboard", "access_level": "operating"},
        ])
    assert error.value.status_code == 422


def test_profile_matrix_rejects_unknown_domain():
    with pytest.raises(HTTPException) as error:
        normalize_profile_domain_access([
            {"domain": "unknown_domain", "access_level": "operating"},
        ])
    assert error.value.status_code == 422


def test_profile_matrix_rejects_unknown_access_level():
    with pytest.raises(HTTPException) as error:
        normalize_profile_domain_access([
            {"domain": "dashboard", "access_level": "owner"},
        ])
    assert error.value.status_code == 422


def test_complete_profile_domain_matrix_requires_all_nine_domains_once():
    complete = [
        {"domain": domain, "access_level": "no_access"}
        for domain in DOMAIN_KEYS
    ]
    assert set(require_complete_profile_domain_matrix(complete)) == set(DOMAIN_KEYS)

    with pytest.raises(HTTPException) as missing:
        require_complete_profile_domain_matrix(complete[:-1])
    assert missing.value.status_code == 422
    assert "all nine domains" in str(missing.value.detail)

    duplicate = complete[:-1] + [{"domain": "dashboard", "access_level": "operating"}]
    with pytest.raises(HTTPException) as repeated:
        require_complete_profile_domain_matrix(duplicate)
    assert repeated.value.status_code == 422


def test_profile_content_hash_is_stable_and_domain_order_independent():
    first = {key: "no_access" for key in DOMAIN_KEYS}
    second = dict(reversed(list(first.items())))
    assert profile_content_hash(first) == profile_content_hash(second)
    second["dashboard"] = "read_only"
    assert profile_content_hash(first) != profile_content_hash(second)


def test_profiles_never_embed_elevated_permission_grants():
    for profile in SYSTEM_ACCESS_PROFILE_TEMPLATES:
        assert "elevated_permissions" not in profile
    assert set(ELEVATED_PERMISSION_RULES) == {"approve", "verify", "publish", "lock", "export", "administer"}


def test_reviewer_and_approver_profiles_are_separate_and_do_not_embed_approval_authority():
    reviewer = next(item for item in SYSTEM_ACCESS_PROFILE_TEMPLATES if item["profile_code"] == "reviewer")
    approver = next(item for item in SYSTEM_ACCESS_PROFILE_TEMPLATES if item["profile_code"] == "approver")
    legacy = LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES[0]

    assert reviewer["name"] == "Reviewer"
    assert approver["name"] == "Approver"
    assert reviewer["domain_access"] == approver["domain_access"]
    assert reviewer["domain_access"]["claim_operations"] == "read_only"
    assert reviewer["domain_access"]["iis"] == "read_only"
    assert "independent examination" in reviewer["description"].lower()
    assert "separately authorized" in approver["description"].lower()
    assert "elevated_permissions" not in reviewer
    assert "elevated_permissions" not in approver
    assert legacy["profile_code"] == "reviewer_approver"
    assert "legacy" in legacy["description"].lower()


def test_billing_administrator_template_does_not_widen_domain_access():
    billing = next(item for item in SYSTEM_ACCESS_PROFILE_TEMPLATES if item["profile_code"] == "billing_administrator")
    assert billing["domain_access"]["administration"] == "read_only"
    assert billing["domain_access"]["iis"] == "no_access"
    assert billing["domain_access"]["evidence_registry"] == "no_access"


def test_owner_template_does_not_include_publish_or_approve_grants():
    owner = next(item for item in SYSTEM_ACCESS_PROFILE_TEMPLATES if item["profile_code"] == "workspace_owner")
    assert set(owner["domain_access"]) == set(DOMAIN_KEYS)
    assert "elevated_permissions" not in owner
    assert "canonical domain controls" in owner["description"].lower()


def test_operating_action_catalog_is_explicit_for_each_domain():
    assert set(OPERATING_ACTIONS_BY_DOMAIN) == set(DOMAIN_KEYS)
    assert OPERATING_ACTIONS_BY_DOMAIN["dashboard"] == ()
    assert "submit" in OPERATING_ACTIONS_BY_DOMAIN["claim_operations"]
    assert "review" in OPERATING_ACTIONS_BY_DOMAIN["iis"]


def test_permission_architecture_exposes_all_domains_and_separate_elevated_actions():
    catalog = permission_architecture()
    assert {item["key"] for item in catalog["domains"]} == set(DOMAIN_KEYS)
    assert {item["key"] for item in catalog["elevated_permissions"]} == set(ELEVATED_PERMISSION_RULES)
    assert all({level["key"] for level in item["base_levels"]} == {"no_access", "read_only", "operating"} for item in catalog["domains"])


def test_permission_architecture_explains_immutable_versions_and_iean_separation():
    principles = " ".join(permission_architecture()["principles"]).lower()
    assert "immutable" in principles
    assert "iean" in principles
    assert "elevated permissions" in principles


def test_seeded_system_profile_matrix_and_hash_match_the_python_catalog():
    sql_path = Path(__file__).parents[1] / "app" / "services" / "administration_v2" / "sql" / "002_roles_v2_seed_system_profiles.sql"
    source = sql_path.read_text(encoding="utf-8")
    match = re.search(r"\$profiles\$(.*?)\$profiles\$::jsonb", source, flags=re.DOTALL)
    assert match is not None
    seeded = json.loads(match.group(1))
    expected = {item["profile_code"]: item for item in SYSTEM_ACCESS_PROFILE_TEMPLATES if item["profile_code"] not in {"reviewer", "approver"}}
    expected.update({item["profile_code"]: item for item in LEGACY_SYSTEM_ACCESS_PROFILE_TEMPLATES})
    assert {item["profile_code"] for item in seeded} == set(expected)
    for item in seeded:
        if item["profile_code"] == "workspace_owner":
            # The existing v1 profile version is immutable historical baseline.
            # Its v1 matrix is preserved; the additive v2 migration below adds
            # the current nine-Operating system-owner version.
            assert item["domain_access"] == WORKSPACE_OWNER_V1_DOMAIN_ACCESS
            assert item["content_hash"] == profile_content_hash(WORKSPACE_OWNER_V1_DOMAIN_ACCESS)
            continue
        profile = expected[item["profile_code"]]
        assert item["domain_access"] == profile["domain_access"]
        assert item["content_hash"] == profile_content_hash(profile["domain_access"])


def test_workspace_owner_v2_profile_migration_adds_version_without_rewriting_v1():
    sql_dir = Path(__file__).parents[1] / "app" / "services" / "administration_v2" / "sql"
    preflight = (sql_dir / "004_workspace_owner_profile_v2_preflight_read_only.sql").read_text(encoding="utf-8")
    seed = (sql_dir / "004_workspace_owner_profile_v2_apply.sql").read_text(encoding="utf-8")
    postcheck = (sql_dir / "004_workspace_owner_profile_v2_postcheck_read_only.sql").read_text(encoding="utf-8")

    expected = {domain: "operating" for domain in DOMAIN_KEYS}
    expected_hash = profile_content_hash(expected)

    assert "system-profile-version-workspace_owner-v2" in seed
    assert expected_hash in seed
    assert "version_number = 2" in seed or "version_number=2" in seed
    assert "ON CONFLICT (profile_id, version_number) DO NOTHING" in seed
    assert "version_number = 1" in seed or "version_number=1" in seed
    assert "713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d" in preflight
    assert "713051c8342ee593212dc9b7395402be45841bdff37803fc36c6f95b2d2c1c9d" in seed
    assert "workspace_member_access_assignments" not in seed
    assert "UPDATE public.workspace_member_access_assignments" not in seed
    assert "FORCE ROW LEVEL SECURITY" not in seed
    assert "workspace_owner_v2" in postcheck
    assert expected_hash in postcheck
    assert "profile description has a local divergence" in seed
    assert "profile_description_postcheck" in postcheck


def test_preflight_seed_and_postcheck_share_the_same_canonical_template_payload():
    sql_dir = Path(__file__).parents[1] / "app" / "services" / "administration_v2" / "sql"
    payloads = []
    for filename in (
        "002_roles_v2_preflight.sql",
        "002_roles_v2_seed_system_profiles.sql",
        "002_roles_v2_postcheck.sql",
    ):
        source = (sql_dir / filename).read_text(encoding="utf-8")
        match = re.search(r"\$profiles\$(.*?)\$profiles\$::jsonb", source, flags=re.DOTALL)
        assert match is not None, filename
        payloads.append(json.loads(match.group(1)))
    assert payloads[0] == payloads[1] == payloads[2]


def test_roles_schema_is_additive_and_does_not_change_security_or_iean_objects():
    sql_dir = Path(__file__).parents[1] / "app" / "services" / "administration_v2" / "sql"
    schema = (sql_dir / "002_roles_v2_schema.sql").read_text(encoding="utf-8").lower()
    assert "add column if not exists" in schema
    assert "enable row level security" not in schema
    assert "force row level security" not in schema
    assert "grant " not in schema
    assert "revoke " not in schema
    statements = re.sub(r"--.*$", "", schema, flags=re.MULTILINE)
    assert not re.search(r"\b(?:alter|update|insert|delete)\s+(?:table\s+)?(?:public\.)?audit_events\b", statements)
    assert not re.search(r"\biean\b", statements)

def test_reviewer_approver_split_migration_is_additive_and_retains_legacy_history():
    sql_dir = Path(__file__).parents[1] / "app" / "services" / "administration_v2" / "sql"
    filenames = (
        "006_reviewer_approver_split_preflight_read_only.sql",
        "006_reviewer_approver_split_apply.sql",
        "006_reviewer_approver_split_postcheck_read_only.sql",
    )
    payloads = []
    sources = []
    for filename in filenames:
        source = (sql_dir / filename).read_text(encoding="utf-8")
        match = re.search(r"\$profiles\$(.*?)\$profiles\$::jsonb", source, flags=re.DOTALL)
        assert match is not None, filename
        payloads.append(json.loads(match.group(1)))
        sources.append(source)

    assert payloads[0] == payloads[1] == payloads[2]
    assert {item["profile_code"] for item in payloads[0]} == {"reviewer", "approver", "reviewer_approver"}
    legacy = next(item for item in payloads[0] if item["profile_code"] == "reviewer_approver")
    assert legacy["status"] == "archived"
    assert legacy["version_key"] == "system-profile-version-reviewer_approver-v1"
    for code in ("reviewer", "approver"):
        item = next(row for row in payloads[0] if row["profile_code"] == code)
        assert item["status"] == "active"
        assert len(item["domain_access"]) == 9
        assert item["domain_access"]["claim_operations"] == "read_only"
        assert item["domain_access"]["iis"] == "read_only"
        assert item["content_hash"] == profile_content_hash(item["domain_access"])

    apply_sql = sources[1].lower()
    assert "update public.workspace_access_profiles" in apply_sql
    assert "set status = 'archived'" in apply_sql or "set status='archived'" in apply_sql
    assert "update public.workspace_member_access_assignments" not in apply_sql
    assert "delete from public.workspace_member_access_assignments" not in apply_sql
    assert "delete from public.workspace_access_profile_versions" not in apply_sql
    assert "delete from public.workspace_access_profile_domain_grants" not in apply_sql
    assert "workspace_elevated_permission_grants" not in apply_sql
    assert "enable row level security" not in apply_sql
    assert "grant " not in apply_sql
    assert "reviewer_approver" in sources[0]
    assert "reviewer_approver" in sources[2]


