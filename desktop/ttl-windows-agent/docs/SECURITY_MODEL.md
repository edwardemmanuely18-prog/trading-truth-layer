# TTL Windows Agent — Current Security Model

## Release distribution and publisher trust

The customer release must be distributed through the official Microsoft Store listing as an MSIX package. Microsoft signs Store-certified packages. Internal-validation and unsigned artifacts are engineering-only and must never be distributed to customers or sideloaded.

The customer must not be instructed to disable SmartScreen, disable Smart App Control, lower Windows security settings, install a self-signed root certificate, or select "Run anyway". The Store listing publisher identity must be checked against the legal/publisher identity recorded in Partner Center before release.

## First-run activation and informed consent

The interactive first-run window displays the security and data-access disclosure before making a network request. The activation POST is not created until the customer selects the disclosure checkbox and chooses "Continue to secure pairing".

The disclosure distinguishes device pairing from MT5 account permission:

- Device pairing authorizes the device to connect to the selected TTL workspace.
- MT5 local session discovery remains disabled by default and requires a separate explicit permission inside the Agent.
- Enabling device pairing does not itself enable MT5 discovery or initiate MT5 evidence acquisition.
- Cancelling the disclosure sends no activation request.
- The activation code is single-use and time-limited by the TTL authorization service. Its expiry is rendered from the server response.
- The workstation label defaults to the generic value "TTL Windows Agent — Workstation"; the Windows computer name is not included by default.

The activation request contains hashes of the device and user codes, an access-token prefix and hash, the device public key, a generic device label, Agent version and platform. It does not send the private key or raw access token in the activation request. The device private key and access token are persisted only after TTL approves the device, protected using Windows DPAPI for the current Windows user.

## Local discovery scope

The Agent runs in the signed-in user's session, at medium integrity. It does not install a Windows service or driver and does not request administrator elevation.

Before MT5-specific consent is enabled, the Agent may:
- Read standard Windows uninstall-registry display metadata for supported desktop applications.
- Read process identity, process name and executable path to identify running supported provider terminals.
- Match local metadata to the supported desktop provider catalogue.
- Persist provider counts, readiness states, timestamps and bounded error codes.

The Agent does not read process command lines or environment blocks, process memory, browser profiles, cookies, password stores, or arbitrary user documents. Default cloud inventory is a privacy-minimized projection, not a raw process or registry dump.

## MT5-specific permission and acquisition

MT5 local read-only session discovery is disabled by default. The customer must separately enable it in the Agent dashboard. Revoking this permission applies immediately and clears the Agent's local masked MT5 account previews.

Consent changes are persisted with a monotonically increasing local consent epoch. Discovery scans capture the epoch before collection; the inventory projection is committed under the same state-store lock only if the epoch is unchanged and consent remains enabled. A scan that overlaps revocation or revocation followed by re-consent has its MT5 account preview discarded and requires a fresh scan. The MT5 provider also invalidates results from native probes that were already in progress when consent changed.

Before acquisition, the Agent revalidates:
- The exact selected MT5 installation identity.
- The currently running process and executable path.
- The account-to-installation association.
- The selected opaque account reference.
- The active terminal session and selected demo/live environment.
- The requested evidence-category allowlist and bounded history period.

The native adapter attaches to the already-running selected terminal. It does not call login(), does not submit broker credentials, does not switch accounts, and does not place, modify or close orders. The Agent returns only the selected scope to TTL. Raw MT5 account numbers are used locally for verification and are replaced with an HMAC-derived opaque reference and an already-masked account label in the evidence payload.

## Cloud connection and command surface

The Agent initiates outbound HTTPS and WSS connections. HTTP clients validate TLS certificates, do not follow redirects, and use bounded timeouts. The Agent uses a locally generated Ed25519 key to sign a fresh server challenge during connection establishment.

The transport sends bounded Agent health data and the privacy-minimized local provider inventory projection to the paired TTL workspace. Provider operations are not arbitrary shell commands. The current native command allowlist is limited to mt5.verify and mt5.acquire; unsupported command types fail closed. Evidence requests are checked against the locally consented MT5 scope and the selected installation/account.

The Agent does not expose an inbound listener. It does not execute commands, scripts, installers, updates or arbitrary files supplied by TTL Cloud.

## Local identity and data storage

- Runtime is per Windows user, not a SYSTEM service.
- Agent state, logs and device identity are stored beneath %LOCALAPPDATA%\Trading Truth Layer\Windows Agent.
- Device identity is stored as a DPAPI-protected current-user envelope.
- Device key generation occurs locally. The private key is never sent to TTL.
- State updates use atomic file replacement.
- The Agent uses a single-instance lock per Windows user.
- Local logs use rotating files and avoid writing raw account data or credential values.
- Support bundles use an explicit health/state allowlist and include local logs; customers should review the bundle before sharing it.

## Update verification contract

The current update verifier uses Ed25519 signatures and fails closed when no pinned public-key map is provided. Verification covers the manifest signature, schema, semantic version, release channel, timestamp validity, artifact SHA-256 syntax and the HTTPS hostname allowlist.

The verifier does not download, execute or install artifacts. No production Agent update channel is enabled until the public trust anchor, artifact origin, code-signing certificate and release pipeline are provisioned. Store distribution is the intended first customer update channel; Store-managed updates must not be conflated with the dormant custom update verifier.

## Startup and lifecycle

The MSIX manifest registers a Windows startup task that is disabled by default. Windows controls whether the customer enables it. When enabled, the startup launcher invokes the Agent using run --tray --background. A background sign-in launch on an unpaired device exits without opening first-run activation.

The Agent's visible dashboard provides local MT5 permission control, discovery, connection state, logs and an explicit Exit Agent action. Exiting stops local discovery and the outbound cloud connection. MT5 permission revocation stops local MT5 session discovery and clears local account previews.

The current Store package lifecycle still requires live acceptance for install, upgrade, uninstall, reinstall, identity continuity and startup behaviour. Do not assume package build/unpack success proves those operations.

## Security limitations and release gates

- Store certification and Microsoft signing do not replace TTL's own security review.
- SmartScreen suppression is not a release objective; the goal is trusted official Store distribution.
- Corporate endpoint controls and antivirus products may still apply their own policies.
- The production Store listing must use the exact Partner Center package identity and publisher.
- The MSIX package must pass clean-device installation and live MT5 read-only acquisition acceptance with SmartScreen and Smart App Control left enabled.
- No customer release may use the unsigned internal-validation artifact.
- No production MT5 certification gate may be opened based solely on packaging or unit-test results.
