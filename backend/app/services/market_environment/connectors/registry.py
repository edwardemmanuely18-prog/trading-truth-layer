from .fred import FREDConnector
from .treasury import TreasuryConnector
from .bls import BLSConnector
from .bea import BEAConnector
from .ny_fed import NYFedConnector
from .ofr import OFRConnector
from .ecb import ECBConnector
from .bis import BISConnector
from .eia import EIAConnector
from .cboe import CBOEConnector
from .base import ConnectorError

CONNECTORS = {c.source_code: c for c in (FREDConnector,TreasuryConnector,BLSConnector,BEAConnector,NYFedConnector,OFRConnector,ECBConnector,BISConnector,EIAConnector,CBOEConnector)}
def build_connector(source_code: str):
    key=source_code.strip().upper()
    try: return CONNECTORS[key]()
    except KeyError as exc: raise ConnectorError(f"No connector registered for source code {key}.") from exc
