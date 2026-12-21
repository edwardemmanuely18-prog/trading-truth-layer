# Domain 01 — Evidence Acquisition: Working Source

**Internal review record — not part of the public guidebook.**  
**Source audit snapshot:** `main` at `5bea1053e99c24d5c742a77bfb0ab9043a4276c6`  
**Post-audit source review:** compared through `main` at `a57acdd7f61f5a08aab7c45ce6a64be6624c61cd`.  
**Prepared:** 21 December 2026  
**Scope:** customer-facing guidance, supported operational workflows and internal review evidence.  
**Publication note:** Only the content between the customer guidebook markers is intended for the public reader. Internal findings and source references below are not published.

> **Internal audit qualification.** The supporting review examined repository source and documentation. It was not a live acceptance test of customer workspaces, provider credentials, external provider sessions, a Windows installation or production tenant data. Any behaviour that requires provider or workspace confirmation must be checked before the guidebook is approved for final publication.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Domain 01 — Evidence Acquisition

Evidence Acquisition helps your organization connect Trading Truth Layer (TTL) to supported trading platforms and to information systems managed by your organization. It provides a controlled way to bring selected source records into TTL, where they can be organized, reviewed and used by other parts of the platform.

This guide explains where to work, how a connection moves from setup to evidence collection, and what the main results mean.

## 1. What Evidence Acquisition does

Use Evidence Acquisition when you need to:

- see which sources are available to your workspace;
- connect a supported trading platform or an organization-managed source;
- check that a connection is working before collecting information;
- choose the information that TTL is allowed to collect;
- start or review a collection; and
- see whether the collected records have been added to the Evidence Registry.

Evidence Acquisition brings information into TTL. It does not, by itself, decide whether a claim is true, approve a claim, or publish an endorsement. Those decisions belong to the relevant review and verification workflows elsewhere in TTL.

## 2. Where to work

The main pages have different purposes:

- **Evidence Acquisition** — gives you an overview of the sources and connections in your workspace, recent collection activity and the records held in the Evidence Registry.
- **Sources** — helps you browse the providers listed for your workspace. Use Provider Connections when you are ready to set up or manage a connection.
- **Provider Connections** — where you add and manage trading-platform connections, complete the required setup, check access and collect information.
- **Institutional Connectivity** — where your organization registers and manages access to its own information systems and decides what information TTL may collect.
- **TTL Windows Agent** — supports selected desktop trading platforms when TTL needs to identify an application on a Windows computer and associate the selected installation and account with a desktop connection.

The options shown depend on your workspace, your permissions and the providers currently supported.

## 3. How information moves into TTL

A typical trading-platform connection follows this sequence:

1. **Choose a source.** Select the provider and the correct account or environment.
2. **Set up access.** Follow the instructions shown for that provider. Some providers use a sign-in or approval step; others may require a supported desktop application or the TTL Windows Agent.
3. **Test the connection, when available.** A test checks whether TTL can reach the provider and use the supplied access. It does not collect records.
4. **Save and verify the connection.** Complete any remaining provider steps, then use Verify when it becomes available.
5. **Start collection.** Use Sync when the connection is ready and the option is available.
6. **Review the result.** Check the collection outcome and confirm whether records were added to the Evidence Registry.

An organization-managed source follows the same broad principle, but an authorized person must first approve which information TTL may access.

Keep these stages separate: a successful test does not mean records have been collected; a verified connection does not mean a collection has completed; and registered evidence does not automatically mean a claim has been verified.

## 4. Connect a trading platform

1. Open **Provider Connections** in the workspace where the connection will be used.
2. Choose the provider group and provider displayed for the platform you want to connect.
3. Select the correct environment, such as Demo or Live, where that choice is offered. Give the connection a clear name.
4. Follow the provider's setup instructions. Enter passwords or other access details only in the official TTL or provider sign-in flow. Do not send them through email, chat or support messages.
5. Complete any additional step shown for that provider. This may include approving a sign-in, selecting an account, opening a supported desktop application or linking the TTL Windows Agent.
6. Run the connection test if it is offered. Save the connection and use **Verify** when the action is available.
7. Once the connection is ready, use **Sync** to collect the selected information. Choose the available collection settings shown for that provider.
8. Return to the connection or Evidence Acquisition overview and review the result.

Provider setup differs. Follow the instructions shown for the provider you selected rather than reusing credentials or steps from another provider. If the expected provider, account or environment is not shown, stop and check the selection before continuing.

## 5. Connect an organization-managed source

Use **Institutional Connectivity** when the information comes from a system managed by your organization rather than a standard trading-platform connection.

1. Open Institutional Connectivity and create or select the profile for the organization or system.
2. Add the approved source by following the instructions shown in TTL.
3. Test access and review the information the source makes available.
4. Select only the information and time period that your organization has approved TTL to access.
5. Complete the required authorization and confirm that the selected scope is correct.
6. Start collection using the action provided for that source.
7. Review the result and check whether the records appear in the Evidence Registry.
8. Withdraw or revoke access when the approval expires or is no longer required.

A connection test or a list of available information does not, on its own, collect records. Collection begins only after the required access has been approved and the collection action has been completed.

## 6. Use TTL Windows Agent

Some desktop trading connections require the TTL Windows Agent on the computer where the trading application is installed. The Agent helps TTL identify supported applications and the installations or accounts that can be selected for a connection.

When the Agent is available for your workspace:

1. Open the Windows Agent page in TTL and use the download offered there.
2. Install and open the Agent on the relevant Windows computer.
3. Follow its activation instructions and enter the temporary activation code in the Windows Agent area of TTL.
4. Review the device information in TTL and approve the device when prompted.
5. Allow the Agent to identify the supported trading applications on that computer.
6. Select the correct application installation and account, then link them to the matching Desktop Provider Connection.
7. Complete the normal connection verification before starting a collection.

The Agent detecting an application or appearing online does not prove that the trading account is signed in or that the provider connection has been verified. If the expected application or account is missing, check that you are using the correct computer, installation and environment. Do not choose a different account just to continue.

The available download and supported applications are shown in your workspace. Use only the Agent provided through TTL.

## 7. Understand connection and collection results

The following terms describe different stages of the process:

| Status or result | What it tells you |
|---|---|
| **Configured** | The connection details have been saved. This does not yet confirm that access works. |
| **Connected** | The provider reports that the connection is connected. This does not mean records have been collected. |
| **Healthy** | The latest connection status reports that the connection is operating normally. It does not guarantee that all expected information is available. |
| **Verified** | The saved connection has passed its verification step. A collection may still need to be started. |
| **Syncing** | TTL is collecting or updating information from the source. |
| **Evidence registered** | Records have been added to the Evidence Registry. This does not mean a related claim has been reviewed or approved. |

When an action fails, read the message shown beside the connection or collection. Check that the source is available, the correct account and environment are selected, and any required sign-in or approval is still valid. Correct the cause before trying again. Do not repeatedly retry an action that may still be running or whose result is unclear.

## 8. Access and safe use

What you can view or change depends on your workspace role and plan. Some team members may be able to view sources and collection results, while adding connections, changing access, verifying connections, starting collections or withdrawing access may require an authorized workspace operator or administrator.

For safe operation:

- Enter passwords, access codes and other secrets only in the official TTL or provider sign-in flow.
- Never include passwords, one-time codes or private access details in screenshots, emails or support messages.
- Check that the source and account are correct before approving access or starting a collection.
- Collect only information your organization is authorized to use.
- Review collection results before relying on the records in a claim, report or business decision.
- Remove access that is no longer needed, and ask a workspace administrator for help when an action is unavailable or its result is unclear.

Evidence Acquisition provides the controlled connection and collection process. The quality and permitted use of the resulting records still depend on the source, the access granted and the review performed by your organization.

<!-- CUSTOMER_GUIDEBOOK_END -->

## 10. Internal reviewer appendix — product findings

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

These observations are retained for product-owner review and do not authorize product changes.

| ID | Severity | Finding observed in the reviewed source | Review consequence |
|---|---|---|---|
| EA-01 | High | The Evidence Acquisition bootstrap registers the Desktop Trading and Financial engines. Gateway connection workflows and engine components exist, but Gateway registration is intentionally deferred in the global Evidence Acquisition bootstrap. | Keep workspace page guidance centred on the provider options actually shown to the customer. Do not imply that every connection workflow is exposed through one shared runtime catalogue. |
| EA-02 | High | The Desktop provider catalogue includes Interactive Brokers, while the Windows Agent provider matrix excludes it as Gateway-owned; the Agent selection UI directs the provider to Gateway setup. | Confirm and maintain one authoritative provider ownership decision across the provider catalogue, Agent selection and connection setup. |
| EA-03 | Medium | Provider-specific native live acceptance remains outstanding for several Windows Agent providers. Agent inventory and binding functionality exists, but discovery alone does not establish a verified provider session. | Keep the customer wording explicit that Agent discovery and provider verification are separate. Recheck provider acceptance before declaring each provider fully available. |
| EA-04 | High | At the audit point, the repository had no published customer release for the Windows Agent. The workspace page exposes a download only after the release, installer and signing checks pass. | Do not describe an internal build as a generally available customer installer. Recheck the release state before final publication. |

### Findings explicitly not changed in this work

- No provider catalogue, engine registration, Windows Agent release, provider integration, authorization, billing or backend code has been modified.
- This revision changes the customer-facing guidebook wording, the public Markdown asset, reader preview copy and regression coverage only.
- The customer-facing guidebook remains a review copy until the product owner approves the wording and the relevant live workflows have been checked.

## 11. Internal reviewer appendix — acceptance checklist

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

- [ ] Domain name and purpose are accepted as **Domain 01 — Evidence Acquisition**.
- [ ] The difference between browsing sources, managing connections and collecting records is explained clearly.
- [ ] Provider setup, testing, verification and collection steps are checked against the current workspace experience.
- [ ] Provider ownership and availability are consistent across the provider catalogue and Windows Agent selection.
- [ ] Windows Agent download availability and supported-provider status are rechecked before final publication.
- [ ] Organization-managed source authorization and collection wording is accepted.
- [ ] A live workspace walkthrough confirms page names, actions and results using approved test connections and non-sensitive data.
- [ ] The wording and publication state are approved before the guidebook is marked as final.

## 12. Internal reviewer appendix — source register

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

The following links support the product statements in the customer guide. They are retained for internal verification only.

### Frontend surfaces

- [Evidence Acquisition overview](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/evidence-acquisition/page.tsx)
- [Sources page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/evidence-acquisition/EvidenceSourcesClient.tsx)
- [Provider Connections engine view](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/ProviderConnectionsEngineClient.tsx)
- [Provider Connections overview](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/ProviderConnectionsOverviewClient.tsx)
- [Desktop provider setup](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/provider-connections/desktop/new/page.tsx)
- [Provider connection detail](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/provider-connections/%5BconnectionId%5D/page.tsx)
- [Windows Agent workspace page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/provider-connections/windows-agent/page.tsx)
- [Windows Agent enrolment panel](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/DesktopAgentEnrollmentPanel.tsx)
- [Windows Agent provider selection panel](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/components/provider-connections/DesktopAgentProviderSelectionPanel.tsx)
- [Institutional Connectivity page](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/app/workspace/%5BworkspaceId%5D/institutional-evidence-connectivity/page.tsx)
- [Domain 01 entry in the Guidebook registry](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/frontend/src/lib/guidebooks.ts)

### Backend and lifecycle owners

- [Evidence Acquisition API routes](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/evidence_acquisition.py)
- [Evidence Acquisition overview service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/evidence_acquisition/service.py)
- [Evidence Acquisition engine registration](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/evidence_acquisition/bootstrap.py)
- [Provider Connections API routes](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/provider_connections.py)
- [Provider Connections service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/provider_connections/service.py)
- [Desktop Agent binding](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/services/provider_connections/desktop_agent_binding.py)
- [TTL Windows Agent API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/ttl_windows_agent_v1.py)
- [Institutional Connectivity API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/institutional_evidence_connectivity.py)
- [Institutional source collection API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/app/api/routes/iec_general_acquisition.py)
- [Evidence Acquisition overview contract test](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/tests/test_evidence_acquisition_overview_contract.py)
- [Desktop Agent binding contract tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/backend/tests/provider_connections/test_desktop_agent_binding.py)

### Windows Agent product documentation

- [TTL Windows Agent README](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/README.md)
- [Windows Agent implementation stages](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/docs/IMPLEMENTATION_STAGES.md)
- [Windows Agent provider support](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/docs/PROVIDER_MATRIX.md)
- [Windows Agent security design](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/5bea1053e99c24d5c742a77bfb0ab9043a4276c6/desktop/ttl-windows-agent/docs/SECURITY_MODEL.md)

---

**End of internal working source — Domain 01.**
