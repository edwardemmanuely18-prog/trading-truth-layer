from __future__ import annotations

import ast
from pathlib import Path


class FakeHTTPException(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FakeField:
    def __init__(self, name: str):
        self.name = name

    def __eq__(self, other):
        return (self.name, other)


class FakeWorkspaceMembership:
    workspace_id = FakeField("workspace_id")
    user_id = FakeField("user_id")


class FakeUser:
    id = FakeField("id")


class FakeSession:
    pass


class QueryStub:
    def __init__(self, result):
        self.result = result
        self.filters = []
        self.lock_calls = 0
        self.join_calls = 0

    def filter(self, *conditions):
        self.filters.extend(conditions)
        return self

    def with_for_update(self, *args, **kwargs):
        self.lock_calls += 1
        self.lock_args = args
        self.lock_kwargs = kwargs
        return self

    def first(self):
        return self.result


class SessionStub:
    def __init__(self, membership, user):
        self.membership_query = QueryStub(membership)
        self.user_query = QueryStub(user)
        self.queried_models = []

    def query(self, *models):
        self.queried_models.append(models)
        if models == (FakeWorkspaceMembership,):
            return self.membership_query
        if models == (FakeUser,):
            return self.user_query
        raise AssertionError(f"Unexpected query target: {models!r}")


def load_helper():
    backend_root = Path(__file__).resolve().parents[4]
    source_path = backend_root / "app" / "api" / "routes" / "members_v2.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(source_path))
    node = next(
        item for item in tree.body
        if isinstance(item, ast.FunctionDef) and item.name == "_get_member_or_404"
    )
    module = ast.Module(body=[node], type_ignores=[])
    namespace = {
        "Session": FakeSession,
        "WorkspaceMembership": FakeWorkspaceMembership,
        "User": FakeUser,
        "HTTPException": FakeHTTPException,
    }
    exec(compile(module, str(source_path), "exec"), namespace)
    return namespace["_get_member_or_404"]


def test_lookup_locks_membership_only_and_reads_user_without_lock():
    helper = load_helper()
    membership = type("Membership", (), {"id": 13, "user_id": 17})()
    user = type("UserRow", (), {"id": 17, "email": "aurumhybrid@gmail.com"})()
    db = SessionStub(membership, user)

    actual_membership, actual_user = helper(db, 1, 17)

    assert actual_membership is membership
    assert actual_user is user
    assert db.queried_models == [
        (FakeWorkspaceMembership,),
        (FakeUser,),
    ]
    assert db.membership_query.lock_calls == 1
    assert db.user_query.lock_calls == 0
    assert db.membership_query.filters == [
        ("workspace_id", 1),
        ("user_id", 17),
    ]
    assert db.user_query.filters == [("id", 17)]


def test_missing_membership_returns_404_without_querying_user():
    helper = load_helper()
    db = SessionStub(None, None)

    try:
        helper(db, 1, 17)
    except FakeHTTPException as exc:
        assert exc.status_code == 404
        assert exc.detail == "Workspace membership not found."
    else:
        raise AssertionError("Expected 404 for missing membership")

    assert db.queried_models == [(FakeWorkspaceMembership,)]
    assert db.membership_query.lock_calls == 1


def test_orphaned_membership_returns_non_disclosing_404():
    helper = load_helper()
    membership = type("Membership", (), {"id": 13, "user_id": 17})()
    db = SessionStub(membership, None)

    try:
        helper(db, 1, 17)
    except FakeHTTPException as exc:
        assert exc.status_code == 404
        assert exc.detail == "Workspace membership not found."
    else:
        raise AssertionError("Expected 404 for missing user identity")

    assert db.membership_query.lock_calls == 1
    assert db.user_query.lock_calls == 0
