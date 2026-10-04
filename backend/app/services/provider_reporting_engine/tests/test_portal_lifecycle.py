from types import SimpleNamespace
from pathlib import Path
import tempfile

from provider_reporting_engine.engine import ProviderReportingEngine
from provider_reporting_engine.models import AcquisitionMethod, ReportRequest
from provider_reporting_engine.registry import reporting_provider_registry

class Resolver:
    def __init__(self, conn): self.conn = conn
    def resolve(self, connection_id): return self.conn

class UEA:
    def synchronize_batch(self, raw): return {"count": len(raw)}

def test_portal_export_runs_common_lifecycle():
    conn = SimpleNamespace(
        id="pc1", provider="MetaTrader 5", workspace_id=1,
        configuration={"credentials": {"account": "5053586340"}},
    )
    engine = ProviderReportingEngine(
        registry=reporting_provider_registry,
        connection_resolver=Resolver(conn),
        uea_synchronizer=UEA(),
    )
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "mt5_report.csv"
        p.write_text("account,balance\n5053586340,1000\n", encoding="utf-8")
        request = ReportRequest(
            connection_id="pc1", provider_id="mt5", report_id="mt5_trading_report",
            workspace_id=1, acquisition_method=AcquisitionMethod.PORTAL_EXPORT,
            account_id="5053586340", parameters={"artifact_path": str(p)},
        )
        session, package, result = engine.acquire(request)
        assert session.status.value == "SYNCHRONIZED"
        assert package.evidence
        assert package.evidence[0].artifact_hash
        assert package.evidence[0].source_authority == "METATRADER_5_PORTAL_REPORT"
        assert result["count"] == len(package.evidence)
