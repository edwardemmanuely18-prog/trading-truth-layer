from dataclasses import dataclass

@dataclass(frozen=True)
class LicensingDecision:
    permitted: bool
    status: str
    reason: str

def evaluate_licensing(licensing_class: str, connector_license_status: str | None = None) -> LicensingDecision:
    license_class=(licensing_class or "UNKNOWN").upper()
    connector_status=(connector_license_status or "UNCONFIRMED").upper()
    if license_class in {"PUBLIC","OPEN_GOVERNMENT"}: return LicensingDecision(True,"PUBLIC_ACCESS","Public access class; source terms must still be respected.")
    if license_class == "PUBLIC_WITH_TERMS": return LicensingDecision(True,"PUBLIC_ACCESS_SUBJECT_TO_TERMS","Public API access is permitted subject to the provider terms, attribution and reuse restrictions.")
    if connector_status in {"LICENSED_INTERNAL_USE","LICENSED_RESEARCH"}: return LicensingDecision(True,connector_status,"Connector marked licensed for the configured use.")
    return LicensingDecision(False,"ENTITLEMENT_REQUIRED","No confirmed entitlement for this data class and use.")
