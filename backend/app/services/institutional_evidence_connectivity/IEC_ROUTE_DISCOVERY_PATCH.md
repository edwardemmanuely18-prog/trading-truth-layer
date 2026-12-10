# Minimal backend route patch — institutional capability dispatch binding

**Target:** `backend/app/api/routes/institutional_evidence_connectivity.py`

**Do not add a public acquisition endpoint using this patch.** This patch only records an explicit institutional adapter-family binding in discovered PSC capabilities so the route planner can construct the correct *candidate route*. Actual execution must remain disabled until live service composition binds the canonical RawEvidence translator and durable source-metric Registry implementation, and the UCS claim-requirement resolver is wired in.

## Locate the block

Inside `discover_institutional_system_capabilities`, find the loop registering `ProviderCapability(...)` after capability discovery. Replace the current block beginning with `for family in capabilities.evidence_families:` and ending after `registered += 1` with this block:

```python
        for family in capabilities.evidence_families:
            provider_source_context_service.register_capability(
                ProviderCapability(
                    capability_key=f"iec-institutional-api:{system_connection_id}:{family.lower()}",
                    workspace_id=workspace_id,
                    psc_id=row.psc_id,
                    evidence_domain=family,
                    record_types=capabilities.record_types,
                    fields=capabilities.fields,
                    # This is an adapter-family binding, not an acquisition engine.
                    acquisition_engines=(),
                    supported_operations=(
                        "DISCOVER_CAPABILITIES",
                        "TEST_CONNECTION",
                        "READ_EVIDENCE",
                    ),
                    historical_coverage={
                        "history": capabilities.history,
                        "start": capabilities.history.get("start"),
                        "end": capabilities.history.get("end"),
                        "history_coverage_state": str(
                            capabilities.history.get("coverage_state") or "UNKNOWN"
                        ).upper(),
                        "capability_discovery_completed": True,
                        "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                        "adapter_ref": "institutional-https-json-v1",
                        "transport_methods": ["HTTPS_JSON_API"],
                        "authentication_methods": [row.auth_mode],
                        "source_metrics": metric_metadata,
                        "source_metric_keys_discovered": sorted(source_metric_keys),
                        "source_metric_keys_declared_by_workspace": sorted(
                            allowed_declared_metrics
                        ),
                    },
                    state=CapabilityState.NOT_REQUESTED,
                    discovered_at=discovered_at,
                    effective_from=discovered_at,
                    evidence_basis="SOURCE_DECLARED_CAPABILITY_DOCUMENT",
                    notes=(
                        "Source-declared capability observed from the validated capability "
                        "document. This binds the institutional-source adapter family; it "
                        "does not prove that acquisition or Registry registration is ready."
                    ),
                )
            )
            registered += 1
```

## Expected behavior

- The capability is represented as `INSTITUTIONAL_SOURCE_ADAPTER`, not assigned to a fifth engine.
- The PSC adapter can project the capability into an institutional adapter candidate only when its explicit adapter metadata exists.
- `CapabilityState.NOT_REQUESTED` remains the persisted PSC state. The IEC projection may expose it as `SUPPORTED` after a validated capability discovery; that means supported/documented capability, **not** acquired data or registered evidence.
- `READ_EVIDENCE` in metadata is not permission to expose an HTTP acquisition route. Execution still requires a current grant, valid UEC request, dispatcher registration, RawEvidence translator, canonical Registry bindings and UCS requirement resolution.

After applying, run the backend tests and inspect the route-planner tests before enabling any acquisition endpoint.
