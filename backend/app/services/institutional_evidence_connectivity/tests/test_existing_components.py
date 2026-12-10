from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from institutional_evidence_connectivity.contracts.common import ContractValidationError
from institutional_evidence_connectivity.integrations.existing_components import (
    ExistingPSCBinding,
    ExistingProviderConnectionsReader,
)
from institutional_evidence_connectivity.services.psc_adapter import source_node_from_psc
from provider_connections.workspace_isolation import connections_for_workspace


class ExistingComponentBindingTests(unittest.TestCase):
    def setUp(self):
        self.psc1 = SimpleNamespace(
            psc_id="psc-1",
            workspace_id=1,
            source_key="1|broker|mt5|live|conn-1",
            source_identity=SimpleNamespace(
                provider_id="broker-x",
                provider_name="Broker X",
                vendor="Broker X",
                system_name="MT5 Main",
                environment="LIVE",
                source_type="PROVIDER_BACKED",
                external_source_reference="conn-1",
                provider_version="1",
                schema_identity="mt5/v1",
            ),
            source_role=SimpleNamespace(value="TRADING"),
            state=SimpleNamespace(value="ACTIVE"),
            current_version=3,
            health=SimpleNamespace(state="HEALTHY"),
        )
        self.cap1 = SimpleNamespace(
            capability_key="trading-history",
            workspace_id=1,
            psc_id="psc-1",
            evidence_domain="TRADING",
            record_types=("TRADE", "ORDER"),
            fields=("trade_id", "timestamp", "net_pnl"),
            acquisition_engines=("desktop_trading_engine",),
            supported_operations=("READ_EVIDENCE",),
            historical_coverage={
                "history_coverage_state": "BOUNDED",
                "start": "2025-01-01T00:00:00+00:00",
                "end": "2026-10-01T00:00:00+00:00",
                "granularities": ["record"],
                "license_state": "ACTIVE",
            },
            state=SimpleNamespace(value="AVAILABLE"),
            evidence_basis="TESTED",
            discovered_at=None,
            effective_from=None,
            effective_to=None,
        )
        self.psc_service = Mock()
        self.psc_service.list.return_value = [self.psc1]
        self.psc_service.capabilities.return_value = [self.cap1]

    def test_source_projection_uses_external_connection_reference(self):
        node = source_node_from_psc(
            self.psc1,
            institutional_profile_id="firm-1",
        )
        self.assertEqual(node.connection_id, "conn-1")
        self.assertEqual(node.psc_id, "psc-1")

    def test_psc_membership_is_explicit_and_workspace_scoped(self):
        binding = ExistingPSCBinding(
            psc_service=self.psc_service,
            profile_exists=lambda wid, pid: wid == 1 and pid == "firm-1",
            psc_belongs_to_profile=lambda psc, wid, pid: psc.psc_id == "psc-1" and pid == "firm-1",
            adapter_ref_resolver=lambda engine: "mt5-desktop-v1" if engine == "desktop_trading_engine" else None,
        )
        projection = binding.project(workspace_id=1, institutional_profile_id="firm-1")
        self.assertEqual(len(projection.source_nodes), 1)
        self.assertEqual(projection.source_nodes[0].connection_id, "conn-1")
        self.assertEqual(len(projection.capabilities), 1)
        self.assertEqual(projection.capabilities[0].metadata["adapter_ref"], "mt5-desktop-v1")
        self.psc_service.list.assert_called_once_with(workspace_id=1)
        self.psc_service.capabilities.assert_called_once_with(workspace_id=1, psc_id="psc-1")

    def test_profile_missing_fails_closed(self):
        binding = ExistingPSCBinding(
            psc_service=self.psc_service,
            profile_exists=lambda wid, pid: False,
            psc_belongs_to_profile=lambda psc, wid, pid: True,
            adapter_ref_resolver=lambda engine: "adapter-v1",
        )
        with self.assertRaises(KeyError):
            binding.project(workspace_id=1, institutional_profile_id="missing")
        self.psc_service.list.assert_not_called()

    def test_cross_workspace_psc_returned_by_repository_fails_closed(self):
        bad_context = SimpleNamespace(**{**vars(self.psc1), "workspace_id": 2})
        self.psc_service.list.return_value = [bad_context]
        binding = ExistingPSCBinding(
            psc_service=self.psc_service,
            profile_exists=lambda wid, pid: True,
            psc_belongs_to_profile=lambda psc, wid, pid: True,
            adapter_ref_resolver=lambda engine: "adapter-v1",
        )
        with self.assertRaises(ContractValidationError):
            binding.project(workspace_id=1, institutional_profile_id="firm-1")

    def test_workspace_connections_filter_excludes_missing_and_cross_tenant(self):
        rows = [
            SimpleNamespace(workspace_id=1, id="a"),
            SimpleNamespace(workspace_id=2, id="b"),
            SimpleNamespace(workspace_id=None, id="c"),
        ]
        self.assertEqual(
            [row.id for row in connections_for_workspace(rows, 1)],
            ["a"],
        )

    def test_provider_connection_reader_rechecks_workspace(self):
        service = Mock()
        service.connections.return_value = [
            {"id": "ok", "workspace_id": 1},
            {"id": "leak", "workspace_id": 2},
        ]
        reader = ExistingProviderConnectionsReader(service)
        rows = reader.list_connections(workspace_id=1)
        self.assertEqual([row["id"] for row in rows], ["ok"])
        service.connections.assert_called_once_with(1)

    def test_reader_requires_workspace_aware_engine_contract(self):
        service = SimpleNamespace(connections=lambda workspace_id: [], engines=lambda: [])
        reader = ExistingProviderConnectionsReader(service)
        with self.assertRaises(TypeError):
            reader.engines(workspace_id=1)


if __name__ == "__main__":
    unittest.main()
