"""V2 external API-client identity and credential lifecycle foundation.

This package intentionally exposes no public API routes. A route must first be
added to the approved external API operation registry and receive an explicit
Authorization V2 grant before it can accept API-client traffic.
"""
from .credentials import (
    API_KEY_PREFIX,
    APIClientCredentialError,
    IssuedAPIClientCredential,
    credential_sha256,
    issue_api_client_credential,
    revoke_api_client_credential,
)

__all__ = [
    "API_KEY_PREFIX",
    "APIClientCredentialError",
    "IssuedAPIClientCredential",
    "credential_sha256",
    "issue_api_client_credential",
    "revoke_api_client_credential",
]
