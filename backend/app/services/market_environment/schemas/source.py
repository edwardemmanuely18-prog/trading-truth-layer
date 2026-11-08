from pydantic import BaseModel, ConfigDict
from typing import Any

class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    source_code: str
    source_name: str
    authority_class: str
    producer_authority: str | None = None
    base_url: str
    documentation_url: str
    authentication_type: str
    licensing_class: str
    terms_url: str | None = None
    enabled: bool
    source_metadata: dict[str, Any]

from pydantic import Field, field_validator
import re

class ConnectorUpdate(BaseModel):
    enabled: bool | None = None
    licensing_status: str | None = Field(default=None, max_length=32)
    configuration: dict[str, Any] | None = None
    credential_env_names: list[str] | None = None

    @field_validator("licensing_status")
    @classmethod
    def validate_licensing_status(cls, value):
        if value is None: return value
        token=value.strip().upper()
        allowed={"PUBLIC","LICENSED_INTERNAL_USE","LICENSED_RESEARCH","ENTITLEMENT_REQUIRED","REVIEW_REQUIRED"}
        if token not in allowed: raise ValueError(f"licensing_status must be one of {sorted(allowed)}")
        return token

    @field_validator("credential_env_names")
    @classmethod
    def validate_env_names(cls, values):
        if values is None: return values
        pattern=re.compile(r"^[A-Z][A-Z0-9_]{1,127}$")
        if any(not pattern.fullmatch(value) for value in values):
            raise ValueError("credential_env_names must contain environment variable names, never secret values")
        if len(values)!=len(set(values)): raise ValueError("credential_env_names must be unique")
        return values

    @field_validator("configuration")
    @classmethod
    def reject_secrets(cls, value):
        if value is None: return value
        forbidden={"api_key","apikey","token","password","secret","authorization","client_secret","headers","auth","credential","credentials"}
        def walk(obj):
            if isinstance(obj,dict):
                for key,item in obj.items():
                    lowered=str(key).strip().lower()
                    if lowered in forbidden or any(token in lowered for token in ("api_key", "access_key", "client_secret", "password", "token", "secret", "authorization", "credential")):
                        raise ValueError("Connector configuration must not contain credentials; use environment variables")
                    walk(item)
            elif isinstance(obj,list):
                for item in obj: walk(item)
        walk(value)
        return value
