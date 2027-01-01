import pytest

from ttl_local_provider_connector.platform.credential_store import (
    CredentialStoreError,
    OSCredentialStore,
)


class FakeKeyring:
    def __init__(self):
        self.values = {}
        self.backend = None

    def set_keyring(self, backend):
        self.backend = backend

    def set_password(self, service, username, value):
        self.values[(service, username)] = value

    def get_password(self, service, username):
        return self.values.get((service, username))

    def delete_password(self, service, username):
        del self.values[(service, username)]


class WindowsBackend:
    __module__ = "keyring.backends.windows"
    priority = 1


class MacOSBackend:
    __module__ = "keyring.backends.macos"
    priority = 1


@pytest.mark.parametrize(
    ("system", "backend"),
    [
        ("Windows", WindowsBackend()),
        ("Darwin", MacOSBackend()),
    ],
)
def test_credential_store_uses_only_explicit_os_backends(system, backend):
    fake = FakeKeyring()
    store = OSCredentialStore(system=system, keyring_module=fake, backend=backend)

    store.set_secret("device.identity", "opaque-test-secret")
    assert store.get_secret("device.identity") == "opaque-test-secret"
    assert store.delete_secret("device.identity") is True
    assert store.get_secret("device.identity") is None
    assert store.delete_secret("device.identity") is False
    assert fake.backend is backend


def test_unsupported_linux_platform_fails_closed():
    with pytest.raises(
        CredentialStoreError,
        match="Windows Credential Manager and macOS Keychain",
    ):
        OSCredentialStore(system="Linux", keyring_module=FakeKeyring())


def test_unavailable_or_unapproved_backends_fail_closed():
    class PlaintextBackend:
        __module__ = "keyring.backends.fail"
        priority = 1

    with pytest.raises(CredentialStoreError, match="not the required operating-system store"):
        OSCredentialStore(
            system="Windows",
            keyring_module=FakeKeyring(),
            backend=PlaintextBackend(),
        )

    class DisabledWindowsBackend:
        __module__ = "keyring.backends.windows"
        priority = 0

    with pytest.raises(CredentialStoreError, match="unavailable"):
        OSCredentialStore(
            system="Windows",
            keyring_module=FakeKeyring(),
            backend=DisabledWindowsBackend(),
        )


def test_invalid_reference_and_empty_secret_are_rejected():
    store = OSCredentialStore(
        system="Windows",
        keyring_module=FakeKeyring(),
        backend=WindowsBackend(),
    )
    with pytest.raises(CredentialStoreError):
        store.set_secret("../outside", "not-accepted")
    with pytest.raises(CredentialStoreError):
        store.set_secret("device.identity", "")
