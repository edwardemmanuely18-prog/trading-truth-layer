/**
 * Compatibility entry point for the IEC institutional-system page.
 * Implementations and shared authentication/error handling live in api.ts.
 */
export { institutionalSystemConnectivityApi } from "./api";

export type {
    InstitutionalSourceRole,
    InstitutionalApiAuthMode,
    InstitutionalSourceMetricDeclaration,
    InstitutionalSystemCreatePayload,
    InstitutionalSystemConfigurationUpdatePayload,
    InstitutionalSystemConfigurationUpdateResponse,
    InstitutionalApiCapabilities,
    InstitutionalSystemConnection,
    InstitutionalSystemListResponse,
    InstitutionalSystemTestResponse,
    InstitutionalSystemDiscoveryResponse,
    InstitutionalParentChildCatalogEntry,
    InstitutionalParentChildCatalogResponse,
    IECClaimAcquisitionRequest,
    IECClaimAcquisitionResponse,
    IECClaimAcquisitionRouteResult,
    IECClaimAcquisitionRequirementResult,
    IECGeneralClaimAcquisitionRequest,
    IECGeneralClaimAcquisitionResponse,
} from "./api";
