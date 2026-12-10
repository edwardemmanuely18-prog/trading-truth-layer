from __future__ import annotations


class AuthorizationV2Error(Exception):
    """Base exception for V2 authorization failures."""


class InvalidAuthorizationRequest(AuthorizationV2Error):
    pass


class CapabilityNotRegistered(AuthorizationV2Error):
    pass


class PolicyNotRegistered(AuthorizationV2Error):
    pass


class ScopeViolation(AuthorizationV2Error):
    pass


class GrantExpired(AuthorizationV2Error):
    pass


class GrantRevoked(AuthorizationV2Error):
    pass


class GrantNotYetActive(AuthorizationV2Error):
    pass


class AuthorizationDenied(AuthorizationV2Error):
    pass
