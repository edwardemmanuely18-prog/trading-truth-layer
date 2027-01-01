# TTL Local Provider Connector — shared core substrate

This package is the first executable-code foundation for LPC-03. It establishes
platform primitives and local contracts without activating a provider or
changing the existing TTL Agent, IBKR Bridge, Provider Connections service, or
any evidence-acquisition engine.

## Included in this stage

- Windows and macOS per-user application-data paths.
- A fail-closed credential-store abstraction backed only by Windows Credential
  Manager or macOS Keychain.
- A versioned provider-pack manifest model. Provider identity and engine
  ownership must be confirmed by a caller-supplied canonical TTL identity
  resolver; this package is not a second provider registry.
- A bounded, versioned JSON-lines worker IPC message contract with request
  correlation and an explicit read-only operation allowlist.
- Unit tests for platform selection, unsupported-platform failure, manifest
  validation, canonical ownership checks, message framing and size limits.

## Deliberately not included

This stage does not implement or enable cloud/WebSocket transport, device
pairing, provider-enrollment polling, provider command claiming or execution,
dynamic code loading, package installation/update, signature verification,
worker process supervision, provider adapters, production secrets, database
migrations, provider activation, installers, code signing, notarization or
customer release.

A manifest signature is represented and structurally validated, but signature
verification and trusted-key rotation are not implemented in this stage.
Consequently, a parsed manifest is descriptive metadata only and is not
authorization to install or execute a plugin.

## Platform boundary

The initial desktop runtime targets Windows x64 and macOS (Intel and Apple
Silicon). Linux is an architectural target for a later institutional service
profile; this package currently fails closed on Linux rather than selecting an
unknown credential backend.

## Credential handling

OSCredentialStore explicitly selects the supported operating-system backend.
It refuses unknown platforms, unavailable backends and plaintext/fallback
keyrings. The API stores and retrieves opaque values by reference; callers must
not place credentials in worker messages, logs, manifests or ordinary state
files.

The existing Windows Agent continues to use its established DPAPI identity
stores, and the existing IBKR Bridge continues to use its established OS
credential-store helper. This stage does not migrate either application's
persisted secrets or identity records.

## Worker IPC contract

Messages are newline-delimited JSON, limited to 256 KiB per frame. Requests
carry an opaque connection reference, optional account reference and
credential-reference names—not credential values. Operations are limited to
discovery, health, connect, verify, acquire and disconnect. Order entry,
transfers, withdrawals, shell execution and arbitrary command strings are not
part of the protocol.

The framing helpers validate messages only. They do not open listeners or
spawn workers; the future worker host must use private local IPC and enforce
OS-level peer/process restrictions.

## Development

    cd desktop/ttl-local-provider-connector
    python -m pip install -e ".[dev]"
    python -m pytest
