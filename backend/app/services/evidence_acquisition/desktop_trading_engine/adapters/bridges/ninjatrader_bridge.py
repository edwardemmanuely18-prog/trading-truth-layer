"""Trading Truth Layer (TTL) NinjaTrader native bridge client.

Thin HTTP client for the authenticated localhost NinjaTrader AddOn bridge.
Provider Reporting remains downstream of this transport layer.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests


class NinjaTraderBridgeError(RuntimeError):
    """Raised when the native NinjaTrader bridge cannot satisfy a request."""


@dataclass
class NinjaTraderBridge:
    base_url: str = "http://127.0.0.1:17843"
    timeout: float = 10.0
    api_key: Optional[str] = None
    account_id: Optional[str] = None
    account_name: Optional[str] = None
    live_ingest_url: Optional[str] = None
    live_ingest_token: Optional[str] = None

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")
        self.session = requests.Session()
        if self.api_key:
            self.session.headers.update({"Authorization": f"Bearer {self.api_key}"})

    @classmethod
    def from_environment(cls) -> "NinjaTraderBridge":
        return cls(
            base_url=os.getenv("NINJATRADER_BRIDGE_URL", "http://127.0.0.1:17843"),
            timeout=float(os.getenv("NINJATRADER_BRIDGE_TIMEOUT", "10")),
            api_key=os.getenv("NINJATRADER_BRIDGE_API_KEY"),
            account_id=os.getenv("NINJATRADER_ACCOUNT_ID"),
            account_name=os.getenv("NINJATRADER_ACCOUNT_NAME"),
            live_ingest_url=os.getenv("TTL_LIVE_INGEST_URL"),
            live_ingest_token=os.getenv("TTL_LIVE_INGEST_TOKEN"),
        )

    def connect(self) -> None:
        result = self.health()
        if not result.get("ok"):
            raise NinjaTraderBridgeError(f"NinjaTrader bridge is not ready: {result}")

    def disconnect(self) -> None:
        self.session.close()

    def is_connected(self) -> bool:
        try:
            return bool(self.health().get("ok"))
        except Exception:
            return False

    def health(self) -> Dict[str, Any]: return self._get_json("/health")
    def diagnostics(self) -> Dict[str, Any]: return self._get_json("/diagnostics")
    def accounts(self) -> List[Dict[str, Any]]:
        data = self._get_json("/accounts")
        return data if isinstance(data, list) else []

    def snapshot(self) -> Any: return self._get_json("/snapshot", self._account_query())

    def account(self) -> Optional[Dict[str, Any]]:
        accounts = self.accounts()
        # An explicit account selection is authoritative. Never silently fall
        # back to another account when the configured identity is unavailable.
        if self.account_id or self.account_name:
            selected = self._select_accounts(accounts)
            return dict(selected[0]) if selected else None
        connected = [a for a in accounts if str(a.get("connection_status", "")).strip().lower() == "connected"]
        external = [a for a in connected if str(a.get("provider", "")).strip().lower() not in {"simulator", "playback"}]
        if external: return dict(external[0])
        if connected: return dict(connected[0])
        return dict(accounts[0]) if accounts else None

    def financial(self) -> Any:
        account = self.account()
        if not isinstance(account, dict): return None
        q = {"accountId": str(account.get("account_id"))} if account.get("account_id") is not None else {"accountName": str(account.get("account_name"))}
        snap = self._get_json("/snapshot", q)
        selected = self._select_snapshot_accounts(snap)
        return selected[0].get("financial") if selected else None

    def terminal(self) -> Dict[str, Any]:
        h = self.health()
        return {"provider":"NinjaTrader","version":h.get("provider_version"),"bridge_version":h.get("bridge_version")}

    def user(self) -> Optional[Dict[str, Any]]:
        a=self.account()
        return {"id":a.get("account_id"),"name":a.get("primary_user")} if a else None

    def broker(self) -> Optional[Dict[str, Any]]:
        a=self.account(); return {"name":a.get("provider")} if a else None

    def server(self) -> Optional[Dict[str, Any]]:
        a=self.account()
        return {"name":a.get("provider"),"connection_status":a.get("connection_status"),"provider":a.get("provider")} if a else None

    def symbols(self) -> List[Any]: return []
    def prices(self) -> List[Any]: return []
    def orders(self) -> List[Dict[str, Any]]: return self._get_json("/orders", self._account_query())
    def executions(self) -> List[Dict[str, Any]]: return self._get_json("/executions", self._account_query())
    def positions(self) -> List[Dict[str, Any]]: return self._get_json("/positions", self._account_query())
    def history(self) -> Dict[str, Any]: return self._get_json("/history", self._account_query())
    def activity(self) -> List[Dict[str, Any]]: return self._get_json("/activity", self._account_query())

    def trades(self) -> List[Dict[str, Any]]:
        data = self.trade_performance()
        records = data.get("records") if isinstance(data, dict) else None
        return records if isinstance(records, list) else []

    def trade_capture_status(self) -> Dict[str, Any]:
        return self._get_json("/trade-capture-status", self._account_query())

    def trade_performance(self) -> Dict[str, Any]:
        data = self._get_json("/trade-performance", self._account_query())
        if not isinstance(data, dict):
            raise NinjaTraderBridgeError("NinjaTrader trade-performance endpoint returned a non-object response")
        return data

    def performance(self) -> Dict[str, Any]: return self._get_json("/performance", self._account_query())
    def analysis(self) -> Dict[str, Any]: return self._get_json("/analysis", self._account_query())
    def graph(self) -> Dict[str, Any]: return self._get_json("/graph", self._account_query())

    def publish_snapshot(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not self.live_ingest_url: return None
        headers={"Content-Type":"application/json"}
        if self.live_ingest_token: headers["Authorization"]=f"Bearer {self.live_ingest_token}"
        r=requests.post(self.live_ingest_url,json=payload,headers=headers,timeout=self.timeout)
        r.raise_for_status()
        if not r.content: return {"status_code":r.status_code}
        try: return r.json()
        except ValueError: return {"status_code":r.status_code,"text":r.text}

    def _account_query(self)->Dict[str,str]:
        if self.account_id: return {"accountId":str(self.account_id)}
        if self.account_name: return {"accountName":str(self.account_name)}
        return {}

    def _get_json(self,path:str,params:Optional[Dict[str,str]]=None)->Any:
        url=f"{self.base_url}{path}"
        try: r=self.session.get(url,params=params or {},timeout=self.timeout)
        except requests.RequestException as exc: raise NinjaTraderBridgeError(f"NinjaTrader bridge request failed: {url}: {exc}") from exc
        if r.status_code>=400: raise NinjaTraderBridgeError(f"NinjaTrader bridge returned HTTP {r.status_code}: {r.text[:500]}")
        try: return r.json()
        except ValueError as exc: raise NinjaTraderBridgeError(f"NinjaTrader bridge returned invalid JSON from {url}") from exc

    def _select_accounts(self,accounts:List[Dict[str,Any]])->List[Dict[str,Any]]:
        if self.account_id: return [a for a in accounts if str(a.get("account_id"))==str(self.account_id)]
        if self.account_name: return [a for a in accounts if str(a.get("account_name","")).lower()==self.account_name.lower()]
        return accounts

    def _select_snapshot_accounts(self,snapshot:Any)->List[Dict[str,Any]]:
        if not isinstance(snapshot,list): return []
        selected=[]
        for item in snapshot:
            a=item.get("account",{}) if isinstance(item,dict) else {}
            if self.account_id and str(a.get("account_id"))!=str(self.account_id): continue
            if self.account_name and str(a.get("account_name","")).lower()!=self.account_name.lower(): continue
            selected.append(item)
        if self.account_id or self.account_name:
            return selected
        return selected or snapshot

    def deals(self)->Dict[str,Any]:
        return {"supported":False,"data":[],"reason":"NinjaTrader native account evidence is represented by orders/executions/positions; a separate provider Deal object has not been established."}


def build_default_bridge()->NinjaTraderBridge: return NinjaTraderBridge.from_environment()

def build_bridge_from_connection_config(*,credentials:Optional[Dict[str,Any]]=None,environment:str="development")->NinjaTraderBridge:
    cfg=credentials or {}
    endpoint=cfg.get("bridge_endpoint") or cfg.get("endpoint") or os.getenv("NINJATRADER_BRIDGE_URL") or "http://127.0.0.1:17843"
    api_key=cfg.get("bridge_api_key") or cfg.get("api_key") or os.getenv("NINJATRADER_BRIDGE_API_KEY")
    account_id=cfg.get("account_id"); account_name=cfg.get("account_name")
    return NinjaTraderBridge(base_url=str(endpoint),timeout=float(cfg.get("timeout",10.0)),api_key=str(api_key) if api_key else None,account_id=str(account_id) if account_id not in (None,"") else None,account_name=str(account_name) if account_name not in (None,"") else None,live_ingest_url=cfg.get("live_ingest_url") or cfg.get("ttl_live_ingest_url") or os.getenv("TTL_LIVE_INGEST_URL"),live_ingest_token=cfg.get("live_ingest_token") or cfg.get("ttl_live_ingest_token") or os.getenv("TTL_LIVE_INGEST_TOKEN"))
