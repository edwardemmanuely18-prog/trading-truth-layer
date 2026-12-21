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