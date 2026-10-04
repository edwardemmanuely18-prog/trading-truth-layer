# CNS V2 — Currency Normalization System

## Canonical position

```text
Evidence Acquisition
        ↓
Evidence Registry
        ↓
CNS V2
        ↓
TPS / TVS / DAS
        ↓
Claim Operations V2
```

CNS V2 is a **derived normalization layer**. It never replaces or mutates
canonical Evidence Registry records.

## Responsibilities

- consume bounded canonical monetary observations from Evidence Registry;
- normalize eligible monetary observations into the workspace reporting currency;
- support historical and live rate semantics;
- preserve native amount/currency alongside normalized amount/currency;
- preserve FX provider/source/date/timestamp/rate identifiers;
- preserve source provenance needed for downstream lineage;
- expose explicit per-observation failure states;
- expose an aggregate context state: complete, partial, inconclusive or empty;
- provide one bounded normalization context to downstream systems.

## Non-responsibilities

CNS V2 does not:

- acquire provider evidence;
- mutate Evidence Registry evidence;
- calculate TPS metrics;
- calculate TVS trust/verification;
- calculate DAS analytics;
- materialize or publish claims;
- silently substitute missing FX rates.

## Observation identity

A monetary observation is identified by:

```text
evidence_id + field
```

This matters because one Registry evidence object may contain several distinct
monetary values (for example `balance`, `equity`, and `net_pnl`).

## Provenance identity

One normalization pass receives one `normalization_id`. Every derived entry and
projection created in that pass carries the same ID. The observation-level key is
`evidence_id + field`.

## Historical vs live

### Historical

Historical rates are resolved against the observation's applicable date/time.
This mode is intended for deterministic historical calculations, claims,
verification and reports.

### Live

Live rates are used for current operational/analytics surfaces only. Live rate
freshness is validated both on provider retrieval and when a cached rate is used.
A stale cached rate cannot silently pass through normalization.

## Failure semantics

Per-observation status is explicit:

```text
NORMALIZED
ALREADY_CANONICAL
RATE_UNAVAILABLE
RATE_STALE
RATE_CONFLICT
UNSUPPORTED_CURRENCY
INVALID_AMOUNT
NOT_APPLICABLE
```

Context aggregation is separate from those per-observation statuses:

```text
COMPLETE
PARTIAL
INCONCLUSIVE
EMPTY
```

CNS does not reinterpret an incomplete normalization as a verification failure.
Downstream claim/verification policy remains with TVS and Claim Operations.

## Provider injection

`currency_service.py` deliberately does not hard-code an external FX provider.
Application bootstrap constructs a `CurrencyRateResolver` with the approved
historical/live providers and injects the resulting service.

## Source preservation

Example:

```text
Registered Evidence
    evidence_id = E-002
    native_amount = 80,000
    native_currency = GBP

CNS V2
    field = amount
    normalized_amount = 101,xxx
    normalized_currency = USD
    rate = ...
    rate_date = ...
    rate_provider = ...
    normalization_id = cns_...
```

The Registry record remains unchanged.
