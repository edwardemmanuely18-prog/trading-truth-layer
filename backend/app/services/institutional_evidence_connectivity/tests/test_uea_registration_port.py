import unittest
from dataclasses import replace
from types import SimpleNamespace

from institutional_evidence_connectivity.contracts.common import RegistrationOutcome, AuthorizationDenied, ContractValidationError, MetricPolicy
from institutional_evidence_connectivity.contracts.request import EvidenceScope, TimeScope
from institutional_evidence_connectivity.integrations.uea_registration import UEARegistryRegistrationPort
from institutional_evidence_connectivity.services.engine_dispatch import EngineAcquisitionPayload
from institutional_evidence_connectivity.contracts.common import TransportOutcome
from .helpers import make_request, make_requirement, make_source
from institutional_evidence_connectivity.contracts.route import AcquisitionRoute


HASH_A = "a" * 64
HASH_B = "b" * 64


def fake_evidence(evidence_hash=HASH_A, *, workspace_id=7, psc_id="psc-a", evidence_type="DEAL"):
    from datetime import timedelta
    from .helpers import NOW
    return SimpleNamespace(
        evidence_hash=evidence_hash,
        evidence_type=SimpleNamespace(value=evidence_type),
        metadata=SimpleNamespace(
            workspace=SimpleNamespace(workspace_id=workspace_id),
            account=SimpleNamespace(broker_account_id="acct-1"),
        ),
        instrument=SimpleNamespace(symbol="EURUSD"),
        timing=SimpleNamespace(executed_at=NOW - timedelta(days=2)),
        raw_payload={"deal_time": NOW - timedelta(days=2), "symbol": "EURUSD"},
        custom_fields={"provider_source_context_id": psc_id},
    )


def fake_institutional_evidence(*, account_id="acct-1", portfolio_id=None, scope_present=True):
    evidence = fake_evidence(evidence_type="INSTITUTIONAL_SOURCE_RECORD")
    # Institutional source account IDs must not be smuggled through broker metadata.
    evidence.metadata.account.broker_account_id = None
    evidence.custom_fields["institutional_source_record_type"] = "DEAL"
    if scope_present:
        source_scope = {"account_id": account_id}
        if portfolio_id is not None:
            source_scope["portfolio_id"] = portfolio_id
        evidence.custom_fields["institutional_source_scope"] = source_scope
    return evidence


class FakeSynchronizer:
    def __init__(self, result=None, error=None):
        self.result = result or SimpleNamespace(
            synchronization_id="uea-sync-1", errors=[], metrics=SimpleNamespace(failed=0)
        )
        self.error = error
        self.calls = []

    def synchronize_batch(self, records):
        self.calls.append(tuple(records))
        if self.error:
            raise self.error
        return self.result


class FakePersistence:
    def __init__(self, rows=None, errors=False):
        self.rows = rows or {}
        self.errors = errors
        self.calls = []

    def get_by_evidence_hash(self, evidence_hash, *, workspace_id=None):
        self.calls.append((evidence_hash, workspace_id))
        if self.errors:
            raise RuntimeError("do not expose this raw db error")
        return self.rows.get(evidence_hash)


class BulkReceiptPersistence(FakePersistence):
    def __init__(self, rows=None, errors=False):
        super().__init__(rows=rows, errors=errors)
        self.bulk_calls = []

    def get_receipts_by_evidence_hashes(self, evidence_hashes, *, workspace_id):
        hashes = tuple(evidence_hashes)
        self.bulk_calls.append((hashes, workspace_id))
        if self.errors:
            raise RuntimeError("hidden registry error")
        return {
            evidence_hash: {
                "workspace_id": row.workspace_id,
                "evidence_hash": row.evidence_hash,
                "canonical_evidence_id": row.canonical_evidence_id,
                "evidence_type": getattr(row, "evidence_type", None),
            }
            for evidence_hash in hashes
            if (row := self.rows.get(evidence_hash)) is not None
        }


class UEARegistrationPortTests(unittest.TestCase):
    def setUp(self):
        requirement = make_requirement(record_types=("DEAL",))
        self.request = make_request(requirement)
        self.source = make_source()
        self.route = AcquisitionRoute(
            route_id="route-1", workspace_id=7, institutional_profile_id="institution-7",
            request_id=self.request.request_id, requirement_id=requirement.requirement_id,
            source_node_id=self.source.source_node_id, psc_id=self.source.psc_id,
            connection_id=self.source.connection_id, engine_name="desktop_trading_engine",
            adapter_ref="mt5-scoped-deals-v1", authorization_grant_ref="grant-source-a",
            capability_ref="capability-source-a", capability_evidence_basis="TESTED",
            selected_by_policy="ALL_ELIGIBLE", selection_explanation=("test",),
            requested_fields=tuple(sorted(set(requirement.required_fields) | (set(requirement.optional_fields) & {"commission"}))),
            requested_time_scope=requirement.time_scope,
            requested_record_types=("DEAL",),
        )
        self.a = fake_evidence(HASH_A)
        self.b = fake_evidence(HASH_B)

    @staticmethod
    def payload(records):
        return EngineAcquisitionPayload(
            transport_outcome=TransportOutcome.SUCCEEDED,
            availability_state="AVAILABLE",
            requested_scope={"account_ids": ["acct-1"]},
            returned_scope={"account_ids": ["acct-1"]},
            registration_payload=tuple(records),
        )

    def test_institutional_account_scope_uses_native_scope_not_broker_metadata(self):
        evidence = fake_institutional_evidence(account_id="acct-1")
        UEARegistryRegistrationPort._validate_record_scope(
            self.request, self.request.requirements[0], evidence
        )

    def test_institutional_account_scope_fails_closed_when_native_scope_is_missing(self):
        evidence = fake_institutional_evidence(scope_present=False)
        # Even a populated broker_account_id is not authoritative for an
        # institutional record; remove the explicit native scope and prove denial.
        evidence.metadata.account.broker_account_id = "acct-1"
        with self.assertRaises(AuthorizationDenied):
            UEARegistryRegistrationPort._validate_record_scope(
                self.request, self.request.requirements[0], evidence
            )

    def test_institutional_portfolio_scope_mismatch_is_denied(self):
        requirement = make_requirement(
            scope=EvidenceScope(account_ids=("acct-1",), portfolio_ids=("portfolio-1",))
        )
        request = make_request(
            requirement,
            scope=EvidenceScope(account_ids=("acct-1",), portfolio_ids=("portfolio-1",)),
        )
        evidence = fake_institutional_evidence(account_id="acct-1", portfolio_id="portfolio-outside")
        with self.assertRaises(AuthorizationDenied):
            UEARegistryRegistrationPort._validate_record_scope(request, requirement, evidence)

    def test_source_native_metric_may_be_absent_on_a_page_before_its_input_type_is_seen(self):
        base_requirement = self.request.requirements[0]
        requirement = replace(
            base_requirement,
            source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
            accepted_source_metric_keys=("var_99_1d",),
            metadata={"source_metric_input_record_types_by_key": {"var_99_1d": ["RISK_SNAPSHOT"]}},
        )
        request = replace(self.request, requirements=(requirement,))
        route = replace(self.route, requested_metric_keys=("var_99_1d",))
        sync = FakeSynchronizer()
        persistence = FakePersistence(rows={
            HASH_A: SimpleNamespace(workspace_id=7, evidence_hash=HASH_A, canonical_evidence_id="canonical-a"),
        })
        port = UEARegistryRegistrationPort(
            synchronizer_factory=lambda: sync,
            registry_persistence=persistence,
        )
        receipt = port.register(request=request, route=route, payload=self.payload([self.a]))
        self.assertEqual(receipt.outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(receipt.registered_evidence_refs, ("canonical-a",))
        self.assertEqual(receipt.registered_source_metric_refs, ())
        self.assertEqual(receipt.source_metric_registration_outcome, RegistrationOutcome.NOT_ATTEMPTED)
        self.assertTrue(receipt.metadata["metric_durable_receipt_verified"] is False)
        self.assertEqual(len(sync.calls), 1)

    def test_registration_requires_durable_workspace_scoped_registry_receipts(self):
        sync = FakeSynchronizer()
        persistence = FakePersistence(rows={
            HASH_A: SimpleNamespace(workspace_id=7, evidence_hash=HASH_A, canonical_evidence_id="canonical-a"),
            HASH_B: SimpleNamespace(workspace_id=7, evidence_hash=HASH_B, canonical_evidence_id="canonical-b"),
        })
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=persistence)
        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a, self.b]))
        self.assertEqual(receipt.outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(set(receipt.registered_evidence_refs), {"canonical-a", "canonical-b"})
        self.assertEqual(receipt.uea_synchronization_id, "uea-sync-1")
        self.assertEqual({workspace for _, workspace in persistence.calls}, {7})
        self.assertEqual(len(sync.calls), 1)

    def test_duplicate_hash_queries_registry_once_and_returns_unique_reference(self):
        sync = FakeSynchronizer()
        persistence = FakePersistence(rows={
            HASH_A: SimpleNamespace(workspace_id=7, evidence_hash=HASH_A, canonical_evidence_id="canonical-a"),
        })
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=persistence)
        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a, fake_evidence(HASH_A)]))
        self.assertEqual(receipt.outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(receipt.registered_evidence_refs, ("canonical-a",))
        self.assertEqual(persistence.calls, [(HASH_A, 7)])
        self.assertEqual(len(sync.calls[0]), 2)

    def test_registration_uses_one_bulk_durable_receipt_readback(self):
        sync = FakeSynchronizer()
        persistence = BulkReceiptPersistence(rows={
            HASH_A: SimpleNamespace(workspace_id=7, evidence_hash=HASH_A, canonical_evidence_id="canonical-a"),
            HASH_B: SimpleNamespace(workspace_id=7, evidence_hash=HASH_B, canonical_evidence_id="canonical-b"),
        })
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=persistence)

        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a, self.b]))

        self.assertEqual(receipt.outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(set(receipt.registered_evidence_refs), {"canonical-a", "canonical-b"})
        self.assertEqual(persistence.calls, [])
        self.assertEqual(len(persistence.bulk_calls), 1)
        self.assertEqual(set(persistence.bulk_calls[0][0]), {HASH_A, HASH_B})
        self.assertEqual(persistence.bulk_calls[0][1], 7)

    def test_registration_uses_commit_receipts_without_followup_registry_query(self):
        commit_receipts = {
            HASH_A: {
                "workspace_id": 7, "evidence_hash": HASH_A,
                "canonical_evidence_id": "canonical-a", "evidence_type": "DEAL",
            },
            HASH_B: {
                "workspace_id": 7, "evidence_hash": HASH_B,
                "canonical_evidence_id": "canonical-b", "evidence_type": "DEAL",
            },
        }
        sync = FakeSynchronizer(result=SimpleNamespace(
            synchronization_id="uea-sync-commit-receipts", errors=[],
            metrics=SimpleNamespace(failed=0), durable_registry_receipts=commit_receipts,
        ))
        persistence = BulkReceiptPersistence(rows={})
        port = UEARegistryRegistrationPort(
            synchronizer_factory=lambda: sync, registry_persistence=persistence,
        )

        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a, self.b]))

        self.assertEqual(receipt.outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(set(receipt.registered_evidence_refs), {"canonical-a", "canonical-b"})
        self.assertEqual(persistence.bulk_calls, [])
        self.assertEqual(persistence.calls, [])

    def test_registration_bulk_readback_queries_only_hashes_missing_from_commit_receipts(self):
        sync = FakeSynchronizer(result=SimpleNamespace(
            synchronization_id="uea-sync-partial-commit-receipts", errors=[],
            metrics=SimpleNamespace(failed=0), durable_registry_receipts={
                HASH_A: {
                    "workspace_id": 7, "evidence_hash": HASH_A,
                    "canonical_evidence_id": "canonical-a", "evidence_type": "DEAL",
                },
            },
        ))
        persistence = BulkReceiptPersistence(rows={
            HASH_B: SimpleNamespace(
                workspace_id=7, evidence_hash=HASH_B, canonical_evidence_id="canonical-b",
                evidence_type="DEAL",
            ),
        })
        port = UEARegistryRegistrationPort(
            synchronizer_factory=lambda: sync, registry_persistence=persistence,
        )

        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a, self.b]))

        self.assertEqual(receipt.outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(set(receipt.registered_evidence_refs), {"canonical-a", "canonical-b"})
        self.assertEqual(len(persistence.bulk_calls), 1)
        self.assertEqual(set(persistence.bulk_calls[0][0]), {HASH_B})
        self.assertEqual(persistence.bulk_calls[0][1], 7)

    def test_missing_receipt_is_partial_when_other_hash_has_durable_reference(self):
        sync = FakeSynchronizer()
        persistence = FakePersistence(rows={
            HASH_A: SimpleNamespace(workspace_id=7, evidence_hash=HASH_A, canonical_evidence_id="canonical-a"),
        })
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=persistence)
        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a, self.b]))
        self.assertEqual(receipt.outcome, RegistrationOutcome.PARTIAL)
        self.assertEqual(receipt.registered_evidence_refs, ("canonical-a",))
        self.assertIn("DURABLE_REGISTRY_RECEIPT_MISSING", {item["reason"] for item in receipt.errors})

    def test_no_durable_receipts_is_failed_not_success(self):
        sync = FakeSynchronizer()
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=FakePersistence())
        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a]))
        self.assertEqual(receipt.outcome, RegistrationOutcome.FAILED)
        self.assertEqual(receipt.registered_evidence_refs, ())

    def test_cross_workspace_payload_is_rejected_before_uea(self):
        sync = FakeSynchronizer()
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=FakePersistence())
        with self.assertRaises(AuthorizationDenied):
            port.register(request=self.request, route=self.route, payload=self.payload([fake_evidence(HASH_A, workspace_id=99)]))
        self.assertEqual(sync.calls, [])

    def test_cross_psc_payload_is_rejected_before_uea(self):
        sync = FakeSynchronizer()
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=FakePersistence())
        with self.assertRaises(AuthorizationDenied):
            port.register(request=self.request, route=self.route, payload=self.payload([fake_evidence(HASH_A, psc_id="psc-other")]))
        self.assertEqual(sync.calls, [])

    def test_record_type_outside_route_is_rejected(self):
        sync = FakeSynchronizer()
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=FakePersistence())
        with self.assertRaises(AuthorizationDenied):
            port.register(request=self.request, route=self.route, payload=self.payload([fake_evidence(HASH_A, evidence_type="ACCOUNT")]))
        self.assertEqual(sync.calls, [])

    def test_uea_exception_is_sanitized_and_not_promoted_to_success(self):
        sync = FakeSynchronizer(error=RuntimeError("sensitive source details"))
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=FakePersistence())
        receipt = port.register(request=self.request, route=self.route, payload=self.payload([self.a]))
        self.assertEqual(receipt.outcome, RegistrationOutcome.FAILED)
        self.assertNotIn("sensitive source details", str(receipt.errors))

    def test_empty_payload_fails_when_raw_evidence_is_required(self):
        sync = FakeSynchronizer()
        port = UEARegistryRegistrationPort(synchronizer_factory=lambda: sync, registry_persistence=FakePersistence())
        receipt = port.register(request=self.request, route=self.route, payload=self.payload([]))
        self.assertEqual(receipt.outcome, RegistrationOutcome.FAILED)
        self.assertIn(
            "REQUIRED_RAW_EVIDENCE_NOT_RETURNED",
            {item["reason"] for item in receipt.errors},
        )
        self.assertEqual(sync.calls, [])


if __name__ == "__main__":
    unittest.main()
