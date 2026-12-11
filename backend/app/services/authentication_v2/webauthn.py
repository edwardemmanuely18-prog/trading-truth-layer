from __future__ import annotations

import base64
import hashlib
import json
from typing import Any


def _b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    raw = str(value or "").encode("ascii")
    return base64.urlsafe_b64decode(raw + b"=" * ((4 - len(raw) % 4) % 4))


def _webauthn_imports():
    try:
        from webauthn import (
            generate_registration_options,
            generate_authentication_options,
            verify_registration_response,
            verify_authentication_response,
            options_to_json,
        )
        from webauthn.helpers.structs import (
            AuthenticatorSelectionCriteria,
            ResidentKeyRequirement,
            UserVerificationRequirement,
            PublicKeyCredentialDescriptor,
            AuthenticatorTransport,
        )
    except ImportError as exc:
        raise RuntimeError(
            "Passkey support is unavailable. Install the pinned 'webauthn' backend dependency."
        ) from exc
    return {
        "generate_registration_options": generate_registration_options,
        "generate_authentication_options": generate_authentication_options,
        "verify_registration_response": verify_registration_response,
        "verify_authentication_response": verify_authentication_response,
        "options_to_json": options_to_json,
        "AuthenticatorSelectionCriteria": AuthenticatorSelectionCriteria,
        "ResidentKeyRequirement": ResidentKeyRequirement,
        "UserVerificationRequirement": UserVerificationRequirement,
        "PublicKeyCredentialDescriptor": PublicKeyCredentialDescriptor,
        "AuthenticatorTransport": AuthenticatorTransport,
    }


def user_handle_for_id(user_id: int) -> bytes:
    # Stable opaque identifier: no email, username, or sequential raw user ID is disclosed.
    return hashlib.sha256(f"ttl-webauthn-user-handle-v1:{int(user_id)}".encode("ascii")).digest()


def registration_options(
    *, rp_id: str, rp_name: str, user_id: int, user_name: str,
    display_name: str, excluded_credential_ids: list[str],
) -> dict[str, Any]:
    api = _webauthn_imports()
    descriptors = [
        api["PublicKeyCredentialDescriptor"](id=_b64url_decode(item))
        for item in excluded_credential_ids
    ]
    options = api["generate_registration_options"](
        rp_id=rp_id,
        rp_name=rp_name,
        user_id=user_handle_for_id(user_id),
        user_name=user_name,
        user_display_name=display_name or user_name,
        authenticator_selection=api["AuthenticatorSelectionCriteria"](
            resident_key=api["ResidentKeyRequirement"].REQUIRED,
            user_verification=api["UserVerificationRequirement"].REQUIRED,
        ),
        exclude_credentials=descriptors,
        timeout=60000,
    )
    return json.loads(api["options_to_json"](options))


def authentication_options(*, rp_id: str, credentials: list[dict[str, Any]]) -> dict[str, Any]:
    api = _webauthn_imports()
    descriptors = []
    for item in credentials:
        transports = []
        for value in item.get("transports") or []:
            try:
                transports.append(api["AuthenticatorTransport"](str(value)))
            except (TypeError, ValueError):
                continue
        descriptors.append(
            api["PublicKeyCredentialDescriptor"](
                id=_b64url_decode(str(item["credential_id"])),
                transports=transports or None,
            )
        )
    options = api["generate_authentication_options"](
        rp_id=rp_id,
        allow_credentials=descriptors,
        user_verification=api["UserVerificationRequirement"].REQUIRED,
        timeout=60000,
    )
    return json.loads(api["options_to_json"](options))


def verify_registration(*, credential: dict[str, Any], challenge: str, rp_id: str, origin: str):
    api = _webauthn_imports()
    return api["verify_registration_response"](
        credential=credential,
        expected_challenge=_b64url_decode(challenge),
        expected_rp_id=rp_id,
        expected_origin=origin,
        require_user_verification=True,
    )


def verify_authentication(
    *, credential: dict[str, Any], challenge: str, rp_id: str, origin: str,
    credential_public_key: str, current_sign_count: int,
):
    api = _webauthn_imports()
    return api["verify_authentication_response"](
        credential=credential,
        expected_challenge=_b64url_decode(challenge),
        expected_rp_id=rp_id,
        expected_origin=origin,
        credential_public_key=_b64url_decode(credential_public_key),
        credential_current_sign_count=int(current_sign_count or 0),
        require_user_verification=True,
    )


def credential_id_to_text(value: bytes) -> str:
    return _b64url_encode(value)


def public_key_to_text(value: bytes) -> str:
    return _b64url_encode(value)


def enum_text(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value))
