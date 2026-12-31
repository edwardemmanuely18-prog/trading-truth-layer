TTL IBKR Bridge — cross-platform desktop foundation

This directory contains the shared Python collector plus a native Tk desktop shell. The same source is packaged independently on Windows x64, macOS Intel and macOS Apple Silicon.

Implemented in this phase:
- Platform-specific per-user application-data paths.
- Connection profile import with pairing credentials stored in Windows Credential Manager or macOS Keychain through keyring.
- A desktop window for importing a profile, starting/stopping the collector, choosing the official IBKR Python SDK source folder, and viewing bridge activity.
- Lazy loading of the canonical IBKR Gateway adapter so the desktop shell can launch before the IBKR SDK is available.
- PyInstaller cross-platform build validation. CI artifacts are unsigned and internal-only.

SDK distribution boundary: the official IBKR TWS API Python source is not bundled by this build. The bridge detects a customer-installed SDK or accepts its source/pythonclient folder through Advanced Browse. This remains a licensing gate. The packaged application supplies Python, but the official IBKR SDK still needs an approved distribution method. Do not substitute an unofficial PyPI package.

Signing and release boundary: GitHub Actions builds are intentionally unsigned. They do not suppress SmartScreen, alter execution policy, bypass Gatekeeper, sign or notarize packages, submit to the Microsoft Store, publish a GitHub release, or deploy TTL. Customer distribution remains gated on Windows Store/MSIX acceptance, Apple Developer ID signing and notarization, and real Paper-account acceptance on both operating systems.
