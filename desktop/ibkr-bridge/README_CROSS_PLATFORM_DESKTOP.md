# TTL IBKR Bridge — cross-platform desktop foundation

This branch introduces a desktop shell around the existing local collector, preserving the collector's HTTPS pairing protocol and canonical Gateway adapter.

## Current implementation scope
- Windows, macOS and Linux per-user path helpers (Linux is useful for tests only).
- Native Tk desktop window for profile import, collector start/stop, official IBKR SDK discovery and activity logs.
- Pairing credentials are stored only in Windows Credential Manager or macOS Keychain through keyring. Unsupported/plaintext backends fail closed.
- The canonical IBKR adapter is loaded only when a connection command requires it, allowing the application to open and diagnose missing prerequisites.
- PyInstaller build-validation workflow for Windows x64, macOS Intel and macOS Apple Silicon.

## IBKR SDK limitation

The official IBKR TWS API Python SDK is deliberately not bundled yet. TTL must receive written clarification from IBKR about redistribution and commercial use before packaging the official SDK. This build detects a locally installed official SDK or lets the operator locate its source/pythonclient folder. The Python runtime and TTL code are packaged; the official IBKR SDK remains an explicit release gate.

## Signing and distribution

This CI workflow produces unsigned internal artifacts only. It does not bypass SmartScreen or Gatekeeper, alter operating-system policy, create publisher signatures, notarize applications, submit to Microsoft Store, publish a release, or deploy TTL.

Customer distribution requires Windows Store/MSIX publisher acceptance and Apple Developer ID signing, hardened runtime, notarization and stapling. Windows SmartScreen and macOS Gatekeeper trust must be validated on clean machines before release.

## Run tests locally

From this directory run: python -m unittest discover -s tests -v

Install requirements.txt and build-requirements.txt before running the workflow's PyInstaller command.
