from ttl_windows_agent.instance_lock import AgentInstanceLock


def test_single_instance_lock_rejects_a_second_owner(tmp_path):
    lock_path = tmp_path / "agent.lock"
    first = AgentInstanceLock(lock_path)
    second = AgentInstanceLock(lock_path)

    assert first.acquire() is True
    assert second.acquire() is False

    first.release()
    assert second.acquire() is True
    second.release()


def test_lock_release_is_idempotent(tmp_path):
    lock = AgentInstanceLock(tmp_path / "agent.lock")
    lock.release()
    assert lock.acquire() is True
    lock.release()
    lock.release()
