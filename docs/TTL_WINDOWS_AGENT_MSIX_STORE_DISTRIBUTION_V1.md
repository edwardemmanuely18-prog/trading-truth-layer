# TTL Windows Agent — Microsoft Store MSIX Distribution v1

## Decision

Use a packaged Win32 desktop application (MSIX) and publish it through the Microsoft Store. The Store becomes the customer installation, signing, hosting and update channel. The existing Inno Setup EXE workflow remains an engineering-only/legacy path until a separately funded Authenticode signing route is approved.

Microsoft signs MSIX packages after Store certification. A Store submission therefore does not require TTL to hold a CA-trusted Authenticode certificate, PFX file, USB token or HSM. An unsigned MSIX built for Store submission must not be distributed directly or sideloaded; it becomes a customer install only after the Store has certified and published it.

## Current implementation boundary

The MSIX workflow:

- Builds the existing Agent entry point as a windowed x64 executable.
- Builds a small startup-task launcher that invokes the main Agent using `run --tray --background`.
- Packages the existing Agent binaries and the current TTL Desktop icon assets in an MSIX.
- Validates the package by building and unpacking it with the Windows SDK `MakeAppx.exe`.
- Produces an unsigned Store-submission package when explicitly requested.
- Labels pull-request packages as internal validation only.

The packaging layer reuses the existing Python Agent, MT5 native adapter, consent controls, DPAPI identity store, outbound transport and backend contracts. The current first-run improvement adds an informed disclosure before device activation and keeps MT5 access as a separate permission.

## First-run customer experience

The first-run activation window must display the security/data-access disclosure before any activation request is submitted. The customer must affirmatively check the disclosure and select Continue to secure pairing. Cancelling at that screen sends no activation request.

The disclosure covers local discovery scope, the limited health/inventory data sent to the approved workspace, the independent MT5 permission, broker-credential handling, read-only trading scope, TLS and DPAPI-protected device identity. Pairing consent does not grant MT5 account access.

The activation flow:
1. Generate device key material and short-lived one-time authorization codes locally after explicit customer consent.
2. Send only the code hashes, device public key, access-token prefix/hash, generic workstation label, Agent version and platform to the TTL authorization service.
3. Display the user code only after TTL acknowledges the authorization request and supplies an expiry.
4. Poll the authorization endpoint using the private device code while the customer approves the workstation in the signed-in TTL workspace.
5. Store the issued device token and private key only after server approval, using Windows DPAPI for the current Windows user.

The default Agent label is generic and does not disclose the Windows computer name.

## Package identity

A real Store package must match the identity values shown on the Partner Center Product identity page. The workflow requires these repository variables for a manual store_submission build:

- TTL_MSIX_PACKAGE_NAME
- TTL_MSIX_PUBLISHER
- TTL_MSIX_PUBLISHER_DISPLAY_NAME
- TTL_MSIX_DISPLAY_NAME

Do not guess these values or copy an identity from another application. The internal PR build uses a separate test identity and is not eligible for Store submission. The Store display name reserved in Partner Center must match the manifest display name.

The Agent version in pyproject.toml must be a stable major.minor.patch value. It is converted to the required four-part MSIX version major.minor.patch.0. Increment the version before each Store submission/update.

## Startup and first-run behaviour

- The Store launch opens the existing windowed Agent executable. Its current frozen-entry behaviour starts the interactive tray/dashboard path and first-run activation when no paired identity exists.
- The package declares a Windows startup task with Enabled="false". Startup is therefore not enabled silently or by default.
- After the customer has launched the Agent once, Windows exposes the task in Startup Apps/Task Manager. The customer can explicitly enable or disable it there.
- If enabled, Windows launches the packaged startup wrapper. The wrapper starts the main Agent with run --tray --background; an unpaired device exits quietly and does not show the activation prompt at sign-in.
- The legacy EXE installer continues to use its existing opt-in HKCU Run entry. The MSIX package uses the Windows package startup-task mechanism instead.

The existing product does not yet provide an in-dashboard switch for the MSIX startup task. Do not describe that as an in-app setting until a dedicated WinRT StartupTask control is implemented and accepted.

## Full-trust capability rationale

The manifest declares the restricted runFullTrust capability because this is a packaged Win32 desktop Agent, not an AppContainer/UWP application. The Agent needs standard user-session interoperability to discover locally installed/running desktop trading terminals, attach read-only to an already-running MT5 terminal after explicit consent, render its local dashboard/tray, and establish outbound HTTPS/WSS connectivity. It does not elevate, install a service, read broker passwords, submit orders, or execute arbitrary remote commands.

Do not add broadFileSystemAccess, administrator privileges, or additional capabilities without a documented requirement and separate review.

## Automated MSIX lifecycle acceptance

The internal-validation CI workflow runs an isolated Windows lifecycle acceptance after producing the unsigned MSIX. The test creates a short-lived self-signed test certificate on the ephemeral runner, signs a temporary copy only, and installs that copy for the CI user. The uploaded MSIX remains the original unsigned artifact and the certificate is removed during cleanup.

The automated sequence verifies:

1. Clean per-user installation and package registration.
2. Installed package identity, publisher, family name, x64 executable and startup launcher.
3. Installed manifest startup task is present and disabled by default.
4. The packaged Agent executable starts and returns its version.
5. The packaged startup launcher binary takes the quiet background-exit path for an unpaired user when exercised from a disposable user-writable directory (the installed payload itself remains package-protected; Windows launches the registered startup task through package activation).
6. A synthetic identity encrypted with the current user's DPAPI survives an in-place package upgrade.
7. The package can be uninstalled while the user's per-user identity and consent state remain intact.
8. Reinstall preserves the same DPAPI identity, state and package family identity.
9. MSIX install/uninstall does not create or remove the legacy Inno Setup HKCU Run entry.

The lifecycle probe redirects LOCALAPPDATA to an isolated temporary directory under the ephemeral GitHub runner. It uses a synthetic invalid-for-TTL token, never accesses production credentials, never contacts TTL, and removes the fixture data and temporary certificate in its cleanup path. The temporary test certificate is not an Authenticode customer signing solution and is never included in the uploaded artifact.

This automated workflow validates per-user package install, upgrade, uninstall and reinstall behaviour on the GitHub-hosted Windows runner. It does not replace a separate clean-device test of first-run interaction, actual Windows Startup Apps toggling and sign-in, Smart App Control/SmartScreen, live MT5 read-only discovery, Store signing, or Microsoft Store certification.

## Data and upgrade acceptance

The Agent currently stores its operational state and DPAPI-protected device identity beneath the user's Local AppData path:

%LOCALAPPDATA%\Trading Truth Layer\Windows Agent

Keep this path unchanged during the initial MSIX packaging pass to avoid an unnecessary identity migration. Before production publication, validate on a clean Windows 10/11 x64 machine that:

1. A pre-existing per-user Agent identity can still be read after installing the Store package.
2. A new user can complete activation and pairing, then restart the machine and reuse the same identity.
3. MT5 terminal discovery and read-only acquisition still work from the packaged process after explicit user consent.
4. Upgrade preserves the Agent identity, logs, and local consent state.
5. Uninstall removes the package and startup task without deleting the user's existing Agent data unexpectedly.
6. Reinstall restores the expected identity behaviour and does not leave a stale HKCU Run entry from the legacy EXE installer.
7. Windows Startup Apps can disable the task, and a background sign-in launch never opens the interactive activation flow.

Treat these as live acceptance gates; a successful package build or unpack test is not proof of Store certification or real terminal compatibility.

## Controlled first Store publication and tester acceptance

For the first actual Store submission, use **Private audience**, not Public audience and not merely "available but not discoverable".

Microsoft documents that a Private audience listing is visible and acquirable only by the selected known user group, including when a non-member knows the listing URL. The tester must sign in to Microsoft Store with the personal Microsoft account associated with the group entry. This provides a Store-signed installation route for a controlled group without making the listing public.

Important: Microsoft states that after a product has been submitted with Public audience, a later submission cannot change it to Private audience. Choose the initial audience deliberately before the first submission. The private audience can later be changed to Public audience in a separate submission after acceptance and release approval.

Recommended sequence:

1. Complete Partner Center verification and reserve the exact product identity.
2. Create the first submission with **Private audience** and a known user group containing only approved test accounts.
3. Select markets and availability deliberately; do not enable public discoverability.
4. Submit the base package for certification and publish it only to that private audience.
5. Install from the Store listing on a clean Windows 10/11 x64 device using a tester account in the private group. Do not use the unsigned internal artifact.
6. Complete first-run activation, Windows Startup Apps enable/disable and sign-in, SmartScreen/Smart App Control observation, MT5 discovery, account authorization, revocation, upgrade, uninstall and reinstall.
7. After the base submission is published, use a Package flight for subsequent controlled beta packages. Microsoft requires a published base submission before the Package flights section becomes available.
8. Keep the listing private until all acceptance evidence is reviewed. Move to Public audience only in a separately approved submission after the private test passes.

A Package flight does not replace the first base submission. It distributes different packages to a selected tester group while the regular package remains available to other audiences. The initial private-audience submission is the first controlled Store distribution boundary.

## Store submission procedure

1. Complete the Microsoft Store developer account verification.
2. Reserve the exact product display name and retrieve the package identity values from Partner Center.
3. Add the four identity values above as repository variables.
4. Run TTL Windows Agent MSIX manually with package_target=store_submission.
5. Download the artifact only after the workflow succeeds; check BUILD-TYPE.txt is store-submission-unsigned and verify the adjacent SHA-256 file.
6. Upload the generated .msix in the Partner Center submission package page.
7. Complete the listing, privacy, support, capability justification, age rating, markets, and certification questionnaire.
8. Submit to Microsoft certification. Do not expose a customer download link until the listing is published.
9. Complete the live Windows/MT5 acceptance tests against the Store-installed package before enabling the download/Store link in TTL.

## Account type guidance

Use a Company developer account when the Store publication is related to the Trading Truth Layer business or will be published under the registered business/organization name. Company verification requires official business details and an organization-domain work email; a D-U-N-S number can help. An Individual account is for publishing under the developer's personal name for distribution unrelated to the person's business, trade or profession. Microsoft states that an Individual account cannot later be converted into a Company account, so choose before completing onboarding.

## Release restrictions

- Do not create a Store submission package until Partner Center has supplied the exact product identity.
- The first Partner Center submission must use Private audience; do not use Public audience for the initial controlled test.
- Do not upload the internal test package to Partner Center.
- Do not distribute an unsigned package by direct link or instruct customers to enable sideloading.
- Do not create a version tag or draft customer release for the existing unsigned Inno Setup installer.
- Do not change backend, Neon, Vercel or Render configuration as part of this packaging task.
- Do not enable the MT5 production certification gate merely because MSIX packaging passes.
