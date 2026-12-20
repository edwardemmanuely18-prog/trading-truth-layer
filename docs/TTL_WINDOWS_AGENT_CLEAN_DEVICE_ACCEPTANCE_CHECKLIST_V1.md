# TTL Windows Agent — Clean-device MSIX Acceptance Checklist v1

## Purpose and release boundary

This checklist validates the customer installation and runtime experience for the TTL Windows Agent on a clean Windows 10/11 x64 device. It follows the hosted-runner lifecycle acceptance, which passed package installation, upgrade, uninstall, reinstall and DPAPI identity continuity.

**Do not install or distribute TTLWindowsAgent-MSIX-53 or any other internal-validation-unsigned artifact.** It has an internal-only package identity and is not an end-user installer.

The manual customer test must use the Microsoft Store-published, Microsoft-signed package. The initial Store publication is to a **Private audience** containing only approved tester Microsoft accounts. Do not choose Public audience for the first submission.

## Test record

| Field | Value |
|---|---|
| Tester | |
| Test date (UTC) | |
| Windows edition | |
| Windows version / build | |
| Device architecture | x64 |
| Microsoft Store tester account (masked) | |
| Store app version | |
| Package identity / family name | |
| Store submission / flight | |
| MT5 terminal version | |
| Result | Not started |

## A. Before installation

- [ ] Partner Center developer account is verified and app display name reserved.
- [ ] Package identity, publisher and display name exactly match Partner Center.
- [ ] First submission audience is Private, with the intended known user group only.
- [ ] Tester personal Microsoft account is included in that group.
- [ ] Tester is signed into Microsoft Store using that same personal Microsoft account (a work/school Microsoft Entra account is not a substitute).
- [ ] Windows device is clean or has a documented prior TTL Agent state that is intentionally being tested.
- [ ] No unsigned internal package or legacy unsigned EXE is being used for this acceptance.

**Stop condition:** do not proceed with a manually signed developer package, self-signed test package, sideloading instructions, or Windows security exclusions.

## B. Store acquisition and installation

- [ ] Open the private Store listing link supplied by Partner Center.
- [ ] Confirm the listing is visible to the approved tester account.
- [ ] Confirm a non-member account cannot view/acquire the private listing (when a second account is available).
- [ ] Install through Microsoft Store.
- [ ] Confirm Windows reports the expected verified publisher.
- [ ] Confirm the application appears in Installed apps.
- [ ] Launch TTL Windows Agent from the Store-installed application.
- [ ] Confirm the activation/disclosure window opens and the Agent does not fail silently.
- [ ] Confirm the package is installed as x64 and the expected product version is shown.

Record any installer, Store, publisher, SmartScreen, App Control or activation messages verbatim. Do not dismiss a security warning as an acceptable installation workaround.

## C. First-run disclosure and pairing

- [ ] Security and Data Access disclosure appears before any activation request is submitted.
- [ ] Disclosure names the provider inventory fields and separate MT5 account metadata fields accurately.
- [ ] Pairing consent is clearly separate from MT5 local read-only session discovery consent.
- [ ] Cancel without consenting; verify no activation request is created and runtime does not start.
- [ ] Relaunch and explicitly consent to pairing.
- [ ] Complete the one-time pairing code flow from the signed-in TTL workspace.
- [ ] Confirm activation succeeds and the dashboard/tray appears.
- [ ] Confirm the Agent reports a healthy connection to the correct TTL workspace.
- [ ] Confirm no broker password or raw account number is displayed in the disclosure or transmitted inventory.

## D. Device identity and local security

- [ ] Confirm identity storage is under %LOCALAPPDATA%\Trading Truth Layer\Windows Agent.
- [ ] Confirm device-identity.dpapi.json is an encrypted DPAPI envelope, not plaintext identity material.
- [ ] Restart the Agent and confirm it reuses the same Agent identity without asking the user to pair again.
- [ ] Sign out and back into Windows; confirm the same user's Agent identity still works.
- [ ] Confirm the Agent runs as the signed-in user and does not request administrator elevation.
- [ ] Confirm no Windows service, driver or scheduled task is installed unexpectedly.
- [ ] Confirm logs contain no access tokens, private keys, broker passwords or raw account numbers.

## E. Windows Startup Apps

- [ ] Immediately after installation, verify TTL startup is disabled by default.
- [ ] Locate TTL Windows Agent in Windows Startup Apps / Task Manager.
- [ ] Enable the startup task explicitly as the user.
- [ ] Sign out and sign back in.
- [ ] Confirm a paired Agent starts in background/tray mode and does not display the interactive first-run activation window.
- [ ] Confirm only one Agent runtime is active.
- [ ] Disable TTL Windows Agent in Startup Apps.
- [ ] Sign out and sign back in again.
- [ ] Confirm the Agent does not auto-start.
- [ ] Launch it manually and confirm it still works.

Record the exact Windows build and the displayed startup entry name/status. The packaged uap5:StartupTask is disabled by default; this test must confirm the actual OS behaviour, not merely inspect the manifest.

## F. SmartScreen and Smart App Control

- [ ] Install from the published Private-audience Store listing, not from a downloaded unsigned MSIX.
- [ ] Record whether Windows SmartScreen displays any warning.
- [ ] Record the Smart App Control state on the device.
- [ ] Record any Microsoft Defender, enterprise application-control or antivirus alert.
- [ ] Confirm installation and launch without disabling SmartScreen, Smart App Control, Defender or other Windows protections.
- [ ] If a warning or block appears, stop and capture its exact text and relevant Windows Security / event details for investigation.

A Store-signed package is expected to avoid the ordinary unsigned-download reputation warning, but this does not guarantee that every device policy or security product will never alert.

## G. MT5 read-only acquisition and revocation

Use a non-production/demo MT5 account for the acceptance test.

- [ ] Start the intended MT5 terminal and sign in manually.
- [ ] Verify the Agent discovers the terminal but does not attach for account discovery until the separate MT5 permission is enabled.
- [ ] Enable MT5 local read-only session discovery explicitly.
- [ ] Verify the customer can distinguish the intended terminal and account before authorization.
- [ ] Verify masked account identity, broker/server, environment, currency and connection status match the selected terminal.
- [ ] Verify discovery does not request or store the broker password.
- [ ] Verify no order placement, modification or account switching is performed.
- [ ] Revoke MT5 permission while the terminal is running.
- [ ] Verify the local MT5 account preview is cleared.
- [ ] Verify a scan already in progress cannot restore old account data after revocation.
- [ ] Verify the next outbound inventory update does not send a stale account preview.
- [ ] Re-enable permission and verify a fresh scan is required before account metadata appears again.
- [ ] Confirm the Agent and TTL workspace reflect the correct consent state and audit events.

## H. Store update / upgrade

After the first private Store submission has been published, publish a higher-version package to the same private audience or a controlled package flight.

- [ ] Confirm Store delivers the higher version to the approved tester.
- [ ] Confirm the update completes without requiring uninstall first.
- [ ] Confirm Agent ID remains unchanged.
- [ ] Confirm DPAPI identity decrypts and outbound connection succeeds after update.
- [ ] Confirm local Agent state, logs and MT5 consent state are preserved.
- [ ] Confirm startup setting is still understandable and controllable after update.
- [ ] Confirm the Agent UI reports the updated version.
- [ ] Confirm no second/stale Agent installation is left behind.

## I. Uninstall / reinstall

- [ ] Uninstall TTL Windows Agent through Windows Installed apps / Store.
- [ ] Confirm the package and package startup entry are removed.
- [ ] Confirm the identity and local state are retained or removed according to the explicitly approved product data-retention policy; record actual behaviour.
- [ ] Reinstall from the private Store listing.
- [ ] Confirm the expected identity/re-pairing behaviour follows that policy.
- [ ] Confirm no stale legacy Inno Setup HKCU Run entry causes a duplicate Agent launch.
- [ ] Confirm final uninstall leaves no running Agent process or package startup entry.

The current implementation deliberately keeps operational state under the stable Local AppData path, and the hosted CI test observed that this data survives package uninstall/reinstall. The product owner must approve that retained-data behaviour before public release and ensure the UI/privacy documentation explains it.

## J. Evidence to capture

Attach or record:

1. Store listing publisher/name and installed app version (do not expose personal email address).
2. Windows build and Startup Apps enabled/disabled states.
3. First-run disclosure and successful pairing screens (mask all codes and identifiers).
4. Agent health/status and workspace connection state.
5. MT5 terminal/account preview before and after revocation (mask account identifiers).
6. Relevant redacted Agent log extracts and Windows Security alert text if any.
7. Upgrade version before/after and identity continuity evidence (never include token/private key).
8. Uninstall/reinstall outcome and package/startup-task cleanup.

## Release decision

- [ ] All mandatory sections B–I passed on at least one clean Windows 10 x64 device.
- [ ] All mandatory sections B–I passed on at least one clean Windows 11 x64 device.
- [ ] No unresolved publisher, trust, SmartScreen, App Control or installer warning.
- [ ] No MT5 consent, stale-data, cross-workspace or read-only boundary defect.
- [ ] Privacy disclosure and retained-data/uninstall behaviour approved.
- [ ] Evidence reviewed and the draft PR can be moved to review.
- [ ] Partner Center certification and private Store publication approved.

**Do not merge PR #39 to main or perform production deployment until these conditions are passed and approved.** After acceptance, use one consolidated change set: merge the reviewed PR into main, validate the combined main branch, then deploy the applicable frontend/backend production upgrades once and validate from the live TTL domain. Do not deploy individual feature-branch changes or publish the unsigned internal package.
