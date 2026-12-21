# Domain 02 — Evidence Registry: Working Source

**Internal review record — not part of the public guidebook.**  
**Source audit snapshot:** `main` at `bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11`  
**Post-snapshot comparison:** compared with the Domain 01 approval snapshot `a63246475ea54a5f6da72b822e06e6d107987084`; the intervening main-branch change is a Billing UI and webhook-deduplication update.  
**Prepared:** 21 December 2026  
**Scope:** customer-facing guidance for Registry pages, record review, collection grouping, audit views and the Institutional Assurance workflow.  
**Publication note:** Only the content between the customer guidebook markers is intended for the public reader. Findings, audit notes and source references below are internal.

> **Internal audit qualification.** This review examined repository source and product documentation. It was not a live acceptance test of customer workspaces, real source records, production audit data or an Institutional Assurance case. Workspace-specific labels, available data and access must be confirmed in the live product before final publication.

<!-- CUSTOMER_GUIDEBOOK_START -->

# Domain 02 — Evidence Registry

The Evidence Registry is the workspace record of information that TTL has received from connected sources. It keeps records organized so authorized team members can find them, understand where they came from, review their details and follow their collection history.

The Registry is where you inspect information after it has been collected. Use Evidence Acquisition to connect sources and start collections; use the Registry to find and review the records that those collections have produced.

## 1. What the Evidence Registry does

The Evidence Registry helps your organization:

- find records received from supported trading platforms and other approved sources;
- view records by subject, such as trades, accounts, documents or system activity;
- see which source and account a record is associated with, where that information is available;
- review when a record was registered and which collection it came from;
- check record status and available integrity information;
- review collection batches and audit activity; and
- prepare evidence for the separate claim review and assurance processes.

The Registry is a record and review area. Its ordinary browsing pages do not change the original source record, edit a provider connection or approve a claim. When new or corrected information is collected, it is recorded through the relevant source and collection process.

A record appearing in the Registry means that TTL has recorded it. It does not, by itself, mean that a claim has been verified, approved or published.

## 2. Where to work

The Evidence Registry area contains several pages. Each has a different purpose.

- **Evidence Explorer** — the general record list. Use it to search, filter and open individual evidence records.
- **Trading Records** — a focused view of trades, orders, positions, executions, deals, instruments, market data and quotes.
- **Account Records** — a focused view of accounts, balances, portfolios, equity, margin, buying power, collateral, cash movements, deposits, withdrawals, fees, dividends, corporate actions, adjustments and risk-related records.
- **Document Records** — an overview of document and report categories represented in the Registry. This page helps you understand the categories present; it is not a document library or a place to open or download the original files.
- **System Records** — records about trading terminals and related system activity, such as expert advisors, indicators, scripts, logs, configuration, charts, gateways, sessions, authentication, endpoints and connections.
- **Evidence Packages** — a grouped view of records associated with collection batches, including the provider, account, number of records and registration dates. It is a collection summary, not a downloadable evidence bundle.
- **Audit & Integrity** — a view of recorded workspace events, evidence integrity details and available chain-of-custody and verification activity.
- **Institutional Assurance** — a separate case-based area for authorized independent review, decisions and closure of an assurance case.

The pages shown to a team member depend on the workspace and the access granted to that person. Some specialist views may show no records when that category has not yet been collected for the workspace.

## 3. What an evidence record contains

The information shown depends on the source and the kind of record. An individual record may include:

- **Record identity** — the TTL record reference and the type of information it represents.
- **Source information** — the provider, platform, account or organization-managed source associated with the record, where supplied.
- **Original source references** — identifiers that help relate the TTL record to the corresponding item in the original system, when available.
- **Record details** — relevant dates, amounts, instruments, activity, status and other fields supplied for that record type.
- **Collection history** — when the information was received and registered, and the collection batch or session associated with it.
- **Integrity information** — references that help distinguish the stored record and identify changes or versions.
- **Source history** — additional details about where the information came from and how it was received, when those details are available to your workspace.

Not every source supplies every field. A blank or unavailable field does not necessarily mean the underlying source has no such information; it may not have been provided for that record or made available to the current view.

TTL presents records in a consistent format so that different source types can be reviewed in a similar way. Where the page provides both a normalized view and source-provided details, use them together: the normalized view makes records easier to compare, while the source details help explain what the original system supplied.

## 4. Find and inspect records

To find a record:

1. Open **Evidence Explorer** in the correct workspace.
2. Enter a record reference or other source detail in the search field, or use the filters to narrow the list.
3. Filter by provider, record type, status or evidence class where those options are available.
4. Review the matching records and use the page controls to move between result pages.
5. Open the record you need to inspect its available details, source information, collection history and integrity references.
6. Return to Evidence Explorer when you need to review another record or change the search.

The specialist views can make this easier when you already know the kind of information you are looking for. For example, use Trading Records for trade activity or Account Records for balances and funding records.

Check the workspace name before relying on a result. Dates are displayed using the workspace's time settings, and the record detail may also show the corresponding UTC time. When comparing records from different sources, confirm the date, time zone, account and environment rather than relying on a timestamp alone.

## 5. Browse specialist record views

Use **Trading Records** when reviewing trading activity. The available views group trades, orders, positions, executions, deals and market-related records. They help you locate the record type you need without searching the entire Registry.

Use **Account Records** for account and financial context. The available views group account information, balances, portfolio and equity details, margin and buying power, collateral, cash movements, deposits and withdrawals, fees, income, corporate actions, adjustments and risk-related records.

Use **System Records** when the information concerns a trading application or its operating environment. These records can help explain the terminal, installed tools, configuration, logs, sessions, authentication and connection activity associated with the collected information.

Use **Document Records** to see which document or report categories are represented. The page is a category overview; it does not provide a file browser or a download of the original document. To inspect a registered evidence record, open it through the appropriate record view when a matching record is available.

The specialist pages organize information already represented in the Registry. They do not independently connect to the source or start a new collection.

## 6. Review Evidence Packages

**Evidence Packages** groups records by the collection batch that brought them into TTL. A package row can show the provider, account, number of records, collection reference and the latest registration time.

Use this page to:

1. find the collection batch you are reviewing;
2. confirm the provider and account shown for that batch;
3. check how many records were registered with it; and
4. review the first and latest registration times shown.

The package view is an index and summary of collection activity. It does not create a new collection, edit the underlying records or download a separate package file. Open individual records in Evidence Explorer when you need to examine their contents.

A batch with a recorded number of records is not, by itself, proof that every expected source item was received. Compare the result with the approved collection scope and the information expected from the source.

## 7. Review audit and integrity information

The **Audit & Integrity** area brings together several types of review information:

- **Audit Timeline** — workspace events, including the event type, summary, actor and related item where available.
- **Integrity Registry** — evidence records with their record type, integrity reference, version and status.
- **Chain of Custody** — available links between evidence records, the collection activity and the source associated with them.
- **Verification Events** — recorded events related to verification activity.

Use these views to understand what has been recorded and to help trace a record through the workspace. An event or integrity reference is supporting information; it should be interpreted with the record and the surrounding review context.

A stored integrity reference can help identify a particular record or reveal that its stored content differs from an earlier version. It does not, on its own, prove that the original source was accurate, that the person supplying it was authorized, or that a claim based on it is true.

The Registry's status and a claim's review status are separate. A record can be registered and available for inspection while a related claim still requires evidence review, verification or approval in Claim Operations.

## 8. Use Institutional Assurance

**Institutional Assurance** is used for a formal review case when an authorized team needs to assess recorded findings, document independent review, decide how findings should be handled and record how the case is closed.

The case workflow can include:

1. opening or selecting an assurance case;
2. reviewing its source findings and supporting information;
3. recording an independent review and its rationale;
4. proposing how a finding should be handled;
5. recording an authorized decision on that proposal; and
6. closing the case with a stated outcome and rationale.

The system checks that the case information and its recorded history are consistent before presenting the verified case details. The person who opened a case cannot act as its independent reviewer. Review and decision actions are available only to people with the required workspace authority.

Institutional Assurance is not an ordinary edit function for Registry records. It records a separate review and decision process about an assurance case; it does not rewrite the source record or automatically approve a claim.

## 9. Access and safe use

What you can see depends on your workspace membership, role and the access granted to the relevant Registry pages. Some detailed source-history information may require additional access. When a page or detail is unavailable, ask your workspace administrator to confirm that the right access has been granted.

For reliable use:

- Check the workspace, provider, account and environment before interpreting a record.
- Keep original source references with the record when discussing a discrepancy.
- Do not treat a registered record, collection batch or integrity reference as automatic proof that a claim is true.
- Review source details and collection dates before using information in a report or decision.
- Do not alter, replace or manually reconstruct source information to make a record appear complete.
- Use Evidence Acquisition when a source needs to be connected or new information needs to be collected.
- Use the appropriate review process when a record is disputed, incomplete or requires an independent decision.
- Do not share sensitive account details or private source information outside the authorized workspace.

The Evidence Registry helps your organization preserve and review information received by TTL. The reliability of a later assessment still depends on the source, the information supplied, the collection scope and the review performed by authorized people.

<!-- CUSTOMER_GUIDEBOOK_END -->

## 10. Internal reviewer appendix — product observations and boundaries

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

| ID | Area | Source-backed observation | Documentation treatment |
|---|---|---|---|
| ER-01 | Evidence Explorer | The Explorer reads a workspace-scoped registry summary, paginated record list and search results. It filters by provider, lifecycle, evidence type and evidence class. Detail navigation opens a single record. | Document search, filtering, pagination and detail inspection. Do not describe Explorer as a source connector or record-editing console. |
| ER-02 | Read-only boundary | The V2 Registry API exposes list, summary, search, package and single-record read operations. It applies workspace membership, domain access and core Registry access. | State that ordinary Registry browsing is read-only and that changes arrive through acquisition/collection and separately authorized workflows. |
| ER-03 | Advanced lineage | Detailed provenance/lineage is disclosed only when the separate advanced-lineage grant is effective. Base Registry reads may remain available while advanced details are redacted. | Describe the visibility difference without naming entitlement keys or internal access-control mechanisms. |
| ER-04 | Specialist views | Trading Records, Account Records and System Records are type-filtered views over the Registry. They are not independent acquisition systems. | Document these as focused ways to browse records already registered. |
| ER-05 | Document Records | The page reads the Registry summary and presents document/report category counts. It is not a file listing, preview or download interface. | Explicitly identify it as a category overview, not a document vault. |
| ER-06 | Evidence Packages | The package page reads groups of records by synchronization batch and presents provider/account, record count, session and registration dates. No package file download is exposed by this page. | Describe as a batch index and summary only. |
| ER-07 | Audit & Integrity | Audit Timeline, Integrity Registry, Chain of Custody and Verification Events are implemented views. Digital Signatures currently displays that no dedicated signature registry is exposed. | Document only the implemented views. Omit the Digital Signatures tab from customer guidance. |
| ER-08 | Institutional Assurance | The workspace page supports assurance-case list/detail, independent review, proposed disposition, decision, case closure, integrity verification and report snapshots. It enforces that a case opener cannot review their own case. Report snapshots do not render PDFs or become registered artifact objects. | Explain the case review workflow, independence rule and separate case boundary. Do not claim PDF downloads or that assurance actions edit Registry records. |
| ER-09 | Evidence status and integrity | A Registry lifecycle value such as REGISTERED or VERIFIED is not the same as claim sufficiency, claim approval or publication authorization. Hashes and integrity references identify stored content; they do not prove the truth of source information. | Preserve these distinctions prominently in the public text. Do not describe hash/integrity data as truth certification. |
| ER-10 | Workspace and time context | Registry reads are workspace-scoped. Explorer and specialist views display workspace-local dates and may provide UTC timestamps in detail. | Instruct customers to check workspace, account, environment and time zone when reconciling records. |

### Findings not changed in this documentation work

- No Registry API, persistence, schema, access, entitlement, record, hash, audit or assurance-case implementation has been modified.
- No Evidence Explorer, specialist Registry page, Evidence Package page, Audit & Integrity page or Institutional Assurance workflow has been changed.
- The public article intentionally omits internal record payload structures, database/storage design, API route details, permission keys and low-level lineage fields.
- The public article must be reviewed against a live workspace with approved non-sensitive records before it is marked final.

## 11. Internal reviewer appendix — acceptance checklist

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

- [ ] Domain name and purpose are accepted as **Domain 02 — Evidence Registry**.
- [ ] Evidence Explorer search, filters, result pagination and detail navigation are confirmed against the live workspace.
- [ ] Trading Records, Account Records and System Records labels and record categories are confirmed.
- [ ] Document Records is described only as the category overview shown in the product.
- [ ] Evidence Packages is confirmed as a batch summary/index, not a downloadable file package.
- [ ] Audit Timeline, Integrity Registry, Chain of Custody and Verification Events are confirmed; the Digital Signatures placeholder remains excluded.
- [ ] Institutional Assurance read/review/decision/closure steps and independent-review separation are witnessed with an authorized test case.
- [ ] Workspace-specific date/time display and any advanced source-history visibility are checked.
- [ ] A live workspace walkthrough uses approved test records and non-sensitive data.
- [ ] The product owner approves wording and publication state before the guidebook is marked final.

## 12. Internal reviewer appendix — source register

<em>Internal review material — exclude this section from the customer-facing guidebook.</em>

These links are pinned to the reviewed source snapshot and retained for internal verification. They are not part of the public guidebook.

### Workspace pages and navigation

- [Evidence Registry navigation and subpages](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/components/Navbar.tsx)
- [Evidence Explorer](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/evidence-explorer/page.tsx)
- [Evidence Detail](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/evidence-explorer/%5BcanonicalEvidenceId%5D/page.tsx)
- [Trading Records](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/trading-records/page.tsx)
- [Account Records](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/account-records/page.tsx)
- [Document Records](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/document-records/page.tsx)
- [System Records](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/system-records/page.tsx)
- [Evidence Packages](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/evidence-packages/page.tsx)
- [Audit & Integrity](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/audit-integrity/page.tsx)
- [Institutional Assurance](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/app/workspace/%5BworkspaceId%5D/artifact-integrity-assurance/page.tsx)
- [Domain guidebook registry](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/frontend/src/lib/guidebooks.ts)

### Registry API, data and access

- [Evidence Registry API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/api/routes/evidence_registry_v2.py)
- [Evidence Registry access and lineage disclosure](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/api/evidence_registry_entitlement.py)
- [Durable Evidence Registry record model](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/models/evidence_registry.py)
- [Evidence Registry read and summary service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/services/evidence_registry_v2_service.py)
- [Evidence Registry context reader](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/services/evidence_registry_v2_context.py)
- [Evidence Registry persistence base](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/services/evidence_registry_v2/persistence/base.py)
- [Evidence Registry database persistence](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/services/evidence_registry_v2/persistence/database.py)

### Audit and Institutional Assurance

- [Workspace audit event model](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/models/audit_event.py)
- [Institutional Assurance API](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/api/routes/artifact_integrity_assurance_v2.py)
- [Institutional Assurance service](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/app/services/artifact_integrity_v2/assurance.py)
- [Assurance API operation tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/tests/artifact_integrity_v2/test_assurance_operations_api.py)

### Focused regression coverage

- [Evidence Registry access and lineage disclosure tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/tests/billing_v2_batch_2_4_3_3/test_evidence_registry_lineage_disclosure.py)
- [Evidence Registry route contract tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/tests/billing_v2_batch_2_4_3_3/test_evidence_registry_route_contract.py)
- [Evidence Registry workspace and route binding tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/tests/data_governance_v2/test_dg02a_evidence_registry_route_binding.py)
- [Evidence Registry registration-period tests](https://github.com/edwardemmanuely18-prog/trading-truth-layer/blob/bc5fbe0c9e9300da052b26ae4b8bb6d886cedd11/backend/tests/test_evidence_registry_registration_period.py)

---

**End of internal working source — Domain 02.**