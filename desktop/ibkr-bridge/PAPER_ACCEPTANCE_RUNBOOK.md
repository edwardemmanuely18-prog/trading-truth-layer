# TTL IBKR Bridge — Paper-account acceptance runbook

## Purpose

This is the controlled end-to-end acceptance procedure for the paired local IBKR Bridge. It validates the existing customer-local TWS / IB Gateway connection, TTL pairing, account discovery, and read-only evidence synchronization. It does not authorize live trading or public distribution.

## Release and test prerequisites

- Use an IBKR **Paper** account only. The TTL Provider Connection must be configured as Demo/Paper.
- Use the signed internal QA package for the target operating system. The cross-platform GitHub Actions artifacts are unsigned build-validation artifacts; they are not customer installers. Do not bypass SmartScreen, Gatekeeper, or publisher-trust controls to run them.
- Use the official IBKR TWS API Python client from an approved local installation path. The SDK is intentionally not bundled until IBKR's written redistribution/commercial-use terms are resolved.
- The customer's TWS or IB Gateway must already be running and authenticated by the customer. TTL Bridge must never collect IBKR usernames, passwords, or MFA codes.
- The bridge profile must be provisioned by TTL for the matching workspace and IBKR Provider Connection. Do not hand-edit pairing credentials or paste them into tickets, logs, or chat.

## Pre-flight

1. Confirm the selected Provider Connection is labelled **Paper** or **Demo**. Stop if it is Live/Production.
2. Start the customer's already-authenticated IB Gateway or TWS Paper session.
3. In the IBKR application, enable its local socket API and allow the local client connection. Confirm the API port against the TTL connection profile; do not assume a default port.
4. Confirm the Gateway/TWS API listens on loopback on the same computer. The bridge connects to `127.0.0.1`; remote Gateway hosts are outside this implementation.
5. Install or locate the official IBKR TWS API Python source using IBKR's own distribution. In TTL IBKR Bridge, use automatic discovery or Browse to select the official `source/pythonclient` folder. Do not copy SDK files from unofficial sources.

## Pairing and local connection

1. Launch TTL IBKR Bridge.
2. Import the TTL connection profile supplied for the Paper Provider Connection.
3. Confirm the UI reports that the profile was securely imported. The pairing credential must be stored in Windows Credential Manager or macOS Keychain. No plaintext fallback is acceptable.
4. Confirm the official IBKR Python API is detected.
5. Select **Start bridge**.
6. Confirm the application reports that the bridge is running and its activity log shows outbound TTL pairing/heartbeat activity. No public inbound listener should be opened.
7. In TTL, open the matching Provider Connection and perform **Verify**. The first verification must establish the local Gateway API handshake and managed-account discovery. A heartbeat/pairing state alone is not proof of broker verification.

## Account-discovery acceptance

Pass only when all of the following hold:

- TTL reports the Provider Connection as verified after the local Gateway API handshake.
- The discovered managed-account count is non-zero.
- The account list belongs to the customer's Paper session and matches the accounts the customer expects.
- The raw account identifiers remain within the authorized TTL workspace. Do not export them into screenshots, logs, or acceptance notes.
- A disconnected Gateway, wrong port, wrong environment, API callback timeout, or empty managed-account list produces a failed/unverified result rather than a false positive.

Record only the environment, operating system, application version, Gateway/TWS version, configured API port, client ID, and discovered account count. Do not record pairing tokens, broker credentials, MFA data, or full account IDs.

## Read-only Synchronize acceptance

After Verify has passed:

1. Run **Synchronize** as a separate action.
2. Confirm TTL receives the provider-native evidence snapshot through the canonical IBKR Gateway adapter.
3. Confirm expected read-only evidence categories available in the Paper session are represented, such as accounts, balances, positions, orders, executions, and related provider status messages. Absence of optional market-data subscriptions must be reported as a limitation/warning, not fabricated data.
4. Confirm each captured item retains its provider identifiers, observation timestamps, environment, and source provenance as applicable.
5. Confirm Verify and Synchronize remain distinct operations. A successful Verify must not be reported as a completed Synchronize.

## Negative and recovery checks

Run these checks only in Paper:

- Stop TWS/IB Gateway and confirm Verify fails or reports disconnected.
- Restore TWS/IB Gateway and confirm the bridge can reconnect.
- Configure a deliberately incorrect API port in a disposable test profile and confirm the socket connection fails cleanly.
- Confirm TTL rejects a heartbeat with an environment, port, or client-ID mismatch.
- Confirm an empty or timed-out managed-account callback leaves the connection unverified.
- Confirm a second active bridge session is not allowed to take over the first active session.
- After the first session expires, confirm a replacement session can recover pending work without silently dropping it.
- Stop the bridge from the desktop UI and confirm the adapter and HTTPS client close before the window exits.

Do not attempt order placement, order modification, or order cancellation. These are unsupported operations and must remain rejected by the local collector.

## Pass criteria

Paper acceptance is complete only when:

- The installed application launches under the operating system's normal trust policy.
- The native credential-store write/read/delete smoke test passes.
- TTL pairing succeeds for the intended workspace and Provider Connection.
- Verify discovers the expected Paper managed accounts and marks the connection verified.
- A separate Synchronize completes with a valid read-only evidence snapshot.
- Disconnect/reconnect and negative tests fail safely and recover as expected.
- No broker login credentials, MFA values, or pairing secrets are collected by TTL.
- No order mutation occurs.

## Evidence and sign-off record

Use a sanitized record containing:

| Field | Value |
|---|---|
| QA date/time (UTC) | |
| Application version / commit | |
| Operating system and version | |
| Distribution type and signing status | |
| TWS or IB Gateway version | |
| Environment | Paper |
| API port / client ID | |
| Managed-account count | |
| Verify result | |
| Synchronize result | |
| Evidence categories observed | |
| Disconnect/reconnect result | |
| Negative tests | |
| Tester / reviewer | |

Do not attach full account IDs, raw profile JSON, bearer tokens, API credentials, or MFA material.

## Current release boundary

This runbook does not make the present unsigned CI artifacts customer-ready. Windows trusted distribution and macOS Developer ID signing, hardened runtime, notarization, and stapling remain release gates. Written IBKR SDK redistribution clarification remains a separate commercial packaging gate. No production deployment or Live-account acceptance is part of this procedure.
