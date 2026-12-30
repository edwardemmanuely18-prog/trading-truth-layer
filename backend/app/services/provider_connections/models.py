"""
Trading Truth Layer (TTL)
Provider Connections
Canonical Models
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel
class ConnectionStatus(str, Enum):
    CREATED="created"; WAITING_FOR_BRIDGE="waiting_for_bridge"; CONNECTING="connecting"; CONNECTED="connected"; SYNCHRONIZING="synchronizing"; DISCONNECTED="disconnected"; FAILED="failed"
class ConnectionEnvironment(str, Enum):
    DEMO="demo"; LIVE="live"; SANDBOX="sandbox"; PAPER="paper"
class ConnectionHealth(str, Enum):
    HEALTHY="healthy"; WARNING="warning"; ERROR="error"; UNKNOWN="unknown"
@dataclass(slots=True)
class ConnectionStatistics:
    synchronization_count:int=0; successful_synchronizations:int=0; failed_synchronizations:int=0; evidence_packages:int=0; last_synchronization:datetime|None=None
@dataclass(slots=True)
class ProviderConnection:
    id:str; workspace_id:int; connection_name:str; provider:str; engine:str; environment:ConnectionEnvironment; configuration:dict[str,Any]=field(default_factory=dict); status:ConnectionStatus=ConnectionStatus.CREATED; health:ConnectionHealth=ConnectionHealth.UNKNOWN; verified:bool=False; connected:bool=False; created_at:datetime=field(default_factory=datetime.utcnow); updated_at:datetime=field(default_factory=datetime.utcnow); statistics:ConnectionStatistics=field(default_factory=ConnectionStatistics)
@dataclass(slots=True)
class RuntimeConnection:
    connection:ProviderConnection; provider:Any
    @property
    def id(self)->str:return self.connection.id
class DesktopConnectionCreateResponse(BaseModel):
    id: str
    provider: str
    connection_name: str
    status: str
    synchronization_profile: str
    created_at: datetime
    bridge_required: bool = False
    bridge_mode: str | None = None
    bridge_pairing_state: str = "not_applicable"
    bridge_name: str | None = None
    bridge_version: str | None = None
    bridge_download_url: str | None = None
    bridge_endpoint: str | None = None
    local_port: int | None = None
    client_id: int | None = None
    bridge_pairing_token: str | None = None
class ProviderConnectionStatisticsResponse(BaseModel):
    synchronization_count:int; successful_synchronizations:int; failed_synchronizations:int; evidence_packages:int; last_synchronization:datetime|None
class ProviderConnectionDetailResponse(BaseModel):
    id: str
    workspace_id: int
    connection_name: str
    provider: str
    engine: str
    environment: str
    status: str
    health: str
    verified: bool
    connected: bool
    created_at: datetime
    updated_at: datetime
    statistics: ProviderConnectionStatisticsResponse
    provider_source_context_id: str | None = None
    bridge_required: bool = False
    bridge_mode: str | None = None
    bridge_name: str | None = None
    bridge_version: str | None = None
    bridge_pairing_state: str = "not_applicable"
    bridge_download_url: str | None = None
    bridge_endpoint: str | None = None
    bridge_local_port: int | None = None
    bridge_client_id: int | None = None
    desktop_agent_binding: dict[str, Any] | None = None
class DesktopConnectionTestResponse(BaseModel):
    success:bool; message:str
class DesktopConnectionVerificationResponse(BaseModel):
    provider:str; verified:bool; checks:list[dict[str,Any]]; error:str|None=None; snapshot:dict[str,Any]|None=None
__all__=["ConnectionStatus","ConnectionEnvironment","ConnectionHealth","ConnectionStatistics","ProviderConnection","RuntimeConnection","DesktopConnectionCreateResponse","DesktopConnectionTestResponse","ProviderConnectionStatisticsResponse","ProviderConnectionDetailResponse","DesktopConnectionVerificationResponse"]
