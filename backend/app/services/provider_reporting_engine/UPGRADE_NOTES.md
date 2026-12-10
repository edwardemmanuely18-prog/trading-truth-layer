# Provider Reporting Engine 1.4.0 — MT5 Evidence Coverage Upgrade

## Files changed

- `provider.py` — shared `prepare_parsed_report(...)` hook; no provider semantics added to shared code.
- `engine.py` — invokes the adapter semantic-preparation hook between parsing and mapping; version 1.4.0.
- `report_parser.py` — shared HTML table parser, JSON Desktop Engine payload expansion, hidden-cell handling, duplicate-header handling and section preservation.
- `report_mapper.py` — preserves parser metadata and supports row-level evidence classes such as `PROVIDER_DERIVED`.
- `normalizer.py` — provider-neutral, key-aware numeric normalization so MT5 values such as `102 813.95` become numeric without converting identifiers into floats.
- `raw_evidence_adapter.py` — reuses report metadata for broker/company and account identity and retains the V3 slots-dataclass fingerprint fix.
- `models.py` — reporting-engine version 1.4.0.
- `adapters/providers/mt5_adapter.py` — MT5-only semantics for the visual PDF report, advanced HTML trading report and authenticated runtime payload.
- `MT5_REPORT_COVERAGE.md` — coverage matrix and provenance rules.
- `tests/test_mt5_report_evidence_coverage.py` + HTML fixture — regression coverage based on the uploaded MT5 report.

## Evidence now covered

HTML/detailed report: account identity and context, positions, orders, working orders, deals, balance funding event, balance, equity, margin, free margin, margin level, provider statistics and report metadata.

PDF/visual Trading Report: account identity, currency, demo/live state where the report exposes it, balance, equity, explicit deposit/withdrawal aggregates, Profit/Loss, Long/Short, Symbols and Risks source records, plus provider-derived report statistics.

Runtime JSON: account and financial snapshots from the existing authenticated Desktop Trading Engine payload, plus balance/deposit activity from provider deals.

## Important boundary

No provider-specific logic was introduced into parser/mapper/normalizer/UEA transport. MT5 semantics remain inside `adapters/providers/mt5_adapter.py`; shared modules only gained reusable capabilities needed by all providers.

No zero-value deposit/withdrawal transaction is fabricated. A zero-count aggregate is preserved only when MT5 explicitly reports it. Otherwise absence is treated as absence of an observed transaction in that report.

## Validation

- Entire upgraded provider-reporting package compiles with `python -m compileall -q`.
- `tests/test_mt5_report_evidence_coverage.py`: 2 passing tests offline.
- The existing repository-level tests that import `app.services...` cannot be collected from the isolated folder alone because the full application package is not included in this standalone zip; they require the complete TTL backend environment.
