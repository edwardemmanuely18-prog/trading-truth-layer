# MT5 Windows Agent — live acceptance checklist v1

This checklist is for the controlled live test after an approved signed installer and an authorized acceptance environment/path are available. It does not authorize an entitlement bypass.

## A. Build and release identity
- [ ] Installer source commit equals the reviewed PR #35 commit.
- [ ] Installer was built from a tagged release using the approved signing certificate.
- [ ] Agent executable and installer both pass Authenticode verification.
- [ ] SHA-256 values are recorded for the executable and setup installer.
- [ ] Installer build type is a customer release, not `unsigned-internal-test`.
- [ ] Windows install completes without disabling Defender or bypassing SmartScreen.

## B. Local Agent and consent
- [ ] Agent opens and its dashboard is reachable.
- [ ] Explicit local MT5 read-only discovery consent is recorded.
- [ ] Inventory discovery identifies the actual running MT5 terminal.
- [ ] Selected terminal executable and process identity match.
- [ ] The selected account belongs to the selected installation.
- [ ] Selected environment matches the Provider Connection environment.
- [ ] No Agent-side broker login is performed.

## C. Verify command
- [ ] `Verify MT5 Agent Session` completes successfully.
- [ ] Agent installation, local consent, connected session, account identity and environment checks pass.
- [ ] Result contains only the masked account label and opaque account reference.
- [ ] Raw login, account number, password and local path are absent.

## D. Controlled acquisition
- [ ] Exact adapter identity is `desktop_trading / mt5 / mt5_windows_agent_native`.
- [ ] The acquisition command is authorized by the existing entitlement gate; no bypass is used.
- [ ] Requested evidence categories match the saved Provider Connection configuration.
- [ ] Result operation, account reference, installation, environment and category scope match the claimed command.
- [ ] Evidence payload SHA-256 matches the Agent result digest.
- [ ] Account evidence carries the HMAC pseudonym and masked display label.
- [ ] No USER, ACTIVITY, unselected evidence family, secret or local executable path is present.

## E. Evidence Registry and lineage
- [ ] Registry receipts are returned only after the persistence transaction commits.
- [ ] Every record has the correct workspace.
- [ ] Every record carries the expected Provider Source Context ID.
- [ ] Source engine is `DESKTOP_TRADING_ENGINE`.
- [ ] Canonical evidence types and counts correspond to the selected scope.
- [ ] No source account login or owner name is persisted.
- [ ] Retry is idempotent: repeated identical evidence is deduplicated safely.
- [ ] A workspace mismatch and selected-scope mismatch are rejected.

## F. Production certification decision
- [ ] Implementation crosswalk and source manifest reviewed.
- [ ] Live Windows acceptance evidence signed off.
- [ ] Shared Desktop Trading engine validation separately approved.
- [ ] MT5 adapter row separately approved with `implementation_status=validated`, verification timestamp, source reference and source SHA-256.
- [ ] Exact engine-level and adapter-level entitlement resource mappings separately approved.
- [ ] Workspace plan/grant is confirmed through the ordinary entitlement evaluator.
- [ ] Controlled production change applied with preflight and postcheck evidence.
- [ ] One consolidated production deployment approved and performed.
- [ ] Final live-domain acceptance repeated after the consolidated release.

**Do not check the final certification boxes based solely on simulator output, CI results, a successful Verify command, or the unsigned pull-request installer artifact.**
