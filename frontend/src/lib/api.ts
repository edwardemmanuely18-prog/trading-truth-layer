// Browser requests are intentionally same-origin and proxied by Next.js.
// No browser access token is stored or attached to API requests.
export const API_BASE_URL = "";
const DEV_USER_ID: number | null = null;
const ACTIVE_WORKSPACE_STORAGE_KEY = "ttl_active_workspace_id";

import { shouldCoalesceApiGet } from "./iis-actor-session-request-policy";
import { classifyUnexpectedApiResponse } from "./api-response-diagnostics";
import {
  getWorkspaceEvidenceUpdateFromRequest,
  publishWorkspaceEvidenceUpdatedFromRequest,
} from "./evidence-acquisition-events";
import type {
    WorkspaceEntitlements,
} from "./entitlements";

const inflightRequests = new Map<
  string,
  Promise<any>
>();

export function getStoredActiveWorkspaceId(): number | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(ACTIVE_WORKSPACE_STORAGE_KEY);
  if (!raw) return null;

  const parsed = Number(raw);
  return Number.isNaN(parsed) ? null : parsed;
}

export function setStoredActiveWorkspaceId(workspaceId: number | null) {
  if (typeof window === "undefined") return;

  if (workspaceId === null || workspaceId === undefined) {
    window.localStorage.removeItem(ACTIVE_WORKSPACE_STORAGE_KEY);
    return;
  }

  window.localStorage.setItem(ACTIVE_WORKSPACE_STORAGE_KEY, String(workspaceId));
}

export function clearStoredActiveWorkspaceId() {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(ACTIVE_WORKSPACE_STORAGE_KEY);
}

export type AuthUser = {
  id: number;
  email: string;
  name: string;
  role: string;
  email_verified: boolean;
};

export type AuthWorkspace = {
  workspace_id: number;
  workspace_name: string;
  workspace_role: string;
};

export type AuthResponse = {
  status?: string;
  message?: string;
  mfa_required?: boolean;
  mfa_setup_required?: boolean;
  passkey_available?: boolean;
  totp_available?: boolean;
  challenge_token?: string;
  user?: AuthUser;
  workspaces?: AuthWorkspace[];
  recovery_codes?: string[];
  recovery_codes_notice?: string;
};

export type MeResponse = {
  user: AuthUser;
  workspaces: AuthWorkspace[];
};

export type RegistrationTermsRequirement = {
  document_key: "terms_of_service";
  title: string;
  version: string;
  content_sha256: string;
  locale: string;
  lifecycle_status: string;
  effective_at: string | null;
  acceptance_type: "AGREEMENT";
  acceptance_context: "registration";
};

export type RegistrationRequirementsResponse = {
  registration_enabled: boolean;
  required_acceptances: RegistrationTermsRequirement[];
  blocked_reason_code: string | null;
  message: string | null;
};

export type RegisterTermsAcceptancePayload = {
  document_key: "terms_of_service";
  version: string;
  content_sha256: string;
  accepted: true;
};

export type RegisterPayload = {
  email: string;
  name: string;
  password: string;
  workspace_name?: string;
  billing_plan_key?: "professional" | "firm" | "institutional";
  billing_interval?: "month" | "year";
  age_confirmed: true;
  terms_acceptance: RegisterTermsAcceptancePayload;
};

export type LoginPayload = {
  email: string;
  password: string;
};

export type ForgotPasswordPayload = {
  email: string;
};

export type ResendVerificationPayload = {
  email: string;
};

export type ResetPasswordPayload = {
  token: string;
  password: string;
  password_confirmation: string;
};

export type TemporalEventProvenance = {
  status: "CAPTURED" | "LEGACY_UNVERIFIED" | "NOT_PRESENT";
  canonical_utc: string | null;
  source_value: string | null;
  source_timezone: string | null;
  source_offset_seconds: number | null;
  precision: string | null;
  precision_digits?: number | null;
  time_basis: string;
};

export type Trade = {
  id: number;
  workspace_id?: number;
  member_id: number;
  symbol: string;
  side: string;
  opened_at: string;
  closed_at?: string | null;
  opened_at_temporal?: TemporalEventProvenance;
  closed_at_temporal?: TemporalEventProvenance;
  temporal_provenance_status?: "CAPTURED" | "LEGACY_UNVERIFIED";
  ingested_at_utc?: string | null;
  entry_price: number;
  exit_price?: number | null;
  quantity: number;
  net_pnl?: number | null;
  currency: string;
  tags?: string[];
  strategy_tag?: string | null;
  source_system?: string | null;
};

export type VerifyClaimResult = {
  claim_id: number;
  workspace_id: number;
  name: string;
  status: string;
  visibility: string;
  claim_hash: string;
  stored_trade_set_hash?: string | null;
  recomputed_trade_set_hash?: string | null;
  integrity: "valid" | "compromised" | "unlocked";
  version_number?: number | null;
  root_claim_id?: number | null;
  parent_claim_id?: number | null;
  published_at?: string | null;
  verified_at?: string | null;
  locked_at?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  public_view_path: string;
  verify_path: string;
};

export type VerifyPayloadV7 = {
  payload_version: string;

  issuer: {
    id?: number;
    name: string;
    type?: string;
    network: string;
    endpoint_kind?: string;
  };

  network_identity: {
    claim_hash: string;
    claim_id: number;
    workspace_id: number;
    verify_path: string;
    public_view_path: string;
    exposure_level: VerificationExposureLevel;
  };

  verification_record: {
    name: string;
    status: string;
    visibility: string;
    version_number?: number | null;
    root_claim_id?: number | null;
    parent_claim_id?: number | null;
  };

  scope: {
    period_start?: string | null;
    period_end?: string | null;
    included_trade_count: number;
    excluded_trade_count: number;
    included_member_ids: number[];
    included_symbols: string[];
  };

  integrity_record: {
    status: string;
    is_valid: boolean;
    stored_trade_set_hash?: string | null;
    recomputed_trade_set_hash?: string | null;
  };

  lifecycle: {
    verified_at?: string | null;
    published_at?: string | null;
    locked_at?: string | null;
  };

  proof_summary: {
    claim_hash: string;
    trade_set_hash?: string | null;
    integrity_status: string;
    integrity_valid: boolean;
    canonical: boolean;
    portable: boolean;
    api_addressable: boolean;
  };

  portable_capabilities?: {
    canonical?: boolean;
    portable?: boolean;
    api_addressable?: boolean;
  };

  // keep legacy fields (important!)
  claim_id: number;
  workspace_id: number;
  name: string;
  status: string;
  visibility: string;
  claim_hash: string;
  public_view_path: string;
  verify_path: string;
};

export interface BrokerConnection {
  id: number;

  provider: string;

  connection_name: string;

  connection_status: string;

  verification_status: string;

  account_environment: string;

  sync_status: string;

  trust_tier: string;

  account_id?: string;

  account_name?: string;

  last_sync_at?: string;

  verified_at?: string;
}

export interface BrokerAdapter {
  id: number;
  provider: string;
  display_name: string;
  adapter_type: string;
  trust_tier: string;
  supports_live_sync: boolean;
  supports_historical_import: boolean;
  status: string;
}

export interface VerifyBrokerConnectionPayload {
  connection_id: number;

  login?: string;
  password?: string;
  server?: string;

  api_key?: string;
  api_secret?: string;

  host?: string;
  port?: number;
  client_id?: number;

  flex_query_id?: string;
  flex_token?: string;
}


export type ImportBatchTemporalBasis = {
  status: "TIME_BASIS_NOT_CAPTURED";
  canonical_utc: null;
  source_timezone: null;
  time_basis: "NOT_RECORDED";
};

export interface ImportJob {
  id: number;

  adapter_provider: string;

  filename: string;

  file_type: string;

  status: string;

  records_detected: number;

  imported_records: number;

  created_at: string;
}

export interface SyncJob {
  id: number;
  provider: string;
  sync_type: string;
  status: string;
  records_processed: number;
  records_imported: number;
  error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
}

export interface EvidenceRecord {
  trade_id: number;

  symbol: string;

  side: string;

  source_system?: string;

  import_source?: string;

  import_job_id?: number;

  broker_connection_id?: number;

  broker_account_id?: string;

  verification_state?: string;

  evidence_trust_tier?: string;

  raw_trade_hash?: string;

  ingestion_timestamp?: string;
}

export interface IntegrityRecord {
  trade_id: number;

  symbol: string;

  verification_state: string | null;

  evidence_trust_tier: string | null;

  integrity_type?: string;

  import_source: string | null;

  import_job_id: number | null;

  broker_connection_id: number | null;

  broker_account_id: string | null;

  broker_trade_id: string | null;

  raw_trade_hash: string | null;

  trade_fingerprint: string | null;

  ingestion_timestamp: string | null;
}

export interface WorkspaceSnapshot {

    health_score: number;

    health_state: string;

    trust_state: string;

    governance_state: string;

    active_alerts: number;

    services: {

        evidence_engine: string;

        verification_engine: string;

        report_engine: string;

        trust_layer: string;

        governance_engine: string;

    };

}

export async function getIntegrityRegistry(
  workspaceId: number
): Promise<IntegrityRecord[]> {

  return apiFetch(
    `/api/workspaces/${workspaceId}/evidence-registry`
  );

}

export type ImportBatch = {
  id: number;
  workspace_id: number;
  filename: string;
  source_type: string;
  rows_received: number;
  rows_imported: number;
  rows_rejected: number;
  rows_skipped_duplicates: number;
  created_at?: string | null;
  created_at_temporal?: ImportBatchTemporalBasis;
};

export type ImportSourceType =
  | "auto"
  | "csv"
  | "mt5"
  | "ibkr";

export type ImportCsvResult = {
  workspace_id: number;
  filename: string;
  format_type?: string;
  rows_received: number;
  rows_imported: number;
  rows_rejected: number;
  rows_skipped_duplicates: number;
  errors?: string[];
};

export type DashboardResponse = {
  workspace_id: number;
  workspace_name: string;
  member_count: number;
  trade_count: number;
  claim_count: number;
};

export type InstitutionalDashboardResponse = {
  workspace_id: number;

  workspace: {
    member_count: number;
    trade_count: number;
    claim_count: number;
  };

  claims: {
    draft: number;
    verified: number;
    published: number;
    locked: number;
  };

  workflow: {
    import_complete: boolean;
    claim_created: boolean;
    verification_started: boolean;
    published: boolean;
    locked: boolean;
  };

  governance: {
    utilization: number;
    status: string;
    effective_plan_code: string;
  };

  import_health: {
    rows_received: number;
    rows_imported: number;
    rows_rejected: number;
    rows_duplicates: number;

    duplicate_ratio: number;
    rejection_ratio: number;
  };

  strategy_analytics: {
    strategy_count: number;

    best_strategy?: {
      tag: string;
      trade_count: number;
      net_pnl: number;
      avg_pnl: number;
      win_rate: number;
      avg_win: number;
      avg_loss: number;
      expectancy: number;
    };

    strategies: any[];
  };

  trading_metrics: any;

  executive: {
    active_alerts: number;
    integrity_health: string;
    verification_coverage: number;
  };
};

export type PlanBilling = {
  monthly_price_usd?: number | null;
  annual_price_usd?: number | null;

  /*
    Backward compatibility layer.
    Legacy plan responses still expose these keys.
  */
  monthly?: number | null;
  annual?: number | null;

  currency?: string | null;
  billing_interval?: string | null;
  stripe_price_lookup_key_monthly?: string | null;
  stripe_price_lookup_key_annual?: string | null;
};

export type PlanDetail = {
  code: string;
  name: string;
  description: string;
  recommended_for: string[];
  billing: PlanBilling;
};

export type WorkspacePlanDetail = PlanDetail;

export type WorkspaceSettings = {
  workspace_id: number;
  name: string;
  description?: string | null;
  billing_email?: string | null;
  plan_code: string;
  billing_status: string;
  billing_provider?: string | null;
  stripe_customer_id?: string | null;
  stripe_subscription_id?: string | null;
  paddle_customer_id?: string | null;
  paddle_subscription_id?: string | null;
  paddle_transaction_id?: string | null;
  paddle_price_id?: string | null;
  subscription_current_period_end?: string | null;
  limits: {
    claim_limit: number;
    trade_limit: number;
    member_limit: number;
    storage_limit_mb: number;
  };
  preferences?: {

      timezone: string;

      language: string;

      currency: string;

      date_format: string;

      auto_refresh: boolean;

      auto_save: boolean;

  };
  plan_detail?: WorkspacePlanDetail;
  effective_plan_code: string;
  effective_plan_detail?: PlanDetail;
  effective_limits?: {
    claim_limit: number;
    trade_limit: number;
    member_limit: number;
    storage_limit_mb: number;
  };
  plan_governance?: {
    configured_plan_code: string;
    effective_plan_code: string;
    billing_status: string;
    paid_access_active: boolean;
    plan_mismatch: boolean;
    reason: string;
    message: string;
  };
  created_at?: string | null;
  updated_at?: string | null;
  is_internal: boolean;
};

export type WorkspacePlanSimulation = {
    workspace_id: number;

    current_plan: string;

    available_plans: {
        code: string;
        name: string;
        entitled: boolean;
        limitations: string[];
        capabilities: string[];
    }[];

    simulated_plan?: string | null;

    simulation_enabled: boolean;

    internal_workspace: boolean;
};

export type WorkspaceSettingsUpdatePayload = {

    name: string;

    description?: string | null;

    billing_email?: string | null;

    timezone: string;

    language: string;

    currency: string;

    date_format: string;

    auto_refresh: boolean;

    auto_save: boolean;

};

export type UsageDimension = {
  used: number;
  limit: number;
  ratio?: number | null;
  status?: "ok" | "near_limit" | "at_limit" | "over_limit" | "unlimited";
};

export type PlanCatalogItem = {
  code: string;
  name: string;
  description: string;
  limits: {
    claim_limit?: number;
    trade_limit?: number;
    member_limit?: number;
    storage_limit_mb?: number;

    /*
      Legacy compact keys still supported by normalization layer.
    */
    claims?: number;
    trades?: number;
    members?: number;
    storage_mb?: number;
  };
  recommended_for: string[];
  public_price_hint?: string;
  billing?: PlanBilling;
};

export type UpgradeRecommendation = {
  current_plan_code: string;
  effective_plan_code?: string;
  recommendation_basis_plan_code?: string;
  recommended_plan_code: string;
  recommended_plan_name: string;
  recommended_plan_is_distinct?: boolean;
  upgrade_required_now: boolean;
  upgrade_recommended_soon: boolean;
  billing_activation_recommended?: boolean;
  already_at_highest_tier?: boolean;
  breached_dimensions: string[];
  near_limit_dimensions: string[];
};

export type WorkspaceGovernance = {
  has_any_over_limit: boolean;
  has_any_at_limit: boolean;
  has_any_near_limit: boolean;
  upgrade_required_now: boolean;
  upgrade_recommended_soon: boolean;
  billing_activation_recommended?: boolean;
  configured_plan_code?: string;
  effective_plan_code?: string;
  paid_access_active?: boolean;
  plan_mismatch?: boolean;
  plan_mismatch_reason?: string;
  plan_mismatch_message?: string;
};

export type WorkspaceStripeReadiness = {
  has_customer_id: boolean;
  has_subscription_id: boolean;
  integration_status: string;
  billing_enabled?: boolean;
  secret_key_configured?: boolean;
  package_installed?: boolean;
};

export type WorkspaceUsageSummary = {
  workspace_id: number;

  plan_code: string;

  billing_status: string;

  effective_plan_code: string;

  limits?: {
    claims: number;
    trades: number;
    members: number;
    storage_mb: number;
  };

  usage?: {
    members: number;
    trades: number;
    active_trades?: number;
    claims: number;
    storage_mb: number;
  };

  metrics?: {
    used: number;
    consumed: number;
    ledger_count: number;
    limit: number;
    utilization: number;
  };

  diagnostics?: {
    resolved_plan_code?: string;

    raw_limit_columns?: {
      claim_limit?: number;
      trade_limit?: number;
      member_limit?: number;
      storage_limit_mb?: number;
    };

    defaults_for_resolved_plan?: {
      claims?: number;
      trades?: number;
      members?: number;
      storage_mb?: number;
    };
  };

  stripe_ready: WorkspaceStripeReadiness;

  governance?: WorkspaceGovernance;

  upgrade_recommendation?: UpgradeRecommendation;

  plan_catalog?: PlanCatalogItem[];

  configured_plan_detail?: PlanDetail;

  effective_plan_detail?: PlanDetail;
};

export type BillingDiagnostics = {
    stripe_package_installed?: boolean;
    stripe_billing_enabled?: boolean;
    billing_enabled?: boolean;
    secret_key_configured?: boolean;

    paddle_enabled?: boolean;
    api_key_configured?: boolean;
    paddle_price_id?: string;

    manual_billing_enabled?: boolean;

    price_lookup_key?: string;

    provider_ready?: boolean;

    checkout_ready?: boolean;

    portal_ready?: boolean;

    webhookConfigured?: boolean;

    enabled_features?: Record<string, boolean>;

    available_plans?: {
        code: string;
        name: string;
        description: string;
        pricing: {
            monthly: number;
            annual: number;
        };
        recommended_for: string[];
        commercial_services: string[];
        features: Record<string, boolean>;
    }[];
};

export type ManualPaymentDetails = {
  enabled?: boolean;
  payment_method?: string | null;
  account_name?: string | null;
  account_number?: string | null;
  bank_name?: string | null;
  phone_number?: string | null;
  notes?: string | null;
};

export type BillingCheckoutResponse = {
  mode: string;
  workspace_id: number;
  url?: string | null;
  checkout_url?: string | null;
  session_id?: string | null;
  transaction_id?: string | null;
  current_plan_code?: string;
  target_plan_code?: string;
  billing_cycle?: string;
  checkout_intent?: string;
  message?: string | null;
  stripe_customer_id?: string | null;
  stripe_price_id?: string | null;
  stripe_price_lookup_key?: string | null;
  paddle_price_id?: string | null;
  manual_payment_details?: ManualPaymentDetails;
  diagnostics?: BillingDiagnostics;
};

export type BillingPortalResponse = {
  workspace_id: number;

  mode?: string;

  provider?: string;

  url?: string | null;

  portal_url?: string | null;

  support_email?: string;

  message?: string |null;

  created_at?: string | null;

  manual_payment_details?: ManualPaymentDetails;
};

export type BillingInvoiceResponse = {

    invoice_available: boolean;

    invoice_url: string | null;

    provider?: string;

    invoice_number?: string;

    issued_at?: string;

    message?: string;

};

export type LegacyPublicPlanCatalogItemInput = {
  code?: unknown;
  name?: unknown;
  description?: unknown;
  recommended_for?: unknown;
  pricing?: unknown;
  monthly_price_usd?: unknown;
  annual_price_usd?: unknown;
  claims?: unknown;
  trades?: unknown;
  members?: unknown;
  storage_mb?: unknown;
  infrastructure?: unknown;
  commercial_services?: unknown;
  capacity_summary?: unknown;
  is_public?: unknown;
};

export type LegacyPublicPlanCatalogItem = {
  code: string;
  name: string;
  description: string;
  recommended_for: string[];
  pricing: {
    monthly: number;
    annual: number;
  };
  claims: number;
  trades: number;
  members: number;
  storage_mb: number;
  infrastructure: string[];
  commercial_services: string[];
  capacity_summary: unknown;
  is_public: boolean;
};

export type WorkspaceBillingFoundation = {
  workspace_id: number;
  plan_code: string;
  plan_name: string;
  effective_plan_code?: string;
  billing_status: string;
  billing_status_is_paid?: boolean;
  plan_mismatch?: boolean;
  billing_email?: string | null;
  billing_provider?: string | null;
  active_billing_provider?: string | null;
  billing_provider_label?: string | null;
  provider_customer_id?: string | null;
  provider_subscription_id?: string | null;
  provider_environment?: string | null;
  manual_billing_visible?: boolean;
  stripe_customer_id?: string | null;
  stripe_subscription_id?: string | null;
  paddle_customer_id?: string | null;
  paddle_subscription_id?: string | null;
  paddle_transaction_id?: string | null;
  paddle_price_id?: string | null;
  subscription_current_period_end?: string | null;
  prices: {
    monthly_price_usd?: number | null;
    annual_price_usd?: number | null;
  };
  stripe_ready: {
    has_customer_id: boolean;
    has_subscription_id: boolean;
    integration_status: string;
    billing_enabled?: boolean;
    secret_key_configured?: boolean;
    package_installed?: boolean;
  };
  paddle_ready?: {
    enabled: boolean;
    api_key_configured: boolean;
    webhook_secret_configured: boolean;
    has_customer_id: boolean;
    has_subscription_id: boolean;
    price_catalog_count: number;
    environment?: string | null;
  };
  manual_billing?: {
    enabled: boolean;
    ready: boolean;
    visible?: boolean;
    payment_method?: string | null;
  };
  manual_payment_details?: ManualPaymentDetails;
  public_plans?: Record<string, LegacyPublicPlanCatalogItemInput> | LegacyPublicPlanCatalogItemInput[];
  checkout_state: {
    can_start_checkout: boolean;
    mode: string;
    portal_available: boolean;
  };
};

export type WorkspaceMemberRole = "owner" | "operator" | "member" | "auditor";

export type WorkspaceMember = {
  workspace_id: number;
  user_id: number;
  email: string;
  name: string;
  global_role: string;
  workspace_role: string;
};

export interface WorkspaceGovernanceSnapshot {

  workspace: {
    id: number;
    name: string;
    plan: string;
  };

  capacity: {
    members: number;
    member_limit: number;
    utilization: number;
  };

  identity_summary: {
    owners: number;
    operators: number;
    auditors: number;
    members: number;
  };

  authority_distribution: {
    critical: number;
    high: number;
    medium: number;
    standard: number;
  };

  governance_health: {
    overall_score: number;

    owner: {
      score: number;
      healthy: boolean;
    };

    operator: {
      score: number;
      healthy: boolean;
    };

    auditor: {
      score: number;
      healthy: boolean;
    };

    invitation: {
      score: number;
      healthy: boolean;
      findings: {
        title: string;
        description: string;
        severity: string;
      }[];
    };
  };

  recommendations: {
    title: string;
    description: string;
    priority: string;
    action: string;
  }[];

  profiles: any[];

  governance_version?: string;

  generated_by?: string;

  snapshot_type?: string;
}

export type AdministrationV2DomainKey =
  | "dashboard"
  | "evidence_acquisition"
  | "evidence_registry"
  | "claim_operations"
  | "market_environment"
  | "trust_intelligence"
  | "iis"
  | "public_trust_layer"
  | "administration";

export type AdministrationV2AccessLevel = "no_access" | "read_only" | "operating";
export type AdministrationV2MembershipStatus = "active" | "suspended" | "revoked";
export type AdministrationV2ScopeKind =
  | "workspace" | "institution" | "fund" | "strategy" | "account"
  | "claim" | "investigation" | "record";
export type AdministrationV2ElevatedAction = "approve" | "verify" | "publish" | "lock" | "export" | "administer";

export type AdministrationV2EffectiveAuthorization = {
  workspace_id: number;
  membership_id: number;
  membership_status: AdministrationV2MembershipStatus;
  assignment_id: number;
  assignment_version: number;
  domain_access: Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;
  elevated_actions: Array<[AdministrationV2DomainKey, AdministrationV2ElevatedAction]>;
  resource_domain_access: Array<{ domain: AdministrationV2DomainKey; scope_kind: string; resource_kind: string; resource_id: string; access_level: AdministrationV2AccessLevel }>;
  resource_scoped_actions: Array<[AdministrationV2DomainKey, AdministrationV2ElevatedAction, string, string, string]>;
  capabilities: string[];
};

export type AdministrationV2ScopeInput = {
  scope_kind: AdministrationV2ScopeKind;
  resource_kind?: string | null;
  resource_id?: string | null;
  domain?: AdministrationV2DomainKey | null;
  effective_at?: string | null;
  expires_at?: string | null;
};

export type AdministrationV2ElevatedRequest = {
  domain: AdministrationV2DomainKey;
  action: AdministrationV2ElevatedAction;
  scope?: AdministrationV2ScopeInput;
  reason: string;
  expires_at?: string | null;
};

export type AdministrationV2MemberAccess = {
  assignment_id: number | null;
  assignment_version: number | null;
  assignment_status: string | null;
  assignment_source?: string | null;
  baseline_code?: string | null;
  created_by_user_id?: number | null;
  created_at?: string | null;
  starts_at?: string | null;
  expires_at?: string | null;
  reason?: string | null;
  configured_domain_access?: Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;
  domain_access: Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;
  domain_grants: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel; status: string; scope?: any }>;
  scopes: Array<any>;
  elevated_permissions: Array<{
    id: number;
    domain: AdministrationV2DomainKey;
    action: AdministrationV2ElevatedAction;
    status: string;
    reason: string;
    requested_by_user_id?: number | null;
    approved_by_user_id?: number | null;
    granted_by_user_id?: number | null;
    decided_by_user_id?: number | null;
    decided_at?: string | null;
    decision_reason?: string | null;
    revoked_at?: string | null;
    revocation_reason?: string | null;
    scope?: any;
    requested_at?: string | null;
    expires_at?: string | null;
  }>;
  profile_version_id?: number | null;
  profile?: { profile_id: number; profile_name: string; profile_code: string; profile_type: string; profile_version_id: number; version_number: number; version_status: string } | null;
};

export type WorkspaceMemberV2 = {
  workspace_id: number;
  membership_id: number;
  user_id: number;
  email: string;
  name: string;
  organizational_designation?: string | null;
  department?: string | null;
  membership_description?: string | null;
  membership_status: AdministrationV2MembershipStatus;
  status_reason?: string | null;
  membership_version: number;
  activated_at?: string | null;
  suspended_at?: string | null;
  revoked_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  access: AdministrationV2MemberAccess;
};

export type WorkspaceInviteV2 = {
  id: number;
  workspace_id: number;
  email: string;
  role: string;
  status: string;
  invitation_status: string;
  full_name?: string | null;
  organizational_designation?: string | null;
  department?: string | null;
  membership_description?: string | null;
  configuration_version: number;
  invited_by_user_id?: number | null;
  accepted_by_user_id?: number | null;
  created_at?: string | null;
  sent_at?: string | null;
  expires_at?: string | null;
  accepted_at?: string | null;
  revoked_at?: string | null;
  token?: string;
  invite_link_path?: string;
  proposed_access?: AdministrationV2MemberAccess;
};

export type WorkspaceMemberInviteV2Input = {
  email: string;
  role?: "member";
  full_name?: string | null;
  organizational_designation?: string | null;
  department?: string | null;
  membership_description?: string | null;
  expires_in_days?: number;
  // New invitations require one published access profile. Legacy matrix fields
  // remain in the transport type for compatibility but are rejected by the V2 route.
  profile_version_id?: number | null;
  profile_overrides?: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel }>;
  domain_access?: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel }>;
  scopes?: AdministrationV2ScopeInput[];
  elevated_permissions?: AdministrationV2ElevatedRequest[];
};

export type WorkspaceMemberAccessReplaceV2Input = {
  expected_assignment_id: number;
  expected_assignment_version: number;
  domain_access: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel }>;
  reason: string;
};

export type WorkspaceMemberAccessChangeResult = WorkspaceMemberV2 & {
  access_change: {
    changed: boolean;
    previous_assignment_id: number;
    new_assignment_id: number;
    assignment_version: number;
    revoked_elevated_permissions: number;
    elevated_permissions_require_fresh_approval: boolean;
  };
};

export type AdministrationV2ProfileVersion = {
  id: number;
  version_key: string;
  version_number: number;
  status: "draft" | "published" | "retired" | string;
  change_reason?: string | null;
  content_hash?: string | null;
  created_by_user_id?: number | null;
  published_by_user_id?: number | null;
  retired_by_user_id?: number | null;
  retired_reason?: string | null;
  created_at?: string | null;
  published_at?: string | null;
  retired_at?: string | null;
  domain_access: Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;
  domain_grant_count: number;
};

export type AdministrationV2AccessProfile = {
  id: number;
  profile_key: string;
  workspace_id?: number | null;
  profile_type: "system" | "custom";
  profile_code: string;
  name: string;
  description?: string | null;
  status: "active" | "archived";
  created_by_user_id?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  archived_at?: string | null;
  archived_by_user_id?: number | null;
  archive_reason?: string | null;
  latest_version?: AdministrationV2ProfileVersion | null;
  versions: AdministrationV2ProfileVersion[];
};

export type AdministrationV2PermissionArchitecture = {
  workspace_id: number;
  can_approve_elevated_permissions?: boolean;
  commercial_role_model?: "owner_only" | "standard_profiles" | "governed_roles" | "institutional_governance" | null;
  domains: Array<{
    key: AdministrationV2DomainKey;
    label: string;
    description: string;
    base_levels: Array<{ key: AdministrationV2AccessLevel; label: string; meaning: string }>;
    operating_actions: string[];
    boundary: string;
  }>;
  actions: Array<{ key: string; label: string; class: string; description: string }>;
  elevated_permissions: Array<{ key: AdministrationV2ElevatedAction; label: string; description: string }>;
  principles: string[];
};

export type AdministrationV2MemberAssignmentHistory = {
  assignment_id: number;
  assignment_version: number;
  assignment_status: string;
  assignment_source: string;
  profile_version_id?: number | null;
  profile?: { profile_id: number; profile_name: string; profile_code: string; profile_type: string; profile_version_id: number; version_number: number; version_status: string } | null;
  domain_access: Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;
  domain_grants: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel; grant_source: string; status: string; scope?: AdministrationV2ScopeInput | null }>;
  elevated_permissions: Array<{ domain: AdministrationV2DomainKey; action: AdministrationV2ElevatedAction; status: string; reason: string; scope?: AdministrationV2ScopeInput | null; expires_at?: string | null }>;
  reason?: string | null;
  created_by_user_id?: number | null;
  approved_by_user_id?: number | null;
  created_at?: string | null;
  starts_at?: string | null;
  expires_at?: string | null;
};

export type AdministrationV2MemberAccessAssignment = {
  workspace_id: number;
  membership_id: number;
  user_id: number;
  name: string;
  email: string;
  organizational_designation?: string | null;
  department?: string | null;
  membership_status: AdministrationV2MembershipStatus;
  assignment_id?: number | null;
  assignment_version?: number | null;
  assignment_status?: string | null;
  assignment_source?: string | null;
  profile_version_id?: number | null;
  profile?: { profile_id: number; profile_name: string; profile_code: string; profile_type: string; profile_version_id: number; version_number: number } | null;
  domain_access: Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;
  domain_grants: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel; grant_source: string; status: string; scope?: AdministrationV2ScopeInput | null }>;
  elevated_permissions: Array<{
    id: number;
    domain: AdministrationV2DomainKey;
    action: AdministrationV2ElevatedAction;
    status: string;
    reason: string;
    requested_by_user_id?: number | null;
    approved_by_user_id?: number | null;
    granted_by_user_id?: number | null;
    decided_by_user_id?: number | null;
    decided_at?: string | null;
    decision_reason?: string | null;
    revoked_at?: string | null;
    revocation_reason?: string | null;
    scope?: AdministrationV2ScopeInput | null;
    expires_at?: string | null;
  }>;
  reason?: string | null;
  assignment_history: AdministrationV2MemberAssignmentHistory[];
};

export type WorkspaceInvite = {
  id: number;
  workspace_id: number;
  email: string;
  role: string;
  token?: string; // Present only in the one-time create/renew response.
  status: string;
  invited_by_user_id?: number | null;
  accepted_by_user_id?: number | null;
  created_at?: string | null;
  expires_at?: string | null;
  accepted_at?: string | null;
};

/* ===========================================================
   Administration V2 — IEAN
   =========================================================== */

export type IEANParticipantType =
  | "REVIEWER"
  | "REFERENCE_PROVIDER"
  | "COUNTERPARTY_REPRESENTATIVE"
  | "EXTERNAL_VALIDATOR";

export type IEANParticipantStatus =
  | "ACTIVE"
  | "SUSPENDED"
  | "DISABLED";

export type IEANIdentityAssuranceState =
  | "DECLARED"
  | "LINK_POSSESSION_CONFIRMED"
  | "ORGANIZATION_DECLARED"
  | "ORGANIZATION_ASSURED";

export type IEANEvidenceClass =
  | "REVIEW"
  | "REFERENCE"
  | "COUNTERPARTY_RECORD"
  | "EXTERNAL_VALIDATION";

export type IEANRequestStatus =
  | "DRAFT"
  | "AUTHORIZED"
  | "ISSUED"
  | "ACCEPTED"
  | "SUBMITTED"
  | "PRESERVED"
  | "ASSURED"
  | "CANONICALIZATION_PENDING"
  | "REGISTERED"
  | "DECLINED"
  | "EXPIRED"
  | "REVOKED"
  | "FAILED"
  | "CANCELLED";

export type IEANInvitationStatus =
  | "ISSUED"
  | "ACCEPTED"
  | "DECLINED"
  | "EXPIRED"
  | "REVOKED";

export type IEANSubmissionStatus =
  | "STARTED"
  | "SUBMITTED"
  | "PRESERVED"
  | "ASSURED"
  | "CANONICALIZATION_PENDING"
  | "REGISTERED"
  | "WITHDRAWN"
  | "FAILED"
  | "DUPLICATE"
  | "OUT_OF_SCOPE";

export type IEANParticipant = {
  participant_id: string;
  workspace_id: number;
  participant_type: IEANParticipantType;
  name: string;
  email: string;
  organization?: string | null;
  status: IEANParticipantStatus;
  identity_assurance_state: IEANIdentityAssuranceState;
};

export type IEANRequestScope = {
  claim_id: number;
  claim_version: number;
  evidence_class: IEANEvidenceClass;
  subject_reference?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  metadata: Record<string, unknown>;
};

export type IEANEvidenceRequest = {
  request_id: string;
  participant_id: string;
  scope: IEANRequestScope;
  purpose: string;
  instructions?: string | null;
  status: IEANRequestStatus | string;
  expires_at: string;
  created_at: string;
  updated_at: string;
  submissions?: IEANSubmission[];
};

export type IEANRequestDetail = {
  request: IEANEvidenceRequest;
  submissions: IEANSubmission[];
};

export type IEANInvitation = {
  invitation_id: string;
  request_id: string;
  status: IEANInvitationStatus | string;
  expires_at: string;
  invitation_url?: string | null;
  delivery_state?: string | null;
  delivery?: Record<string, unknown> | null;
};

export type IEANSubmission = {
  submission_id: string;
  request_id: string;
  participant_id: string;
  evidence_class?: IEANEvidenceClass | string | null;
  status: IEANSubmissionStatus | string;

  /**
   * IEAN-owned processing state before/around UEA canonicalization.
   * This is descriptive state only; it is not Registry verification authority.
   */
  canonicalization_state?: string | null;

  /**
   * Canonical IEAN submission integrity hash returned by the backend.
   */
  content_hash?: string | null;

  /**
   * Backward compatibility with older API payloads.
   * New code should consume content_hash.
   */
  raw_payload_hash?: string | null;

  /**
   * Explicit IEAN assurance state returned by the backend.
   */
  assurance_state?: string | null;

  canonical_evidence_id?: string | null;

  assurance?: Record<string, unknown> | null;
  provenance?: Record<string, unknown> | null;

  submitted_at?: string | null;
  registered_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

export type IEANParticipantCreatePayload = {
  participant_type: IEANParticipantType;
  display_name: string;
  organization_name?: string | null;
  email?: string | null;
  notes?: string | null;
};

export type IEANParticipantStatusPayload = {
  status: IEANParticipantStatus;
};

export type IEANParticipantAssurancePayload = {
  level: IEANIdentityAssuranceState;
};

export type IEANRequestCreatePayload = {
  participant_id: string;
  claim_id: number;
  claim_version: number;
  evidence_class: IEANEvidenceClass;
  scope?: Record<string, unknown>;
  purpose: string;
  instructions?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  expires_in_days?: number;
};

export type IEANInvitationCreatePayload = {
  send_email?: boolean;
};

export type IEANRequestRevocationResponse = {
  request_id: string;
  status: IEANRequestStatus | string;
};

export type IEANSubmissionReviewPayload = {
  decision: string;
  note?: string | null;
};

export type IEANExternalParticipantContext = {
  participant_id: string;
  name: string;
  organization?: string | null;
  participant_type: IEANParticipantType;
  identity_assurance_level?: IEANIdentityAssuranceState | null;
};

export type IEANExternalInvitationContext = {
  workspace_id?: number;
  request_id: string;
  claim_id: number;
  claim_version: number;
  evidence_class: IEANEvidenceClass;

  subject_reference?: string | null;
  period_start?: string | null;
  period_end?: string | null;

  scope_metadata?: Record<string, unknown>;
  scope?: Record<string, unknown>;

  reason?: string | null;
  instructions?: string | null;
  purpose?: string | null;

  status: IEANInvitationStatus | string;
  request_status?: IEANRequestStatus | string;

  expires_at: string;

  participant: IEANExternalParticipantContext;
};

export type IEANExternalAcceptResponse = {
  session_id: string;
  request_id: string;
  participant_id: string;
  session_expires_at: string;
  context: IEANExternalInvitationContext;
};

export type IEANExternalSessionContext = {
  session_id: string;
  participant: {
    participant_id: string;
    display_name: string;
    organization_name?: string | null;
    participant_type: IEANParticipantType;
    identity_assurance_level?: IEANIdentityAssuranceState | null;
  };
  request: {
    request_id: string;
    workspace_id: number;
    claim_id: number;
    claim_version: number;
    evidence_class: IEANEvidenceClass;
    purpose?: string | null;
    instructions?: string | null;
    period_start?: string | null;
    period_end?: string | null;
    scope?: Record<string, unknown>;
    expires_at: string;
    status: IEANRequestStatus | string;
  };
};

export type IEANExternalSubmissionStartResponse = {
  submission_id: string;
  request_id: string;
  status: IEANSubmissionStatus | string;
};

export type IEANExternalSubmissionFinalizeResponse = {
  submission_id: string;
  request_id: string;
  status: IEANSubmissionStatus | string;

  /**
   * Deterministic hash of the submitted payload.
   */
  content_hash?: string | null;

  /**
   * Explicit IEAN assurance result.
   */
  assurance_state?: string | null;

  /**
   * IEAN-owned canonicalization processing state.
   */
  canonicalization_state?: string | null;

  canonical_evidence_id?: string | null;

  /**
   * Optional backend processing message.
   */
  message?: string | null;
};

export type ClaimSchema = {
  id: number;
  workspace_id: number;
  name: string;
  period_start: string;
  period_end: string;
  included_member_ids_json: number[];
  included_symbols_json: string[];
  excluded_trade_ids_json: number[];
  methodology_notes: string;
  status: string;
  visibility: string;
  parent_claim_id?: number | null;
  root_claim_id?: number | null;
  version_number?: number;
  verified_at?: string | null;
  published_at?: string | null;
  locked_at?: string | null;
  locked_trade_set_hash?: string | null;
  claim_hash?: string;
  verify_path?: string | null;
  public_view_path?: string | null;
};

export type ClaimSchemaCreatePayload = {
  workspace_id: number;
  name: string;
  period_start: string;
  period_end: string;
  included_member_ids_json: number[];
  included_symbols_json: string[];
  excluded_trade_ids_json: number[];
  methodology_notes: string;
  visibility: string;
};

export type ClaimSchemaUpdatePayload = {
  name: string;
  period_start: string;
  period_end: string;
  included_member_ids_json: number[];
  included_symbols_json: string[];
  excluded_trade_ids_json: number[];
  methodology_notes: string;
  visibility: string;
};

export type ClaimVersion = {
  id: number;
  name: string;
  status: string;
  visibility: string;
  version_number: number;
  parent_claim_id?: number | null;
  root_claim_id?: number | null;
  claim_hash?: string;
};

export type ClaimSchemaPreview = {
  claim_schema_id: number;
  claim_hash?: string;
  name: string;
  verification_status: string;
  trade_count: number;
  net_pnl: number;
  profit_factor: number;
  win_rate: number;
  leaderboard: {
    rank: number;
    member_id?: number;
    member: string;
    net_pnl: number;
    win_rate: number;
    profit_factor: number;
  }[];
  issuer?: ClaimIssuer;
  scope: {
    period_start: string;
    period_end: string;
    included_members: number[];
    included_symbols: string[];
    methodology_notes: string;
    visibility?: string;
  };
  lifecycle?: {
    status: string;
    verified_at?: string | null;
    published_at?: string | null;
    locked_at?: string | null;
    locked_trade_set_hash?: string | null;
  };
  lineage?: {
    parent_claim_id?: number | null;
    root_claim_id?: number | null;
    version_number?: number;
  };
};

export type ClaimTemplateBlueprint = {
  version?: number;
  claim_type?: string;
  name?: string;
  institutional_question?: string;
  decision_supported?: string;
  business_context?: string;
  intended_consumers?: string[];
  reliance_limitations?: string[];

  temporal_scope?: {
    mode?: string;
    period_start?: string | null;
    period_end?: string | null;
    as_of_date?: string | null;
    lookback_value?: number | null;
    lookback_unit?: string | null;
  };

  scope_notes?: string;

  account_scope_mode?: "ALL" | "SELECTED";
  account_ids?: string[];

  scope?: {
    included_member_ids?: number[];
    included_symbols?: string[];
    excluded_trade_ids?: number[];
    [key: string]: unknown;
  };

  [key: string]: unknown;
};

export type ClaimTemplate = {
  id: number;

  workspace_id: number;

  name: string;

  description: string | null;

  template_type: string;

  included_member_ids_json: number[];

  included_symbols_json: string[];

  excluded_trade_ids_json: number[];

  methodology_notes: string;

  visibility: string;

  active: boolean;

  /**
   * Canonical UCS V2 authored builder payload.
   * The backend materializes this from the template's
   * persisted blueprint envelope.
   */
  blueprint?: ClaimTemplateBlueprint | null;

  preset_type?: string;

  default_visibility?: string;

  is_active?: boolean;

  is_system?: boolean;

  created_at?: string | null;

  updated_at?: string | null;
};

export type ClaimTemplateCreatePayload = {
  workspace_id: number;

  name: string;

  description: string;

  template_type: string;

  included_member_ids_json: number[];

  included_symbols_json: string[];

  excluded_trade_ids_json: number[];

  methodology_notes: string;

  visibility: string;

  active: boolean;

  /**
   * Complete UCS V2 builder state to persist with the template.
   */
  blueprint?: ClaimTemplateBlueprint | null;
};

export type ClaimTemplateUpdatePayload = {
  workspace_id?: number;

  name?: string;

  description?: string;

  template_type?: string;

  included_member_ids_json?: number[];

  included_symbols_json?: string[];

  excluded_trade_ids_json?: number[];

  methodology_notes?: string;

  visibility?: string;

  active?: boolean;

  blueprint?: ClaimTemplateBlueprint;
};

export type UCSClaimType =
  | "IDENTITY"
  | "INFRASTRUCTURE"
  | "FINANCIAL"
  | "TRADING"
  | "RISK"
  | "GOVERNANCE"
  | "DUE_DILIGENCE"
  | "TRANSPARENCY"
  | "INTEGRITY"
  | "COMPLIANCE"
  | "REPUTATION"
  | "TRUST_INTELLIGENCE"
  // Legacy compatibility values.
  // These are retained so existing frontend consumers do not break,
  // but they are not part of the canonical 12-pillar UCS V2 taxonomy.
  | "OPERATIONAL"
  | "NETWORK";

/* ===========================================================
   TRUST INTELLIGENCE DOMAIN
   Canonical institutional domain read models.
   =========================================================== */

export type TrustIntelligenceSubdomainSlug =
  | "cross-pillar-state"
  | "institutional-state"
  | "composition-drivers"
  | "coverage-confidence-readiness"
  | "stability-trend"
  | "material-change"
  | "revalidation"
  | "decision-context";

  export type TrustIntelligenceSubdomainDefinition = {
  slug: TrustIntelligenceSubdomainSlug;
  label: string;
  shortLabel: string;
  description: string;
};

export const TRUST_INTELLIGENCE_SUBDOMAINS: readonly TrustIntelligenceSubdomainDefinition[] = [
  {
    slug: "cross-pillar-state",
    label: "Cross-Pillar State",
    shortLabel: "Cross-Pillar",
    description:
      "Reconstruct the governed state of the eleven lower pillars from canonical dependencies.",
  },
  {
    slug: "institutional-state",
    label: "Institutional Trust State",
    shortLabel: "Institutional State",
    description:
      "Define the current institutional trust posture, canonical basis and limitations.",
  },
  {
    slug: "composition-drivers",
    label: "Composition & Drivers",
    shortLabel: "Composition",
    description:
      "Explain established, developing, limiting and insufficient institutional drivers.",
  },
  {
    slug: "coverage-confidence-readiness",
    label: "Coverage, Confidence & Readiness",
    shortLabel: "Coverage & Readiness",
    description:
      "Separate information coverage, confidence and institutional readiness.",
  },
  {
    slug: "stability-trend",
    label: "Stability & Trend",
    shortLabel: "Stability & Trend",
    description:
      "Present current versus historical state, supported transitions and trend context.",
  },
  {
    slug: "material-change",
    label: "Material Change & Trust Events",
    shortLabel: "Material Change",
    description:
      "Present governed observations of material change and institutional impact.",
  },
  {
    slug: "revalidation",
    label: "Revalidation",
    shortLabel: "Revalidation",
    description:
      "Present Temporal Trust revalidation requirements, triggers and affected scope.",
  },
  {
    slug: "decision-context",
    label: "Decision Context",
    shortLabel: "Decision Context",
    description:
      "Present state changes, limitations and institutional reliance context.",
  },
];

export function isTrustIntelligenceSubdomainSlug(
  value: string,
): value is TrustIntelligenceSubdomainSlug {
  return TRUST_INTELLIGENCE_SUBDOMAINS.some(
    (item) => item.slug === value,
  );
}

export type TrustIntelligenceDomainMetadata = {
  source?: string | null;
  owner?: string | null;
  verification_owner?: string | null;
  analytics_owner?: string | null;
  performance_owner?: string | null;
  temporal_owner?: string | null;
  methodology_version?: string | null;
  generated_at?: string | null;
  [key: string]: unknown;
};

export type TrustIntelligenceState = {
  current?: string | null;
  historical?: string | null;
  confidence?: string | null;
  readiness?: string | null;
  stability?: string | null;
  trend?: string | null;
  state_id?: string | null;
  [key: string]: unknown;
};

export type TrustIntelligenceVerificationContext = {
  available?: boolean;
  state?: string | null;
  band?: string | null;
  score?: number | null;
  maximum?: number | null;
  assessed_score?: number | null;
  assessed_maximum?: number | null;
  score_basis?: string | null;
  certificate_id?: string | null;
  verified_at?: string | null;
  component_states?: Record<string, unknown>;
  component_details?: Record<string, unknown>;
  notes?: string[];
  limitations?: string[];
  owner?: string | null;
  basis?: string | null;
};

export type TrustIntelligenceAnalyticalSignal = {
  key?: string;
  label?: string;
  owner?: string | null;
  state?: string | null;
  value?: unknown;
  unit?: string | null;
  display_unit?: string | null;
  interpretation?: string | null;
  methodology?: string | null;
  timeframe?: Record<string, unknown> | null;
  evidence_refs?: string[];
  reasoning_refs?: string[];
  verification_refs?: string[];
  limitations?: string[];
  source_system?: string | null;
};

export type TrustIntelligencePillarProfile = {
  pillar?: string;
  state?: Record<string, unknown>;
  verification?: TrustIntelligenceVerificationContext;
  analytics?: {
    available?: boolean;
    signal_count?: number;
    owners?: string[];
    signals?: TrustIntelligenceAnalyticalSignal[];
    interpretations?: Record<string, unknown>[];
    summary?: string | null;
    families?: string[];
    limitations?: string[];
  };
  evidence?: Record<string, unknown>;
  timeframe?: Record<string, unknown>;
  temporal?: Record<string, unknown>;
  relationships?: Record<string, unknown>[];
  intelligence_summary?: string | null;
  claim_confidence?: string | number | null;
  claim_verdict?: string | null;
  limitations?: string[];
  source?: string | null;
  owners?: Record<string, unknown>;
  [key: string]: unknown;
};

export type TrustIntelligencePillarRelationship = {
  source?: string;
  relationship?: string;
  relation?: string;
  target?: string;
  direction?: string;
  state?: string | null;
  basis?: string | null;
  interpretation?: string | null;
  timeframe?: Record<string, unknown> | null;
  score?: number | null;
  maximum?: number | null;
  analytics_basis?: string[];
  verification_basis?: string[];
  [key: string]: unknown;
};

export type TrustIntelligenceDomainResponse = {
  workspace_id: number;

  domain?: "TRUST_INTELLIGENCE" | string | null;
  contract_version?: string | null;

  claim_id?: number | null;
  version_number?: number | null;

  state?: TrustIntelligenceState | null;
  canonical_state?: Record<string, unknown> | null;

  pillar_intelligence?: Record<string, TrustIntelligencePillarProfile> | null;
  pillar_relationships?: TrustIntelligencePillarRelationship[] | null;

  institutional_state?: Record<string, unknown> | null;
  cross_pillar_state?: Record<string, unknown> | null;
  composition_drivers?: Record<string, unknown> | null;
  coverage_confidence_readiness?: Record<string, unknown> | null;
  stability_trend?: Record<string, unknown> | null;
  material_change?: Record<string, unknown> | null;
  revalidation?: Record<string, unknown> | null;
  decision_context?: Record<string, unknown> | null;

  subdomains?: Record<string, Record<string, unknown>> | null;

  graphs?: Record<string, unknown> | null;
  temporal_context?: Record<string, unknown> | null;

  limitations?: unknown[] | null;

  metadata?: TrustIntelligenceDomainMetadata | null;

  [key: string]: unknown;
};

export type TrustIntelligenceSubdomainResponse = {
  workspace_id: number;

  domain?: "TRUST_INTELLIGENCE" | string | null;
  contract_version?: string | null;

  claim_id?: number | null;
  version_number?: number | null;

  subdomain?: Record<string, unknown> | null;
  data?: Record<string, unknown> | null;

  metadata?: TrustIntelligenceDomainMetadata | null;

  [key: string]: unknown;
};

export type TrustIntelligenceAnalyticalHistoryResponse = {
  workspace_id: number;
  pillar: string;
  metric?: string | null;
  owner?: string | null;

  rows_considered?: number;
  current_rows?: number;

  monitoring?: Record<string, unknown> | null;

  metric_catalog?: Array<Record<string, unknown>> | null;

  history?: Record<string, unknown> | null;

  source?: string | null;

  owners?: Record<string, string> | null;

  limitations?: unknown[] | null;

  [key: string]: unknown;
};


export type TrustIntelligenceTemporalEventsResponse = {
  workspace_id: number;
  claim_id?: number | null;
  version_number?: number | null;
  count?: number;
  events?: Array<Record<string, unknown>> | null;
  source?: string | null;
  owner?: string | null;
  read_mode?: string | null;
  materiality_owner?: string | null;
  limitations?: unknown[] | null;
  [key: string]: unknown;
};




export type TrustIntelligenceAnalyticalReconciliationResponse = {
  workspace_id: number;
  snapshots_scanned: number;
  candidate_observations: number;
  recorded_or_already_present: number;
  event_mode: string;
  materiality_assessment: string;
  revalidation_triggered: boolean;
  source: string;

  has_more?: boolean;
  reconciliation_complete?: boolean;
  next_cursor?: {
    claim_id: number;
    version_number: number;
  } | null;

  limitations?: unknown[];
  [key: string]: unknown;
};




export type UCSClaimDefinition = {
  identity: {
    claim_id: number | null;
    claim_number: number | null;
    workspace_id: number;
    root_claim_id?: number | null;
    parent_claim_id?: number | null;
    version_number: number;
    version_relationship: string;
  };

  name: string;
  claim_type: UCSClaimType;
  layer: string;
  pillar_number: number;
  purpose: string;
  institutional_question: string;
  business_context?: string | null;
  decision_context?: string | null;

  scope: {
    period_start?: string | null;
    period_end?: string | null;
    entity_ids?: string[];
    account_ids?: string[];
    member_ids?: string[];
    asset_classes?: string[];
    symbols?: string[];
    strategies?: string[];
    currencies?: string[];
    jurisdictions?: string[];
    aggregation_level?: string | null;
    source_ids?: string[];

    boundaries?: Array<{
      boundary_type: string;
      values: string[];
      mode: string;
      source?: string | null;
      required: boolean;
      notes?: string | null;
    }>;

    resolution_status?: string;
    scope_notes?: string | null;
  };

  evidence_requirements?: {
    claim_type: UCSClaimType;

    requirements: Array<{
      evidence_type: string;
      level: string;
      role: string;
      origin: string;
      source_engines: string[];
      source_adapter_families?: string[];
      source_metric_keys?: string[];
      authority: string;
      min_independent_sources: number;
      coverage_required: boolean;
      freshness_required: boolean;
      conditional_required?: boolean;
      reconciliation_required: boolean;
      notes?: string | null;
    }>;

    minimum_sufficiency: string;
    verification_depth: string;
    methodology_version: string;
    revalidation_required: boolean;
  } | null;

  authority_model?: {
    required_authority_classes: string[];
    preferred_authority_classes: string[];
    required_authority_types: string[];
    preferred_authority_types: string[];

    authority_bases: Array<{
      authority_type: string;
      source_id?: string | null;
      source_name?: string | null;
      basis?: string | null;
      contract_id?: string | null;
      jurisdiction?: string | null;
      effective_from?: string | null;
      effective_to?: string | null;
      scope_description?: string | null;
      authority_weight: number;
      independent: boolean;
      limitations: string[];
    }>;

    independent_authority_required: boolean;
    effective_period_start?: string | null;
    effective_period_end?: string | null;
    jurisdiction?: string | null;
    contract_id?: string | null;
    scope?: string | Record<string, unknown> | null;
    status: string;
    limitations: string[];
    authority_notes?: string | null;
  };

  reliability_policy?: {
    freshness_window_seconds?: number | null;
    revalidation_interval_seconds?: number | null;
    stale_evidence_policy: string;
    conflict_policy: string;
  };

  consumers?: {
    intended_consumers: string[];
    disclosure_class: string;
    reliance_class: string;
    portability: string;
    reliance_limitations: string[];
  };

  sufficiency_rules?: {
    minimum_required_items: number;
    minimum_required_coverage_ratio: number;
    minimum_independent_sources: number;
    require_authority: boolean;
    require_reconciliation: boolean;
    allow_partial: boolean;
    allow_conditional: boolean;
    block_on_conflict: boolean;
    block_on_unknown: boolean;
    block_on_unobservable_required: boolean;
    block_on_stale_required: boolean;
    required_outcome: string;
  };

  materiality_context?: {
    materiality_basis: string[];
    decision_impact_dimensions: string[];
    material_findings: string[];
    default_level: string;
    threshold_policy: string;
    notes?: string | null;
  };

  freshness_revalidation?: {
    expected_freshness_seconds?: number | null;
    evidence_age_limit_seconds?: number | null;
    change_sensitive: boolean;
    event_triggers: string[];
    review_conditions: string[];
    revalidation_scope: string[];
    adaptive_monitoring: boolean;
    stale_outcome: string;
    policy_mode?: string | null;
    policy_basis?: string | null;
    notes?: string | null;
  };

  authoring_contract?: Record<string, unknown>;

  verification_method?: {
    engine: string;
    version: string;
    rules: string[];
    required_reconciliations: string[];
    representation_reality_test: boolean;
    notes?: string | null;
  };

  output_profile?: {
    claim_type: UCSClaimType;
    layer: string;
    pillar_number: number;
    title: string;
    purpose: string;
    institutional_question: string;

    chapter_composition?: {
      chapters: string[];
      fields_by_chapter?: unknown;
    };

    primary_outputs: string[];
    primary_consumers: string[];
    source_domains: string[];
    output_notes?: string | null;
  } | null;

  methodology_notes?: string | null;

  lifecycle: {
    lifecycle: string;
    visibility: string;
    mutable: boolean;
    terminal: boolean;
  };

  lineage: {
    root_claim_id?: number | null;
    parent_claim_id?: number | null;
    version_number: number;
    previous_claim_hash?: string | null;
    claim_hash?: string | null;
  };

  created_at?: string | null;
  updated_at?: string | null;
  verified_at?: string | null;
  published_at?: string | null;
  locked_at?: string | null;

  created_by?: string | null;
  verified_by?: string | null;
  published_by?: string | null;
  locked_by?: string | null;
};

/* ===========================================================
   UCS V2 — MATERIALIZED PLANE B STATE
   =========================================================== */

/**
 * Canonical TPS measurement metadata.
 *
 * These descriptors are supplied by TPS after Currency V2 normalization.
 * The frontend formats them but never performs currency conversion or
 * changes the analytical value.
 */
export type TPSOutputState =
  | "COMPUTED"
  | "INSUFFICIENT"
  | "UNAVAILABLE"
  | "NOT_APPLICABLE"
  | "UNKNOWN";

export type TPSOutputMeasurementMetadata = {
  key?: string;
  state?: TPSOutputState;
  reason?: string | null;
  unit: string;
  display_unit?: string | null;
  currency_source?: string | null;
  currency?: string | null;
  evidence_basis?: string[];
};

/**
 * Materialized TPS output map.
 *
 * Values remain backend-derived canonical outputs. Structured outputs
 * may therefore be objects/arrays rather than scalar numbers.
 */
export type TPSDerivedOutputs = Record<string, unknown>;

/**
 * Per-output measurement semantics keyed by canonical TPS output name.
 */
export type TPSDerivedOutputMetadata = Record<
  string,
  TPSOutputMeasurementMetadata
>;


export type UCSEvidenceCapability = {
  evidence_type: string;
  state: string;
  observed_count: number;
  requirement_levels: string[];
  roles: string[];
  establishes: string[];
  derived_outputs: string[];
  processing_domain: string;
  downstream_domains: string[];
  minimum_inputs: string[];
  notes?: string | null;
};

export type UCSObservedScopeState = {
  period_start?: string | null;
  period_end?: string | null;
  entity_ids: string[];
  account_ids: string[];
  member_ids: string[];
  asset_classes: string[];
  symbols: string[];
  strategies: string[];
  currencies: string[];
  jurisdictions: string[];
  source_ids: string[];
  registry_evidence_ids?: string[];
  generated_at?: string | null;
  provider_names: string[];
  provider_platforms: string[];
  broker_servers: string[];
  evidence_types: string[];
  evidence_count: number;
  source_count: number;
  resolution_status?: string | null;
  scope_notes?: string | null;
};

export type UCSFindingsState = {
  institutional_verdict?: string | null;
  key_findings: string[];
  strengths: string[];
  weaknesses: string[];
  observed_risks: string[];
  observed_controls: string[];
  confidence: number | string | null;
  recommendations: string[];
  claim_type?: string | null;
  profile_version?: string | null;
  finding_records?: Array<Record<string, unknown>>;
  material_finding_count?: number;
  affected_metrics?: string[];
  verification_impact?: string[];
  trust_impact?: string[];
  revalidation_impact?: string[];
  limitations?: string[];
  analytical_interpretations?: Array<Record<string, unknown>>;
  claim_intelligence_status?: string | null;
  institutional_question?: string | null;
  purpose?: string | null;
  decision_context?: string | null;
  scope_summary?: string | null;
  evidence_posture?: Record<string, unknown>;
  analytical_posture?: Record<string, unknown>;
  verification_posture?: Record<string, unknown>;
  reasoning_posture?: Record<string, unknown>;
  intelligence_summary?: string | null;
};

export type DASOutputMeasurementMetadata = {
  key?: string | null;
  label?: string | null;
  source?: string | null;
  state?: string | null;
  reason?: string | null;
  unit?: string | null;
  display_unit?: string | null;
  currency?: string | null;
  currency_source?: string | null;
  evidence_basis?: string[];
  methodology?: string | null;

  // Institutional analytical context
  required_inputs?: string[];
  source_evidence?: string[];
  limitations?: string[];
};

export type DASDerivedOutputMetadata = Record<
  string,
  DASOutputMeasurementMetadata
>;

export type UCSAnalyticsState = {
  available: boolean;

  /*
   * Existing TPS-backed analytics compatibility fields.
   */
  equity_curve?: unknown;
  metrics: unknown[];
  timeline: unknown[];
  trade_distribution?: unknown;
  performance?: unknown;
  exposure?: unknown;
  pnl?: unknown;

  /*
   * Canonical DAS deterministic domain analytics.
   *
   * These values are computed by DAS on the backend.
   * The browser only consumes them; it never performs
   * domain calculations.
   */
  domain_outputs?: Record<string, unknown>;
  domain_output_metadata?: DASDerivedOutputMetadata;
  domain_output_states?: Record<string, string>;
  source_metric_inventory?: Record<string, unknown>;
  domain_output_count?: number;
  domain_unavailable_count?: number;
  domain_insufficient_count?: number;
  domain_not_applicable_count?: number;
  domain_unknown_count?: number;
  analytical_coverage_ratio?: number | null;
  domains_executed?: string[];
  analytics_version?: string | null;
  registry_snapshot_id?: string | null;
  warnings?: string[];
  limitations?: string[];
  claim_type?: string | null;
  claim_profile_version?: string | null;
  analytics_families?: string[];
  elite_relationships?: string[];
  applicable_output_count?: number;
  applicable_output_coverage_ratio?: number | null;
  interpretation?: string | null;
  population_context?: Record<string, unknown>;
};

export type UCSGovernanceState = {
  lifecycle?: string | null;
  version?: string | null;
  claim_graph: unknown[];
  lineage: unknown[];
  audit: unknown[];
  network: unknown[];
  exposure?: unknown;
  publication?: unknown;
};

export type UCSRelationshipsState = {
  supports: unknown[];
  consumed_by: unknown[];
  depends_on: unknown[];
  related_claims: unknown[];
  verification_certificate?: unknown;
  capital_assessment?: unknown;
  source_nodes?: Array<Record<string, unknown>>;
  processing_nodes?: Array<Record<string, unknown>>;
  institutional_consumers?: string[];
  relationship_edges?: Array<Record<string, unknown>>;
  relationship_summary?: string | null;
};

export type UCSPublicTrustState = {
  public_url?: string | null;
  verification_url?: string | null;
  qr?: unknown;
  disclosure?: unknown;
  redactions: string[];
  public_summary?: string | null;
  institutional_summary?: string | null;
  materialization_status?: string | null;
  claim_type?: string | null;
  profile_version?: string | null;
  visibility?: string | null;
  lifecycle?: string | null;
  disclosure_class?: string | null;
  reliance_class?: string | null;
  portability?: string | null;
  permitted_fields?: string[];
  disclosure_eligible?: boolean;
  disclosure_reasons?: string[];
  currentness?: string | null;
  limitations?: string[];
  posture_summary?: string | null;
  publication_basis?: string[];
  blocked_fields?: string[];
  revalidation_triggers?: string[];
  blocking_conditions?: string[];
  verification_limitations?: string[];
  lifecycle_dependency?: string | null;
};

export type UCSGovernanceHistoryState = {
  audit_timeline: unknown[];
  disputes: unknown[];
  reviews: unknown[];
  challenges: unknown[];
  approvals: unknown[];
  materialization_status?: string | null;
  record_count?: number | null;
  generated_at?: string | null;
};

export type UCSRequirementStatus = {
  availability_state?: string | null;
  mapped_count?: number | null;
  eligible_count?: number | null;
  excluded_count?: number | null;
  required_missing?: boolean;
  coverage_ratio?: number | null;
  notes?: string | null;

  [key: string]: unknown;
};

export type UCSCalculationContextState = {
  calculation_run_id?: string | null;
  normalization_id?: string | null;
  status?: string | null;
  reporting_currency?: string | null;
  source_currency_count?: number | null;
  fx_context?: Record<string, unknown> | null;
  provenance?: Record<string, unknown> | null;
  registry_snapshot_id?: string | null;
  engine_versions?: Record<string, string> | null;
  frozen?: boolean;
  limitations?: string[];
  [key: string]: unknown;
};

export type UCSEvidenceReasoningState = {
  available?: boolean;
  authority_context?: Record<string, unknown>;
  coverage_context?: Record<string, unknown>;
  independence_context?: Record<string, unknown>;
  dependency_context?: Record<string, unknown>;
  representation_context?: Record<string, unknown>;
  reconciliation_context?: Record<string, unknown>;
  conflict_count?: number | null;
  unresolved_conflict_count?: number | null;
  adjudication_count?: number | null;
  evidence_graph?: Record<string, unknown> | null;
  calculation_run_id?: string | null;
  [key: string]: unknown;
};

export type UCSTemporalTrustState = {
  current_state?: string | null;
  historical_state?: string | null;
  revalidation_required?: boolean;
  applicable?: boolean;
  freshness_mode?: string | null;
  freshness_basis?: string | null;
  stale_policy?: string | null;
  policy_mode?: string | null;
  policy_basis?: string | null;
  revalidation_status?: string | null;
  affected_dependency_count?: number | null;
  affected_claim_count?: number | null;
  trigger_state?: string | null;
  last_evaluated_at?: string | null;
  stale_since?: string | null;
  last_event_id?: string | null;
  reasons?: string[];
  open_requests?: Array<Record<string, unknown>>;
  material_changes?: Array<Record<string, unknown>>;
  [key: string]: unknown;
};

export type UCSInvestigationState = {
  available?: boolean;
  status?: string | null;
  case_count?: number | null;
  open_case_count?: number | null;
  material_variance_count?: number | null;
  unresolved_count?: number | null;
  findings?: string[];
  investigation_ids?: number[];
  [key: string]: unknown;
};

export type UCSClaimIntelligenceState = {
  engine?: string | null;
  version?: string | null;
  contract_version?: string | null;
  profile_version?: string | null;

  claim_type?: string | null;
  claim_id?: number | null;
  version_number?: number | null;

  status?: string | null;
  claim_intelligence_status?: string | null;

  institutional_verdict?: string | null;
  intelligence_summary?: string | null;
  summary?: string | null;

  institutional_question?: string | null;
  purpose?: string | null;
  decision_supported?: string | null;
  decision_context?: string | null;
  business_context?: string | null;
  scope_summary?: string | null;

  intended_consumers?: string[];
  reliance_class?: string | null;
  reliance_limitations?: string[];

  intent?: Record<string, unknown>;
  institutional_intent?: Record<string, unknown>;
  context?: Record<string, unknown>;

  evidence_posture?: Record<string, unknown>;
  analytical_posture?: Record<string, unknown>;
  reasoning_posture?: Record<string, unknown>;
  verification_posture?: Record<string, unknown>;
  temporal_posture?: Record<string, unknown>;
  materiality_posture?: Record<string, unknown>;
  reliance_posture?: Record<string, unknown>;

  trust_contribution?: Record<string, unknown>;
  public_trust_posture?: Record<string, unknown>;

  decision_dimensions?: Array<Record<string, unknown>>;
  dimensions?: Array<Record<string, unknown>>;

  analytical_interpretations?: Array<Record<string, unknown>>;
  findings?: Array<Record<string, unknown>>;
  finding_records?: Array<Record<string, unknown>>;
  relationships?: Array<Record<string, unknown>>;

  revalidation_implications?: string[];
  limitations?: string[];
  observed_risks?: string[];
  observed_controls?: string[];
  recommendations?: string[];

  iis_handoff_signals?: Array<Record<string, unknown>>;
  intelligence_rule_ids?: string[];

  population_context?: Record<string, unknown>;

  decision_model?: {
    dimensions?: Array<Record<string, unknown>>;
    dimension_count?: number;
    supported_count?: number;
    limited_count?: number;
    unsupported_count?: number;
  };

  /*
   * Allows the frontend claim-intelligence components to pass this
   * canonical state into generic Record<string, unknown> readers.
   */
  [key: string]: unknown;
};

export type UCSPlaneBState = {
  available?: boolean;
  materialized?: boolean;

  claim_id?: number | null;
  workspace_id: number;
  version_number?: number | null;

  status?: string | null;
  lifecycle?: string | null;
  visibility?: string | null;

  snapshot_id?: string | null;

  claim_intelligence?: UCSClaimIntelligenceState;

  stale?: boolean;
  revalidation_required?: boolean;

  blockers?: string[];
  limitations?: string[];

  evidence?: {
    source_count?: number;
    evidence_count?: number;
    evidence_type_count?: number;
    evidence_type_counts?: Record<string, number>;
    eligible_evidence_type_counts?: Record<string, number>;
    /** Timestamp when UCS built the canonical evidence projection. */
    generated_at?: string | null;
    /** Source Registry timestamp; absent when the Registry supplies none. */
    registry_generated_at?: string | null;

    /*
     * Legacy compatibility field.
     */
    coverage_ratio?: number | null;

    /*
     * Canonical UCS V2 required-evidence coverage:
     * matched required requirements / required requirements.
     */
    required_evidence_coverage_ratio?: number | null;

    /*
     * Legacy object coverage.
     */
    object_coverage_ratio?: number | null;

    /*
     * Canonical eligible-object coverage:
     * eligible objects / registered Registry objects.
     */
    eligible_object_coverage_ratio?: number | null;

    evidence_class_coverage_ratio?: number | null;
    eligible_evidence_class_coverage_ratio?: number | null;
    coverage_basis?: string | null;
    source_count_state?: string | null;

    mapped_count?: number | null;
    eligible_count?: number | null;
    excluded_count?: number | null;
    unmapped_count?: number | null;
    non_eligible_or_unmapped_count?: number | null;

    required_requirement_count?: number | null;
    matched_required_requirement_count?: number | null;
    missing_required_requirement_count?: number | null;
    requirement_status?: Record<string, UCSRequirementStatus>;

    evidence_quality?: string | null;
    quality?: string | null;

    primary_tier?: string | null;

    freshness_status?: string | null;
    freshness?: string | null;

    reconciliation_status?: string | null;
    reconciliation?: string | null;

    missing_required?: string[];
    conflicts?: string[];

    registry_snapshot_id?: string | null;

    capabilities?: UCSEvidenceCapability[];
  };

  performance?: {
    available: boolean;
    version?: string | null;

    /*
     * Existing headline TPS compatibility fields.
     */
    trade_count?: number | null;

    net_profit?: number | null;
    gross_profit?: number | null;
    gross_loss?: number | null;

    profit_factor?: number | null;
    expectancy?: number | null;

    average_win?: number | null;
    average_loss?: number | null;
    payoff_ratio?: number | null;

    winning_trades?: number | null;
    losing_trades?: number | null;

    win_rate?: number | null;
    loss_rate?: number | null;

    max_drawdown?: number | null;
    recovery_factor?: number | null;

    volatility?: number | null;
    sharpe?: number | null;
    sortino?: number | null;

    performance_band?: string | null;
    generated_at?: string | null;

    /*
     * Expanded TPS analytical contract.
     *
     * These outputs are already calculated by TPS. The frontend must
     * only render them and must not recompute them.
     */
    derived_outputs?: TPSDerivedOutputs;

    /*
     * Measurement semantics for every canonical derived output.
     *
     * Example:
     *   net_profit -> CURRENCY / USD
     *   win_rate   -> RATE / %
     *   trade_duration -> SECONDS
     */
    derived_output_metadata?: TPSDerivedOutputMetadata;

    derived_output_states?: Record<string, TPSOutputState>;

    /*
     * Optional downstream metadata preserved for forward compatibility.
     * Currency V2 normalization details may remain nested here when the
     * canonical serializer exposes them through TPS metadata.
     */
    metadata?: Record<string, unknown>;
  };

  verification?: {
    available: boolean;
    version?: string | null;

    /*
     * Canonical backend serialization.
     */
    score?: number | null;
    band?: string | null;
    state?: string | null;

    /*
     * Compatibility aliases.
     */
    verification_score?: number | null;
    verification_band?: string | null;
    verification_state?: string | null;

    certificate_id?: string | null;
    generated_at?: string | null;

    evidence_score?: number | null;
    integrity_score?: number | null;
    governance_score?: number | null;
    transparency_score?: number | null;
    stability_score?: number | null;
    network_score?: number | null;
    review_score?: number | null;
    dispute_score?: number | null;
    component_states?: Record<string, string>;
    verification_maximum?: number | null;
    limitations?: string[];
    notes?: string[];
      /*
     * TVS canonical component maximums.
     *
     * These values are supplied by TVS itself.
     * The frontend must never hard-code denominators such as /10.
     */
    evidence_maximum?: number | null;
    integrity_maximum?: number | null;
    governance_maximum?: number | null;
    transparency_maximum?: number | null;
    stability_maximum?: number | null;
    network_maximum?: number | null;
    review_maximum?: number | null;
    dispute_maximum?: number | null;

    /*
     * Aggregate TVS maximum, when supplied by the verification result.
     */
    maximum_points?: number | null;
    assessed_verification_score?: number | null;
    assessed_verification_maximum?: number | null;
    score_basis?: string | null;
    component_details?: Record<string, {
      assessment_state?: string | null;
      reason?: string | null;
      scoring_included?: boolean;
      canonical_score?: number | null;
      canonical_maximum?: number | null;
    }>;

    metadata?: Record<string, unknown>;
    reasoning_available?: boolean;
    calculation_run_id?: string | null;
    cns_normalization_id?: string | null;
  };

  observed_scope?: UCSObservedScopeState;

  findings?: UCSFindingsState;

  analytics?: UCSAnalyticsState;

  governance_state?: UCSGovernanceState;

  relationships?: UCSRelationshipsState;

  public_trust?: UCSPublicTrustState;

  governance_history?: UCSGovernanceHistoryState;

  governance?: Record<string, unknown>;

  trust_intelligence?: Record<string, unknown>;

  calculation_context?: UCSCalculationContextState;
  evidence_reasoning?: UCSEvidenceReasoningState;
  temporal_trust?: UCSTemporalTrustState;
  investigation?: UCSInvestigationState;
  claim_output_lineage?: Record<string, unknown>;

  plane_b?: {
    observed_scope_available?: boolean;
    findings_available?: boolean;
    analytics_available?: boolean;
    governance_available?: boolean;
    relationships_available?: boolean;
    public_trust_available?: boolean;
    governance_history_available?: boolean;
    [key: string]: unknown;
  };

  metadata?: Record<string, unknown>;

  [key: string]: unknown;
};

export type UCSClaimLibraryRecord = {
  id: number | null;
  workspace_id: number;
  name: string;
  claim_type: UCSClaimType;
  layer: string;
  pillar_number: number;
  purpose?: string | null;
  institutional_question?: string | null;
  version_number: number;
  root_claim_id?: number | null;
  parent_claim_id?: number | null;
  version_relationship?: string | null;
  lifecycle: string;
  visibility: string;
  mutable: boolean;
  terminal: boolean;
  claim_hash?: string | null;
  primary_outputs?: string[];

  state_available?: boolean;
  snapshot_id?: string | null;

  performance?: {
    available?: boolean;
    computed_count?: number | null;
    pending_count?: number | null;
    metrics?: Array<{
      key: string;
      label: string;
      value: unknown;
    }>;
    [key: string]: unknown;
  };

  analytics?: {
    available?: boolean;
    domain_outputs?: Record<string, unknown>;
    domain_output_metadata?: DASDerivedOutputMetadata;
    domain_output_states?: Record<string, string>;
    domain_output_count?: number | null;
    domain_unavailable_count?: number | null;
    domain_insufficient_count?: number | null;
    domain_not_applicable_count?: number | null;
    domain_unknown_count?: number | null;
    [key: string]: unknown;
  };

  verification?: {
    available?: boolean;
    state?: string | null;
    band?: string | null;
    certificate_id?: string | null;
    score?: number | null;
    maximum_points?: number | null;
    [key: string]: unknown;
  };

  [key: string]: unknown;
};

export type UCSClaimLibraryResponse = {
  workspace_id: number;
  total: number;
  filtered_total: number;
  page_size: number;
  sort: "NEWEST" | "OLDEST";
  has_next: boolean;
  next_cursor?: string | null;
  claims: UCSClaimLibraryRecord[];
  metadata?: Record<string, unknown>;
};

export type UCSClaimLibraryFilters = {
  search?: string;
  lifecycle?: string;
  claimType?: UCSClaimType | string;
  visibility?: string;
  pillar?: string | number;
  materialization?: string;
  sort?: "NEWEST" | "OLDEST";
  pageSize?: number;
  cursor?: string | null;
};


export interface UCSClaimInventoryResponse {
  workspace_id: number;
  total: number;

  claims: Array<{
    id: number | null;
    workspace_id: number;
    name: string;
    claim_type: UCSClaimType;
    layer: string;
    pillar_number: number;
    purpose?: string | null;
    institutional_question?: string | null;
    version_number: number;
    root_claim_id?: number | null;
    parent_claim_id?: number | null;
    version_relationship?: string | null;
    lifecycle: string;
    visibility: string;
    mutable: boolean;
    terminal: boolean;
    claim_hash?: string | null;
    primary_outputs?: string[];
  }>;

  metadata: {
    ucs_version?: string;
    route_version?: string;
    source?: string;
    legacy_fallback?: boolean;
    [key: string]: unknown;
  };
}


export interface UCSClaimResponse {
  claim: {
    id: number | null;
    claim_number: number | null;
    workspace_id: number;
    name: string;
    claim_type: UCSClaimType;
    layer: string;
    pillar_number: number;
    purpose?: string | null;
    institutional_question?: string | null;
    version_number: number;
    root_claim_id?: number | null;
    parent_claim_id?: number | null;
    version_relationship?: string | null;
    lifecycle: string;
    visibility: string;
    mutable: boolean;
    terminal: boolean;
    claim_hash?: string | null;
  };

  /**
   * Plane A — canonical claim definition.
   *
   * Available immediately after draft creation, independently
   * of Evidence Registry / TPS / TVS snapshot materialization.
   */
  definition: UCSClaimDefinition;

  /**
   * Plane B — materialized institutional state.
   *
   * This is populated only when the canonical upstream snapshot
   * has been materialized.
   */
  state: UCSPlaneBState;

  composition: {
    chapter_count: number;
    chapters: string[];

    title?: string | null;
    purpose?: string | null;
    institutional_question?: string | null;

    primary_outputs?: string[];
    primary_consumers?: string[];
    source_domains?: string[];

    output_notes?: string | null;
  };

  metadata: {
    ucs_version: string;
    route_version: string;

    cache_status?: string | null;
    source?: string | null;

    /**
     * Plane availability is explicit.
     */
    plane_a_available?: boolean;
    plane_b_materialized?: boolean;
    snapshot_available?: boolean;

    path?: string | null;

    workspace_id: number;
    claim_id: number;
    version_number: number;
  };
}

export type UCSClaimLifecycleAction = "verify" | "publish" | "lock";

export type UCSClaimLifecycleResponse = {
  workspace_id: number;
  claim_id: number;
  claim_number?: number | null;
  version_number: number;
  claim_type: UCSClaimType;
  lifecycle: string;
  visibility: string;
  mutable: boolean;
  terminal: boolean;
  claim_hash?: string | null;
  verified_at?: string | null;
  published_at?: string | null;
  locked_at?: string | null;
 navigation?: {
   internal_claim_path?: string | null;
   [key: string]: unknown;
 };
  metadata?: Record<string, unknown>;
};

export type UCSClaimLifecycleProgressResponse = {
  workspace_id: number;
  claim_id: number;
  version_number: number;
  claim_type: UCSClaimType;
  action: "verify" | "publish" | "lock" | string;
  status?: "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | string;
  operation_id: string;
  progress_percent?: number | null;
  stage?: string | null;
  stage_index?: number | null;
  stage_count?: number | null;
  message?: string | null;
  error?: string | null;
  snapshot_id?: string | null;
  lifecycle?: string | null;
  visibility?: string | null;
  mutable?: boolean | null;
  terminal?: boolean | null;
  navigation?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
};

export type UCSClaimMaterializationResponse = {
  workspace_id: number;
  claim_id: number;
  version_number: number;
  claim_type: UCSClaimType;

  // Materialization operation state
  status?: "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | string;
  operation_id?: string | null;
  progress_percent?: number | null;
  stage?: string | null;
  stage_index?: number | null;
  stage_count?: number | null;
  message?: string | null;
  error?: string | null;
  snapshot_id?: string | null;

  composite_snapshot_id?: string | null;
  generated_at?: string | null;
  elapsed_seconds?: number | null;

  eligibility?: {
    registered?: number;
    eligible?: number;
    excluded?: number;
    required_requirements?: number;
    missing_required_requirements?: number;
    matched_requirement_keys?: string[];
    missing_required_keys?: string[];

    evidence_type_counts?: Record<string, number>;
    required_evidence_types?: string[];
    eligible_evidence_types?: string[];
    eligible_evidence_by_type?: Record<string, number>;

    global_exclusion_reasons?: Record<string, number>;
    type_exclusion_reasons?: Record<
      string,
      Record<string, number>
    >;

    [key: string]: unknown;
  };

  evidence_profile?: {
    claim_scoped?: boolean;
    total_objects?: number;
    evidence_count?: number;
    total_records?: number;

    evidence_types?: string[];
    evidence_type_count?: number;
    evidence_type_counts?: Record<string, number>;

    providers?: string[];
    provider_count?: number;

    required_evidence_types?: string[];
    eligible_evidence_by_type?: Record<string, number>;
    eligible_evidence_types?: string[];

    missing_required?: string[];

    required_requirement_count?: number;
    matched_required_requirement_count?: number;
    missing_required_requirement_count?: number;

    coverage_ratio?: number | null;

    coverage?: {
      coverage_ratio?: number | null;
      basis?: string | null;
    };

    evidence_capabilities?: UCSEvidenceCapability[];

    [key: string]: unknown;
  };

  tps?: {
    required?: boolean;
    available?: boolean;

    version?: string | null;

    trade_count?: number | null;
    net_profit?: number | null;
    gross_profit?: number | null;
    gross_loss?: number | null;
    profit_factor?: number | null;
    expectancy?: number | null;
    average_win?: number | null;
    average_loss?: number | null;
    payoff_ratio?: number | null;
    winning_trades?: number | null;
    losing_trades?: number | null;
    win_rate?: number | null;
    loss_rate?: number | null;
    max_drawdown?: number | null;
    recovery_factor?: number | null;
    volatility?: number | null;
    sharpe?: number | null;
    sortino?: number | null;

    performance_band?: string | null;
    generated_at?: string | null;

    /*
     * Expanded canonical TPS analytical outputs.
     */
    derived_outputs?: TPSDerivedOutputs;

    /*
     * Unit / currency / evidence-basis metadata supplied by TPS.
     */
    derived_output_metadata?: TPSDerivedOutputMetadata;

    derived_output_states?: Record<string, TPSOutputState>;

    metadata?: Record<string, unknown>;

    /*
     * Preserve forward-compatible backend additions.
     */
    [key: string]: unknown;
  };

  tvs?: {
    available?: boolean;
    certificate_id?: string | null;
    verification_state?: string | null;
    verification_band?: string | null;
    verification_score?: number | null;

    evidence_score?: number | null;
    integrity_score?: number | null;
    governance_score?: number | null;
    transparency_score?: number | null;
    stability_score?: number | null;
    network_score?: number | null;
    review_score?: number | null;
    dispute_score?: number | null;

    /*
     * TVS canonical component maximums.
     */
    evidence_maximum?: number | null;
    integrity_maximum?: number | null;
    governance_maximum?: number | null;
    transparency_maximum?: number | null;
    stability_maximum?: number | null;
    network_maximum?: number | null;
    review_maximum?: number | null;
    dispute_maximum?: number | null;
    maximum_points?: number | null;

    [key: string]: unknown;
  };

  downstream?: {
    findings?: UCSFindingsState;
    trust_intelligence?: Record<string, unknown>;
    relationships?: UCSRelationshipsState;
    public_trust?: UCSPublicTrustState;
    governance_history?: UCSGovernanceHistoryState;
    governance?: Record<string, unknown>;
    [key: string]: unknown;
  };

  snapshot?: {
    id?: string | null;
    available?: boolean;
    [key: string]: unknown;
  } | null;

  navigation?: {
    internal_claim_path?: string | null;
    [key: string]: unknown;
  };

  metadata?: Record<string, unknown>;

  [key: string]: unknown;
};

export type UCSFreshnessPolicyPayload = {
  freshness_mode?: string | null;
  freshness_basis?: string | null;
  expected_freshness_seconds?: number | null;
  evidence_age_limit_seconds?: number | null;
  change_sensitivity?: boolean | null;
  stale_policy?: string | null;
  event_triggers?: string[];
  review_conditions?: string[];
  revalidation_scope?: string[];
  adaptive_monitoring?: boolean | null;
};

export type UCSCreateDraftTemporalScope = {
  mode: "PERIOD" | "AS_OF" | "LOOKBACK" | "ONGOING";

  period_start?: string | null;
  period_end?: string | null;
  as_of_date?: string | null;

  lookback_value?: number | null;
  lookback_unit?: string | null;

  freshness_requirement?: string | null;
  freshness_policy?: UCSFreshnessPolicyPayload | null;
  temporal_notes?: string | null;
};

export type UCSCreateDraftClaimPayload = {
  claim_type: UCSClaimType;
  name: string;

  institutional_question?: string | null;
  purpose?: string | null;
  business_context?: string | null;
  decision_supported?: string | null;
  consumers?: string | null;
  reliance_limits?: string | null;

  evidence_classes?: string | null;
  source_classes?: string | null;
  authority_requirements?: string | null;
  independence_requirements?: string | null;
  coverage_requirements?: string | null;
  verification_depth?: string | null;
  evidence_quality_notes?: string | null;

  temporal_scope: UCSCreateDraftTemporalScope;

  evidence_scope?: string | null;
  verification_method?: string | null;
  sufficiency_rules?: string | null;
  materiality_context?: string | null;
  freshness_revalidation?: string | null;

  intended_consumers?: string[];
  disclosure_class?: string | null;
  reliance_class?: string | null;
  portability?: string | null;
  reliance_limitations?: string[];

  required_authority_classes?: string[];
  preferred_authority_classes?: string[];
  required_authority_types?: string[];
  preferred_authority_types?: string[];
  authority_bases?: Array<Record<string, unknown>>;

  materiality_basis?: string[];
  decision_impact_dimensions?: string[];
  material_findings?: string[];
  materiality_level?: string;
  materiality_threshold_policy?: string;

  entity_ids?: string[];
  account_ids?: string[];
  member_ids?: string[];
  asset_classes?: string[];
  symbols?: string[];
  strategies?: string[];
  currencies?: string[];
  jurisdictions?: string[];
  source_ids?: string[];
  aggregation_level?: string | null;

  boundaries?: Array<{
    boundary_type: string;
    values: string[];
    mode?: string;
    source?: string | null;
    required?: boolean;
    notes?: string | null;
  }>;

  methodology_notes?: string | null;
};

export type UCSUpdateDraftClaimPayload = {
  name: string;
  institutional_question: string;
  business_context?: string | null;
  decision_supported?: string | null;

  intended_consumers?: string[];
  disclosure_class?: string | null;
  reliance_class?: string | null;
  portability?: string | null;
  reliance_limitations?: string[];

  temporal_scope: UCSCreateDraftTemporalScope;

  evidence_scope?: string | null;
  account_ids?: string[];
  boundaries?: Array<{
    boundary_type: string;
    values: string[];
    mode?: string;
    source?: string | null;
    required?: boolean;
    notes?: string | null;
  }>;
};

export type UCSCreateDraftClaimResponse = {
  claim: UCSClaimResponse["claim"];

  navigation: {
    workspace_id: number;
    claim_id: number | null;
    version_number: number;
    internal_claim_path: string;
    library_path: string;
  };

  metadata: {
    ucs_version: string;
    route_version: string;
    operation: string;
    lifecycle: string;
    visibility: string;
    workspace_id: number;
  };
};

export type EquityCurvePoint = {
  index: number;
  trade_id: number;
  member_id: number;
  symbol: string;
  opened_at: string;
  net_pnl: number;
  cumulative_pnl: number;
};

export type ClaimEquityCurve = {
  claim_schema_id: number;
  claim_hash: string;
  name: string;
  status: string;
  trade_count: number;
  point_count: number;
  starting_equity: number;
  ending_equity: number;
  curve: EquityCurvePoint[];
};

export type ClaimTradeEvidenceRow = {
  index: number;
  trade_id: number;
  workspace_id: number;
  member_id: number;
  symbol: string;
  side: string;
  opened_at: string;
  closed_at?: string | null;
  entry_price: number;
  exit_price?: number | null;
  quantity: number;
  net_pnl: number;
  currency: string;
  tags?: string[];
  source_system?: string | null;
  cumulative_pnl: number | null;
};

export type ClaimTradeScopeReason =
  | "OUTSIDE_PERIOD"
  | "MEMBER_FILTER"
  | "SYMBOL_FILTER"
  | "MANUAL_EXCLUSION";

export type ClaimTradeScopeRow = {
  index: number;
  trade_id: number;
  workspace_id: number;
  member_id: number;
  symbol: string;
  side: string;
  opened_at: string;
  closed_at: string | null;
  entry_price: number;
  exit_price: number | null;
  quantity: number;
  net_pnl: number;
  currency: string;
  tags?: string[];
  source_system?: string | null;
  cumulative_pnl: number | null;
  scope_status: "included" | "excluded";
  exclusion_reason?: ClaimTradeScopeReason | null;
  exclusion_reason_label?: string | null;
  exclusion_reason_detail?: string | null;
};

export type ClaimTradeScopeSummary = {
  workspace_trade_count: number;
  included_trade_count: number;
  excluded_trade_count: number;
  excluded_breakdown: Partial<Record<ClaimTradeScopeReason, number>>;
};

export type ClaimTradeEvidence = {
  claim_schema_id: number;
  claim_hash: string;
  name: string;
  status: string;
  trade_count: number;
  trades: ClaimTradeEvidenceRow[];
  included_trade_count?: number;
  excluded_trade_count?: number;
  included_trades?: ClaimTradeScopeRow[];
  excluded_trades?: ClaimTradeScopeRow[];
  summary?: ClaimTradeScopeSummary;
};

export type EvidencePack = {
  claim_schema_id: number;
  claim_hash?: string;
  exported_at?: string;
  export_version?: string;
  schema_snapshot: Record<string, unknown>;
  trade_set_hash: string;
  metrics_snapshot: Record<string, unknown>;
  equity_curve_snapshot?: Record<string, unknown>;
  methodology_notes: string;
  lifecycle?: {
    status: string;
    verified_at?: string | null;
    published_at?: string | null;
    locked_at?: string | null;
    locked_trade_set_hash?: string | null;
  };
};

export type EvidenceBundleManifest = {
  export_version: string;
  exported_at: string;
  claim_schema_id: number;
  claim_hash: string;
  included_files: string[];
};

export type AuditEvent = {
  id: number;
  event_type: string;
  entity_type: string;
  entity_id: string;
  actor_id?: string | null;
  workspace_id?: string | null;
  provenance_scope?: "WORKSPACE" | "PLATFORM" | "LEGACY_UNCLASSIFIED";
  old_state?: string | null;
  new_state?: string | null;
  metadata_json?: string | null;
  created_at?: string | null;
};

export type V2AuditEvent = {
  id: number;

  event_category: string;
  event_type: string;

  workspace_id: number;
  claim_id?: number | null;
  version_number?: number | null;

  root_claim_id?: number | null;
  parent_claim_id?: number | null;

  entity_type?: string | null;
  entity_id?: string | null;

  actor_id?: string | null;
  actor_type?: string | null;

  old_state?: string | null;
  new_state?: string | null;

  old_visibility?: string | null;
  new_visibility?: string | null;

  claim_hash?: string | null;
  previous_claim_hash?: string | null;

  reason?: string | null;
  summary?: string | null;

  correlation_id?: string | null;
  causation_id?: string | null;

  source_system?: string | null;
  source_event_id?: string | null;

  metadata?: Record<string, unknown> | null;

  occurred_at: string;
  created_at?: string | null;
};

export type EvidenceBundleAuditPayload = {
  claim_schema_id: number;
  claim_hash: string;
  exported_at: string;
  export_version: string;
  event_count: number;
  events: AuditEvent[];
};

export type EvidenceBundle = {
  claim_schema_id: number;
  claim_hash: string;
  exported_at: string;
  export_version: string;
  included_files: string[];
  manifest: EvidenceBundleManifest;
  evidence_pack: EvidencePack;
  audit_events: EvidenceBundleAuditPayload;
};

export type PublicClaim = {
  claim_schema_id: number;
  claim_hash: string;
  root_claim_id?: number | null;
  public_view_path?: string | null;
  verify_path?: string | null;
  name: string;
  verification_status: string;
  trade_count: number;
  net_pnl: number;
  profit_factor: number;
  win_rate: number;
  leaderboard: {
    rank: number;
    member_id?: number;
    member: string;
    net_pnl: number;
    win_rate: number;
    profit_factor: number;
  }[];
  issuer?: ClaimIssuer;
  profile?: PublicTrustProfile | null;
  scope: {
    period_start: string;
    period_end: string;
    included_members: number[];
    included_symbols: string[];
    methodology_notes: string;
    visibility?: string;
  };
  lifecycle: {
    status: string;
    verified_at?: string | null;
    published_at?: string | null;
    locked_at?: string | null;
    locked_trade_set_hash?: string | null;
  };
  lineage?: {
    parent_claim_id?: number | null;
    root_claim_id?: number | null;
    version_number?: number;
  };
  trade_set_hash: string;
  is_publicly_accessible?: boolean;
};

export type PublicClaimDirectoryItem = PublicClaim;

export type PublicVerifyResult = {
  claim_schema_id: number;
  claim_hash: string;
  name: string;
  verification_status: string;
  integrity_status: "valid" | "compromised";
  trade_count: number;
  net_pnl: number;
  profit_factor: number;
  win_rate: number;
  leaderboard: {
    rank: number;
    member_id?: number;
    member: string;
    net_pnl: number;
    win_rate: number;
    profit_factor: number;
  }[];
  issuer?: ClaimIssuer;
  scope: {
    period_start: string;
    period_end: string;
    included_members: number[];
    included_symbols: string[];
    methodology_notes: string;
    visibility?: string;
  };
  lifecycle: {
    status: string;
    verified_at?: string | null;
    published_at?: string | null;
    locked_at?: string | null;
  };
  lineage?: {
    parent_claim_id?: number | null;
    root_claim_id?: number | null;
    version_number?: number;
  };
  trade_set_hash: string;
  trades?: ClaimTradeScopeRow[];
  included_trade_count?: number;
  excluded_trade_count?: number;
  included_trades?: ClaimTradeScopeRow[];
  excluded_trades?: ClaimTradeScopeRow[];
  summary?: ClaimTradeScopeSummary;
  equity_curve?: {
    point_count: number;
    starting_equity: number;
    ending_equity: number;
    curve: EquityCurvePoint[];
  };
  public_view_path?: string;
  verify_path?: string;
};

export type ImportPreviewResponse = {
  preview_session_id: number;
  status: string;

  preview: {
    workspace_id: number;
    source_type: string;
    source_timezone?: string | null;

    rows_received: number;
    rows_accepted: number;
    rows_rejected: number;
    rows_duplicates: number;

    normalized_preview: any[];
    rejected_preview: any[];
    duplicate_preview: any[];
  };

  message: string;
};

export type ConfirmImportPreviewResponse = {
  preview_session_id: number;
  status: string;

  rows_imported: number;
  rows_rejected: number;
  rows_duplicates: number;

  message: string;
};

export type IntegrationProviderType =
  | "manual"
  | "csv"
  | "mt4"
  | "mt5"
  | "broker_api"
  | "platform_api"
  | "webhook"
  | "unknown";

export type VerificationExposureLevel =
  | "internal_only"
  | "unlisted"
  | "public"
  | "external_distribution";

export type ClaimIssuer = {
  id: number;
  name: string;
  type: string;
  network: string;
};

export type ExternalVerificationIdentity = {
  claim_hash: string;
  verify_path: string;
  public_view_path?: string | null;
  trade_set_hash?: string | null;
  verification_status: string;
  integrity_status?: string | null;
  exposure_level: VerificationExposureLevel;
};

export type ExternalVerificationRecord = {
  claim_schema_id: number;
  workspace_id?: number | null;
  name: string;
  identity: ExternalVerificationIdentity;
  scope: {
    period_start: string;
    period_end: string;
    included_members: number[];
    included_symbols: string[];
    methodology_notes: string;
    visibility?: string;
  };
  lifecycle: {
    status: string;
    verified_at?: string | null;
    published_at?: string | null;
    locked_at?: string | null;
  };
  metrics: {
    trade_count: number;
    net_pnl: number;
    profit_factor: number;
    win_rate: number;
  };
  lineage?: {
    parent_claim_id?: number | null;
    root_claim_id?: number | null;
    version_number?: number | null;
  };
};

export type IntegrationSourceMetadata = {
  provider: IntegrationProviderType;
  provider_label?: string | null;
  source_system?: string | null;
  source_account_id?: string | null;
  source_workspace_ref?: string | null;
  sync_mode?: "manual" | "scheduled" | "webhook" | "api" | "unknown";
  last_synced_at?: string | null;
};

export type PlatformCapabilityFlags = {
  public_verification_enabled: boolean;
  public_distribution_enabled: boolean;
  external_verification_enabled: boolean;
  api_access_enabled: boolean;
  broker_import_enabled: boolean;
  webhook_ingestion_enabled: boolean;
};

export type PlatformReadiness = {
  workspace_id?: number | null;
  capabilities: PlatformCapabilityFlags;
  integration_sources: IntegrationSourceMetadata[];
  verification_exposure_level: VerificationExposureLevel;
  recommended_next_step?: string | null;
};

export type ExternalVerificationLookupResult = {
  record: ExternalVerificationRecord;
  platform_readiness?: PlatformReadiness;
};

export type ClaimIntegrityResult = {
  claim_schema_id: number;
  claim_hash?: string;
  name: string;
  status: string;
  integrity_status: "valid" | "compromised";
  trade_count: number;
  stored_hash: string;
  recomputed_hash: string;
  hash_match: boolean;
  verified_at: string;
};

export type ClaimDisputeStatus = "open" | "under_review" | "resolved" | "rejected";

export type ClaimDispute = {
  id: number;
  claim_schema_id: number;
  workspace_id: number;

  status: ClaimDisputeStatus;
  challenge_type: string;
  reason_code: string;

  summary: string;
  evidence_note?: string | null;

  reporter_user_id: number;
  reviewer_user_id?: number | null;

  resolution_note?: string | null;

  opened_at: string;
  updated_at: string;
  resolved_at?: string | null;
};

export type PublicTrustProfile = {
  profile_id: string;
  workspace_id: number;
  name: string;
  type: string;
  network: string;
  claims_count: number;
  locked_claims_count: number;
  contested_claims_count: number;
  average_trust_score: number;
  average_network_score: number;
  total_net_pnl: number;
  trust_profile_band: string;
};

/* ===========================================================
   TVS CANONICAL VERIFICATION CERTIFICATE
   =========================================================== */

export type VerificationTier =
    | "tier_1"
    | "tier_2"
    | "tier_3";

export type VerificationCertificateIdentity = {

    claim_id: number;

    workspace_id: number;

    claim_hash: string;

    verify_path: string;

    public_view_path: string;

    exposure_level: VerificationExposureLevel;

};

export type VerificationCertificateIssuer = {

    id?: number;

    name: string;

    type: string;

    network: string;

};

export type VerificationCertificateVerification = {

    status: string;

    visibility: string;

    canonical: boolean;

    portable: boolean;

    api_addressable: boolean;

};

export type VerificationCertificateLifecycle = {

    verified_at?: string | null;

    published_at?: string |null;

    locked_at?: string | null;

};

export type VerificationCertificateLineage = {

    version_number?: number | null;

    parent_claim_id?: number | null;

    root_claim_id?: number | null;

};

export type VerificationCertificateIntegrity = {

    status: string;

    valid: boolean;

    stored_trade_set_hash?: string | null;

    recomputed_trade_set_hash?: string | null;

};

export type VerificationCertificateScope = {

    period_start?: string | null;

    period_end?: string | null;

    included_trade_count: number;

    excluded_trade_count: number;

    included_member_ids: number[];

    included_symbols: string[];

};

export type VerificationCertificatePerformance = {

    trade_count: number;

    net_pnl: number;

    profit_factor: number;

    win_rate: number;

};

export type VerificationCertificateTrust = {

    score: number;

    band: string;

    tier: VerificationTier;

};

export type VerificationCertificateEvidence = {

    primary_tier: VerificationTier;

    primary_source: string;

    trade_set_hash?: string | null;

};

export type VerificationCertificate = {

    payload_version: string;

    identity: VerificationCertificateIdentity;

    issuer: VerificationCertificateIssuer;

    verification: VerificationCertificateVerification;

    lifecycle: VerificationCertificateLifecycle;

    lineage: VerificationCertificateLineage;

    integrity: VerificationCertificateIntegrity;

    scope: VerificationCertificateScope;

    performance: VerificationCertificatePerformance;

    trust: VerificationCertificateTrust;

    evidence: VerificationCertificateEvidence;

    leaderboard?: PublicClaim["leaderboard"];

    profile?: PublicTrustProfile | null;

    equity_curve?: ClaimEquityCurve;

};

export type PublicProfileResponse = {
  profile: PublicTrustProfile;
  claims: PublicClaimDirectoryItem[];
  claims_count: number;
};

export type ApiErrorPayload = {
  code?: string;
  message?: string;
  detail?: string;
  page?: string;
  plan?: string;
  resource?: string;
  workspace_id?: number;
  used?: number;
  limit?: number;
  recommended_action?: string;
  upgrade_hint?: string;
  upgrade_required?: boolean;
  reason_code?: string;
  action?: string | null;
  required_action?: string;
  required_actor?: string;
  next_step?: string;
  changes_applied?: boolean;
  audit_recorded?: boolean;
  capability?: string;
  investigation_id?: string;
  domain?: string;
  required_level?: string;
  actual_level?: string;
  request_id?: string;
  cf_ray_id?: string;
  upstream?: "cloudflare" | "html";
  retryable?: boolean;
};

export type IISOperationFeedback = {
  outcome: "success" | "error";
  title: string;
  message: string;
  method: string;
  path: string;
  workspace_id?: number;
  status?: number;
  code?: string;
  reason_code?: string;
  action?: string | null;
  required_actor?: string;
  next_step?: string;
  changes_applied?: boolean;
  audit_recorded?: boolean;
  request_id?: string;
  cf_ray_id?: string;
};

export const IIS_OPERATION_FEEDBACK_EVENT = "ttl:iis-operation-feedback";

function isIISMutationRequest(path: string, method: string): boolean {
  return /\/investigations\/v2(?:\/|$)/i.test(path) &&
    ["POST", "PUT", "PATCH", "DELETE"].includes(method.toUpperCase());
}

function getIISWorkspaceId(path: string): number | undefined {
  const match = path.match(/\/workspaces\/(\d+)\/investigations\/v2(?:\/|$)/i);
  if (!match) return undefined;
  const workspaceId = Number(match[1]);
  return Number.isSafeInteger(workspaceId) && workspaceId > 0 ? workspaceId : undefined;
}

function publishIISOperationFeedback(detail: IISOperationFeedback | null): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<IISOperationFeedback | null>(IIS_OPERATION_FEEDBACK_EVENT, { detail }));
}

function getIISApiFailureMessage(payload: ApiErrorPayload | null, fallback: string): string {
  if (typeof payload?.message === "string" && payload.message.trim()) return payload.message;

  const code = String(payload?.code || "").toLowerCase();
  if (code === "workspace_domain_access_denied" || code === "workspace_resource_domain_access_denied") {
    return `This operation requires ${payload?.required_level || "a higher"} level of ${payload?.domain || "workspace"} access. Your current access level is ${payload?.actual_level || "not granted"}.`;
  }
  if (code === "missing_workspace_capability") {
    return "Your current workspace Authorization grants do not include the capability required for this operation.";
  }
  if (code === "missing_investigation_capability") {
    return "Your current Authorization grants do not include the capability required for this investigation operation.";
  }
  return fallback;
}

function getIISOperationLabel(path: string, method: string): string {
  const normalized = path.split("?")[0].toLowerCase();
  if (/\/evidence\/preservation\/[^/]+\/verify$/.test(normalized)) return "Independent preservation verification";
  if (/\/evidence\/preservation\/[^/]+\/status$/.test(normalized)) return "Preservation status update";
  if (/\/evidence\/links\/[^/]+\/preservation$/.test(normalized)) return "Preservation record creation";
  if (/\/evidence\/derived-artifacts/.test(normalized)) return "Derived-artifact operation";
  if (/\/evidence\/acquisition/.test(normalized)) return "Evidence acquisition coordination";
  if (/\/evidence\/links/.test(normalized)) return "Canonical evidence-link operation";
  if (/\/scope|\/authority/.test(normalized)) return "Authority and scope operation";
  if (/\/findings/.test(normalized)) return "Finding and conclusion operation";
  if (/\/recommendations|\/actions/.test(normalized)) return "Recommendation and action operation";
  if (/\/reports/.test(normalized)) return "Investigation reporting operation";
  if (/\/intake/.test(normalized)) return "Investigation intake operation";
  const verb = method.toUpperCase() === "POST" ? "Submission" : method.toUpperCase() === "DELETE" ? "Removal" : "Update";
  return `IIS ${verb.toLowerCase()} operation`;
}

export type VerificationAnalytics = {

    executive: {

        workspace_trust_score: number;

        allocator_ready: boolean;

        network_health: string;

        verification_band: string;

    };

    coverage: {

        verification: number;

        publication: number;

        lock: number;

    };

    lifecycle: {

        draft: number;

        verified: number;

        published: number;

        locked: number;

    };

    visibility: {

        private?: number;

        unlisted?: number;

        public?: number;

    };

    broker_network: {

        total_accounts: number;

        verified: number;

        live: number;

        providers: string[];

    };

    integrity: {

        integrity_score: number;

        open_findings: number;

        resolved: number;

        claims_scanned: number;

        critical: number;

        high: number;

        warning: number;

        fatal: number;

        total_alerts: number;

        audit_events: number;

    };

    claims: {

        id: number;

        name: string;

        status: string;

        visibility: string;

        network_state: string;

        claim_hash?: string | null;

        verified_at?: string | null;

        published_at?: string | null;

        locked_at?: string | null;

    }[];

};

export type ExternalReview = {
  id: number;

  claim_schema_id: number;

  reviewer_name: string;

  reviewer_organization?: string | null;

  reviewer_role: string;

  observation_type: string;

  statement: string;

  rating?: number | null;

  review_direction: string;

  status: string;

  created_at?: string | null;
};

export type ExternalReviewResponse = {
  count: number;
  reviews: ExternalReview[];
};

export type ExternalReviewAnalytics = {
  total_reviews: number;

  roles: Record<string, number>;

  observation_types: Record<string, number>;
};

export type CreateReviewPayload = {
  claim_schema_id: number;

  reviewer_name: string;

  reviewer_organization?: string;

  reviewer_role: string;

  observation_type: string;

  statement: string;

  review_finding?: string;
};

export async function createExternalReview(
  workspaceId: number,
  payload: CreateReviewPayload
) {
  return apiFetch(
    `/external-reviews/workspace/${workspaceId}`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export type TrustScoresAnalytics = {
  average_trust_score: number;
  average_network_score: number;

  claims_count: number;
  locked_claims_count: number;
  contested_claims_count: number;

  total_net_pnl: number;

  trust_profile_band: string;

  workspace_id: number;
  profile_id: string;

  type: string;
  network: string;
};

export type TrustScore = {

  claim_id: number;

  claim_name: string;

  status: string;

  trust_score: number;

  review_count: number;

  average_rating: number;

  tier: string;

  verification_band: string;

  decision: string;

  confidence: number;

  verified_at?: string | null;

  published_at?: string | null;

  locked_at?: string | null;

};

export type TrustScoreResponse = {

  summary: {

    claims: number;

    average_score: number;

    institutional_grade: string;

    verified: number;

    network_score: number;

  };

  count: number;

  scores: TrustScore[];

};

/* ===========================================================
   INSTITUTIONAL INVESTIGATION SYSTEM (IIS)
=========================================================== */

export interface InvestigationNode {

    id: string;

    type: string;

    node_type: string;

    label: string;

    score: number;

    severity?: string;

    metadata?: Record<string, any>;

}

export interface InvestigationRelationship {

    source: string;

    target: string;

    relationship: string;

    weight: number;

    confidence: number;

    metadata: Record<string, any>;

}

export interface InvestigationTimelineEvent {

    timestamp: string;

    category: string;

    title: string;

    description: string;

    severity: string;

    evidence_reference?: string;

    metadata?: Record<string, any>;

}

export interface InvestigationFinding {

    id: string;

    title: string;

    description: string;

    severity: string;

    confidence: number;

    affected_claims: number[];

    affected_trades: number[];

    affected_members: number[];

    affected_accounts: number[];

    affected_sync_jobs: number[];

    evidence: string[];

    recommendation: string;

}

export interface InvestigationRecommendation {

    priority: number;

    title: string;

    rationale: string;

    action: string;

    automated?: boolean;

}

export interface InvestigationCriticalPathStep {
    order: number;
    title: string;
    category: string;
    severity: string;
    description: string;
    metadata: Record<string, unknown>;
}

export interface InvestigationCriticalPath {
    score: number;
    root_cause: string;
    steps: InvestigationCriticalPathStep[];
    recommendations: string[];
}

export interface InvestigationSummary {

    investigation_confidence: number;

    total_findings: number;

    critical_findings: number;

    high_findings: number;

    medium_findings: number;

    low_findings: number;

    informational_findings: number;

    evidence_nodes: number;

    relationships: number;

    timeline_events: number;

    affected_claims: number;

    affected_members: number;

    affected_accounts: number;

    affected_sync_jobs: number;

    overall_risk: string;

    executive_summary: string;

}

export interface InvestigationReport {

    workspace_id: number;

    scope: string;

    scope_id: number;

    status: string;

    generated_at: string;

    metadata?: Record<string, unknown>;

    summary: InvestigationSummary;

    findings: InvestigationFinding[];

    nodes: InvestigationNode[];

    relationships: InvestigationRelationship[];

    timeline: InvestigationTimelineEvent[];

    recommendations: InvestigationRecommendation[];

    critical_path?: InvestigationCriticalPath;

    execution?: InvestigationDomain;

    evidence?: InvestigationDomain;

    governance?: InvestigationDomain;

    broker?: InvestigationDomain;

    synchronization?: InvestigationDomain;

    review?: InvestigationDomain;

    behavior?: InvestigationDomain;

    verification?: InvestigationDomain;

    allocator?: InvestigationDecision;

}

export interface InvestigationDomain {

    name: string;

    confidence: number;

    findings: InvestigationFinding[];

    metadata: Record<string, any>;

}

export interface InvestigationDecision {

    decision: string;

    confidence: number;

    rationale: string;

    residual_risk: string;

    required_actions: string[];

    metadata: Record<string, unknown>;

}

export interface InvestigationDomains {

    execution: InvestigationDomain;

    evidence: InvestigationDomain;

    governance: InvestigationDomain;

    broker: InvestigationDomain;

    synchronization: InvestigationDomain;

    review: InvestigationDomain;

    behavior: InvestigationDomain;

    verification: InvestigationDomain;

    allocator: InvestigationDomain;

}

export type LeaderboardAnalytics = {
  summary: {
    claims: number;
    members: number;
  };

  claim_rankings: any[];

  member_rankings: any[];
};

export type RiskAnalytics = {
  overview: {
    trades: number;
    net_pnl: number;
    wins: number;
    losses: number;
    win_rate: number;
    profit_factor: number;
    max_drawdown: number;
  };

  recent_claims: {
    claim_schema_id: number;
    name: string;
    status: string;
    trade_count: number;
    net_pnl: number;
    profit_factor: number;
    max_drawdown: number;
  }[];
};

export async function getRiskAnalytics(
  workspaceId: number
): Promise<RiskAnalytics> {

  return apiFetch<RiskAnalytics>(
    `/workspace/${workspaceId}/risk-analytics`
  );
}

/* ===========================================================
   EVIDENCE ACQUISITION
=========================================================== */

export interface EvidenceAcquisitionConnectionAggregate {
    engine: string;
    provider: string;
    provider_type: string;
    catalogue_registered: boolean;
    registry_registered: boolean;
    engine_registry_registered: boolean;
    certified: boolean;
    registry_state: string;
    configured_connections: number;
    connected_connections: number;
    healthy_connections: number;
    synchronizing_connections: number;
    failed_connections: number;
    verified_connections: number;
    synchronization_count: number;
    successful_synchronizations: number;
    failed_synchronizations: number;
    evidence_packages: number;
    latest_synchronization: string | null;
    latest_connection_record_updated_at: string | null;
}

export interface EvidenceAcquisitionAdapterReadiness {
    provider_id?: string;
    engine_id?: string;
    identity_kind: "provider" | "transport" | "unknown";
    transport_id?: string;
    identity_maturity?: string;
    adapter_status?: string;
    adapter_module?: string | null;
    adapter_entrypoint?: string | null;
    capabilities?: Record<string, string>;
    required_capabilities?: string[];
    missing_required_capabilities?: string[];
    unknown_required_capabilities?: string[];
    verification_status?: string;
    verification_evidence?: string[];
    verification_scope?: string | null;
    live_provider_connection: "not_verified" | string;
    readiness_state: string;
    runtime_registered: boolean;
    runtime_state: string;
    engine_registry_registered: boolean;
    certified: boolean;
    connection_state: string;
    adapter_contract_verified?: boolean;
    identity_maturity_eligible?: boolean;
    connection_test_eligible: boolean;
    new_connection_eligible: boolean;
    can_acquire_evidence: boolean;
}

export interface EvidenceAcquisitionProviderDefinition {
    name: string;
    engine: string;
    provider_id?: string | null;
    engine_id?: string | null;
    identity_kind?: "provider" | "transport" | "unknown";
    transport_id?: string | null;
    target?: boolean | null;
    maturity?: string | null;
    pack?: string | null;
    legacy_provider_code?: string | null;
    adapter_readiness?: EvidenceAcquisitionAdapterReadiness | null;
    readiness_state?: string;
    new_connection_eligible?: boolean;
    connection_test_eligible?: boolean;
    can_acquire_evidence?: boolean;
    provider_type: string;
    catalogue_registered: boolean;
    registry_registered: boolean;
    engine_registry_registered: boolean;
    certified: boolean;
    registry_state: string;
}

export interface EvidenceAcquisitionEngineSummary {
    registered: boolean;
    healthy: boolean;
    entitled: boolean;
    configured_connections: number;
    connected_connections: number;
    healthy_connections: number;
    verified_connections: number;
    synchronizing_connections: number;
    failed_connections: number;
    evidence_packages: number;
}

export interface EvidenceAcquisitionEvidenceRegistrySummary {
    registered_records: number;
    synchronization_batches: number;
    synchronization_sessions: number;
    latest_registered_at: string | null;
    lifecycle_counts: {
        registered: number;
        verified: number;
        published: number;
    };
}

export interface EvidenceAcquisitionOverview {
    summary: {
        connected_sources: number;
        registered_adapters: number;
        active_synchronizations: number;
        evidence_packages: number;
        configured_connections: number;
        connected_connections: number;
        healthy_connections: number;
        verified_connections: number;
        configured_provider_types: number;
        synchronization_count: number;
        successful_synchronizations: number;
        failed_synchronizations: number;
    };
    runtime: {
        state: string;
        registered_engines: number;
        running_engines: number;
        active_connections: number;
        synchronization_jobs: number;
    };
    providers: {
        total: number;
        catalogue_total: number;
        configured_provider_types: number;
        certified: number;
        active: number;
        synchronizing: number;
        failed: number;
        configured_connections: number;
        connected_connections: number;
        verified_connections: number;
    };
    bridge: {
        registered_engines: number;
        desktop_registered: boolean;
        financial_registered: boolean;
        gateway_registered: boolean;
        healthy: boolean;
        desktop: boolean;
        financial: boolean;
        gateway: boolean;
    };
    engines: {
        gateway: EvidenceAcquisitionEngineSummary;
        desktop: EvidenceAcquisitionEngineSummary;
        financial: EvidenceAcquisitionEngineSummary;
    };
    workspace_connections: EvidenceAcquisitionConnectionAggregate[];
    provider_definitions: EvidenceAcquisitionProviderDefinition[];
    entitled_engines: {
        desktop: boolean;
        gateway: boolean;
        financial: boolean;
    };
    evidence_registry: EvidenceAcquisitionEvidenceRegistrySummary;
}

export interface EvidenceAcquisitionSource {
    name: string;
    engine: string;
    provider_id?: string | null;
    engine_id?: string | null;
    identity_kind?: "provider" | "transport" | "unknown";
    transport_id?: string | null;
    target?: boolean | null;
    maturity?: string | null;
    pack?: string | null;
    legacy_provider_code?: string | null;
    adapter_readiness?: EvidenceAcquisitionAdapterReadiness | null;
    readiness_state?: string;
    new_connection_eligible?: boolean;
    connection_test_eligible?: boolean;
    can_acquire_evidence?: boolean;
    provider_type: string;
    catalogue_registered: boolean;
    registry_registered: boolean;
    engine_registry_registered: boolean;
    certified: boolean;
    registry_state: string;
    active: boolean;
    connected: boolean;
    state: string;
    configured_connections: number;
    connected_connections: number;
    healthy_connections: number;
    verified_connections: number;
    synchronizing_connections: number;
    failed_connections: number;
    synchronization_count: number;
    successful_synchronizations: number;
    failed_synchronizations: number;
    evidence_packages: number;
}

/* ===========================================================
   V2 EVIDENCE REGISTRY
   =========================================================== */

export interface V2EvidenceRegistryProvider {
  provider_name: string;
  provider_platform: string;
  broker_server: string | null;
  broker_account_id: string | null;
  broker_account_name: string | null;
  account_state: string | null;
  account_currency: string | null;
  original_ticket_id: string | null;
  original_deal_id: string | null;
  original_order_id: string | null;
  original_position_id: string | null;
  original_execution_id: string | null;
}

export interface V2EvidenceRegistryRecord {
  canonical_evidence_id: string;
  evidence_type: string;
  workspace_id: number | null;
  provider_id: string | null;
  evidence_hash: string;
  evidence_version: number;
  lifecycle: string;
  synchronization_batch: string | null;
  synchronization_session: string | null;
  registered_at: string | null;
  registered_at_utc: string | null;
  registered_at_timezone: string;

  provider: V2EvidenceRegistryProvider;

  metadata: Record<string, unknown>;
}

export interface V2EvidenceRegistryDetail
  extends V2EvidenceRegistryRecord {
  registered_at_utc: string | null;
  registered_at_timezone: string;
  advanced_lineage_available?: boolean;

  canonical_payload: Record<string, unknown> | null;
  provenance_payload: Record<string, unknown> | null;

  payload_hash: string | null;
  evidence_payload_size: number | null;
}

export interface V2EvidenceRegistryPagination {
  page: number;
  page_size: number;
  total_records: number;
  total_pages: number;
  has_previous: boolean;
  has_next: boolean;
}

export interface V2EvidenceRegistryPage {
  workspace_id: number;
  evidence_type: string | null;
  evidence_types: string[] | null;
  filters?: {
    evidence_type: string | null;
    provider_name: string | null;
    lifecycle: string | null;
    evidence_class: string | null;
  };
  records: V2EvidenceRegistryRecord[];
  pagination: V2EvidenceRegistryPagination;
}

export interface V2EvidencePackage {
  synchronization_batch: string;
  record_count: number;
  synchronization_session: string | null;
  provider_name: string | null;
  provider_platform: string | null;
  broker_account_id: string | null;
  first_registered_at: string | null;
  last_registered_at: string | null;
}

export interface V2EvidencePackagePage {
  workspace_id: number;
  packages: V2EvidencePackage[];
  pagination: {
    page: number;
    page_size: number;
    total_packages: number;
    total_pages: number;
    has_previous: boolean;
    has_next: boolean;
  };
}

export interface V2EvidenceRegistryResponse {
  workspace_id: number;
  records: V2EvidenceRegistryRecord[];
}

export interface V2EvidenceRegistrySummary {
  workspace_id: number;
  total_records: number;
  lifecycle_counts: Record<string, number>;
  provider_counts: Record<string, number>;
  evidence_type_counts: Record<string, number>;
}

export interface V2EvidenceRegistrySearchResponse {
  workspace_id: number;
  query: string;
  filters?: {
    evidence_type: string | null;
    provider_name: string | null;
    lifecycle: string | null;
    evidence_class: string | null;
  };
  results: V2EvidenceRegistryRecord[];
  pagination: V2EvidenceRegistryPagination;
}

export interface V2EvidencePackage {
    synchronization_batch: string;
    record_count: number;
    synchronization_session: string | null;
    provider_name: string | null;
    provider_platform: string | null;
    broker_account_id: string | null;
    first_registered_at: string | null;
    last_registered_at: string | null;
}

export interface V2EvidencePackagePage {
    workspace_id: number;
    packages: V2EvidencePackage[];
    pagination: {
        page: number;
        page_size: number;
        total_packages: number;
        total_pages: number;
        has_previous: boolean;
        has_next: boolean;
    };
}

export async function getV2EvidencePackagesPage(
    workspaceId: number,
    page = 1,
    pageSize = 25,
): Promise<V2EvidencePackagePage> {
    return apiFetch<V2EvidencePackagePage>(
        `/workspaces/${workspaceId}/evidence-registry/v2/packages?page=${page}&page_size=${pageSize}`,
    );
}

export interface EvidenceAcquisitionSynchronization {

    id: string;

    provider: string;

    status: string;

    progress: number;

    started_at?: string | null;

    completed_at?: string | null;

}

export interface EvidenceAcquisitionDiagnostics {
    runtime_state: string;
    runtime_health: string;
    registered_engines: number;
    registered_providers: number;
    active_connections: number;
    synchronization_jobs: number;
    running_engines: number;
    failed_engines: number;
    certified_providers: number;
    runtime_version: string;
    started_at: string | null;
    stopped_at: string | null;
    last_health_check: string | null;
    bridge: {
        registered_engines: number;
        desktop_registered: boolean;
        financial_registered: boolean;
        gateway_registered: boolean;
        reporting_registered: boolean;
        healthy: boolean;
        desktop: boolean;
        financial: boolean;
        gateway: boolean;
        reporting: boolean;
    };
    engine_checks: Array<{
        engine: string;
        registered: boolean;
        healthy: boolean;
        status: string;
        provider_count: number;
    }>;
    health_checks: Array<{
        component: string;
        status: string;
        checked_at: string | null;
        detail?: string;
    }>;
    health_check_counts: {
        total: number;
        healthy: number;
        degraded: number;
        unhealthy: number;
        informational?: number;
        not_recorded?: number;
        unknown: number;
    };
    workspace_id?: number;
    workspace_summary?: {
        configured_connections: number;
        connected_connections: number;
        healthy_connections: number;
        verified_connections: number;
        failed_connections?: number;
        synchronization_attempts: number;
        successful_synchronizations: number;
        failed_synchronizations: number;
        successful_synchronization_provider_group_coverage?: number;
        active_synchronizations: number;
        latest_synchronization?: string | null;
        configured_provider_groups: number;
        certified_provider_groups: number;
    };
    workspace_engine_checks?: Array<{
        engine: "desktop" | "gateway" | "financial";
        component: string;
        status: string;
        registered: boolean;
        runtime_healthy: boolean;
        runtime_status?: string;
        configured_connections: number;
        connected_connections: number;
        healthy_connections: number;
        verified_connections: number;
        failed_connections?: number;
        detail: string;
    }>;
}

/* -----------------------------------------------------------
   Overview
------------------------------------------------------------ */

export async function getEvidenceAcquisitionOverview(
    workspaceId: number,
): Promise<EvidenceAcquisitionOverview> {

    return apiFetch<EvidenceAcquisitionOverview>(
        `/workspaces/${workspaceId}/evidence-acquisition/overview`,
    );

}

/* -----------------------------------------------------------
   Sources
------------------------------------------------------------ */

export async function getEvidenceAcquisitionSources(
    workspaceId: number,
): Promise<EvidenceAcquisitionSource[]> {

    return apiFetch<EvidenceAcquisitionSource[]>(
        `/workspaces/${workspaceId}/evidence-acquisition/sources`,
    );

}

/* -----------------------------------------------------------
   Synchronization Center
------------------------------------------------------------ */

export async function getEvidenceAcquisitionSynchronizations(
    workspaceId: number,
): Promise<EvidenceAcquisitionSynchronization[]> {

    return apiFetch<EvidenceAcquisitionSynchronization[]>(
        `/workspaces/${workspaceId}/evidence-acquisition/synchronizations`,
    );

}

/* -----------------------------------------------------------
   Diagnostics
------------------------------------------------------------ */

export async function getEvidenceAcquisitionDiagnostics(
    workspaceId: number,
): Promise<EvidenceAcquisitionDiagnostics> {

    return apiFetch<EvidenceAcquisitionDiagnostics>(
        `/workspaces/${workspaceId}/evidence-acquisition/diagnostics`,
    );

}

export async function testDesktopConnection(
    workspaceId: number,
    payload: DesktopConnectionTestRequest,
): Promise<DesktopConnectionTestResponse> {

    return apiFetch<DesktopConnectionTestResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/desktop/test`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

export async function createDesktopConnection(
    workspaceId: number,
    payload: DesktopConnectionCreateRequest,
): Promise<DesktopConnectionCreateResponse> {

    return apiFetch<DesktopConnectionCreateResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/desktop/create`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

export async function testPairedDesktopConnection(
    workspaceId: number,
    connectionId: string,
): Promise<TestPairedDesktopConnectionResponse> {
    return apiFetch<TestPairedDesktopConnectionResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/${encodeURIComponent(
            connectionId,
        )}/verify`,
        {
            method: "POST",
            body: JSON.stringify({}),
        },
    );
}

export async function downloadDesktopBridge(
    workspaceId: number,
    connectionId: string,
    bridgeDownloadUrl?: string,
    filename = "TTLBridge.mq4",
): Promise<void> {
    const path =
        bridgeDownloadUrl ||
        `/api/workspaces/${workspaceId}/provider-connections/${encodeURIComponent(
            connectionId,
        )}/bridge/download`;

    await apiDownload(
        path,
        filename,
    );
}

export async function testGatewayConnection(
    workspaceId: number,
    payload: GatewayConnectionTestRequest,
): Promise<GatewayConnectionTestResponse> {
    return apiFetch<GatewayConnectionTestResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/gateway/test`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

export async function createGatewayConnection(
    workspaceId: number,
    payload: GatewayConnectionCreateRequest,
): Promise<GatewayConnectionCreateResponse> {
    return apiFetch<GatewayConnectionCreateResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/gateway/create`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

export async function testFinancialConnection(
    workspaceId: number,
    payload: FinancialConnectionTestRequest,
): Promise<FinancialConnectionTestResponse> {
    return apiFetch<FinancialConnectionTestResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/financial/test`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

export async function createFinancialConnection(
    workspaceId: number,
    payload: FinancialConnectionCreateRequest,
): Promise<FinancialConnectionCreateResponse> {
    return apiFetch<FinancialConnectionCreateResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/financial/create`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

/* ===========================================================
   PROVIDER CONNECTIONS
=========================================================== */

export interface ProviderConnectionsOverview {

    summary: {
        supported_providers: number;

        configured_connections: number;
        verified_connections: number;
        healthy_connections: number;
        synchronizing: number;
        evidence_packages: number;
        last_successful_sync: string | null;
    };

    engines: {

        desktop: {
            name: string;
            display_name?: string;
            supported_providers: number;

            configured_connections: number;
            active_connections: number;
            synchronizing_connections: number;
            healthy_connections: number;
            initialized: boolean;
            running: boolean;
            healthy: boolean;
        };

        gateway: {
            name: string;
            display_name?: string;
            supported_providers: number;

            configured_connections: number;
            active_connections: number;
            synchronizing_connections: number;
            healthy_connections: number;
            initialized: boolean;
            running: boolean;
            healthy: boolean;
        };

        financial: {
            name: string;
            display_name?: string;
            supported_providers: number;

            configured_connections: number;
            active_connections: number;
            synchronizing_connections: number;
            healthy_connections: number;
            initialized: boolean;
            running: boolean;
            healthy: boolean;
        };

    };

}

export interface ProviderConnectionEngine {

    id: string;

    name: string;

    supported_providers: number;

    configured_connections: number;

    healthy_connections: number;

    status: string;

}

export interface ProviderConnectionRecord {
    id: string;
    workspace_id: number;
    connection_name: string;
    provider: string;
    engine: string;
    environment: string;
    status: string;
    health: string;
    connected: boolean;
    verified: boolean;
}

export interface ProviderConnectionStatistics {
    synchronization_count: number;
    successful_synchronizations: number;
    failed_synchronizations: number;
    evidence_packages: number;
    last_synchronization: string | null;
}

export interface DesktopAgentBindingInfo {
    schema_version: 1;
    binding_status: "discovery_bound";
    provider_verification_status: "not_verified";
    provider_key: string;
    agent: {
        agent_id: string;
        agent_label: string | null;
        last_seen_at: string;
    };
    installation: {
        installation_id: string;
        display_name: string | null;
        publisher: string | null;
        display_version: string | null;
    };
    account: null | {
        account_ref: string;
        account_label: string;
        broker_name: string | null;
        server_name: string | null;
        environment: "demo" | "live" | "contest" | "unknown";
        currency: string | null;
        connection_state: "connected" | "disconnected" | "unknown";
        source: string | null;
    };
    provider_readiness: null | {
        status: string;
        reason_code: string;
        checked_at: string | null;
    };
    inventory: {
        sha256: string;
        discovered_at: string;
        collected_at: string;
        received_at: string;
    };
    bound_at: string;
    bound_by_user_id: number;
}

export interface ProviderConnectionDetail {
    id: string;
    workspace_id: number;
    connection_name: string;
    provider: string;
    engine: string;
    environment: string;
    status: string;
    health: string;
    verified: boolean;
    connected: boolean;
    created_at: string;
    updated_at: string;
    statistics: ProviderConnectionStatistics;
    bridge_required?: boolean;
    bridge_mode?: string | null;
    bridge_name?: string | null;
    bridge_version?: string | null;
    bridge_pairing_state?: string;
    bridge_download_url?: string | null;
    bridge_endpoint?: string | null;
    bridge_local_port?: number | null;
    bridge_client_id?: number | null;
    desktop_agent_binding?: DesktopAgentBindingInfo | null;
}

export interface DesktopConnectionVerificationCheck {
    name: string;
    passed: boolean;
    message: string;
    observed: any;
    expected: any;
}

export interface DesktopConnectionVerificationResponse {
    provider: string;
    verified: boolean;
    checks: DesktopConnectionVerificationCheck[];
    error: string | null;
    snapshot: {
        provider: string;
        provider_version?: string | null;
        connected: boolean;
        account_id?: string | null;
        broker?: string | null;
        server?: string | null;
        terminal?: string | null;
        terminal_version?: string | null;
        metadata?: Record<string, any>;
    } | null;
}

export interface ProviderConnectionActivity {

    total: number;

    connected: number;

    disconnected: number;

    failed: number;

    synchronizing: number;

}


/* ===========================================================
   INSTITUTIONAL EVIDENCE CONNECTIVITY — API CONTRACTS
   =========================================================== */

export interface InstitutionalProfile {
    institutional_profile_id: string;
    workspace_id: number;
    legal_name: string;
    institution_type: string;
    jurisdiction?: string | null;
    operating_model?: string | null;
    metadata?: Record<string, unknown>;
    created_at?: string;
    updated_at?: string;
}

export interface IECSourceNode {
    source_node_id: string;
    workspace_id: number;
    institutional_profile_id: string;
    psc_id: string;
    source_label: string;
    source_category: string;
    connection_id?: string | null;
    parent_source_node_id?: string | null;
    state: string;
    metadata?: Record<string, unknown>;
    created_at?: string;
    updated_at?: string;
}

export interface IECSourceRelationship {
    relationship_id: string;
    workspace_id: number;
    institutional_profile_id: string;
    source_node_id: string;
    related_source_node_id: string;
    relationship_type: string;
    effective_from?: string;
    effective_to?: string | null;
    declared_by?: string | null;
    evidence_refs?: string[];
    metadata?: Record<string, unknown>;
}

export interface IECGrant {
    grant_id: string;
    workspace_id: number;
    institutional_profile_id: string;
    source_node_ids: string[];
    psc_ids: string[];
    operations: string[];
    evidence_families: string[];
    record_types: string[];
    fields: string[];
    source_metric_keys: string[];
    authorized_scope: Record<string, unknown>;
    authorized_time_scope: {
        start?: string | null;
        end?: string | null;
        as_of?: string | null;
    };
    authorization_scope_ref?: string | null;
    has_secret_reference: boolean;
    has_credential_reference: boolean;
    expires_at?: string | null;
    revoked_at?: string | null;
    license_state: string;
    license_reference?: string | null;
    granted_by?: string | null;
    consent_reference?: string | null;
    read_only: boolean;
    state: string;
    effective_from?: string;
    metadata?: Record<string, unknown>;
}

export interface IECEvent {
    event_id: string;
    workspace_id: number;
    institutional_profile_id: string;
    event_type: string;
    occurred_at?: string;
    actor_type?: string;
    actor_ref?: string | null;
    source_node_id?: string | null;
    psc_id?: string | null;
    connection_id?: string | null;
    authorization_grant_ref?: string | null;
    before_state?: Record<string, unknown>;
    after_state?: Record<string, unknown>;
    reason?: string | null;
    correlation_id?: string | null;
    metadata?: Record<string, unknown>;
}

export interface IECCapability {
    capability_key: string;
    evidence_domain?: string;
    record_types?: string[];
    fields?: string[];
    acquisition_engines?: string[];
    supported_operations?: string[];
    historical_coverage?: unknown;
    state: string;
    discovered_at?: string | null;
    effective_from?: string | null;
    effective_to?: string | null;
    evidence_basis?: string;
    notes?: string | null;
}

export interface IECCapabilitiesResponse {
    workspace_id: number;
    institutional_profile_id: string;
    source_node_id: string;
    psc_id: string;
    capabilities: IECCapability[];
    capability_semantics?: string;
}

/**
 * IEC enriches the existing provider-connection representation.
 * It does not create a second provider-connection registry.
 */
export interface IECProviderConnection
    extends ProviderConnectionRecord {
    provider_source_context_id?: string | null;
    bridge_required?: boolean;
    bridge_mode?: string | null;
}

export interface IECProfileTopology {
    profile: InstitutionalProfile;
    source_nodes: IECSourceNode[];
    relationships: IECSourceRelationship[];
    acquisition_enabled: boolean;
    acquisition_disabled_reason?: string | null;
}

export interface IECProfileListResponse {
    workspace_id: number;
    profiles: InstitutionalProfile[];
}

/* IEC request payloads */

export interface IECProfileCreatePayload {
    legal_name: string;
    institution_type: string;
    jurisdiction?: string | null;
    operating_model?: string | null;
    metadata?: Record<string, unknown>;
}

export interface IECAttachSourcePayload {
    psc_id: string;
    source_label?: string;
    source_category?: string;
    parent_source_node_id?: string | null;
    metadata?: Record<string, unknown>;
}

export interface IECRelationshipCreatePayload {
    source_node_id: string;
    related_source_node_id: string;
    relationship_type: string;
    effective_from?: string | null;
    effective_to?: string | null;
    evidence_refs?: string[];
    metadata?: Record<string, unknown>;
}

export interface IECAuthorizationGrantCreatePayload {
    source_node_ids: string[];
    psc_ids: string[];
    operations: string[];
    evidence_families: string[];
    record_types?: string[];
    fields?: string[];
    source_metric_keys?: string[];
    authorized_scope?: Record<string, unknown>;
    authorized_time_scope?: {
        start?: string | null;
        end?: string | null;
        as_of?: string | null;
    };
    authorization_scope_ref?: string;

    // References only. Never pass raw passwords, tokens or API keys.
    credential_reference?: string;
    secret_reference?: string;

    expires_at?: string;
    license_reference?: string;
    license_state?: string;
    consent_reference?: string;
    metadata?: Record<string, unknown>;
}

export interface IECAuthorizationGrantRevokePayload {
    reason: string;
}

/* ===========================================================
   IEC — INSTITUTION-OWNED SYSTEM CONNECTIVITY
   This is separate from attaching an existing provider connection.
   =========================================================== */

export type InstitutionalSourceRole =
    | "TRADING"
    | "RISK"
    | "PORTFOLIO"
    | "FINANCIAL"
    | "CUSTODY"
    | "REPORTING"
    | "CONTROL"
    | "TECHNOLOGY"
    | "DILIGENCE";

export type InstitutionalApiAuthMode = "NONE" | "BEARER_ENV_REF";

export interface InstitutionalSourceMetricDeclaration {
    metric_key: string;
    unit?: string;
    methodology_name?: string;
    methodology_version?: string;
    input_basis?: string;
    granularity?: string;
    description?: string;
    history_start?: string;
    history_end?: string;
    history_coverage_state?: string;
    /** Exact source-native input record dependencies, when declared by the provider. */
    input_record_type?: string;
    input_record_types?: string[];
}

/** Evidence-family-scoped contract for v1.1; declarations are not observed evidence. */
export interface InstitutionalFamilyCapability {
    evidence_family: string;
    record_types: string[];
    fields: string[];
    granularities: string[];
    source_metrics: InstitutionalSourceMetricDeclaration[];
    /** Source-declared minimum raw field projection per record type, if available. */
    record_requirements?: Array<{
        record_type: string;
        required_fields: string[];
    }>;
    history: {
        coverage_state?: string | null;
        start?: string | null;
        end?: string | null;
        notes?: string | null;
    };
}

export interface InstitutionalSystemConfigurationUpdatePayload {
    base_url: string;
    health_path: string;
    capabilities_path: string;
    acquisition_path: string;
    auth_mode: InstitutionalApiAuthMode;
    /** Supply only when adding/replacing a server-side reference; never returned by list APIs. */
    credential_reference?: string;
    /** Blank/unset auto-pins the source-declared version on the next successful discovery. */
    expected_schema_version: string;
    /** True only when an approved schema version is explicitly entered above. */
    retain_schema_pin: boolean;
}

export interface InstitutionalSystemConfigurationUpdateResponse {
    system: InstitutionalSystemConnection;
    configuration_changed: boolean;
    capabilities_invalidated: boolean;
    required_next_steps: string[];
    evidence_acquired: false;
    acquisition_enabled: false;
}

export interface InstitutionalParentChildCatalogEntry {
    system_key: string;
    system_name: string;
    source_role: InstitutionalSourceRole;
    schema_version: string;
    capabilities_path: string;
    acquisition_path: string;
    evidence_families: string[];
    institution_name?: string;
    parent_system_id?: string;
    dataset_role?: string;
    record_type_count?: number;
    source_metric_key_count?: number;
    already_registered: boolean;
    existing_connection_id?: string | null;
}

export interface InstitutionalParentChildCatalogResponse {
    contract: "TTL_IEC_PARENT_CHILD_API_CATALOG";
    version: "1.0";
    workspace_id: number;
    institutional_profile_id: string;
    institution_name: string;
    parent_system_connection_id: string;
    parent_source_node_id: string;
    parent_system_key: string;
    parent_system_name: string;
    parent_remote_system_id?: string | null;
    systems: InstitutionalParentChildCatalogEntry[];
    catalogued_child_count: number;
    already_registered_count: number;
    evidence_acquired: false;
    acquisition_enabled: false;
}

export interface InstitutionalSystemCreatePayload {
    system_key: string;
    system_name: string;
    vendor_name: string;
    source_role: InstitutionalSourceRole;
    environment: string;
    base_url: string;
    health_path: string;
    capabilities_path: string;
    acquisition_path: string;
    auth_mode: InstitutionalApiAuthMode;
    credential_reference?: string;
    expected_schema_version?: string;
    evidence_families: string[];
    record_types: string[];
    fields: string[];
    source_metric_keys: string[];
    /** Register only if the selected child key is present in this parent's live validated catalog. */
    parent_system_connection_id?: string;
}

export interface InstitutionalApiCapabilities {
    contract: "TTL_INSTITUTIONAL_SOURCE_API";
    version: "1.0" | "1.1";
    system_id: string;
    system_name: string;
    schema_version: string;
    /** Optional source-declared deployment environment; informational, not trusted policy. */
    source_environment?: string | null;
    /** Original label supplied by the source when it differs from the canonical category. */
    source_environment_label?: string | null;
    /** Exact source-declared identifiers for a bounded grant-scope chooser. */
    scope_catalog?: Record<string, string[]>;
    evidence_families: string[];
    record_types: string[];
    fields: string[];
    /** Metadata about metrics only; discovery must not return metric values. */
    source_metrics: InstitutionalSourceMetricDeclaration[];
    history: {
        coverage_state?: string | null;
        start?: string | null;
        end?: string | null;
        notes?: string | null;
    };
    /** Present for v1.1. Keep each record/field/metric associated with its family. */
    family_capabilities?: InstitutionalFamilyCapability[];
}

export interface InstitutionalSystemConnection {
    system_connection_id: string;
    workspace_id: number;
    institutional_profile_id: string;
    source_node_id: string;
    psc_id: string;
    system_key: string;
    system_name: string;
    vendor_name: string;
    source_role: InstitutionalSourceRole;
    environment: string;
    transport_type: "HTTP_JSON_API" | "HTTPS_JSON_API";
    base_url: string;
    health_path: string;
    capabilities_path: string;
    acquisition_path: string;
    auth_mode: InstitutionalApiAuthMode;
    has_credential_reference: boolean;
    expected_schema_version?: string | null;
    declared_evidence_families: string[];
    declared_record_types: string[];
    declared_fields: string[];
    declared_source_metric_keys: string[];
    discovered_capabilities: InstitutionalApiCapabilities | Record<string, never>;
    state: string;
    last_test_at?: string | null;
    last_discovery_at?: string | null;
    last_http_status?: number | null;
    last_error_code?: string | null;
    created_by?: string | null;
    created_at?: string | null;
    updated_at?: string | null;
    /** Optional topology link for child APIs discovered from another registered connection. */
    parent_system_connection_id?: string | null;
    parent_system_name?: string | null;
    parent_system_key?: string | null;
    /** Connection listing does not authorize acquisition; the separate general route evaluates its own server gates. */
    acquisition_enabled: false;
}

export interface InstitutionalSystemListResponse {
    workspace_id: number;
    institutional_profile_id: string;
    systems: InstitutionalSystemConnection[];
    transport_scope: "HTTP(S)_JSON_API";
    acquisition_enabled: false;
    message: string;
}

export interface InstitutionalSystemTestResponse {
    system: InstitutionalSystemConnection;
    test: {
        health_state: "HEALTHY";
        http_status: number;
        authentication_mode: InstitutionalApiAuthMode;
    };
    evidence_acquired: false;
    acquisition_enabled: false;
}

export interface InstitutionalSystemDiscoveryResponse {
    system: InstitutionalSystemConnection;
    capabilities: InstitutionalApiCapabilities;
    psc_capability_profiles_registered: number;
    capability_semantics: string;
    evidence_acquired: false;
    acquisition_enabled: false;
}

export interface InstitutionalCapabilityInspectionResponse {
    contract: "TTL_IEC_CAPABILITY_INSPECTION";
    contract_version: "1.0";
    inspection_status: "VALIDATED_SOURCE_DECLARATIONS" | "NOT_DISCOVERED";
    source_identity: {
        system_id: string;
        system_name: string;
        schema_version?: string | null;
        capability_contract_version?: "1.0" | "1.1" | null;
    };
    snapshot: InstitutionalApiCapabilities | null;
    family_scoped: boolean;
    family_selection_allowed: boolean;
    counts: {
        evidence_family_count: number;
        family_capability_count: number;
        record_type_declaration_count: number;
        field_declaration_count: number;
        source_metric_declaration_count: number;
    };
    workspace_declaration: {
        evidence_families: string[];
        record_types: string[];
        fields: string[];
        source_metric_keys: string[];
    };
    source_connection?: {
        system_connection_id: string;
        state: string;
        last_discovery_at?: string | null;
        last_test_at?: string | null;
    };
    limitations: string[];
    source_metric_values_included: false;
    evidence_acquired: false;
    authorization_granted: false;
    acquisition_enabled: false;
}

export interface InstitutionalCapabilitySelectionPayload {
    selected_evidence_families: string[];
    reason: string;
}

export interface InstitutionalCapabilitySelectionResponse {
    contract: "TTL_IEC_CAPABILITY_SELECTION";
    contract_version: "1.0";
    system: InstitutionalSystemConnection;
    selected_evidence_families: string[];
    record_types: string[];
    fields: string[];
    source_metric_keys: string[];
    selection_semantics: "WORKSPACE_SELECTED_SOURCE_DECLARATIONS_NOT_AUTHORIZATION";
    authorization_granted: false;
    evidence_acquired: false;
    acquisition_enabled: false;
}

/** Narrow request contract for the explicitly guarded synthetic staging route. */
export interface IECClaimAcquisitionRequest {
    idempotency_key: string;
    correlation_id?: string | null;
}

export interface IECClaimAcquisitionRouteResult {
    route_id: string;
    requirement_id: string;
    source_node_id: string;
    psc_id: string;
    connection_id: string | null;
    adapter_ref: string;
    dispatch_family: string;
    transport_outcome: string;
    registration_outcome: string;
    registered_evidence_refs: string[];
    registered_source_metric_refs: string[];
}

export interface IECClaimAcquisitionRequirementResult {
    requirement_id: string;
    availability_state: string;
    requested: boolean;
    supported?: boolean | null;
    authorized?: boolean | null;
    returned: boolean;
    registered: boolean;
    records_returned: number;
    observed_fields: string[];
    observed_record_types: string[];
    coverage_ratio?: number | null;
    limitations: string[];
    reason_codes: string[];
    evidence_refs: string[];
    registered_source_metric_refs: string[];
}

export interface IECClaimAcquisitionResponse {
    contract: "TTL_IEC_CLAIM_ACQUISITION_RESPONSE";
    contract_version: "1.0";
    status: "COMPLETED" | "PARTIAL" | "FAILED";
    workspace_id: number;
    institutional_profile_id: string;
    system_connection_id: string;
    source_node_id: string;
    psc_id: string;
    source_environment: "TEST";
    claim_id: number;
    claim_version_number: number;
    mapping_registry_version: string;
    selected_mapping_ids: string[];
    selected_requirement_count: number;
    request_id: string;
    correlation_id: string;
    idempotency_key: string;
    transport_outcome: string;
    registration_outcome: string;
    canonical_availability_state: string;
    routes: IECClaimAcquisitionRouteResult[];
    requirements: IECClaimAcquisitionRequirementResult[];
    registered_evidence_refs: string[];
    registered_source_metric_refs: string[];
    errors: Array<{ stage: string; reason: string }>;
    fixture_marker: "SYNTHETIC_FIXTURE_ONLY";
    claim_sufficiency_evaluated: false;
    tvs_verdict: null;
    claim_lifecycle_mutated: false;
}


/** General product endpoint request: routing, scope and mappings are server-owned. */
export interface IECGeneralClaimAcquisitionRequest {
    idempotency_key: string;
    correlation_id?: string | null;
}

/** General claim-scoped acquisition response; never a sufficiency or TVS verdict. */
export interface IECGeneralClaimAcquisitionResponse {
    contract: "TTL_IEC_GENERAL_CLAIM_ACQUISITION_RESPONSE";
    contract_version: "1.0";
    status: "COMPLETED" | "PARTIAL" | "FAILED";
    workspace_id: number;
    institutional_profile_id: string;
    system_connection_id: string;
    source_node_id: string;
    psc_id: string;
    source_environment: string;
    claim_id: number;
    claim_version_number: number;
    mapping_registry_version: string;
    selected_mapping_ids: string[];
    selected_requirement_count: number;
    mapping_subset_complete_for_claim_profile: false;
    request_id: string;
    correlation_id: string;
    idempotency_key: string;
    transport_outcome: string;
    registration_outcome: string;
    canonical_availability_state: string;
    routes: IECClaimAcquisitionRouteResult[];
    requirements: IECClaimAcquisitionRequirementResult[];
    registered_evidence_refs: string[];
    registered_source_metric_refs: string[];
    errors: Array<{ stage: string; reason: string }>;
    claim_sufficiency_evaluated: false;
    tvs_verdict: null;
    claim_lifecycle_mutated: false;
}


/* ===========================================================
   IEC -> CLAIM-TYPE DISCOVERABILITY CONTRACT

   These are metadata/index contracts, not verification decisions.
   The eventual Registry registration path must persist these links
   alongside each registered raw-evidence item or source metric.
   Claim Operations/UCS remains authoritative for requirements and
   TVS remains authoritative for sufficiency/verdicts.
   =========================================================== */

export type CanonicalUCSClaimType = Exclude<UCSClaimType, "OPERATIONAL" | "NETWORK">;
export type IECMappedEvidenceKind = "RAW_EVIDENCE" | "SOURCE_METRIC";
export type IECClaimMappingBasis =
    | "UCS_REQUIREMENT_PROFILE"
    | "TTL_CURATED_CROSSWALK"
    | "SOURCE_DECLARATION"
    | "HUMAN_REVIEW";
export type IECClaimMappingState = "PROPOSED" | "APPROVED" | "RETIRED";

/**
 * One candidate relationship between an evidence family/record/metric and a
 * canonical claim type. Source self-declaration alone is not an approved
 * mapping, and this record never represents claim sufficiency.
 */
export interface IECClaimTypeMapping {
    mapping_id?: string;
    evidence_kind: IECMappedEvidenceKind;
    evidence_family: string;
    record_type?: string | null;
    source_metric_key?: string | null;
    claim_type: CanonicalUCSClaimType;
    evidence_role?: string | null;
    mapping_basis: IECClaimMappingBasis;
    mapping_version: string;
    state: IECClaimMappingState;
    notes?: string | null;
}

/**
 * Intended read/index shape for an individual registered evidence object or
 * source-produced metric after canonical registration. This is a frontend/API
 * contract only until the UEA/Registry registration payload and persistence
 * path explicitly implement it. Do not fake a registry receipt from this type.
 */
export interface IECRegisteredEvidenceClaimIndex {
    workspace_id: number;
    canonical_evidence_id: string;
    institutional_profile_id: string;
    source_node_id: string;
    psc_id: string;
    evidence_kind: IECMappedEvidenceKind;
    evidence_family: string;
    record_type?: string | null;
    source_metric_key?: string | null;
    source_metric_producer?: string | null;
    observed_at?: string | null;
    claim_type_mappings: IECClaimTypeMapping[];
    mapping_version: string;
    claim_sufficiency_evaluated: false;
}


export async function getProviderConnectionsOverview(
    workspaceId: number,
): Promise<ProviderConnectionsOverview> {

    return apiFetch<ProviderConnectionsOverview>(
        `/api/workspaces/${workspaceId}/provider-connections/overview`,
    );

}

export async function getProviderConnectionEngines(
    workspaceId: number,
): Promise<ProviderConnectionEngine[]> {

    return apiFetch<ProviderConnectionEngine[]>(
        `/api/workspaces/${workspaceId}/provider-connections/engines`,
    );

}

export async function getProviderConnections(
    workspaceId: number,
): Promise<ProviderConnectionRecord[]> {

    return apiFetch<ProviderConnectionRecord[]>(
        `/api/workspaces/${workspaceId}/provider-connections/connections`,
    );

}

export async function getProviderConnectionActivity(
    workspaceId: number,
): Promise<ProviderConnectionActivity> {

    return apiFetch<ProviderConnectionActivity>(
        `/api/workspaces/${workspaceId}/provider-connections/activity`,
    );

}

export async function getProviderConnection(
    workspaceId: number,
    connectionId: string,
): Promise<ProviderConnectionDetail> {
    return apiFetch<ProviderConnectionDetail>(
        `/api/workspaces/${workspaceId}/provider-connections/${encodeURIComponent(connectionId)}`,
        {
            cache: "no-store",
        },
    );
}

// ============================================================================
// Provider Connections
// ============================================================================

export interface ProviderConnectionDeleteResult {
    connection_id: string;
    deleted: boolean;
    capacity_released: boolean;
    runtime_cleanup_complete: boolean;
    provider_source_context_cleanup_complete: boolean;
    provider_source_context_bindings_deactivated: number;
    cleanup_status: "complete" | "pending_retry";
}

export async function deleteProviderConnection(
    workspaceId: number,
    connectionId: string,
): Promise<ProviderConnectionDeleteResult> {
    return apiFetch<ProviderConnectionDeleteResult>(
        `/api/workspaces/${workspaceId}/provider-connections/${encodeURIComponent(connectionId)}`,
        { method: "DELETE" },
    );
}

export async function synchronizeProviderConnection(
    workspaceId: number,
    connectionId: string,
) {
    return apiFetch(
        `/api/workspaces/${workspaceId}/provider-connections/${encodeURIComponent(
            connectionId,
        )}/synchronize`,
        {
            method: "POST",
        },
    );
}

export async function verifyProviderConnection(
    workspaceId: number,
    connectionId: string,
): Promise<DesktopConnectionVerificationResponse> {
    return apiFetch<DesktopConnectionVerificationResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/${encodeURIComponent(connectionId)}/verify`,
        {
            method: "POST",
        },
    );
}


/* ===========================================================
   INSTITUTIONAL EVIDENCE CONNECTIVITY — API
   =========================================================== */

function iecWorkspacePath(
    workspaceId: number,
    suffix = "",
): string {
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
        throw new Error("A valid workspace is required.");
    }

    return (
        `/workspaces/${workspaceId}` +
        `/institutional-evidence-connectivity${suffix}`
    );
}

function iecProfilePath(
    workspaceId: number,
    profileId: string,
    suffix = "",
): string {
    if (!profileId.trim()) {
        throw new Error("An institutional profile is required.");
    }

    return iecWorkspacePath(
        workspaceId,
        `/profiles/${encodeURIComponent(profileId)}${suffix}`,
    );
}

/** IEC general institutional acquisition request; source policy and route are server-owned. */
export interface IECGeneralSourceAcquisitionRequest {
    idempotency_key: string;
    correlation_id: string;
}

/** IEC-owned synchronous result. This contract intentionally has no result_id. */
export interface IECGeneralSourceAcquisitionResponse {
    contract: "TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE";
    contract_version: "1.1";
    status: "COMPLETED" | "PARTIAL" | "FAILED";
    workspace_id: number;
    institutional_profile_id: string;
    system_connection_id: string;
    source_node_id: string;
    psc_id: string;
    source_environment: string;
    source_contract_id: string;
    source_contract_version: string;
    request_id: string;
    correlation_id: string;
    idempotency_key: string;
    transport_outcome: string;
    registration_outcome: string;
    canonical_availability_state: string;
    source_contract_requirement_count: number;
    registered_evidence_refs: string[];
    registered_source_metric_refs: string[];
    temporal_revalidation_status: "NOT_REQUIRED" | "NO_CHANGE" | "RECORDED" | "UNCONFIRMED" | "FAILED";
    temporal_revalidation_event_id: string | null;
    temporal_revalidation_request_count: number;
    limitations: string[];
    errors: Array<{ stage: string; reason: string }>;
}

export const institutionalEvidenceConnectivityApi = {
    /**
     * Executes the IEC-owned general institutional acquisition path. IEC independently
     * authorizes the source grant, capability, route and runtime before dispatch.
     */
    async acquireGeneralInstitutionalSourceEvidence(
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
        payload: IECGeneralSourceAcquisitionRequest,
    ): Promise<IECGeneralSourceAcquisitionResponse> {
        if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
            throw new Error("A valid workspace is required.");
        }
        if (!profileId.trim() || !systemConnectionId.trim()) {
            throw new Error("A valid institutional profile and source connection are required.");
        }
        const tokenPattern = /^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/;
        if (!tokenPattern.test(payload.idempotency_key) || !tokenPattern.test(payload.correlation_id)) {
            throw new Error("IEC idempotency and correlation tokens must be 8–128 safe characters.");
        }
        return apiFetch<IECGeneralSourceAcquisitionResponse>(
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}/general-acquisitions`,
            { method: "POST", body: JSON.stringify(payload), cache: "no-store" },
        );
    },

    async listProfiles(
        workspaceId: number,
    ): Promise<IECProfileListResponse> {
        return apiFetch<IECProfileListResponse>(
            iecWorkspacePath(workspaceId, "/profiles"),
            { cache: "no-store" },
        );
    },

    async createProfile(
        workspaceId: number,
        payload: IECProfileCreatePayload,
    ): Promise<InstitutionalProfile> {
        return apiFetch<InstitutionalProfile>(
            iecWorkspacePath(workspaceId, "/profiles"),
            {
                method: "POST",
                body: JSON.stringify(payload),
            },
        );
    },

    async getProfileTopology(
        workspaceId: number,
        profileId: string,
    ): Promise<IECProfileTopology> {
        return apiFetch<IECProfileTopology>(
            iecProfilePath(workspaceId, profileId),
            { cache: "no-store" },
        );
    },

    /**
     * Reads the existing provider-connection registry.
     * IEC does not create a duplicate connection registry.
     */
    async listProviderConnections(
        workspaceId: number,
    ): Promise<IECProviderConnection[]> {
        return getProviderConnections(workspaceId);
    },

    async attachSource(
        workspaceId: number,
        profileId: string,
        payload: IECAttachSourcePayload,
    ): Promise<IECSourceNode> {
        return apiFetch<IECSourceNode>(
            iecProfilePath(workspaceId, profileId, "/sources"),
            {
                method: "POST",
                body: JSON.stringify(payload),
            },
        );
    },

    async getCapabilities(
        workspaceId: number,
        profileId: string,
        sourceNodeId: string,
    ): Promise<IECCapabilitiesResponse> {
        if (!sourceNodeId.trim()) {
            throw new Error("A source node is required.");
        }

        return apiFetch<IECCapabilitiesResponse>(
            iecProfilePath(
                workspaceId,
                profileId,
                `/sources/${encodeURIComponent(sourceNodeId)}/capabilities`,
            ),
            { cache: "no-store" },
        );
    },

    async createRelationship(
        workspaceId: number,
        profileId: string,
        payload: IECRelationshipCreatePayload,
    ): Promise<IECSourceRelationship> {
        return apiFetch<IECSourceRelationship>(
            iecProfilePath(workspaceId, profileId, "/relationships"),
            {
                method: "POST",
                body: JSON.stringify(payload),
            },
        );
    },

    async listGrants(
        workspaceId: number,
        profileId: string,
    ): Promise<{ grants: IECGrant[] }> {
        return apiFetch<{ grants: IECGrant[] }>(
            iecProfilePath(
                workspaceId,
                profileId,
                "/authorization-grants",
            ),
            { cache: "no-store" },
        );
    },

    async createGrant(
        workspaceId: number,
        profileId: string,
        payload: IECAuthorizationGrantCreatePayload,
    ): Promise<IECGrant> {
        return apiFetch<IECGrant>(
            iecProfilePath(
                workspaceId,
                profileId,
                "/authorization-grants",
            ),
            {
                method: "POST",
                body: JSON.stringify(payload),
            },
        );
    },

    async revokeGrant(
        workspaceId: number,
        profileId: string,
        grantId: string,
        reason: string,
    ): Promise<IECGrant> {
        if (!grantId.trim()) {
            throw new Error("An authorization grant is required.");
        }

        if (reason.trim().length < 3) {
            throw new Error("Enter a reason of at least 3 characters.");
        }

        return apiFetch<IECGrant>(
            iecProfilePath(
                workspaceId,
                profileId,
                `/authorization-grants/${encodeURIComponent(grantId)}/revoke`,
            ),
            {
                method: "POST",
                body: JSON.stringify({ reason: reason.trim() }),
            },
        );
    },

    async listEvents(
        workspaceId: number,
        profileId: string,
        limit = 100,
    ): Promise<{ events: IECEvent[] }> {
        if (!Number.isInteger(limit) || limit < 1 || limit > 500) {
            throw new Error("Event limit must be between 1 and 500.");
        }

        const query = new URLSearchParams({
            limit: String(limit),
        });

        return apiFetch<{ events: IECEvent[] }>(
            iecProfilePath(
                workspaceId,
                profileId,
                `/events?${query.toString()}`,
            ),
            { cache: "no-store" },
        );
    },
};


/* ===========================================================
   IEC — INSTITUTION-OWNED SYSTEM CONNECTIVITY API
   =========================================================== */

function institutionalSystemCollectionPath(
    workspaceId: number,
    profileId: string,
): string {
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
        throw new Error("A valid workspace is required.");
    }
    if (!profileId.trim()) {
        throw new Error("An institutional profile is required.");
    }

    return (
        `/workspaces/${workspaceId}` +
        `/institutional-evidence-connectivity/profiles/` +
        `${encodeURIComponent(profileId)}/institutional-sources`
    );
}

function institutionalSystemItemPath(
    workspaceId: number,
    profileId: string,
    systemConnectionId: string,
): string {
    if (!systemConnectionId.trim()) {
        throw new Error("An institutional system connection is required.");
    }
    return (
        `${institutionalSystemCollectionPath(workspaceId, profileId)}/` +
        encodeURIComponent(systemConnectionId)
    );
}

export const institutionalSystemConnectivityApi = {
    list: async (
        workspaceId: number,
        profileId: string,
    ): Promise<InstitutionalSystemListResponse> => {
        return apiFetch<InstitutionalSystemListResponse>(
            institutionalSystemCollectionPath(workspaceId, profileId),
            { method: "GET", cache: "no-store" },
        );
    },

    create: async (
        workspaceId: number,
        profileId: string,
        payload: InstitutionalSystemCreatePayload,
    ): Promise<InstitutionalSystemConnection> => {
        return apiFetch<InstitutionalSystemConnection>(
            institutionalSystemCollectionPath(workspaceId, profileId),
            {
                method: "POST",
                body: JSON.stringify(payload),
            },
        );
    },

    discoverChildSystems: async (
        workspaceId: number,
        profileId: string,
        parentSystemConnectionId: string,
    ): Promise<InstitutionalParentChildCatalogResponse> => {
        return apiFetch<InstitutionalParentChildCatalogResponse>(
            `${institutionalSystemItemPath(workspaceId, profileId, parentSystemConnectionId)}/discover-child-systems`,
            { method: "POST", body: JSON.stringify({}), cache: "no-store" },
        );
    },

    updateConfiguration: async (
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
        payload: InstitutionalSystemConfigurationUpdatePayload,
    ): Promise<InstitutionalSystemConfigurationUpdateResponse> => {
        return apiFetch<InstitutionalSystemConfigurationUpdateResponse>(
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}/configuration`,
            { method: "PATCH", body: JSON.stringify(payload), cache: "no-store" },
        );
    },

    test: async (
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
        reason?: string,
    ): Promise<InstitutionalSystemTestResponse> => {
        return apiFetch<InstitutionalSystemTestResponse>(
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}/test`,
            { method: "POST", body: JSON.stringify(reason ? { reason } : {}), cache: "no-store" },
        );
    },

    discover: async (
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
        reason?: string,
    ): Promise<InstitutionalSystemDiscoveryResponse> => {
        return apiFetch<InstitutionalSystemDiscoveryResponse>(
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}/discover`,
            { method: "POST", body: JSON.stringify(reason ? { reason } : {}), cache: "no-store" },
        );
    },

    /** Inspect only the persisted, validated capability declaration; never reads the source. */
    inspectCapabilities: async (
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
    ): Promise<InstitutionalCapabilityInspectionResponse> => {
        return apiFetch<InstitutionalCapabilityInspectionResponse>(
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}/capabilities/inspection`,
            { method: "GET", cache: "no-store" },
        );
    },

    /** Persist selected family declarations; this does not create or change authorization grants. */
    selectCapabilities: async (
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
        payload: InstitutionalCapabilitySelectionPayload,
    ): Promise<InstitutionalCapabilitySelectionResponse> => {
        if (!Array.isArray(payload.selected_evidence_families) || payload.selected_evidence_families.length > 40) {
            throw new Error("Select no more than 40 source-declared evidence families.");
        }
        if (!payload.reason.trim() || payload.reason.trim().length < 3) {
            throw new Error("Provide a reason of at least three characters for the capability selection.");
        }
        return apiFetch<InstitutionalCapabilitySelectionResponse>(
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}/capabilities/selection`,
            {
                method: "POST",
                body: JSON.stringify({
                    selected_evidence_families: payload.selected_evidence_families,
                    reason: payload.reason.trim(),
                }),
                cache: "no-store",
            },
        );
    },

    /**
     * Explicit staging-only claim acquisition. The backend independently fails closed
     * unless test mode, the dedicated staging DB, loopback fixture policy and other
     * acquisition gates are enabled. Never route production use through this method.
     */
    acquireClaimEvidence: async (
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
        claimId: number,
        claimVersionNumber: number,
        payload: IECClaimAcquisitionRequest,
    ): Promise<IECClaimAcquisitionResponse> => {
        if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
            throw new Error("A valid workspace is required.");
        }
        if (!profileId.trim() || !systemConnectionId.trim()) {
            throw new Error("A valid institutional profile and source connection are required.");
        }
        if (!Number.isSafeInteger(claimId) || claimId <= 0 || !Number.isSafeInteger(claimVersionNumber) || claimVersionNumber <= 0) {
            throw new Error("A valid canonical UCS claim and version are required.");
        }
        if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/.test(payload.idempotency_key)) {
            throw new Error("The idempotency key must be 8–128 characters using letters, digits, dot, underscore, colon or hyphen.");
        }
        const path =
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}` +
            `/claims/${claimId}/versions/${claimVersionNumber}/acquisitions`;
        return apiFetch<IECClaimAcquisitionResponse>(path, {
            method: "POST",
            body: JSON.stringify(payload),
            cache: "no-store",
        });
    },

    /** General server-mapped product route. It is not the synthetic staging route. */
    acquireGeneralClaimEvidence: async (
        workspaceId: number,
        profileId: string,
        systemConnectionId: string,
        claimId: number,
        claimVersionNumber: number,
        payload: IECGeneralClaimAcquisitionRequest,
    ): Promise<IECGeneralClaimAcquisitionResponse> => {
        if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
            throw new Error("A valid workspace is required.");
        }
        if (!profileId.trim() || !systemConnectionId.trim()) {
            throw new Error("A valid institutional profile and source connection are required.");
        }
        if (!Number.isSafeInteger(claimId) || claimId <= 0 || !Number.isSafeInteger(claimVersionNumber) || claimVersionNumber <= 0) {
            throw new Error("A valid canonical UCS claim and version are required.");
        }
        if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/.test(payload.idempotency_key)) {
            throw new Error("The idempotency key must be 8–128 characters using letters, digits, dot, underscore, colon or hyphen.");
        }
        if (payload.correlation_id && !/^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/.test(payload.correlation_id)) {
            throw new Error("The correlation ID must be 8–128 characters using letters, digits, dot, underscore, colon or hyphen.");
        }
        const path =
            `${institutionalSystemItemPath(workspaceId, profileId, systemConnectionId)}` +
            `/claims/${claimId}/versions/${claimVersionNumber}/general-acquisitions`;
        return apiFetch<IECGeneralClaimAcquisitionResponse>(path, {
            method: "POST",
            body: JSON.stringify(payload),
            cache: "no-store",
        });
    },
};


/* ===========================================================
   PROVIDER REPORTING ENGINE
=========================================================== */

export type ProviderReportingReport = {
    report_id: string;
    display_name: string;
    status?: string;
    source_authority: string;
    formats: string[];
    acquisition_methods: string[];
    evidence_types: string[];
    evidence_classes: string[];
    historical: boolean;
    machine_readable: boolean;
    description?: string | null;
    acquisition_support?: {
        method: string;
        status: string;
        source_kind: string;
        source_authority: string;
        provider_generated_artifact: boolean;
        required_connection_fields: string[];
        description?: string | null;
    }[];
};

export type ProviderReportingCapability = {
    provider_id: string;
    provider_name: string;
    provider_aliases?: string[];
    platform_kind: string;
    read_only: boolean;
    requires_existing_provider_connection: boolean;
    acquisition_methods: string[];
    authentication_methods: string[];
    reports: ProviderReportingReport[];
    description?: string | null;
};


export type ProviderReportingCapabilitiesResponse = {
    workspace_id: number;
    providers: ProviderReportingCapability[];
};

export type ProviderReportingConnection = {
    connection_id: string;
    provider_connection_id: string;
    workspace_id: number;
    provider_id: string;
    provider_account_id?: string | null;
    acquisition_method: string;
    authentication_method: string;
    authorized_scopes: string[];
    status: string;
    health: string;
    capability_snapshot: Record<string, any>;
    created_at: string;
    updated_at: string;
    last_successful_sync?: string | null;
    last_sync?: {
        status?: string;
        report_id?: string;
        artifact_id?: string | null;
        package_id?: string | null;
        evidence_count?: number;
    } | null;
};

export type ProviderReportingConnectionsResponse = {
    workspace_id: number;
    connections: ProviderReportingConnection[];
};

export type CreateProviderReportingConnectionRequest = {
    provider_connection_id: string;
    acquisition_method: string;
    authentication_method: string;
    provider_account_id?: string | null;
    credential_reference?: string | null;
    authorized_scopes?: string[];
};

export type ProviderReportingReportsResponse = {
    workspace_id: number;
    connection_id: string;
    reports: ProviderReportingReport[];
};

export type SynchronizeProviderReportRequest = {
    report_id: string;
    period_start?: string | null;
    period_end?: string | null;
    parameters?: Record<string, any>;
};

export type SynchronizeProviderReportResponse = {
    success: boolean;
    connection_id: string;
    provider_connection_id: string;
    provider: string;
    report_id: string;
    status: string;
    session_id?: string | null;
    artifact_id?: string | null;
    package_id?: string | null;
    evidence_count: number;
    source_artifact_hashes: string[];
    synchronization_result?: any;
};

export async function getProviderReportingCapabilities(
    workspaceId: number,
): Promise<ProviderReportingCapabilitiesResponse> {
    return apiFetch<ProviderReportingCapabilitiesResponse>(
        `/api/workspaces/${workspaceId}/provider-reporting/capabilities`,
        {
            cache: "no-store",
        },
    );
}

export async function getProviderReportingConnections(
    workspaceId: number,
): Promise<ProviderReportingConnectionsResponse> {
    return apiFetch<ProviderReportingConnectionsResponse>(
        `/api/workspaces/${workspaceId}/provider-reporting/connections`,
        {
            cache: "no-store",
        },
    );
}

export async function createProviderReportingConnection(
    workspaceId: number,
    payload: CreateProviderReportingConnectionRequest,
): Promise<ProviderReportingConnection> {
    return apiFetch<ProviderReportingConnection>(
        `/api/workspaces/${workspaceId}/provider-reporting/connections`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

export async function getProviderReportingConnection(
    workspaceId: number,
    reportingConnectionId: string,
): Promise<ProviderReportingConnection> {
    return apiFetch<ProviderReportingConnection>(
        `/api/workspaces/${workspaceId}/provider-reporting/connections/${encodeURIComponent(
            reportingConnectionId,
        )}`,
        {
            cache: "no-store",
        },
    );
}

export async function getProviderReportingReports(
    workspaceId: number,
    reportingConnectionId: string,
): Promise<ProviderReportingReportsResponse> {
    return apiFetch<ProviderReportingReportsResponse>(
        `/api/workspaces/${workspaceId}/provider-reporting/connections/${encodeURIComponent(
            reportingConnectionId,
        )}/reports`,
        {
            cache: "no-store",
        },
    );
}

export async function synchronizeProviderReport(
    workspaceId: number,
    reportingConnectionId: string,
    payload: SynchronizeProviderReportRequest,
): Promise<SynchronizeProviderReportResponse> {
    return apiFetch<SynchronizeProviderReportResponse>(
        `/api/workspaces/${workspaceId}/provider-reporting/connections/${encodeURIComponent(
            reportingConnectionId,
        )}/synchronize`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        },
    );
}

export async function downloadProviderReportingBridge(
    workspaceId: number,
    reportingConnectionId: string,
): Promise<void> {
    await apiDownload(
        `/api/workspaces/${workspaceId}/provider-reporting/connections/${encodeURIComponent(
            reportingConnectionId,
        )}/bridge/download`,
        "TTLProviderReportingBridge.mq4",
    );
}

/* ===========================================================
   DESKTOP TRADING ENGINE
=========================================================== */

export interface DesktopConnectionTestRequest {
    provider: string;

    connection_name: string;

    environment: "live" | "demo";

    evidence_categories: string[];

    synchronization_profile: string;

    credentials: Record<string, any>;
    credential_reference?: string;
}

export interface DesktopConnectionConnection {
    workspace_id: number;
    provider: string;
    connection_name: string;
    environment: string;
    synchronization_profile: string;
    verification_status: string;
    connection_status: string;
    evidence_categories: string[];
}

export interface DesktopConnectionDiscovery {
    provider: string;
    provider_registered: boolean;
    engine_version: string;
    engine_running: boolean;
    engine_initialized: boolean;

    provider_version?: string | null;

    broker_name?: string | null;

    terminal_company?: string | null;
    terminal_version?: string | null;
    terminal_build?: string | null;
    terminal_architecture?: string | null;
    terminal_path?: string | null;

    account_number?: string | null;
    server?: string | null;

    supported_evidence: string[];

    healthy: boolean;
}

export interface DesktopConnectionSynchronization {
    engine: string;
    initialized: boolean;
    running: boolean;
    healthy: boolean;
    synchronization_profile: string;
    synchronization_state: string;
    synchronized_categories: string[];
    evidence_packages: number;
    synchronized_at?: string | null;
}

export interface DesktopConnectionRuntime {
    initialized: boolean;
    running: boolean;
    healthy: boolean;
    statistics: Record<string, any>;
}

export interface DesktopConnectionResponse {
    success: boolean;
    message: string;

    connection: DesktopConnectionConnection;

    discovery: DesktopConnectionDiscovery;

    synchronization: DesktopConnectionSynchronization;

    runtime: DesktopConnectionRuntime;
}

export type DesktopConnectionTestResponse =
    DesktopConnectionResponse;

export interface DesktopConnectionCreateRequest {
    provider: string;

    connection_name: string;

    environment: "live" | "demo";

    synchronization_profile: string;

    evidence_categories: string[];

    credentials: Record<string, any>;
    credential_reference?: string;
}

export interface DesktopConnectionCreateResponse {
    id: string;
    provider: string;
    connection_name: string;
    status: string;
    synchronization_profile: string;
    created_at: string;

    bridge_required?: boolean;

    bridge_pairing_state?:
        | "not_applicable"
        | "pending"
        | "paired"
        | "expired"
        | "revoked";

    bridge_name?: string | null;
    bridge_version?: string | null;
    bridge_download_url?: string | null;
    /** Public HTTPS endpoint embedded in the personalized MT4 EA; never a pairing secret. */
    bridge_endpoint?: string | null;
    bridge_pairing_token?: string | null;
    local_port?: number | null;
    client_id?: number | null;
}

export interface TestPairedDesktopConnectionResponse {
    provider: string;
    verified: boolean;
    checks: Array<Record<string, unknown>>;
    error?: string | null;
    snapshot?: Record<string, unknown> | null;

    connection_id: string;
    bridge_pairing_state: string;
}

export const GATEWAY_EVIDENCE_TYPES = [
    "gateways",
    "sessions",
    "authentications",
    "endpoints",
    "connections",
    "accounts",
    "instruments",
    "market_data",
    "quotes",
    "orders",
    "executions",
    "positions",
    "trades",
] as const;

export type GatewayEvidenceType =
    (typeof GATEWAY_EVIDENCE_TYPES)[number];

export interface GatewayConnectionTestRequest {
    provider: string;
    connection_name: string;
    environment: "live" | "demo";
    synchronization_profile: string;
    evidence_categories: GatewayEvidenceType[];
    credentials: Record<string, any>;
    credential_reference?: string;
}

export interface GatewayConnectionResponse {
    success: boolean;
    message: string;

    connection: {
        workspace_id?: number;
        provider: string;
        connection_name: string;
        environment: string;
        synchronization_profile: string;
        connection_status: string;
    };

    discovery: {
        provider: string;
        provider_registered: boolean;
        provider_version?: string | null;
        gateway_type?: string | null;

        connected: boolean;
        healthy?: boolean;

        host?: string | null;
        port?: number | null;
        client_id?: number | null;

        account_ids?: string[];
        account_count?: number;

        evidence_categories?: string[];
        evidence_counts?: Record<string, number>;

        synchronization_id?: string | null;

        metadata?: Record<string, any>;
    };

    synchronization?: {
        successful?: boolean;
        synchronization_id?: string | null;
        evidence_count?: number;
        evidence_counts?: Record<string, number>;
        validation_errors?: string[];
        translation_errors?: string[];
        warnings?: string[];
    };

    runtime?: {
        state?: string;
        health?: string;
        adapter?: string;
        connector?: string;
    };
}

export type GatewayConnectionTestResponse =
    GatewayConnectionResponse;

export type GatewayConnectionVerificationResponse =
    GatewayConnectionResponse;

export interface GatewayConnectionCreateRequest {
    provider: string;
    connection_name: string;
    environment: "live" | "demo";
    synchronization_profile: string;
    evidence_categories: GatewayEvidenceType[];
    credentials: Record<string, any>;
    credential_reference?: string;
}

export interface GatewayConnectionCreateResponse {
    id: string;
    provider: string;
    connection_name: string;
    status: string;
    synchronization_profile: string;
    created_at: string;
    bridge_required?: boolean;
    bridge_mode?: string | null;
    bridge_pairing_state?: string;
    bridge_name?: string | null;
    bridge_version?: string | null;
    bridge_download_url?: string | null;
    bridge_endpoint?: string | null;
    local_port?: number | null;
    client_id?: number | null;
}

// ============================================================
// FINANCIAL INFRASTRUCTURE ENGINE
// ============================================================

export type FinancialEvidenceType =
    | "cash_balance"
    | "cash_transfer"
    | "settlement_instruction"
    | "settlement_confirmation"
    | "custody_holding"
    | "funding_event"
    | "corporate_action"
    | "bank_statement"
    | "letter_of_credit"
    | "bank_guarantee"
    | "collateral"
    | "margin"
    | "payment";

export interface FinancialConnectionTestRequest {
    provider: string;
    connection_name: string;
    environment: "live" | "demo";
    synchronization_profile: string;
    evidence_categories: string[];
    credentials: Record<string, any>;
    credential_reference?: string;
}

export interface FinancialConnectionResponse {
    success: boolean;
    message: string;

    connection?: {
        workspace_id?: number;
        provider: string;
        connection_name: string;
        environment: string;
        synchronization_profile: string;
        connection_status: string;
    };

    discovery?: {
        provider?: string;
        provider_registered?: boolean;
        provider_version?: string | null;

        connected?: boolean;
        authenticated?: boolean;
        healthy?: boolean;

        account_ids?: string[];
        account_count?: number;

        evidence_categories?: string[];
        evidence_counts?: Record<string, number>;

        synchronization_id?: string | null;

        metadata?: Record<string, any>;
    };

    synchronization?: {
        successful?: boolean;
        synchronization_id?: string | null;
        evidence_count?: number;
        evidence_counts?: Record<string, number>;
        validation_errors?: string[];
        translation_errors?: string[];
        warnings?: string[];
    };

    runtime?: {
        state?: string;
        health?: string;
        adapter?: string;
        connector?: string;
    };
}

export type FinancialConnectionTestResponse =
    FinancialConnectionResponse;

export interface FinancialConnectionCreateRequest {
    provider: string;
    connection_name: string;
    environment: "live" | "demo";
    synchronization_profile: string;
    evidence_categories: string[];
    credentials: Record<string, any>;
    credential_reference?: string;
}

export interface FinancialConnectionCreateResponse {
    id: string;
    provider: string;
    connection_name: string;
    engine?: string;
    environment?: string;
    status: string;
    health?: string;
    verified?: boolean;
    synchronization_profile?: string;
    created_at: string;
}

export class ApiError extends Error {
  status: number;
  payload: ApiErrorPayload | null;
  rawBody: string;
  redirectTo?: string;

  constructor(
    message: string,
    status: number,
    payload: ApiErrorPayload | null,
    rawBody: string,
    options?: { redirectTo?: string }
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
    this.rawBody = rawBody;
    this.redirectTo = options?.redirectTo;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function resolveBillingProviderLabel(
  foundation?: WorkspaceBillingFoundation | null
): string {
  const provider = String(
    foundation?.billing_provider_label ||
      foundation?.active_billing_provider ||
      foundation?.billing_provider ||
      ""
  )
    .trim()
    .toLowerCase();

  if (provider === "paddle") return "Paddle";
  if (provider === "stripe") return "Stripe";
  if (provider === "manual" || provider === "manual billing") return "Manual Billing";
  if (provider === "none" || !provider) return "Unconfigured";
  return foundation?.billing_provider_label || provider;
}

export function isSandboxBillingFoundation(
  foundation?: WorkspaceBillingFoundation | null
): boolean {
  return isSandboxPlanCode(
    foundation?.effective_plan_code ?? foundation?.plan_code ?? null
  );
}

export function getApiErrorCode(error: unknown): string | null {
  if (!isApiError(error)) return null;
  return error.payload?.code ?? null;
}

function getAuthHeaders(headers?: HeadersInit) {
  return new Headers(headers || {});
}

let csrfTokenCache: string | null = null;
let csrfTokenPromise: Promise<string | null> | null = null;

async function getBrowserCsrfToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  if (csrfTokenCache) return csrfTokenCache;
  if (csrfTokenPromise) return csrfTokenPromise;
  csrfTokenPromise = (async () => {
    try {
      const response = await fetch("/auth/csrf", {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!response.ok) return null;
      const payload = await response.json();
      const token = typeof payload?.csrf_token === "string" ? payload.csrf_token : null;
      csrfTokenCache = token;
      return token;
    } catch {
      return null;
    } finally {
      csrfTokenPromise = null;
    }
  })();
  return csrfTokenPromise;
}

export function clearBrowserCsrfTokenCache() {
  csrfTokenCache = null;
  csrfTokenPromise = null;
}

// Warm the session-bound CSRF token after authenticated bootstrap so a user
// does not pay for the extra GET /auth/csrf round-trip when clicking Logout.
export function primeBrowserCsrfToken(): Promise<string | null> {
  return getBrowserCsrfToken();
}

function isReplayableBrowserFetchBody(body: BodyInit | null | undefined): boolean {
  if (body == null || typeof body === "string") return true;
  if (typeof URLSearchParams !== "undefined" && body instanceof URLSearchParams) return true;
  if (typeof FormData !== "undefined" && body instanceof FormData) return true;
  if (typeof Blob !== "undefined" && body instanceof Blob) return true;
  if (body instanceof ArrayBuffer) return true;
  return ArrayBuffer.isView(body);
}

async function isCsrfValidationFailure(response: Response): Promise<boolean> {
  if (response.status !== 403) return false;
  try {
    const payload = await response.clone().json() as { detail?: unknown };
    return payload?.detail === "CSRF validation failed.";
  } catch {
    return false;
  }
}

export async function browserFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const method = String(
    init?.method || (typeof Request !== "undefined" && input instanceof Request ? input.method : "GET")
  ).toUpperCase();
  const requiresCsrf = typeof window !== "undefined" && !["GET", "HEAD", "OPTIONS", "TRACE"].includes(method);
  const credentials = init?.credentials ?? "same-origin";
  const canReplayInput = typeof input === "string" || (typeof URL !== "undefined" && input instanceof URL);
  const canReplayBody = isReplayableBrowserFetchBody(init?.body);

  const headers = new Headers(init?.headers || {});
  if (requiresCsrf) {
    // Never reuse a caller-supplied token: the token must be derived from the
    // browser session currently accompanying this request.
    headers.delete("X-CSRF-Token");
    const csrfToken = await getBrowserCsrfToken();
    if (csrfToken) headers.set("X-CSRF-Token", csrfToken);
  }

  const response = await fetch(input, {
    ...init,
    headers,
    credentials,
  });

  // A session may be rotated in another tab or by an authentication/MFA
  // response. The old cached token then no longer matches the HttpOnly session
  // cookie. Retry only the middleware's exact pre-handler CSRF rejection,
  // once, and only when the request body can be safely replayed.
  if (!requiresCsrf || !canReplayInput || !canReplayBody || !(await isCsrfValidationFailure(response))) {
    return response;
  }

  clearBrowserCsrfTokenCache();
  const refreshedToken = await getBrowserCsrfToken();
  if (!refreshedToken) return response;

  const retryHeaders = new Headers(init?.headers || {});
  retryHeaders.delete("X-CSRF-Token");
  retryHeaders.set("X-CSRF-Token", refreshedToken);

  return fetch(input, {
    ...init,
    headers: retryHeaders,
    credentials,
  });
}

function parseApiErrorPayload(rawText: string): ApiErrorPayload | null {
  if (!rawText) return null;

  try {
    const parsed = JSON.parse(rawText);

    if (typeof parsed === "string") {
      return { message: parsed };
    }

    if (parsed && typeof parsed === "object") {
      if ("detail" in parsed) {
        const detail = (parsed as { detail?: unknown }).detail;

        if (typeof detail === "string") {
          return { message: detail, detail };
        }

        if (Array.isArray(detail)) {
          const first = detail[0];

          if (
            first &&
            typeof first === "object" &&
            "msg" in first
          ) {
            return {
              message: String((first as any).msg),
              detail: String((first as any).msg),
            };
          }

          return {
            message: "Validation failed",
            detail: "Validation failed",
          };
        }

        if (detail && typeof detail === "object") {
          return detail as ApiErrorPayload;
        }
      }

      return parsed as ApiErrorPayload;
    }
  } catch {
    return { message: rawText, detail: rawText };
  }

  return null;
}


function getApiErrorMessage(
  payload: ApiErrorPayload | null,
  status: number,
): string {
  const safeText = (value: unknown): string | null => {
    if (typeof value !== "string") return null;
    const candidate = value.trim();
    if (
      !candidate ||
      candidate.startsWith("{") ||
      candidate.startsWith("[") ||
      /"code"\s*:/.test(candidate)
    ) return null;
    return candidate;
  };

  const code = String(payload?.code ?? "").trim().toLowerCase();
  const suppliedMessage = safeText(payload?.message);
  if (suppliedMessage) return suppliedMessage;

  const detail = safeText(payload?.detail);
  if (detail) return detail;

  const domain = String(payload?.domain ?? "workspace").replace(/[_-]+/g, " ");
  const requiredLevel = String(payload?.required_level ?? "higher").replace(/[_-]+/g, " ");
  const actualLevel = String(payload?.actual_level ?? "not granted").replace(/[_-]+/g, " ");

  if (code === "workspace_domain_access_denied" || code === "workspace_resource_domain_access_denied") {
    return `Access to ${domain} is restricted. This operation requires ${requiredLevel} access; your current access is ${actualLevel}. Contact the workspace administrator to review your access.`;
  }
  if (code === "elevated_permission_denied") {
    const action = String(payload?.required_action ?? payload?.action ?? "elevated").replace(/[_-]+/g, " ");
    return `This action requires separately approved ${domain} ${action} authority. Your current account does not hold that authority. Ask an authorized workspace administrator to review the request; this denial did not grant or change permissions.`;
  }
  if (
    code === "missing_workspace_capability" ||
    code === "missing_v2_capability" ||
    code === "actor_capability_denied" ||
    code === "missing_investigation_capability"
  ) {
    return "Your current workspace access does not include the permission required for this operation. Contact the workspace administrator to review the assigned access.";
  }
  if (code === "page_locked" || code === "feature_locked" || code === "billing_required") {
    return "This workspace feature is not available under the current plan. Contact the workspace administrator to review the workspace subscription.";
  }
  if (status >= 500) {
    return "TTL could not complete this request because the service is temporarily unavailable. Refresh the page and retry; contact the workspace administrator if the issue continues.";
  }
  return "TTL could not complete this request. Your access or the requested resource may be unavailable. Contact the workspace administrator if you believe you should have access.";
}

const MAX_API_ERROR_BODY_CHARS = 8192;

function responseRequestDiagnostics(response: Response): Pick<ApiErrorPayload, "request_id" | "cf_ray_id"> {
  const requestId =
    response.headers.get("x-request-id") ||
    response.headers.get("x-correlation-id") ||
    response.headers.get("x-render-request-id") ||
    undefined;
  const cfRayId = response.headers.get("cf-ray") || undefined;
  return {
    ...(requestId ? { request_id: requestId } : {}),
    ...(cfRayId ? { cf_ray_id: cfRayId } : {}),
  };
}

function getApiBaseUrl() {
  return "";
}

export async function getBrokerConnections(
  workspaceId: number
): Promise<BrokerConnection[]> {
  return apiFetch<BrokerConnection[]>(
    withDevUser(
      `/workspaces/${workspaceId}/broker-connections`
    ),
    {
      cache: "no-store",
    }
  );
}

export async function getBrokerAdapters(
  workspaceId: number
): Promise<BrokerAdapter[]> {
  return apiFetch(
    `/workspaces/${workspaceId}/broker-adapters`
  );
}

export async function createBrokerConnection(
  workspaceId: number,
  payload: {
    provider: string;
    connection_name: string;
  }
) {
  return apiFetch(
    `/workspaces/${workspaceId}/broker-connections`,
    {
      method: "POST",
      body: JSON.stringify(payload),
      headers: {
        "Content-Type": "application/json",
      },
    }
  );
}

export async function verifyBrokerConnection(
  workspaceId: number,
  payload: VerifyBrokerConnectionPayload
) {
  return apiFetch(
    `/api/workspaces/${workspaceId}/broker-connections/verify`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function getImportJobs(
  workspaceId: number
): Promise<ImportJob[]> {
  return apiFetch(
    `/workspaces/${workspaceId}/import-jobs`
  );
}

export async function uploadImportJob(
  workspaceId: number,
  adapterProvider: string,
  file: File
) {
  const formData = new FormData();

  formData.append(
    "adapter_provider",
    adapterProvider
  );

  formData.append(
    "file",
    file
  );

  const res = await browserFetch(
    `/api/workspaces/${workspaceId}/import-jobs`,
    { method: "POST", body: formData, cache: "no-store" }
  );

  if (!res.ok) {
    throw new Error(
      "Upload failed"
    );
  }

  return res.json();
}

export async function getSyncJobs(
  workspaceId: number
): Promise<SyncJob[]> {
  return apiFetch<SyncJob[]>(
    `/workspaces/${workspaceId}/sync-jobs`
  );
}

export async function createSyncJob(
  workspaceId: number,
  payload: {
    connection_id: number;
    sync_type: string;
  }
) {
  return apiFetch(
    `/workspaces/${workspaceId}/sync-jobs`,
    {
      method: "POST",
      headers: {
        "Content-Type":
          "application/json",
      },
      body: JSON.stringify(payload),
    }
  );
}

export async function executeSyncJob(
  workspaceId: number,
  jobId: number
) {
  const response = await apiFetch(
    `/workspaces/${workspaceId}/sync-jobs/${jobId}/execute`,
    {
      method: "POST",
    }
  );

  return response;
}

export async function createImportPreview(
  workspaceId: number,
  sourceType: string,
  file: File,
  sourceTimezone?: string
) {
  const formData = new FormData();

  formData.append(
    "source_type",
    sourceType
  );

  formData.append(
    "file",
    file
  );
  if (sourceTimezone?.trim()) {
    formData.append("source_timezone", sourceTimezone.trim());
  }

  return apiFetch(
    `/workspaces/${workspaceId}/imports/preview`,
    {
      method: "POST",
      body: formData,
    }
  );
}

export async function confirmImportPreview(
  workspaceId: number,
  previewSessionId: number
) {
  return apiFetch(
    `/workspaces/${workspaceId}/imports/preview/${previewSessionId}/confirm`,
    {
      method: "POST",
    }
  );
}

export async function getImportBatches(
  workspaceId: number
): Promise<ImportBatch[]> {
  return apiFetch<ImportBatch[]>(
    `/workspaces/${workspaceId}/import-batches`
  );
}

export async function getEvidenceRegistry(
  workspaceId: number
): Promise<EvidenceRecord[]> {

  return apiFetch(
    `/workspaces/${workspaceId}/evidence-registry`
  );
}

export async function getVerificationAnalytics(
  workspaceId: number
): Promise<VerificationAnalytics> {

  return apiFetch<VerificationAnalytics>(
    `/workspaces/${workspaceId}/verification-analytics`
  );

}

export async function getExternalReviews(
  workspaceId: number
): Promise<ExternalReviewResponse> {

  return apiFetch<ExternalReviewResponse>(
    `/external-reviews/workspace/${workspaceId}`
  );

}

export async function getExternalReviewAnalytics(
  workspaceId: number
): Promise<ExternalReviewAnalytics> {

  return apiFetch<ExternalReviewAnalytics>(
    `/external-reviews/workspace/${workspaceId}/analytics`
  );

}

export async function getEvidenceRecords(
  workspaceId: number
): Promise<EvidenceRecord[]> {
  return apiFetch<EvidenceRecord[]>(
    `/workspaces/${workspaceId}/evidence-records`
  );
}

export async function getAuditEvents(
  workspaceId: number
): Promise<AuditEvent[]> {

  return apiFetch<AuditEvent[]>(
    `/workspaces/${workspaceId}/audit-events`
  );

}

export async function getTrustScores(
  workspaceId: number
): Promise<TrustScoreResponse> {

  return apiFetch<TrustScoreResponse>(
    `/trust-scores/workspace/${workspaceId}`
  );
}

// ============================================================
// COMMERCIAL ACCESS GATEWAY
// ============================================================

type AuthorizationFailurePayload = {

    code?: string;

    page?: string;

    feature?: string;

    plan?: string;

    upgrade_required?: boolean;

    message?: string;

};

function handleAuthorizationFailure(

    payload: AuthorizationFailurePayload | undefined,

): never {

    if (!payload) {

        throw new Error(
            "Authorization failed."
        );

    }

    const code =
        payload.code ?? "";

    const commercialFailure =

        code === "page_locked" ||

        code === "feature_locked" ||

        code === "billing_required" ||

        code === "plan_limit_reached" ||

        payload.upgrade_required === true;

    if (!commercialFailure) {

        throw new Error(
            payload.message ??
            "Authorization failed."
        );

    }

    const workspaceId =
        getStoredActiveWorkspaceId();

    const target =

        workspaceId

            ? `/workspace/${workspaceId}/billing?upgrade=true`

            : "/";

    if (typeof window !== "undefined") {

        window.location.replace(
            target,
        );

    }

    throw new Error(
        payload.message ??
        "Upgrade required.",
    );

}

import type {

    EvidenceGraphNode,

    EvidenceGraphEdge,

    EvidenceGraphResponse,

} from "./evidence-graph/types";

export async function getEvidenceGraph(
    workspaceId:number,
    claimId?:number,
): Promise<EvidenceGraphResponse> {

  if (claimId) {

      return apiFetch<EvidenceGraphResponse>(
          `/evidence-graph/claim/${claimId}?workspace_id=${workspaceId}`
      );

  }

  return apiFetch<EvidenceGraphResponse>(
      `/evidence-graph/workspace/${workspaceId}`
  );

}

/* ===========================================================
   IIS API
=========================================================== */

export async function getWorkspaceInvestigation(
    workspaceId: number,
): Promise<InvestigationReport> {

    const raw = await apiFetch<any>(
        `/investigations/workspaces/${workspaceId}`,
    );

    return adaptInvestigationReport(raw);
}

function adaptInvestigationReport(
    raw: any,
): InvestigationReport {

    const graph = raw.graph ?? {};

    const nodes = graph.nodes ?? [];

    const relationships = graph.relationships ?? [];

    const findings = raw.findings ?? [];

    const recommendations = raw.recommendations ?? [];

    return {

        workspace_id: raw.workspace_id,

        scope: raw.scope,

        scope_id: raw.scope_id,

        status: raw.status,

        generated_at: raw.generated_at,

        metadata: raw.metadata ?? {},

        execution: raw.execution,

        evidence: raw.evidence,

        governance: raw.governance,

        broker: raw.broker,

        synchronization: raw.synchronization,

        review: raw.review,

        behavior: raw.behavior,

        verification: raw.verification,

        allocator: raw.allocator,

        summary: raw.summary,

        findings,

        nodes,

        relationships,

        timeline:
            raw.timeline ??
            [],

        recommendations,

        critical_path:
            raw.critical_path,

    };

}

export async function getClaimInvestigation(
    workspaceId: number,
    claimId: number,
): Promise<InvestigationReport> {

    return apiFetch<InvestigationReport>(
        `/investigations/workspaces/${workspaceId}/claims/${claimId}`,
    );

}

export async function getMemberInvestigation(
    workspaceId: number,
    memberId: number,
): Promise<InvestigationReport> {

    return apiFetch<InvestigationReport>(
        `/investigations/workspaces/${workspaceId}/members/${memberId}`,
    );

}

export async function getAccountInvestigation(
    workspaceId: number,
    accountId: number,
): Promise<InvestigationReport> {

    return apiFetch<InvestigationReport>(
        `/investigations/workspaces/${workspaceId}/accounts/${accountId}`,
    );

}

export async function getBrokerInvestigation(
    workspaceId: number,
    brokerId: number,
): Promise<InvestigationReport> {

    return apiFetch<InvestigationReport>(
        `/investigations/workspaces/${workspaceId}/brokers/${brokerId}`,
    );

}

export async function getSyncJobInvestigation(
    workspaceId: number,
    syncJobId: number,
): Promise<InvestigationReport> {

    return apiFetch<InvestigationReport>(
        `/investigations/workspaces/${workspaceId}/sync-jobs/${syncJobId}`,
    );

}

export async function getStrategyInvestigation(
    workspaceId: number,
    strategy: string,
): Promise<InvestigationReport> {

    return apiFetch<InvestigationReport>(
        `/investigations/workspaces/${workspaceId}/strategies/${encodeURIComponent(strategy)}`,
    );

}

export interface InvestigationOverview {

    score: number;

    total_findings: number;

    critical_findings: number;

    relationships: number;

    timeline_events: number;

    generated_at: string;

}

export async function getInvestigationOverview(
    workspaceId: number,
): Promise<InvestigationOverview> {

    return apiFetch<InvestigationOverview>(
        `/investigations/workspaces/${workspaceId}/overview`,
    );

}

export async function getInvestigationDomains(
    workspaceId: number,
): Promise<InvestigationDomains> {

    return apiFetch<InvestigationDomains>(
        `/investigations/workspaces/${workspaceId}/domains`,
    );

}

export async function getAllocatorInvestigation(
    workspaceId: number,
): Promise<InvestigationDomain> {

    return apiFetch<InvestigationDomain>(
        `/investigations/workspaces/${workspaceId}/allocator`,
    );

}

export async function getVerificationInvestigation(
    workspaceId: number,
): Promise<InvestigationDomain> {

    return apiFetch<InvestigationDomain>(
        `/investigations/workspaces/${workspaceId}/verification`,
    );

}

export async function getInstitutionalInvestigation(
    workspaceId: number,
) {

    const [

        report,

        overview,

        domains,

    ] = await Promise.all([

        getWorkspaceInvestigation(
            workspaceId,
        ),

        getInvestigationOverview(
            workspaceId,
        ),

        getInvestigationDomains(
            workspaceId,
        ),

    ]);

    return {

        report,

        overview,

        domains,

    };

}

export async function getCriticalPath(
    workspaceId: number,
    claimId: number,
) {
    return apiFetch(
        `/evidence-graph/claim/${claimId}/critical-path?workspace_id=${workspaceId}`
    );
}

export async function getRiskGraph(
    workspaceId: number,
    claimId: number,
) {
    return apiFetch(
        `/evidence-graph/claim/${claimId}/risk?workspace_id=${workspaceId}`
    );
}

export async function getFullGraph(
    workspaceId: number,
    claimId: number,
) {
    return apiFetch(
        `/evidence-graph/claim/${claimId}/full?workspace_id=${workspaceId}`
    );
}

export async function
getLeaderboardAnalytics(
  workspaceId: number
): Promise<LeaderboardAnalytics> {

  return apiFetch(
    `/workspace/${workspaceId}/leaderboard-analytics`
  );
}

export async function acknowledgeAlert(
  alertId: number,
  workspaceId: number
) {
  return apiFetch(
    `/api/integrity-alerts/${alertId}/acknowledge?workspace_id=${workspaceId}`,
    {
      method: "POST",
    }
  );
}

export async function investigateAlert(
  alertId: number,
  workspaceId: number
) {
  return apiFetch(
    `/api/integrity-alerts/${alertId}/investigate?workspace_id=${workspaceId}`,
    {
      method: "POST",
    }
  );
}

export async function resolveAlert(
  alertId: number,
  workspaceId: number
) {
  return apiFetch(
    `/api/integrity-alerts/${alertId}/resolve?workspace_id=${workspaceId}`,
    {
      method: "POST",
    }
  );
}

export const getInstitutionalDashboard =
  async (
    workspaceId: number
  ): Promise<InstitutionalDashboardResponse> => {

    return apiFetch<
      InstitutionalDashboardResponse
    >(
      withDevUser(
        `/workspaces/${workspaceId}/dashboard`
      ),
      {
        cache: "no-store",
      }
    );
  };

export type DashboardSummary = {
  trade_count: number;

  member_count: number;

  claim_count: number;

  draft_claims: number;

  verified_claims: number;

  published_claims: number;

  locked_claims: number;

  active_alerts: number;
};

export type IntegrityDashboardResponse = {
  integrity_score: number;

  claims_scanned: number;

  total_alerts: number;

  open_findings: number;

  resolved_findings: number;

  severity: {
    warning: number;
    high: number;
    critical: number;
    fatal: number;
  };

  scanner_status: Record<
    string,
    {
      status: string;
      findings: number;
    }
  >;

  alert_distribution: Record<
    string,
    number
  >;

  recent_findings: {
    id: number;
    severity: string;
    type: string;
    status: string;
    message: string;
    created_at: string;
  }[];
};

export type IntegrityDashboard = {
  integrity_score: number;

  claims_scanned: number;

  total_alerts: number;

  healthy: boolean;

  severity: {
    warning: number;
    high: number;
    critical: number;
    fatal: number;
  };
};

export type IntegrityAlertFeedItem = {
  id: number;

  severity: string;

  alert_type: string;

  status: string;

  message: string;

  created_at: string | null;

  acknowledged_at: string | null;

  resolved_at: string | null;

  acknowledged_by: string | null;

  resolved_by: string | null;
};

export async function getIntegrityDashboard(
  workspaceId: number
): Promise<IntegrityDashboardResponse> {

  return apiFetch(
    `/integrity/dashboard/${workspaceId}`
  );

}

export type DashboardExecutive = {
  workspace: {
    members: number;
    trades: number;
    claims: number;
  };

  integrity: {
    alerts: number;
  };
};

export async function getDashboardExecutive(
  workspaceId: number
): Promise<DashboardExecutive> {

  return apiFetch(
    `/dashboard-executive/${workspaceId}`
  );

}

export type IntegrityScanHistoryItem = {
  id: number;

  status: string;

  claims_scanned: number;

  alerts_found: number;

  started_at: string;

  completed_at: string;
};

export async function getIntegrityScanHistory(
  workspaceId: number
): Promise<
  IntegrityScanHistoryItem[]
> {
  return apiFetch(
    `/integrity/history/${workspaceId}`
  );
}

export interface EvidenceAnalyticsResponse {
  overview: {
    records: number;
    coverage: number;
    reliability: number;
    protection: number;
    quality_score: number;
    quality_band: string;
  };

  verification: {
    broker_verified: number;
    verified: number;
    self_reported: number;
  };

  tiers: {
    tier_1: number;
    tier_2: number;
    tier_3: number;
  };

  protection: {
    fingerprinted: number;
    hash_protected: number;
    unprotected: number;
  };

  feed: {
    trade_id: number;
    symbol: string;
    verification_state: string;
    trust_tier: string;
    integrity_type: string;
  }[];

  exceptions: {
    trade_id: number;
    symbol: string;
    issues: string[];
  }[];

  quality: {

    verification_quality: number;

    protection_quality: number;

    completeness_quality: number;

    import_quality: number;

    score: number;

    band: string;
  };
}

export interface DueDiligenceResponse {

  overview: {
    claims: number;
    published_claims: number;
    locked_claims: number;
    evidence_records: number;
  };

  trust: {
    trust_score: number;
    network_score: number;
    trust_band: string;
  };

  verification: {
    coverage: number;
    verified_claims: number;
    status: string;
  };

  scanner_health: {
    health_score: number;
    compromised_claims: number;
    open_findings: number;
    resolved_findings: number;
  }

  evidence: {
    quality_score: number;
    quality_band: string;
    coverage: number;
  };

  governance: {
    compliance: number;
  };

  risk: {
    risk_score: number;
    profit_factor: number;
    win_rate: number;
    max_drawdown: number;
  };

  assessment: {
    grade: string;
    status: string;
    confidence: number;
    recommendation: string;
  };
}

export async function getDueDiligence(
  workspaceId: number
): Promise<DueDiligenceResponse> {

  return apiFetch(
    `/workspace/${workspaceId}/due-diligence`
  );
}

export async function getDueDiligenceReport(
  workspaceId: number
) {
  return apiFetch(
    `/reports/workspace/${workspaceId}/due-diligence`
  );
}

export async function getVerificationReport(
  workspaceId: number
) {
  return apiFetch(
    `/reports/workspace/${workspaceId}/verification`
  );
}

export async function getAuditReport(
  workspaceId: number
) {
  return apiFetch(
    `/reports/workspace/${workspaceId}/audit`
  );
}

export async function getAllocatorReport(
  workspaceId: number
) {
  return apiFetch(
    `/reports/workspace/${workspaceId}/allocator`
  );
}

export async function downloadInstitutionalInvestigationReport(
    workspaceId: number,
): Promise<void> {

    return apiDownload(
        `/reports/workspace/${workspaceId}/investigation/download`,
        `institutional_investigation_report_${workspaceId}.pdf`,
    );

}

export async function downloadExecutiveReport(
    workspaceId: number,
): Promise<void> {

    return apiDownload(

        `/reports/workspace/${workspaceId}/executive/download`,

        `executive_report_${workspaceId}.pdf`,

    );

}

export async function getEvidenceAnalytics(
  workspaceId: number
): Promise<EvidenceAnalyticsResponse> {

  return apiFetch(
    `/evidence-analytics/${workspaceId}`
  );
}

export async function getDashboardSummary(
  workspaceId: number
): Promise<DashboardSummary> {

  return apiFetch(
    `/dashboard-summary/${workspaceId}`
  );

}

export async function getWorkspaceSnapshot(
    workspaceId: number
) {

    return apiFetch(
        `/workspaces/${workspaceId}/snapshot`
    );

}

export async function getIntegrityAlertFeed(
  workspaceId: number
): Promise<IntegrityAlertFeedItem[]> {

  return apiFetch(
    `/integrity-alert-feed/${workspaceId}`
  );

}

export async function runIntegrityScan(
  workspaceId: number
) {

  return apiFetch(
    `/integrity/scan/${workspaceId}`,
    {
      method: "POST",
    }
  );

}

export const getStrategyPerformance = async (
  workspaceId: number,
  strategy?: string
) => {
  const params = new URLSearchParams()

  if (strategy) params.append("strategy", strategy)

  return apiFetch<any>(
    withDevUser(
      `/workspaces/${workspaceId}/strategy-performance${
        params.toString() ? `?${params.toString()}` : ""
      }`
    ),
    { cache: "no-store" }
  )
}

/* ===========================================================
   BILLING API
=========================================================== */

export async function getWorkspaceBillingFoundation(
    workspaceId: number,
): Promise<WorkspaceBillingFoundation> {

    return ensureWorkspaceBillingFoundation(
        await apiFetch<WorkspaceBillingFoundation>(
            `/billing/foundation/${workspaceId}`
        )
    );

}

export async function getWorkspaceUsage(
    workspaceId: number,
): Promise<WorkspaceUsageSummary> {

    return ensureWorkspaceUsageSummary(
        await apiFetch<WorkspaceUsageSummary>(
            `/workspaces/${workspaceId}/usage`
        )
    );

}

export async function getWorkspaceGovernance(
    workspaceId: number,
): Promise<WorkspaceGovernance> {

    return apiFetch<WorkspaceGovernance>(
        `/workspaces/${workspaceId}/governance`
    );

}

export async function getWorkspaceSettings(
    workspaceId: number,
): Promise<WorkspaceSettings> {

    return ensureWorkspaceSettings(
        await apiFetch<WorkspaceSettings>(
            `/workspaces/${workspaceId}/settings`
        )
    );

}

export async function getBillingDiagnostics(
    workspaceId: number,
): Promise<BillingDiagnostics> {

    return apiFetch<BillingDiagnostics>(
        `/billing/workspaces/${workspaceId}/diagnostics`
    );

}

export async function createBillingCheckout(
    workspaceId: number,
    payload: {
        plan_code: string;
        billing_cycle: "monthly" | "annual";
    },
): Promise<BillingCheckoutResponse> {

    return apiFetch<BillingCheckoutResponse>(
        `/billing/workspaces/${workspaceId}/checkout`,
        {
            method: "POST",
            body: JSON.stringify(payload),
        }
    );

}

export async function openBillingPortal(
    workspaceId: number,
): Promise<BillingPortalResponse> {

    return apiFetch<BillingPortalResponse>(
        `/billing/workspaces/${workspaceId}/portal`
    );

}

export async function downloadLatestInvoice(
    workspaceId: number,
): Promise<BillingInvoiceResponse> {

    return apiFetch<BillingInvoiceResponse>(
        `/billing/workspaces/${workspaceId}/invoice/latest`
    );

}


function withApiPrefix(path: string) {
    // auth routes should NOT be prefixed
    if (path.startsWith("/auth")) return path;

    // everything else MUST go through /api
    return path.startsWith("/api") ? path : `/api${path}`;
  }

export async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = getAuthHeaders(options?.headers);

  const baseUrl = getApiBaseUrl();
  const finalPath = withApiPrefix(path);
  const requestMethod = String(options?.method || "GET").toUpperCase();
  // Never share an abortable request: the first caller's AbortSignal controls
  // the underlying fetch, so a second caller could inherit a promise that the
  // first component cleanup or refresh is about to cancel.
  const hasCallerAbortSignal = options?.signal != null;
  const shouldCoalesceGet =
    !hasCallerAbortSignal && shouldCoalesceApiGet(requestMethod, finalPath);
  const requestKey = `${requestMethod}:${finalPath}`;

  if (shouldCoalesceGet) {
    const existing = inflightRequests.get(requestKey);
    if (existing) return existing as Promise<T>;
  }

  if (!(options?.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }


  const requestPromise = (async () => {
    const isIISMutation = isIISMutationRequest(finalPath, requestMethod);
    if (isIISMutation) publishIISOperationFeedback(null);

    let res: Response;
    try {
      res = await browserFetch(`${baseUrl}${finalPath}`, {
        ...options,
        method: requestMethod,
        headers,
      });
    } catch (transportError) {
      if (isIISMutation) {
        const label = getIISOperationLabel(finalPath, requestMethod);
        publishIISOperationFeedback({
          outcome: "error",
          title: `${label} response unavailable`,
          message: "The browser could not confirm the server response. Refresh the affected IIS register before retrying; the operation's persistence outcome is unknown.",
          method: requestMethod,
          path: finalPath,
          workspace_id: getIISWorkspaceId(finalPath),
        });
      }
      throw transportError;
    }

    if (!res.ok) {

      if (res.status === 401) {

          clearStoredActiveWorkspaceId();
          clearBrowserCsrfTokenCache();

      }

      const rawText = await res.text();
      const upstreamFailure = classifyUnexpectedApiResponse(res, rawText);
      const parsedPayload = upstreamFailure ? null : parseApiErrorPayload(rawText);
      const responseDiagnostics: ApiErrorPayload = responseRequestDiagnostics(res);
      const payload: ApiErrorPayload | null = upstreamFailure ?? (
        parsedPayload
          ? { ...parsedPayload, ...responseDiagnostics }
          : Object.keys(responseDiagnostics).length ? responseDiagnostics : null
      );

      const message = getApiErrorMessage(payload, res.status);

      if (

          payload?.code === "page_locked" ||

          payload?.code === "feature_locked" ||

          payload?.code === "billing_required" ||

          payload?.code === "plan_limit_reached" ||

          payload?.code === "PLAN_LIMIT_REACHED" ||

          payload?.upgrade_required === true

      ) {

          handleAuthorizationFailure(
              payload,
          );

      }

      if (isIISMutation) {
        const label = getIISOperationLabel(finalPath, requestMethod);
        publishIISOperationFeedback({
          outcome: "error",
          title: res.status === 403 ? `${label} blocked` : `${label} could not be completed`,
          message: getIISApiFailureMessage(payload, message),
          method: requestMethod,
          path: finalPath,
          workspace_id: getIISWorkspaceId(finalPath),
          status: res.status,
          code: payload?.code,
          reason_code: payload?.reason_code,
          action: payload?.action,
          required_actor: payload?.required_actor || (
            ["workspace_domain_access_denied", "workspace_resource_domain_access_denied"].includes(String(payload?.code || "").toLowerCase())
              ? "A workspace Authorization administrator"
              : undefined
          ),
          next_step: payload?.next_step || (
            ["workspace_domain_access_denied", "workspace_resource_domain_access_denied"].includes(String(payload?.code || "").toLowerCase())
              ? `Ask the workspace Authorization administrator to review the ${payload?.domain || "applicable"} domain grant. This operation requires ${payload?.required_level || "a higher"} access; the current level is ${payload?.actual_level || "not granted"}.`
              : undefined
          ),
          changes_applied: payload?.changes_applied,
          audit_recorded: payload?.audit_recorded,
          request_id: payload?.request_id,
          cf_ray_id: payload?.cf_ray_id,
        });
      }

      throw new ApiError(
        message,
        res.status,
        payload,
        payload?.upstream ? "" : rawText.slice(0, MAX_API_ERROR_BODY_CHARS),
      );
    }

    const responseText = await res.text();

    try {
      const isWorkspaceEvidenceMutation =
        getWorkspaceEvidenceUpdateFromRequest(finalPath, requestMethod) !== null;
      const parsed = (
        responseText.trim()
          ? JSON.parse(responseText)
          : isIISMutation || isWorkspaceEvidenceMutation
            ? null
            : JSON.parse(responseText)
      ) as T;
      if (isIISMutation) {
        const label = getIISOperationLabel(finalPath, requestMethod);
        const responseMessage = parsed && typeof parsed === "object" &&
          "message" in parsed && typeof (parsed as { message?: unknown }).message === "string"
          ? String((parsed as { message: string }).message)
          : `${label} completed successfully.`;
        publishIISOperationFeedback({
          outcome: "success",
          title: `${label} completed`,
          message: responseMessage,
          method: requestMethod,
          path: finalPath,
          workspace_id: getIISWorkspaceId(finalPath),
        });
      }
      publishWorkspaceEvidenceUpdatedFromRequest(finalPath, requestMethod);
      return parsed;
    } catch (parseError) {
      if (parseError instanceof ApiError) throw parseError;
      const invalidPayload: ApiErrorPayload =
        classifyUnexpectedApiResponse(res, responseText) ?? responseRequestDiagnostics(res);
      const invalidResponseMessage =
        invalidPayload?.message || "Invalid JSON response from server";
      if (isIISMutation) {
        const label = getIISOperationLabel(finalPath, requestMethod);
        publishIISOperationFeedback({
          outcome: "error",
          title: `${label} response could not be read`,
          message: invalidResponseMessage + " Refresh the affected register before retrying.",
          method: requestMethod,
          path: finalPath,
          workspace_id: getIISWorkspaceId(finalPath),
          status: res.status,
          code: invalidPayload?.code,
          request_id: invalidPayload?.request_id,
          cf_ray_id: invalidPayload?.cf_ray_id,
        });
      }
      throw new ApiError(
        invalidResponseMessage,
        res.status,
        invalidPayload,
        invalidPayload?.upstream ? "" : responseText.slice(0, MAX_API_ERROR_BODY_CHARS)
      );
    }

})();

if (shouldCoalesceGet) {
  inflightRequests.set(requestKey, requestPromise);

  void requestPromise
    .finally(() => {
      inflightRequests.delete(requestKey);
    })
    .catch(() => {
      /*
       * The original requestPromise rejection is handled by
       * the caller. This catch prevents the Promise returned
       * by finally() from becoming an unhandled rejection.
       */
    });
}

return requestPromise;
}

export async function apiDownload(path: string, filename: string): Promise<void> {
  const headers = getAuthHeaders();
  const baseUrl = getApiBaseUrl();

  const finalPath = path.startsWith("/api") ? path : `/api${path}`;

  const res = await browserFetch(`${baseUrl}${finalPath}`, {
    method: "GET",
    headers,
    cache: "no-store",
  });

  if (!res.ok) {

      if (res.status === 401) {

          clearStoredActiveWorkspaceId();
          clearBrowserCsrfTokenCache();

      }

      const rawText = await res.text();

      const payload = parseApiErrorPayload(rawText);

      if (

          payload?.code === "page_locked" ||

          payload?.code === "feature_locked" ||

          payload?.code === "billing_required" ||

          payload?.code === "plan_limit_reached" ||

          payload?.code === "PLAN_LIMIT_REACHED" ||

          payload?.upgrade_required === true

      ) {

          handleAuthorizationFailure(payload);

      }

      throw new ApiError(

          payload?.message || "Download failed",

          res.status,

          payload,

          rawText,

      );

  }

  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);

  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();

  window.URL.revokeObjectURL(url);
}

function withDevUser(path: string) {
  if (DEV_USER_ID === null) return path;

  const separator = path.includes("?") ? "&" : "?";
  return `${path}${separator}user_id=${DEV_USER_ID}`;
}

function ensureLeaderboard<T extends { leaderboard?: unknown }>(row: T) {
  return {
    ...row,
    leaderboard: Array.isArray(row.leaderboard) ? row.leaderboard : [],
  };
}

function isSandboxPlanCode(value?: string | null): boolean {
  return String(value ?? "").toLowerCase().trim() === "sandbox";
}

function ensurePlanBilling(
  row?: Partial<PlanBilling> | null,
  planCode?: string | null
): PlanBilling {
  const sandbox = isSandboxPlanCode(planCode);

  return {
    monthly_price_usd:
      typeof row?.monthly_price_usd === "number"
        ? row.monthly_price_usd
        : row?.monthly_price_usd ?? (sandbox ? 0 : null),
    annual_price_usd:
      typeof row?.annual_price_usd === "number"
        ? row.annual_price_usd
        : row?.annual_price_usd ?? (sandbox ? 0 : null),
    currency: row?.currency ?? "USD",
    billing_interval: row?.billing_interval ?? "monthly",
    stripe_price_lookup_key_monthly: sandbox
      ? null
      : row?.stripe_price_lookup_key_monthly ?? null,
    stripe_price_lookup_key_annual: sandbox
      ? null
      : row?.stripe_price_lookup_key_annual ?? null,
  };
}

function ensureClaimLineage(row?: {
  parent_claim_id?: number | null;
  root_claim_id?: number | null;
  version_number?: number | null;
} | null):
  | {
      parent_claim_id?: number;
      root_claim_id?: number;
      version_number?: number;
    }
  | undefined {
  if (!row) return undefined;

  return {
    parent_claim_id:
      typeof row.parent_claim_id === "number" ? row.parent_claim_id : undefined,
    root_claim_id:
      typeof row.root_claim_id === "number" ? row.root_claim_id : undefined,
    version_number:
      typeof row.version_number === "number" ? row.version_number : undefined,
  };
}

function ensureVerificationCertificate(
    row: any,
): VerificationCertificate {

    return {

        payload_version:
            row?.payload_version ?? "v8",

        identity: {

            claim_id:
                Number(
                    row?.identity?.claim_id ??
                    row?.claim_id ??
                    0
                ),

            workspace_id:
                Number(
                    row?.identity?.workspace_id ??
                    row?.workspace_id ??
                    0
                ),

            claim_hash:
                row?.identity?.claim_hash ??
                row?.claim_hash ??
                "",

            verify_path:
                row?.identity?.verify_path ??
                row?.verify_path ??
                "",

            public_view_path:
                row?.identity?.public_view_path ??
                row?.public_view_path ??
                "",

            exposure_level:
                row?.identity?.exposure_level ??
                "public",

        },

        issuer:
            ensureClaimIssuer(row?.issuer)!,

        verification: {

            status:
                row?.verification?.status ??
                row?.status ??
                "",

            visibility:
                row?.verification?.visibility ??
                row?.visibility ??
                "",

            canonical:
                Boolean(
                    row?.verification?.canonical ?? true
                ),

            portable:
                Boolean(
                    row?.verification?.portable ?? true
                ),

            api_addressable:
                Boolean(
                    row?.verification?.api_addressable ?? true
                ),

        },

        lifecycle: {

            verified_at:
                row?.lifecycle?.verified_at ??
                row?.verified_at,

            published_at:
                row?.lifecycle?.published_at ??
                row?.published_at,

            locked_at:
                row?.lifecycle?.locked_at ??
                row?.locked_at,

        },

        lineage:
            ensureClaimLineage(row?.lineage) ?? {},

        integrity: {

            status:
                row?.integrity?.status ??
                row?.integrity_status ??
                "",

            valid:
                Boolean(
                    row?.integrity?.valid ??
                    row?.integrity_valid ??
                    true
                ),

            stored_trade_set_hash:
                row?.integrity?.stored_trade_set_hash,

            recomputed_trade_set_hash:
                row?.integrity?.recomputed_trade_set_hash,

        },

        scope: {

            period_start:
                row?.scope?.period_start,

            period_end:
                row?.scope?.period_end,

            included_trade_count:
                Number(
                    row?.scope?.included_trade_count ??
                    row?.trade_count ??
                    0
                ),

            excluded_trade_count:
                Number(
                    row?.scope?.excluded_trade_count ??
                    0
                ),

            included_member_ids:
                row?.scope?.included_member_ids ??
                row?.scope?.included_members ??
                [],

            included_symbols:
                row?.scope?.included_symbols ??
                [],

        },

        performance: {

            trade_count:
                Number(
                    row?.performance?.trade_count ??
                    row?.trade_count ??
                    0
                ),

            net_pnl:
                Number(
                    row?.performance?.net_pnl ??
                    row?.net_pnl ??
                    0
                ),

            profit_factor:
                Number(
                    row?.performance?.profit_factor ??
                    row?.profit_factor ??
                    0
                ),

            win_rate:
                Number(
                    row?.performance?.win_rate ??
                    row?.win_rate ??
                    0
                ),

        },

        trust: {

            score:
                Number(
                    row?.trust?.score ??
                    row?.trust_score ??
                    0
                ),

            band:
                row?.trust?.band ??
                row?.trust_band ??
                "",

            tier:
                row?.trust?.tier ??
                "tier_3",

        },

        evidence: {

            primary_tier:
                row?.evidence?.primary_tier ??
                "tier_3",

            primary_source:
                row?.evidence?.primary_source ??
                "Unknown",

            trade_set_hash:
                row?.evidence?.trade_set_hash ??
                row?.trade_set_hash,

        },

        leaderboard:
            Array.isArray(row?.leaderboard)
                ? row.leaderboard
                : [],

        profile:
            row?.profile
                ? ensurePublicTrustProfile(row.profile)
                : null,

        equity_curve:
            row?.equity_curve,

    };

}

function ensureClaimIssuer(
  row?: Partial<ClaimIssuer> | null
): ClaimIssuer | undefined {
  if (!row) return undefined;

  return {
    id: Number(row.id ?? 0),
    name: String(row.name ?? ""),
    type: String(row.type ?? "workspace"),
    network: String(row.network ?? "internal"),
  };
}

function ensureWorkspacePlanDetail(
  row?: Partial<WorkspacePlanDetail> | null
): WorkspacePlanDetail | undefined {
  if (!row) return undefined;

  const code = String(row.code ?? "");

  return {
    code,
    name: String(row.name ?? ""),
    description: String(row.description ?? ""),
    recommended_for: Array.isArray(row.recommended_for) ? row.recommended_for.map(String) : [],
    billing: ensurePlanBilling(row.billing, code),
  };
}

function ensurePlanCatalogItem(row: unknown): LegacyPublicPlanCatalogItem {
  const source = row !== null && typeof row === "object" && !Array.isArray(row)
    ? row as Record<string, unknown>
    : {};
  const rawPricing = source.pricing;
  const pricing = rawPricing !== null && typeof rawPricing === "object" && !Array.isArray(rawPricing)
    ? rawPricing as Record<string, unknown>
    : {};

  return {
    code: String(source.code ?? ""),
    name: String(source.name ?? ""),
    description: String(source.description ?? ""),
    recommended_for: Array.isArray(source.recommended_for)
      ? source.recommended_for.map(String)
      : [],
    pricing: {
      monthly: Number(pricing.monthly ?? source.monthly_price_usd ?? 0),
      annual: Number(pricing.annual ?? source.annual_price_usd ?? 0),
    },
    claims: Number(source.claims ?? 0),
    trades: Number(source.trades ?? 0),
    members: Number(source.members ?? 0),
    storage_mb: Number(source.storage_mb ?? 0),
    infrastructure: Array.isArray(source.infrastructure)
      ? source.infrastructure.map(String)
      : [],
    commercial_services: Array.isArray(source.commercial_services)
      ? source.commercial_services.map(String)
      : [],
    capacity_summary: source.capacity_summary ?? {},
    is_public: Boolean(source.is_public),
  };
}

function ensureWorkspaceUsagePlanCatalogItem(row: unknown): PlanCatalogItem {
  const source = row !== null && typeof row === "object" && !Array.isArray(row)
    ? row as Record<string, unknown>
    : {};
  const rawLimits = source.limits;
  const limits = rawLimits !== null && typeof rawLimits === "object" && !Array.isArray(rawLimits)
    ? rawLimits as Record<string, unknown>
    : {};
  const rawBilling = source.billing;
  const billing = rawBilling !== null && typeof rawBilling === "object" && !Array.isArray(rawBilling)
    ? rawBilling as Partial<PlanBilling>
    : undefined;
  const code = String(source.code ?? "");

  return {
    code,
    name: String(source.name ?? ""),
    description: String(source.description ?? ""),
    limits: {
      claim_limit: Number(limits.claim_limit ?? limits.claims ?? source.claim_limit ?? source.claims ?? 0),
      trade_limit: Number(limits.trade_limit ?? limits.trades ?? source.trade_limit ?? source.trades ?? 0),
      member_limit: Number(limits.member_limit ?? limits.members ?? source.member_limit ?? source.members ?? 0),
      storage_limit_mb: Number(limits.storage_limit_mb ?? limits.storage_mb ?? source.storage_limit_mb ?? source.storage_mb ?? 0),
    },
    recommended_for: Array.isArray(source.recommended_for)
      ? source.recommended_for.map(String)
      : [],
    public_price_hint: typeof source.public_price_hint === "string"
      ? source.public_price_hint
      : undefined,
    billing: billing ? ensurePlanBilling(billing, code) : undefined,
  };
}

function ensureWorkspaceSettings(row: WorkspaceSettings): WorkspaceSettings {
  return {
    ...row,
    preferences: {

        timezone:
            row.preferences?.timezone ??
            "UTC",

        language:
            row.preferences?.language ??
            "English",

        currency:
            row.preferences?.currency ??
            "USD",

        date_format:
            row.preferences?.date_format ??
            "YYYY-MM-DD",

        auto_refresh:
            row.preferences?.auto_refresh ??
            true,

        auto_save:
            row.preferences?.auto_save ??
            true,

    },
    billing_provider: row?.billing_provider ?? null,
    stripe_customer_id: row?.stripe_customer_id ?? null,
    stripe_subscription_id: row?.stripe_subscription_id ?? null,
    paddle_customer_id: row?.paddle_customer_id ?? null,
    paddle_subscription_id: row?.paddle_subscription_id ?? null,
    paddle_transaction_id: row?.paddle_transaction_id ?? null,
    paddle_price_id: row?.paddle_price_id ?? null,
    limits: {
      claim_limit: Number(row?.limits?.claim_limit ?? 0),
      trade_limit: Number(row?.limits?.trade_limit ?? 0),
      member_limit: Number(row?.limits?.member_limit ?? 0),
      storage_limit_mb: Number(row?.limits?.storage_limit_mb ?? 0),
    },
    plan_detail: ensureWorkspacePlanDetail(row?.plan_detail),
    effective_plan_code: String(row?.effective_plan_code ?? row?.plan_code ?? "starter"),
    effective_plan_detail: ensureWorkspacePlanDetail(row?.effective_plan_detail),
    effective_limits: row?.effective_limits
      ? {
          claim_limit: Number(row.effective_limits.claim_limit ?? 0),
          trade_limit: Number(row.effective_limits.trade_limit ?? 0),
          member_limit: Number(row.effective_limits.member_limit ?? 0),
          storage_limit_mb: Number(row.effective_limits.storage_limit_mb ?? 0),
        }
      : undefined,
    plan_governance: row?.plan_governance
      ? {
          configured_plan_code: String(row.plan_governance.configured_plan_code ?? row.plan_code ?? "starter"),
          effective_plan_code: String(
            row.plan_governance.effective_plan_code ?? row.effective_plan_code ?? row.plan_code ?? "starter"
          ),
          billing_status: String(row.plan_governance.billing_status ?? row.billing_status ?? "inactive"),
          paid_access_active: Boolean(row.plan_governance.paid_access_active),
          plan_mismatch: Boolean(row.plan_governance.plan_mismatch),
          reason: String(row.plan_governance.reason ?? "ok"),
          message: String(row.plan_governance.message ?? ""),
        }
      : undefined,
  };
}

function ensurePublicClaim(row: PublicClaimDirectoryItem): PublicClaimDirectoryItem {
  return {
    ...row,
    root_claim_id:
      typeof row.root_claim_id === "number"
        ? row.root_claim_id
        : null,

    public_view_path:
      row.public_view_path ??
      `/claim/${row.claim_schema_id}/public`,

    verify_path:
      row.verify_path ??
      `/verify/${row.claim_hash}`,
      
    leaderboard: Array.isArray(row.leaderboard) ? row.leaderboard : [],
    scope: row.scope ?? {
      period_start: "—",
      period_end: "—",
      included_members: [],
      included_symbols: [],
      methodology_notes: "",
      visibility: "—",
    },
    lifecycle: row.lifecycle ?? {
      status: row.verification_status || "unknown",
      verified_at: null,
      published_at: null,
      locked_at: null,
      locked_trade_set_hash: null,
    },
    issuer: ensureClaimIssuer(row.issuer),
    profile: row?.profile ? ensurePublicTrustProfile(row.profile) : null,
    lineage: ensureClaimLineage(row.lineage),
    trade_set_hash: row.trade_set_hash ?? "—",
  };
}

function ensureUsageDimension(row?: Partial<UsageDimension> | null): UsageDimension {
  return {
    used: Number(row?.used ?? 0),
    limit: Number(row?.limit ?? 0),
    ratio: typeof row?.ratio === "number" ? row.ratio : row?.ratio ?? null,
    status: row?.status ?? "ok",
  };
}

function ensureWorkspaceUsageSummary(row: WorkspaceUsageSummary): WorkspaceUsageSummary {
  return {
    ...row,
    effective_plan_code: String(row?.effective_plan_code ?? row?.plan_code ?? "starter"),
    usage: {
      members: Number(row?.usage?.members ?? 0),

      trades: Number(row?.usage?.trades ?? 0),

      active_trades: Number(row?.usage?.active_trades ?? 0),

      claims: Number(row?.usage?.claims ?? 0),

      storage_mb: Number(row?.usage?.storage_mb ?? 0),
    },

    limits: {
      claims: Number(row?.limits?.claims ?? 0),

      trades: Number(row?.limits?.trades ?? 0),

      members: Number(row?.limits?.members ?? 0),

      storage_mb: Number(row?.limits?.storage_mb ?? 0),
    },

    // ✅ compatibility metrics layer
    metrics: {
      used: Number(
        row?.metrics?.used ??
        row?.usage?.trades ??
        0
      ),

      consumed: Number(
        row?.metrics?.consumed ??
        row?.usage?.trades ??
        0
      ),

      ledger_count: Number(
        row?.metrics?.ledger_count ??
        row?.usage?.active_trades ??
        0
      ),

      limit: Math.max(
        1,
        Number(
          row?.metrics?.limit ??
          row?.limits?.trades ??
          200
        )
      ),

      utilization: Number(
        row?.metrics?.utilization ??
        0
      ),
    },
     stripe_ready: {
      has_customer_id: Boolean(row?.stripe_ready?.has_customer_id),
      has_subscription_id: Boolean(row?.stripe_ready?.has_subscription_id),
      integration_status: row?.stripe_ready?.integration_status || "fallback_only",
      billing_enabled: Boolean(row?.stripe_ready?.billing_enabled),
      secret_key_configured: Boolean(row?.stripe_ready?.secret_key_configured),
      package_installed: Boolean(row?.stripe_ready?.package_installed),
    },
    governance: row?.governance
      ? {
          has_any_over_limit: Boolean(row.governance.has_any_over_limit),
          has_any_at_limit: Boolean(row.governance.has_any_at_limit),
          has_any_near_limit: Boolean(row.governance.has_any_near_limit),
          upgrade_required_now: Boolean(row.governance.upgrade_required_now),
          upgrade_recommended_soon: Boolean(row.governance.upgrade_recommended_soon),
          billing_activation_recommended: Boolean(row.governance.billing_activation_recommended),
          configured_plan_code: row.governance.configured_plan_code ?? row.plan_code,
          effective_plan_code:
            row.governance.effective_plan_code ?? row.effective_plan_code ?? row.plan_code,
          paid_access_active: Boolean(row.governance.paid_access_active),
          plan_mismatch: Boolean(row.governance.plan_mismatch),
          plan_mismatch_reason: row.governance.plan_mismatch_reason ?? "",
          plan_mismatch_message: row.governance.plan_mismatch_message ?? "",
        }
      : undefined,
    upgrade_recommendation: row?.upgrade_recommendation
      ? {
          current_plan_code: row.upgrade_recommendation.current_plan_code,
          effective_plan_code: row.upgrade_recommendation.effective_plan_code,
          recommendation_basis_plan_code: row.upgrade_recommendation.recommendation_basis_plan_code,
          recommended_plan_code: row.upgrade_recommendation.recommended_plan_code,
          recommended_plan_name: row.upgrade_recommendation.recommended_plan_name,
          recommended_plan_is_distinct: Boolean(row.upgrade_recommendation.recommended_plan_is_distinct),
          upgrade_required_now: Boolean(row.upgrade_recommendation.upgrade_required_now),
          upgrade_recommended_soon: Boolean(row.upgrade_recommendation.upgrade_recommended_soon),
          billing_activation_recommended: Boolean(row.upgrade_recommendation.billing_activation_recommended),
          already_at_highest_tier: Boolean(row.upgrade_recommendation.already_at_highest_tier),
          breached_dimensions: Array.isArray(row.upgrade_recommendation.breached_dimensions)
            ? row.upgrade_recommendation.breached_dimensions
            : [],
          near_limit_dimensions: Array.isArray(row.upgrade_recommendation.near_limit_dimensions)
            ? row.upgrade_recommendation.near_limit_dimensions
            : [],
        }
      : undefined,
    plan_catalog: Array.isArray(row?.plan_catalog)
      ? row.plan_catalog.map((item) => ensureWorkspaceUsagePlanCatalogItem(item))
      : [],
    configured_plan_detail: ensureWorkspacePlanDetail(row?.configured_plan_detail),
    effective_plan_detail: ensureWorkspacePlanDetail(row?.effective_plan_detail),
  };
}

function ensureManualPaymentDetails(
  row?: Partial<ManualPaymentDetails> | null
): ManualPaymentDetails | undefined {
  if (!row) return undefined;
  return {
    enabled: Boolean(row.enabled),
    payment_method: row.payment_method ?? null,
    account_name: row.account_name ?? null,
    account_number: row.account_number ?? null,
    bank_name: row.bank_name ?? null,
    phone_number: row.phone_number ?? null,
    notes: row.notes ?? null,
  };
}

function ensureWorkspaceBillingFoundation(
  row: WorkspaceBillingFoundation
): WorkspaceBillingFoundation {
  return {
    ...row,
    effective_plan_code: row?.effective_plan_code ?? row?.plan_code ?? "starter",
    billing_status_is_paid: Boolean(row?.billing_status_is_paid),
    plan_mismatch: Boolean(row?.plan_mismatch),
    billing_provider: row?.billing_provider ?? null,
    active_billing_provider: row?.active_billing_provider ?? row?.billing_provider ?? null,
    billing_provider_label: row?.billing_provider_label ?? null,
    provider_customer_id: row?.provider_customer_id ?? null,
    provider_subscription_id: row?.provider_subscription_id ?? null,
    provider_environment: row?.provider_environment ?? null,
    manual_billing_visible: Boolean(row?.manual_billing_visible),
    stripe_customer_id: row?.stripe_customer_id ?? null,
    stripe_subscription_id: row?.stripe_subscription_id ?? null,
    paddle_customer_id: row?.paddle_customer_id ?? null,
    paddle_subscription_id: row?.paddle_subscription_id ?? null,
    paddle_transaction_id: row?.paddle_transaction_id ?? null,
    paddle_price_id: row?.paddle_price_id ?? null,
    prices: {
      monthly_price_usd:
        row?.prices?.monthly_price_usd ??
        (isSandboxPlanCode(row?.plan_code) ? 0 : null),
      annual_price_usd:
        row?.prices?.annual_price_usd ??
        (isSandboxPlanCode(row?.plan_code) ? 0 : null),
    },
    stripe_ready: {
      has_customer_id: Boolean(row?.stripe_ready?.has_customer_id),
      has_subscription_id: Boolean(row?.stripe_ready?.has_subscription_id),
      integration_status: row?.stripe_ready?.integration_status || "fallback_only",
      billing_enabled: Boolean(row?.stripe_ready?.billing_enabled),
      secret_key_configured: Boolean(row?.stripe_ready?.secret_key_configured),
      package_installed: Boolean(row?.stripe_ready?.package_installed),
    },
    paddle_ready: row?.paddle_ready
      ? {
          enabled: Boolean(row.paddle_ready.enabled),
          api_key_configured: Boolean(row.paddle_ready.api_key_configured),
          webhook_secret_configured: Boolean(row.paddle_ready.webhook_secret_configured),
          has_customer_id: Boolean(row.paddle_ready.has_customer_id),
          has_subscription_id: Boolean(row.paddle_ready.has_subscription_id),
          price_catalog_count: Number(row.paddle_ready.price_catalog_count ?? 0),
          environment: row.paddle_ready.environment ?? null,
        }
      : undefined,
    manual_billing: row?.manual_billing
      ? {
          enabled: Boolean(row.manual_billing.enabled),
          ready: Boolean(row.manual_billing.ready),
          visible: Boolean(row.manual_billing.visible),
          payment_method: row.manual_billing.payment_method ?? null,
        }
      : undefined,
    manual_payment_details:
      row?.manual_billing_visible || row?.manual_billing?.visible
        ? ensureManualPaymentDetails(row?.manual_payment_details)
        : undefined,

    public_plans: (() => {
      const rawPlans = row.public_plans;
      if (!rawPlans) return {};

      // The current backend returns a code-keyed object.
      if (!Array.isArray(rawPlans) && typeof rawPlans === "object") {
        return Object.fromEntries(
          Object.entries(rawPlans).map(([code, plan]) => [
            code,
            ensurePlanCatalogItem(plan),
          ]),
        );
      }

      // Retain compatibility with older array-shaped plan responses.
      if (Array.isArray(rawPlans)) {
        return Object.fromEntries(
          rawPlans.map((plan) => {
            const normalizedPlan = ensurePlanCatalogItem(plan);
            return [normalizedPlan.code, normalizedPlan];
          }),
        );
      }

      return {};
    })(),

    checkout_state: {
      can_start_checkout: Boolean(row?.checkout_state?.can_start_checkout),
      mode: row?.checkout_state?.mode || "placeholder_until_checkout",
      portal_available: Boolean(row?.checkout_state?.portal_available),
    },
  };
}

function ensureWorkspaceMember(row: WorkspaceMember): WorkspaceMember {
  return {
    workspace_id: Number(row.workspace_id ?? 0),
    user_id: Number(row.user_id ?? 0),
    email: String(row.email ?? ""),
    name: String(row.name ?? ""),
    global_role: String(row.global_role ?? "member"),
    workspace_role: String(row.workspace_role ?? "member"),
  };
}

function ensureWorkspaceInvite(row: WorkspaceInvite): WorkspaceInvite {
  return {
    id: Number(row.id ?? 0),
    workspace_id: Number(row.workspace_id ?? 0),
    email: String(row.email ?? ""),
    role: String(row.role ?? "member"),
    token: typeof row.token === "string" ? row.token : undefined,
    status: String(row.status ?? "pending"),
    invited_by_user_id:
      typeof row.invited_by_user_id === "number"
        ? row.invited_by_user_id
        : row.invited_by_user_id ?? null,
    accepted_by_user_id:
      typeof row.accepted_by_user_id === "number"
        ? row.accepted_by_user_id
        : row.accepted_by_user_id ?? null,
    created_at: row.created_at ?? null,
    expires_at: row.expires_at ?? null,
    accepted_at: row.accepted_at ?? null,
  };
}

function ensureClaimTradeScopeRow(
  row: Partial<ClaimTradeScopeRow>,
  fallbackStatus: "included" | "excluded"
): ClaimTradeScopeRow {
  return {
    index: Number(row.index ?? 0),
    trade_id: Number(row.trade_id ?? 0),
    workspace_id: Number(row.workspace_id ?? 0),
    member_id: Number(row.member_id ?? 0),
    symbol: String(row.symbol ?? ""),
    side: String(row.side ?? ""),
    opened_at: String(row.opened_at ?? ""),
    closed_at: row.closed_at ?? null,
    entry_price: Number(row.entry_price ?? 0),
    exit_price: typeof row.exit_price === "number" ? row.exit_price : row.exit_price ?? null,
    quantity: Number(row.quantity ?? 0),
    net_pnl: Number(row.net_pnl ?? 0),
    currency: String(row.currency ?? ""),
    tags: row.tags ?? ((row as any).strategy_tag ? [(row as any).strategy_tag] : []),
    source_system: row.source_system ?? null,
    cumulative_pnl:
      typeof row.cumulative_pnl === "number" ? row.cumulative_pnl : row.cumulative_pnl ?? null,
    scope_status: row.scope_status ?? fallbackStatus,
    exclusion_reason: row.exclusion_reason ?? null,
    exclusion_reason_label: row.exclusion_reason_label ?? null,
    exclusion_reason_detail: row.exclusion_reason_detail ?? null,
  };
}

function ensureClaimTradeEvidence(row: ClaimTradeEvidence): ClaimTradeEvidence {
  const includedRows = Array.isArray(row?.included_trades)
    ? row.included_trades.map((item) => ensureClaimTradeScopeRow(item, "included"))
    : Array.isArray(row?.trades)
      ? row.trades.map((item) => ensureClaimTradeScopeRow(item as ClaimTradeScopeRow, "included"))
      : [];

  const excludedRows = Array.isArray(row?.excluded_trades)
    ? row.excluded_trades.map((item) => ensureClaimTradeScopeRow(item, "excluded"))
    : [];

  return {
    ...row,
    trade_count: Number(row?.trade_count ?? includedRows.length),
    trades: includedRows,
    included_trade_count: Number(row?.included_trade_count ?? includedRows.length),
    excluded_trade_count: Number(row?.excluded_trade_count ?? excludedRows.length),
    included_trades: includedRows,
    excluded_trades: excludedRows,
    summary: row?.summary
      ? {
          workspace_trade_count: Number(row.summary.workspace_trade_count ?? 0),
          included_trade_count: Number(row.summary.included_trade_count ?? includedRows.length),
          excluded_trade_count: Number(row.summary.excluded_trade_count ?? excludedRows.length),
          excluded_breakdown: row.summary.excluded_breakdown ?? {},
        }
      : {
          workspace_trade_count: includedRows.length + excludedRows.length,
          included_trade_count: includedRows.length,
          excluded_trade_count: excludedRows.length,
          excluded_breakdown: {},
        },
  };
}

function ensureClaimDispute(row: Partial<ClaimDispute>): ClaimDispute {
  return {
    id: Number(row.id ?? 0),
    claim_schema_id: Number(row.claim_schema_id ?? 0),
    workspace_id: Number(row.workspace_id ?? 0),

    status: (row.status ?? "open") as ClaimDisputeStatus,
    challenge_type: String(row.challenge_type ?? "general_review"),
    reason_code: String(row.reason_code ?? "other"),

    summary: String(row.summary ?? ""),
    evidence_note: row.evidence_note ?? null,

    reporter_user_id: Number(row.reporter_user_id ?? 0),
    reviewer_user_id:
      typeof row.reviewer_user_id === "number"
        ? row.reviewer_user_id
        : row.reviewer_user_id ?? null,

    resolution_note: row.resolution_note ?? null,

    opened_at: String(row.opened_at ?? ""),
    updated_at: String(row.updated_at ?? ""),
    resolved_at: row.resolved_at ?? null,
  };
}

function ensurePublicTrustProfile(
  row?: Partial<PublicTrustProfile> | null
): PublicTrustProfile {
  return {
    profile_id: String(row?.profile_id ?? ""),
    workspace_id: Number(row?.workspace_id ?? 0),
    name: String(row?.name ?? ""),
    type: String(row?.type ?? "workspace"),
    network: String(row?.network ?? "internal"),
    claims_count: Number(row?.claims_count ?? 0),
    locked_claims_count: Number(row?.locked_claims_count ?? 0),
    contested_claims_count: Number(row?.contested_claims_count ?? 0),
    average_trust_score: Number(row?.average_trust_score ?? 0),
    average_network_score: Number(row?.average_network_score ?? 0),
    total_net_pnl: Number(row?.total_net_pnl ?? 0),
    trust_profile_band: String(row?.trust_profile_band ?? "fragile"),
  };
}

function ensurePublicProfileResponse(row: PublicProfileResponse): PublicProfileResponse {
  return {
    profile: ensurePublicTrustProfile(row?.profile),
    claims: Array.isArray(row?.claims) ? row.claims.map(ensurePublicClaim) : [],
    claims_count: Number(row?.claims_count ?? 0),
  };
}

function ensureIntegrationSourceMetadata(
  row?: Partial<IntegrationSourceMetadata> | null
): IntegrationSourceMetadata {
  return {
    provider: (row?.provider ?? "unknown") as IntegrationProviderType,
    provider_label: row?.provider_label ?? null,
    source_system: row?.source_system ?? null,
    source_account_id: row?.source_account_id ?? null,
    source_workspace_ref: row?.source_workspace_ref ?? null,
    sync_mode: (row?.sync_mode ?? "unknown") as
      | "manual"
      | "scheduled"
      | "webhook"
      | "api"
      | "unknown",
    last_synced_at: row?.last_synced_at ?? null,
  };
}

function ensurePlatformReadiness(row?: Partial<PlatformReadiness> | null): PlatformReadiness | undefined {
  if (!row) return undefined;

  return {
    workspace_id:
      typeof row.workspace_id === "number" ? row.workspace_id : row.workspace_id ?? null,
    capabilities: {
      public_verification_enabled: Boolean(row.capabilities?.public_verification_enabled),
      public_distribution_enabled: Boolean(row.capabilities?.public_distribution_enabled),
      external_verification_enabled: Boolean(row.capabilities?.external_verification_enabled),
      api_access_enabled: Boolean(row.capabilities?.api_access_enabled),
      broker_import_enabled: Boolean(row.capabilities?.broker_import_enabled),
      webhook_ingestion_enabled: Boolean(row.capabilities?.webhook_ingestion_enabled),
    },
    integration_sources: Array.isArray(row.integration_sources)
      ? row.integration_sources.map((item) => ensureIntegrationSourceMetadata(item))
      : [],
    verification_exposure_level:
      (row.verification_exposure_level ?? "internal_only") as VerificationExposureLevel,
    recommended_next_step: row.recommended_next_step ?? null,
  };
}

function ensureExternalVerificationRecord(
  row: ExternalVerificationRecord | PublicVerifyResult
): ExternalVerificationRecord {
  const scope = "scope" in row && row.scope
    ? row.scope
    : {
        period_start: "—",
        period_end: "—",
        included_members: [],
        included_symbols: [],
        methodology_notes: "",
        visibility: "—",
      };

  const lifecycle = "lifecycle" in row && row.lifecycle
    ? row.lifecycle
    : {
        status: (row as any)?.verification_status ?? "unknown",
        verified_at: null,
        published_at: null,
        locked_at: null,
      };
  const issuer = "issuer" in row ? ensureClaimIssuer((row as any).issuer) : undefined;

  return {
    claim_schema_id: Number((row as any)?.claim_schema_id ?? 0),
    workspace_id:
      typeof (row as any)?.workspace_id === "number"
        ? (row as any).workspace_id
        : (row as any)?.workspace_id ?? null,
    name: String((row as any)?.name ?? issuer?.name ?? ""),
    identity: {
      claim_hash: String((row as any)?.claim_hash ?? ""),
      verify_path: String(
        (row as any)?.verify_path ??
          ((row as any)?.claim_hash ? `/verify/${(row as any).claim_hash}` : "")
      ),
      public_view_path:
        (row as any)?.public_view_path ??
        ((row as any)?.claim_schema_id
          ? `/claim/${(row as any).claim_schema_id}/public`
          : null),
      trade_set_hash: (row as any)?.trade_set_hash ?? null,
      verification_status: String((row as any)?.verification_status ?? "unknown"),
      integrity_status: (row as any)?.integrity_status ?? null,
      exposure_level:
        ((scope as any)?.visibility === "public"
          ? "public"
          : (scope as any)?.visibility === "unlisted"
            ? "unlisted"
            : "internal_only") as VerificationExposureLevel,
    },
    scope: {
      period_start: String(scope.period_start ?? "—"),
      period_end: String(scope.period_end ?? "—"),
      included_members: Array.isArray(scope.included_members) ? scope.included_members : [],
      included_symbols: Array.isArray(scope.included_symbols) ? scope.included_symbols : [],
      methodology_notes: String(scope.methodology_notes ?? ""),
      visibility: scope.visibility ?? "—",
    },
    lifecycle: {
      status: String(lifecycle.status ?? "unknown"),
      verified_at: lifecycle.verified_at ?? null,
      published_at: lifecycle.published_at ?? null,
      locked_at: lifecycle.locked_at ?? null,
    },
    metrics: {
      trade_count: Number((row as any)?.trade_count ?? 0),
      net_pnl: Number((row as any)?.net_pnl ?? 0),
      profit_factor: Number((row as any)?.profit_factor ?? 0),
      win_rate: Number((row as any)?.win_rate ?? 0),
    },
    lineage:
      "lineage" in row && row.lineage
        ? {
            parent_claim_id: row.lineage.parent_claim_id ?? null,
            root_claim_id: row.lineage.root_claim_id ?? null,
            version_number: row.lineage.version_number ?? null,
          }
        : undefined,
  };
}

function ensureExternalVerificationLookupResult(
  row: ExternalVerificationLookupResult | PublicVerifyResult
): ExternalVerificationLookupResult {
  if ("record" in row && row.record) {
    return {
      record: ensureExternalVerificationRecord(row.record),
      platform_readiness: ensurePlatformReadiness(row.platform_readiness),
    };
  }

  const publicRow = row as PublicVerifyResult;

  return {
    record: ensureExternalVerificationRecord(publicRow),
    platform_readiness: undefined,
  };
}

function normalizeVerifyPayload(
  row: VerifyPayloadV7 | VerifyClaimResult
): VerifyClaimResult {
  // Phase 7 payload detected
  if ((row as VerifyPayloadV7)?.payload_version) {
    const v7 = row as VerifyPayloadV7;

    return {
      claim_id: v7.claim_id,
      workspace_id: v7.workspace_id,
      name: v7.verification_record?.name || v7.name,
      status: v7.verification_record?.status || v7.status,
      visibility: v7.verification_record?.visibility || v7.visibility,
      claim_hash: v7.network_identity?.claim_hash || v7.claim_hash,
      stored_trade_set_hash: v7.integrity_record?.stored_trade_set_hash,
      recomputed_trade_set_hash: v7.integrity_record?.recomputed_trade_set_hash,
      integrity: v7.integrity_record?.status as any,
      version_number: v7.verification_record?.version_number,
      root_claim_id: v7.verification_record?.root_claim_id,
      parent_claim_id: v7.verification_record?.parent_claim_id,
      published_at: v7.lifecycle?.published_at,
      verified_at: v7.lifecycle?.verified_at,
      locked_at: v7.lifecycle?.locked_at,
      period_start: v7.scope?.period_start,
      period_end: v7.scope?.period_end,
      public_view_path: v7.network_identity?.public_view_path || v7.public_view_path,
      verify_path: v7.network_identity?.verify_path || v7.verify_path,
    };
  }

  // fallback (Phase 5)
  return row as VerifyClaimResult;
}

export interface InstitutionalAccountSource {
  binding_id: string;
  workspace_account_id: string;
  source_type: string;
  source_id: string;
  provider_connection_id?: string | null;
  psc_id?: string | null;
  state: string;
  first_observed_at: string;
  last_observed_at: string;
}

export interface InstitutionalAccount {
  workspace_account_id: string;
  workspace_id: number;
  account_key: string;
  provider_id: string;
  provider_name: string;
  platform?: string | null;
  environment: string;
  provider_account_id: string;
  account_name?: string | null;
  account_type?: string | null;
  currency?: string | null;
  identity_state: string;
  first_seen_at: string;
  last_seen_at: string;
  metadata?: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  source_count?: number;
}

export interface InstitutionalAccountsResponse {
  workspace_id: number;
  accounts: InstitutionalAccount[];
  count: number;
  source_of_truth: string;
}

export interface InstitutionalAccountReconciliationResponse
  extends InstitutionalAccountsResponse {
  reconciliation: {
    connections_scanned: number;
    accounts_observed_now: number;
    accounts_registered: number;
    existing_accounts_retained: number;
    source_of_truth: string;
    evidence_registry_role: string;
  };
}


export const api = {
    getRegistrationRequirements: async (): Promise<RegistrationRequirementsResponse> => {
      return apiFetch<RegistrationRequirementsResponse>("/auth/registration-requirements", { cache: "no-store" });
    },

    register: async (payload: RegisterPayload): Promise<AuthResponse> => {
    clearStoredActiveWorkspaceId();
    clearBrowserCsrfTokenCache();
    return apiFetch<AuthResponse>(`/auth/register`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

    login: async (payload: LoginPayload): Promise<AuthResponse> => {
    clearStoredActiveWorkspaceId();
    clearBrowserCsrfTokenCache();
    try {
      return await apiFetch<AuthResponse>(`/auth/login`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    } finally {
      // Successful login replaces the session cookie; discard any CSRF token
      // that was derived from the session present before authentication.
      clearBrowserCsrfTokenCache();
    }
  },

  verifyEmail: async (token: string) => {
    return apiFetch<{ status: string }>("/auth/verify-email", {
      method: "POST",
      body: JSON.stringify({ token }),
    });
  },

  forgotPassword: async (
    payload: ForgotPasswordPayload
  ) => {
    return apiFetch<{
      message: string;
    }>(
      `/auth/forgot-password`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  mfaSetup: async (challengeToken: string) => {
    return apiFetch<{ status: string; qr_data_url: string; manual_key_available: boolean; totp_digits: number; totp_period_seconds: number }>(
      "/auth/mfa/setup",
      { method: "POST", body: JSON.stringify({ challenge_token: challengeToken }) }
    );
  },

  mfaSetupRotate: async (challengeToken: string) => {
    return apiFetch<{ status: string; qr_data_url: string; manual_key_available: boolean; totp_digits: number; totp_period_seconds: number }>(
      "/auth/mfa/setup/rotate",
      { method: "POST", body: JSON.stringify({ challenge_token: challengeToken }) }
    );
  },

  mfaManualKey: async (challengeToken: string) => {
    return apiFetch<{ manual_key: string; warning: string }>(
      "/auth/mfa/setup/manual-key",
      { method: "POST", body: JSON.stringify({ challenge_token: challengeToken }) }
    );
  },

  mfaPasskeyOptions: async (challengeToken: string) => {
    return apiFetch<{ challenge_token: string; public_key: Record<string, any> }>(
      "/auth/mfa/passkey/options",
      { method: "POST", body: JSON.stringify({ challenge_token: challengeToken }) }
    );
  },

  mfaPasskeyVerify: async (challengeToken: string, parentChallengeToken: string, credential: Record<string, any>) => {
    try {
      return await apiFetch<AuthResponse>("/auth/mfa/passkey/verify", {
        method: "POST",
        body: JSON.stringify({ challenge_token: challengeToken, parent_challenge_token: parentChallengeToken, credential }),
      });
    } finally {
      // Passkey MFA completion issues a new browser session.
      clearBrowserCsrfTokenCache();
    }
  },

  passkeyRegistrationOptions: async (display_name: string) => {
    return apiFetch<{ challenge_token: string; public_key: Record<string, any> }>(
      "/auth/passkeys/registration/options",
      { method: "POST", body: JSON.stringify({ display_name }) }
    );
  },

  passkeyRegistrationVerify: async (challenge_token: string, credential: Record<string, any>, display_name: string) => {
    return apiFetch<{ status: string; passkey: { id: number; display_name: string } }>(
      "/auth/passkeys/registration/verify",
      { method: "POST", body: JSON.stringify({ challenge_token, credential, display_name }) }
    );
  },

  passkeyList: async () => {
    return apiFetch<{ passkeys: Array<{ id: number; display_name: string; device_type?: string | null; backed_up: boolean; transports: string[]; created_at?: string | null; last_used_at?: string | null }> }>("/auth/passkeys");
  },

  passkeyRevoke: async (id: number) => {
    return apiFetch<{ status: string }>(`/auth/passkeys/${id}`, { method: "DELETE" });
  },

  mfaVerify: async (challengeToken: string, code: string) => {
    try {
      return await apiFetch<AuthResponse>("/auth/mfa/verify", {
        method: "POST",
        body: JSON.stringify({ challenge_token: challengeToken, code }),
      });
    } finally {
      // TOTP/recovery-code MFA completion issues a new browser session.
      clearBrowserCsrfTokenCache();
    }
  },

  resetPassword: async (
    payload: ResetPasswordPayload
  ) => {
    return apiFetch<{
      status: string;
    }>(
      `/auth/reset-password`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  async resendVerification(
    payload: ResendVerificationPayload
  ) {
    return apiFetch<{
      message: string;
    }>(
      "/auth/resend-verification",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  logout: async () => {
    const result = await apiFetch<{ status: string }>("/auth/logout", { method: "POST" });
    if (result?.status !== "logged_out") {
      throw new Error("The server did not confirm session revocation.");
    }
    // Do not discard retry context when the server rejects or the request fails.
    clearStoredActiveWorkspaceId();
    clearBrowserCsrfTokenCache();
    return result;
  },

  getInstitutionalDashboard: async (
    workspaceId: number
  ): Promise<InstitutionalDashboardResponse> => {

    return apiFetch<
      InstitutionalDashboardResponse
    >(
      withDevUser(
        `/workspaces/${workspaceId}/dashboard`
      ),
      {
        cache: "no-store",
      }
    );
  },

    /* ===========================================================
     INSTITUTIONAL ACCOUNT TOPOLOGY
     =========================================================== */

  getInstitutionalAccounts: async (
    workspaceId: number
  ): Promise<InstitutionalAccountsResponse> => {
    return apiFetch<InstitutionalAccountsResponse>(
      `/workspaces/${workspaceId}/institutional-accounts`,
      {
        method: "GET",
        cache: "no-store",
      }
    );
  },

  reconcileInstitutionalAccounts: async (
    workspaceId: number
  ): Promise<InstitutionalAccountReconciliationResponse> => {
    return apiFetch<InstitutionalAccountReconciliationResponse>(
      `/workspaces/${workspaceId}/institutional-accounts/reconcile`,
      {
        method: "POST",
        cache: "no-store",
      }
    );
  },


    /* ===========================================================
     V2 EVIDENCE REGISTRY
     =========================================================== */

  getV2EvidenceRegistry: async (
    workspaceId: number
  ): Promise<V2EvidenceRegistryResponse> => {
    return apiFetch<V2EvidenceRegistryResponse>(
      `/workspaces/${workspaceId}/evidence-registry/v2`,
      {
        cache: "no-store",
      }
    );
  },

  getV2EvidenceRegistryPage: async (
    workspaceId: number,
    page = 1,
    pageSize = 50,
    evidenceType?: string,
    evidenceTypes?: string[],
    filters?: { providerName?: string; lifecycle?: string; evidenceClass?: string },
  ): Promise<V2EvidenceRegistryPage> => {
    const params = new URLSearchParams();

    const boundedPageSize = Math.min(
      Math.max(pageSize, 1),
      50,
    );

    params.set("page", String(page));
    params.set("page_size", String(boundedPageSize));

    if (evidenceType) {
      params.set(
        "evidence_type",
        evidenceType,
      );
    }

    if (evidenceTypes?.length) {
      params.set(
        "evidence_types",
        evidenceTypes.join(","),
      );
    }
    if (filters?.providerName) params.set("provider_name", filters.providerName);
    if (filters?.lifecycle) params.set("lifecycle", filters.lifecycle);
    if (filters?.evidenceClass) params.set("evidence_class", filters.evidenceClass);

    return apiFetch<V2EvidenceRegistryPage>(
      `/workspaces/${workspaceId}/evidence-registry/v2?${params.toString()}`,
      {
        cache: "no-store",
      },
    );
  },

  getV2EvidencePackagesPage: async (
    workspaceId: number,
    page = 1,
    pageSize = 25,
  ): Promise<V2EvidencePackagePage> => {
    const params = new URLSearchParams();

    params.set(
      "page",
      String(page),
    );

    params.set(
      "page_size",
      String(pageSize),
    );

    return apiFetch<V2EvidencePackagePage>(
      `/workspaces/${workspaceId}/evidence-registry/v2/packages?${params.toString()}`,
      {
        cache: "no-store",
      },
    );
  },

  getV2EvidenceRegistrySummary: async (
    workspaceId: number
  ): Promise<V2EvidenceRegistrySummary> => {
    return apiFetch<V2EvidenceRegistrySummary>(
      `/workspaces/${workspaceId}/evidence-registry/v2/summary`,
      {
        cache: "no-store",
      }
    );
  },

  searchV2EvidenceRegistry: async (
    workspaceId: number,
    query: string,
    page = 1,
    pageSize = 50,
    filters?: {
      evidenceType?: string;
      providerName?: string;
      lifecycle?: string;
      evidenceClass?: string;
    },
  ): Promise<V2EvidenceRegistrySearchResponse> => {
    const params = new URLSearchParams();
    params.set("query", query);
    params.set("page", String(page));
    params.set("page_size", String(Math.min(Math.max(pageSize, 1), 50)));
    if (filters?.evidenceType) params.set("evidence_type", filters.evidenceType);
    if (filters?.providerName) params.set("provider_name", filters.providerName);
    if (filters?.lifecycle) params.set("lifecycle", filters.lifecycle);
    if (filters?.evidenceClass) params.set("evidence_class", filters.evidenceClass);
    return apiFetch<V2EvidenceRegistrySearchResponse>(
      `/workspaces/${workspaceId}/evidence-registry/v2/search?${params.toString()}`,
      { cache: "no-store" },
    );
  },

  getV2EvidenceRecord: async (
    workspaceId: number,
    canonicalEvidenceId: string
  ): Promise<V2EvidenceRegistryDetail> => {
    return apiFetch<V2EvidenceRegistryDetail>(
      `/workspaces/${workspaceId}/evidence-registry/v2/${encodeURIComponent(
        canonicalEvidenceId
      )}`,
      {
        cache: "no-store",
      }
    );
  },

  getUcsV2Claims: async (
    workspaceId: number
  ): Promise<UCSClaimInventoryResponse> => {
    return apiFetch<UCSClaimInventoryResponse>(
      `/workspaces/${workspaceId}/claims/ucs`,
      {
        method: "GET",
        cache: "no-store",
      }
    );
  },

  getUcsV2ClaimLibrary: async (
    workspaceId: number,
    filters: UCSClaimLibraryFilters = {},
  ): Promise<UCSClaimLibraryResponse> => {
    const params = new URLSearchParams();

    if (filters.search?.trim()) {
      params.set("q", filters.search.trim());
    }

    if (filters.lifecycle && filters.lifecycle !== "ALL") {
      params.set("lifecycle", filters.lifecycle);
    }

    if (filters.claimType && filters.claimType !== "ALL") {
      params.set("claim_type", filters.claimType);
    }

    if (filters.visibility && filters.visibility !== "ALL") {
      params.set("visibility", filters.visibility);
    }

    if (
      filters.pillar !== undefined &&
      filters.pillar !== "ALL"
    ) {
      params.set(
        "pillar_number",
        String(filters.pillar),
      );
    }

    if (
      filters.materialization &&
      filters.materialization !== "ALL"
    ) {
      params.set(
        "materialization",
        filters.materialization,
      );
    }

    params.set(
      "sort",
      filters.sort ?? "NEWEST",
    );

    params.set(
      "page_size",
      String(filters.pageSize ?? 50),
    );

    if (filters.cursor) {
      params.set(
        "cursor",
        filters.cursor,
      );
    }

    const query = params.toString();

    return apiFetch<UCSClaimLibraryResponse>(
      `/workspaces/${workspaceId}/claims/ucs/library${
        query ? `?${query}` : ""
      }`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },


  getUcsV2Claim: async (
    workspaceId: number,
    claimId: number,
    claimType?: UCSClaimType,
    versionNumber?: number,
    includeState?: boolean,
    compactSnapshot = false,
  ): Promise<UCSClaimResponse> => {
    const params = new URLSearchParams();

    if (claimType) {
      params.set("claim_type", claimType);
    }

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber),
      );
    }

    if (includeState !== undefined) {
      params.set("include_state", String(includeState));
    }
    if (compactSnapshot && includeState !== false) {
      params.set("compact_snapshot", "true");
    }

    const query = params.toString();

    return apiFetch<UCSClaimResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs${
        query ? `?${query}` : ""
      }`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },

  getUcsV2ClaimGovernanceHistory: async (
    workspaceId: number,
    claimId: number,
    versionNumber: number,
  ): Promise<UCSGovernanceHistoryState> => {
    const params = new URLSearchParams({
      version_number: String(versionNumber),
    });
    return apiFetch<UCSGovernanceHistoryState>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/governance/history?${params.toString()}`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },

  /* =========================================================
    TRUST INTELLIGENCE DOMAIN
    ========================================================= */

  getTrustIntelligence: async (
    workspaceId: number,
    params: {
      claimId?: number;
      versionNumber?: number;
      profileProjection?: boolean;
    } = {},
  ): Promise<TrustIntelligenceDomainResponse> => {
    const query = new URLSearchParams();
    if (params.claimId !== undefined && Number.isSafeInteger(params.claimId) && params.claimId > 0) {
      query.set("claim_id", String(params.claimId));
    }
    if (params.versionNumber !== undefined && Number.isSafeInteger(params.versionNumber) && params.versionNumber > 0) {
      query.set("version_number", String(params.versionNumber));
    }
    if (params.profileProjection) {
      query.set("profile_projection", "true");
    }
    const suffix = query.toString();
    return apiFetch<TrustIntelligenceDomainResponse>(
      `/workspaces/${workspaceId}/trust-intelligence${suffix ? `?${suffix}` : ""}`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },
  getTrustIntelligenceWorkspaceProjection: async (
    workspaceId: number,
  ): Promise<Record<string, unknown>> => {
    return apiFetch<Record<string, unknown>>(
      `/workspaces/${workspaceId}/trust-intelligence/workspace-projection`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },
  getTrustIntelligenceWorkspaceMarketContext: async (
    workspaceId: number,
  ): Promise<Record<string, unknown>> => {
    return apiFetch<Record<string, unknown>>(
      `/workspaces/${workspaceId}/trust-intelligence/workspace-market-context`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },
  getTrustIntelligenceWorkspaceClaimPage: async (
    workspaceId: number,
    params: { limit?: number; cursorPillar?: string; cursorSeriesId?: number } = {},
  ): Promise<Record<string, unknown>> => {
    const query = new URLSearchParams();
    if (params.limit !== undefined) query.set("limit", String(params.limit));
    if (params.cursorPillar) query.set("cursor_pillar", params.cursorPillar);
    if (params.cursorSeriesId !== undefined) query.set("cursor_series_id", String(params.cursorSeriesId));
    const suffix = query.toString();
    return apiFetch<Record<string, unknown>>(
      `/workspaces/${workspaceId}/trust-intelligence/workspace-claims${suffix ? `?${suffix}` : ""}`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },
  getTrustIntelligenceSubdomain: async (
    workspaceId: number,
    subdomain: TrustIntelligenceSubdomainSlug,
    pagination?: { eventOffset?: number; requestOffset?: number; pageSize?: number },
  ): Promise<TrustIntelligenceSubdomainResponse> => {
    const params = new URLSearchParams();
    if (subdomain === "revalidation" && pagination) {
      const pageSize = Math.max(1, Math.min(500, pagination.pageSize ?? 100));
      params.set("event_limit", String(pageSize));
      params.set("event_offset", String(Math.max(0, pagination.eventOffset ?? 0)));
      params.set("request_limit", String(pageSize));
      params.set("request_offset", String(Math.max(0, pagination.requestOffset ?? 0)));
    }
    const query = params.toString();
    return apiFetch<TrustIntelligenceSubdomainResponse>(
      `/workspaces/${workspaceId}/trust-intelligence/subdomains/${encodeURIComponent(
        subdomain,
      )}${query ? `?${query}` : ""}`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },

  getTrustIntelligenceOverview: async (
    workspaceId: number,
  ): Promise<TrustIntelligenceDomainResponse> => {
    return api.getTrustIntelligence(workspaceId);
  },

  getTrustIntelligenceClaim: async (
    workspaceId: number,
    claimId: number,
    versionNumber?: number,
  ): Promise<UCSClaimResponse> => {
    const params = new URLSearchParams();

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber),
      );
    }

    const query = params.toString();

    return apiFetch<UCSClaimResponse>(
      `/workspaces/${workspaceId}/trust-intelligence/claims/${claimId}${
        query ? `?${query}` : ""
      }`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },

  getTrustIntelligenceAnalyticalHistory: async (
    workspaceId: number,
    subdomain: TrustIntelligenceSubdomainSlug,
    pillar: string,
    metric?: string,
    owner?: string,
    limit?: number,
  ): Promise<TrustIntelligenceAnalyticalHistoryResponse> => {
    const params = new URLSearchParams();
    params.set("pillar", pillar);
    if (metric) params.set("metric", metric);
    if (owner) params.set("owner", owner);
    if (limit !== undefined) params.set("limit", String(limit));
    const path = `/workspaces/${workspaceId}/trust-intelligence/subdomains/${encodeURIComponent(subdomain)}/analytics?${params.toString()}`;
    return apiFetch<TrustIntelligenceAnalyticalHistoryResponse>(withDevUser(path), {
      method: "GET",
      cache: "no-store",
    });
  },

  getTrustIntelligenceTemporalEvents: async (
    workspaceId: number,
    claimId?: number,
    versionNumber?: number,
    limit = 200,
    scope: "workspace" | "claim" = "claim",
  ): Promise<TrustIntelligenceTemporalEventsResponse> => {
    const params = new URLSearchParams();

    if (
      claimId !== undefined &&
      Number.isInteger(claimId) &&
      claimId > 0
    ) {
      params.set("claim_id", String(claimId));
    }

    if (
      versionNumber !== undefined &&
      Number.isInteger(versionNumber) &&
      versionNumber > 0
    ) {
      params.set("version_number", String(versionNumber));
    }

    params.set("scope", scope);
    params.set(
      "limit",
      String(Math.max(1, Math.min(500, Math.floor(limit)))),
    );

    const path =
      `/workspaces/${workspaceId}/trust-intelligence/subdomains/material-change/events?${params.toString()}`;

    return apiFetch<TrustIntelligenceTemporalEventsResponse>(
      withDevUser(path),
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },


  
  
  reconcileTrustIntelligenceAnalyticalChanges: async (
    workspaceId: number,
    options: {
      cursorClaimId?: number;
      cursorVersionNumber?: number;
      batchSize?: number;
    } = {},
  ): Promise<TrustIntelligenceAnalyticalReconciliationResponse> => {
    const params = new URLSearchParams();

    if (
      options.cursorClaimId !== undefined &&
      Number.isInteger(options.cursorClaimId)
    ) {
      params.set(
        "cursor_claim_id",
        String(options.cursorClaimId),
      );
    }

    if (
      options.cursorVersionNumber !== undefined &&
      Number.isInteger(options.cursorVersionNumber)
    ) {
      params.set(
        "cursor_version_number",
        String(options.cursorVersionNumber),
      );
    }

    const requestedBatchSize = Number.isFinite(options.batchSize)
      ? Math.floor(options.batchSize as number)
      : 25;

    const batchSize = Math.max(
      1,
      Math.min(100, requestedBatchSize),
    );

    params.set("batch_size", String(batchSize));

    const query = params.toString();
    const path =
      `/workspaces/${workspaceId}/trust-intelligence/subdomains/material-change/events/reconcile` +
      (query ? `?${query}` : "");

    return apiFetch<TrustIntelligenceAnalyticalReconciliationResponse>(
      withDevUser(path),
      {
        method: "POST",
        cache: "no-store",
      },
    );
  },


  getTrustIntelligenceSubdomainByClaim: async (
    workspaceId: number,
    claimId: number,
    subdomainId: string,
    versionNumber?: number,
  ): Promise<TrustIntelligenceSubdomainResponse> => {
    const params = new URLSearchParams();

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber),
      );
    }

    const query = params.toString();

    return apiFetch<TrustIntelligenceSubdomainResponse>(
      `/workspaces/${workspaceId}/trust-intelligence/claims/${claimId}/subdomains/${encodeURIComponent(
        subdomainId,
      )}${
        query ? `?${query}` : ""
      }`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },

  createUcsV2DraftClaim: async (
    workspaceId: number,
    payload: UCSCreateDraftClaimPayload
  ): Promise<UCSCreateDraftClaimResponse> => {
    return apiFetch<UCSCreateDraftClaimResponse>(
      `/workspaces/${workspaceId}/claims/ucs`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        cache: "no-store",
      }
    );
  },

  updateUcsV2DraftClaim: async (
    workspaceId: number,
    claimId: number,
    payload: UCSUpdateDraftClaimPayload
  ): Promise<UCSCreateDraftClaimResponse> => {
    return apiFetch<UCSCreateDraftClaimResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
        cache: "no-store",
      }
    );
  },

  materializeUcsV2Claim: async (
    workspaceId: number,
    claimId: number,
    claimType: UCSClaimType,
    versionNumber?: number,
    asynchronous = false,
    idempotencyKey?: string,
  ): Promise<UCSClaimMaterializationResponse> => {
    const durableIdempotencyKey = idempotencyKey?.trim() || globalThis.crypto.randomUUID();
    const params = new URLSearchParams({
      claim_type: claimType,
    });

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber)
      );
    }

    if (asynchronous) {
      params.set(
        "async_materialization",
        "true"
      );
    }

    return apiFetch<UCSClaimMaterializationResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/materialize?${params.toString()}`,
      {
        method: "POST",
        headers: { "Idempotency-Key": durableIdempotencyKey },
        cache: "no-store",
      }
    );
  },

  getLatestUcsV2MaterializationStatus: async (
    workspaceId: number,
    claimId: number,
    versionNumber: number,
  ): Promise<UCSClaimMaterializationResponse> => {
    const params = new URLSearchParams({
      version_number: String(versionNumber),
    });
    return apiFetch<UCSClaimMaterializationResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/materialize/latest-status?${params.toString()}`,
      {
        method: "GET",
        cache: "no-store",
      },
    );
  },

  getUcsV2MaterializationStatus: async (
    workspaceId: number,
    claimId: number,
    operationId: string,
    versionNumber?: number
  ): Promise<UCSClaimMaterializationResponse> => {
    const params = new URLSearchParams();

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber)
      );
    }

    const query = params.toString();

    return apiFetch<UCSClaimMaterializationResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/materialize/status/${encodeURIComponent(operationId)}${
        query ? `?${query}` : ""
      }`,
      {
        method: "GET",
        cache: "no-store",
      }
    );
  },

  startUcsV2Lifecycle: async (
    workspaceId: number,
    claimId: number,
    action: "verify" | "publish" | "lock",
    claimType?: UCSClaimType,
    versionNumber?: number,
    reason?: string,
    idempotencyKey?: string,
  ): Promise<UCSClaimLifecycleProgressResponse> => {
    const durableIdempotencyKey = idempotencyKey?.trim() || globalThis.crypto.randomUUID();
    const params = new URLSearchParams();
    if (claimType) params.set("claim_type", claimType);
    if (versionNumber !== undefined) params.set("version_number", String(versionNumber));
    if (reason) params.set("reason", reason);
    const query = params.toString();
    return apiFetch<UCSClaimLifecycleProgressResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/lifecycle/start/${action}${query ? `?${query}` : ""}`,
      { method: "POST", headers: { "Idempotency-Key": durableIdempotencyKey }, cache: "no-store" },
    );
  },

  getUcsV2LifecycleStatus: async (
    workspaceId: number,
    claimId: number,
    operationId: string,
    versionNumber?: number,
  ): Promise<UCSClaimLifecycleProgressResponse> => {
    const params = new URLSearchParams();
    if (versionNumber !== undefined) params.set("version_number", String(versionNumber));
    const query = params.toString();
    return apiFetch<UCSClaimLifecycleProgressResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/lifecycle/status/${encodeURIComponent(operationId)}${query ? `?${query}` : ""}`,
      { method: "GET", cache: "no-store" },
    );
  },

  verifyUcsV2Claim: async (
    workspaceId: number,
    claimId: number,
    claimType?: UCSClaimType,
    versionNumber?: number
  ): Promise<UCSClaimLifecycleResponse> => {
    const params = new URLSearchParams();

    if (claimType) {
      params.set("claim_type", claimType);
    }

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber)
      );
    }

    const query = params.toString();

    return apiFetch<UCSClaimLifecycleResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/verify${
        query ? `?${query}` : ""
      }`,
      {
        method: "POST",
        cache: "no-store",
      }
    );
  },

  publishUcsV2Claim: async (
    workspaceId: number,
    claimId: number,
    claimType?: UCSClaimType,
    versionNumber?: number
  ): Promise<UCSClaimLifecycleResponse> => {
    const params = new URLSearchParams();

    if (claimType) {
      params.set("claim_type", claimType);
    }

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber)
      );
    }

    const query = params.toString();

    return apiFetch<UCSClaimLifecycleResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/publish${
        query ? `?${query}` : ""
      }`,
      {
        method: "POST",
        cache: "no-store",
      }
    );
  },

  lockUcsV2Claim: async (
    workspaceId: number,
    claimId: number,
    claimType?: UCSClaimType,
    versionNumber?: number
  ): Promise<UCSClaimLifecycleResponse> => {
    const params = new URLSearchParams();

    if (claimType) {
      params.set("claim_type", claimType);
    }

    if (versionNumber !== undefined) {
      params.set(
        "version_number",
        String(versionNumber)
      );
    }

    const query = params.toString();

    return apiFetch<UCSClaimLifecycleResponse>(
      `/workspaces/${workspaceId}/claims/${claimId}/ucs/lock${
        query ? `?${query}` : ""
      }`,
      {
        method: "POST",
        cache: "no-store",
      }
    );
  },

  async getDashboardSummary(
    workspaceId: number
  ): Promise<DashboardSummary> {
    return apiFetch<DashboardSummary>(
      `/dashboard-summary/${workspaceId}`
    );
  },

  getWorkspaceSnapshot(
      workspaceId: number
  ): Promise<WorkspaceSnapshot> {

      return apiFetch<WorkspaceSnapshot>(
          `/workspaces/${workspaceId}/snapshot`
      );

  },

  getWorkspaceGovernanceSnapshot: async (
      workspaceId: number
  ): Promise<WorkspaceGovernanceSnapshot> => {

      return apiFetch<WorkspaceGovernanceSnapshot>(
          withDevUser(
              `/workspaces/${workspaceId}/governance`
          ),
          {
              cache: "no-store",
          }
      );

  },

  async getIntegrityDashboard(
    workspaceId: number
  ): Promise<
    IntegrityDashboardResponse
  > {
    return apiFetch(
      `/integrity/dashboard/${workspaceId}`
    );
  },

  async getIntegrityAlerts(
    workspaceId: number
  ): Promise<
    IntegrityAlertFeedItem[]
  > {
    return apiFetch(
      `/integrity-alert-feed/${workspaceId}`
    );
  },

  async getClaimTemplates(
    workspaceId: number
  ): Promise<ClaimTemplate[]> {
    return apiFetch(
      `/workspaces/${workspaceId}/claim-templates`
    );
  },

  async getClaimTemplate(
    templateId: number,
    workspaceId: number
  ): Promise<ClaimTemplate> {
    const normalizedWorkspaceId = Number(workspaceId);

    if (
      !Number.isInteger(templateId) ||
      templateId < 1 ||
      !Number.isInteger(normalizedWorkspaceId) ||
      normalizedWorkspaceId < 1
    ) {
      throw new Error(
        "Valid template_id and workspace_id are required to load a claim template."
      );
    }

    const params = new URLSearchParams({
      workspace_id: String(normalizedWorkspaceId),
    });

    return apiFetch<ClaimTemplate>(
      `/claim-templates/${templateId}?${params.toString()}`,
      {
        cache: "no-store",
      }
    );
  },

  async createClaimTemplate(
    payload: ClaimTemplateCreatePayload
  ): Promise<ClaimTemplate> {
    const workspaceId = Number(payload.workspace_id);

    if (!Number.isInteger(workspaceId) || workspaceId < 1) {
      throw new Error(
        "A valid workspace_id is required to create a claim template."
      );
    }

    const params = new URLSearchParams({
      workspace_id: String(workspaceId),
    });

    return apiFetch<ClaimTemplate>(
      `/claim-templates?${params.toString()}`,
      {
        method: "POST",
        cache: "no-store",
        body: JSON.stringify(payload),
      }
    );
  },


  async updateClaimTemplate(
    templateId: number,
    payload: ClaimTemplateUpdatePayload,
    workspaceId: number
  ): Promise<ClaimTemplate> {
    const normalizedWorkspaceId = Number(workspaceId);

    if (
      !Number.isInteger(templateId) ||
      templateId < 1 ||
      !Number.isInteger(normalizedWorkspaceId) ||
      normalizedWorkspaceId < 1
    ) {
      throw new Error(
        "Valid template_id and workspace_id are required to update a claim template."
      );
    }

    const params = new URLSearchParams({
      workspace_id: String(normalizedWorkspaceId),
    });

    return apiFetch<ClaimTemplate>(
      `/claim-templates/${templateId}?${params.toString()}`,
      {
        method: "PUT",
        cache: "no-store",
        body: JSON.stringify(payload),
      }
    );
  },

  async deleteClaimTemplate(
    templateId: number,
    workspaceId: number
  ): Promise<void> {
    const normalizedWorkspaceId = Number(workspaceId);

    if (
      !Number.isInteger(templateId) ||
      templateId < 1 ||
      !Number.isInteger(normalizedWorkspaceId) ||
      normalizedWorkspaceId < 1
    ) {
      throw new Error(
        "Valid template_id and workspace_id are required to delete a claim template."
      );
    }

    const params = new URLSearchParams({
      workspace_id: String(normalizedWorkspaceId),
    });

    return apiFetch<void>(
      `/claim-templates/${templateId}?${params.toString()}`,
      {
        method: "DELETE",
        cache: "no-store",
      }
    );
  },

  async getClaimPresets(
    workspaceId: number
  ): Promise<any[]> {
    return apiFetch<any[]>(
      `/workspaces/${workspaceId}/claim-presets`
    );
  },

  getStrategyPerformance,

  getMe: async (): Promise<MeResponse> => {
    try {
      return await apiFetch<MeResponse>(withDevUser(`/auth/me`), {
        cache: "no-store",
      });
    } catch (error) {
      if (isApiError(error) && error.status === 401) {
        clearStoredActiveWorkspaceId();
        clearBrowserCsrfTokenCache();
      }
      throw error;
    }
  },

  getMyWorkspaces: async (): Promise<AuthWorkspace[]> => {
    return apiFetch<AuthWorkspace[]>(withDevUser(`/workspaces`), {
      cache: "no-store",
    });
  },

  getWorkspaceTradeMetrics: async (
    workspaceId: number
  ): Promise<WorkspaceUsageSummary> => {

    const row = await apiFetch<WorkspaceUsageSummary>(
      withDevUser(`/workspaces/${workspaceId}/usage`),
      {
        cache: "no-store",
      }
    );

    return ensureWorkspaceUsageSummary(row);
  },

  getDashboard: async (workspaceId: number): Promise<DashboardResponse> => {
    return await apiFetch<DashboardResponse>(
      withDevUser(`/workspaces/${workspaceId}/dashboard`),
      { cache: "no-store" }
    );
  },

  getWorkspaceSettings: async (workspaceId: number): Promise<WorkspaceSettings> => {
    const row = await apiFetch<WorkspaceSettings>(withDevUser(`/workspaces/${workspaceId}/settings`), {
      cache: "no-store",
    });

    return ensureWorkspaceSettings(row);
  },

  updateWorkspaceSettings: async (
    workspaceId: number,
    payload: WorkspaceSettingsUpdatePayload
  ): Promise<WorkspaceSettings> => {
    const row = await apiFetch<WorkspaceSettings>(withDevUser(`/workspaces/${workspaceId}/settings`), {
      method: "PATCH",
      body: JSON.stringify(payload),
    });

    return ensureWorkspaceSettings(row);
  },

  getWorkspaceUsage: async (
    workspaceId: number
  ): Promise<WorkspaceUsageSummary> => {
    const row = await apiFetch<WorkspaceUsageSummary>(
      withDevUser(`/workspaces/${workspaceId}/usage`),
      { cache: "no-store" }
    );

    return ensureWorkspaceUsageSummary(row);
  },

  getWorkspaceBillingFoundation: async (workspaceId: number): Promise<WorkspaceBillingFoundation> => {
    return apiFetch<WorkspaceBillingFoundation>(`/billing/workspaces/${workspaceId}/billing-foundation`, {
      cache: "no-store",
    });
  },

  createBillingCheckoutSession: async (
    workspaceId: number,
    payload: { plan_code: string; billing_cycle: string }
  ): Promise<BillingCheckoutResponse> => {
    const row = await apiFetch<BillingCheckoutResponse>(withDevUser(`/billing/workspaces/${workspaceId}/checkout`), {
      method: "POST",
      body: JSON.stringify(payload),
    });

    return {
      ...row,
      url: row?.checkout_url ?? row?.url ?? null,
      checkout_url: row?.checkout_url ?? row?.url ?? null,
      checkout_intent: row?.checkout_intent ?? undefined,
      manual_payment_details: ensureManualPaymentDetails(row?.manual_payment_details),
    };
  },

  createBillingPortalSession: async (workspaceId: number): Promise<BillingPortalResponse> => {
    const row = await apiFetch<BillingPortalResponse>(withDevUser(`/billing/workspaces/${workspaceId}/portal`), {
      method: "POST",
      body: JSON.stringify({}),
    });

    return {
      ...row,
      url: row?.portal_url ?? row?.url ?? null,
      portal_url: row?.portal_url ?? row?.url ?? null,
      manual_payment_details: ensureManualPaymentDetails(row?.manual_payment_details),
    };
  },

  getWorkspacePlanSimulation,

  setWorkspacePlanSimulation,

  clearWorkspacePlanSimulation,

  async previewImportFile(
    workspaceId: number,
    file: File,
    sourceType: ImportSourceType,
    sourceTimezone?: string
  ): Promise<ImportPreviewResponse> {

    const formData = new FormData();

    formData.append("file", file);
    formData.append("source_type", sourceType);
    if (sourceTimezone?.trim()) {
      formData.append("source_timezone", sourceTimezone.trim());
    }

    return apiFetch<ImportPreviewResponse>(
      withDevUser(
        `/workspaces/${workspaceId}/imports/preview`
      ),
      {
        method: "POST",
        body: formData,
      }
    );
  },

  async confirmImportPreview(
    workspaceId: number,
    previewSessionId: number
  ): Promise<ConfirmImportPreviewResponse> {

    return apiFetch<ConfirmImportPreviewResponse>(
      withDevUser(
        `/workspaces/${workspaceId}/imports/preview/${previewSessionId}/confirm`
      ),
      {
        method: "POST",
      }
    );
  },

  async getTrades(
    workspaceId: number,
    params?: {
      tag?: string;
      strategy?: string
      symbol?: string;
      side?: string;
      limit?: number;
      offset?: number;
    }
  ) {
    const query = new URLSearchParams();

    if (params?.tag) query.append("tag", params.tag);
    if (params?.strategy)
        query.set("strategy", params.strategy)
    if (params?.symbol) query.append("symbol", params.symbol);
    if (params?.side) query.append("side", params.side);
    if (params?.limit) query.append("limit", String(params.limit));
    if (params?.offset) query.append("offset", String(params.offset));

    const qs = query.toString();

    return apiFetch<Trade[]>(
      withDevUser(
        `/workspaces/${workspaceId}/trades${qs ? `?${qs}` : ""}`
      ),
      { cache: "no-store" }
    );
  },

  getImports: async (workspaceId: number): Promise<ImportBatch[]> => {
    return apiFetch<ImportBatch[]>(withDevUser(`/workspaces/${workspaceId}/imports`), {
      cache: "no-store",
    });
  },

  getWorkspaceMembers: async (workspaceId: number): Promise<WorkspaceMember[]> => {
    const result = await apiFetch<WorkspaceMember[] | { members?: WorkspaceMember[] }>(withDevUser(`/workspaces/${workspaceId}/members`), {
      cache: "no-store",
    });
    const rows = Array.isArray(result) ? result : result?.members;
    return Array.isArray(rows) ? rows.map(ensureWorkspaceMember) : [];
  },

  updateWorkspaceMemberRole: async (
    workspaceId: number,
    userId: number,
    payload: { role: WorkspaceMemberRole }
  ): Promise<WorkspaceMember> => {
    const row = await apiFetch<WorkspaceMember>(
      withDevUser(`/workspaces/${workspaceId}/members/${userId}`),
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    );
    return ensureWorkspaceMember(row);
  },

  removeWorkspaceMember: async (
    workspaceId: number,
    userId: number
  ): Promise<{ removed: boolean; workspace_id: number; user_id: number }> => {
    return apiFetch(withDevUser(`/workspaces/${workspaceId}/members/${userId}`), {
      method: "DELETE",
    });
  },

  getWorkspaceInvites: async (workspaceId: number): Promise<WorkspaceInvite[]> => {
    const rows = await apiFetch<WorkspaceInvite[]>(withDevUser(`/workspaces/${workspaceId}/invites`), {
      cache: "no-store",
    });
    return Array.isArray(rows) ? rows.map(ensureWorkspaceInvite) : [];
  },

  createWorkspaceInvite: async (
    workspaceId: number,
    payload: { email: string; role: WorkspaceMemberRole | "member" | "operator" | "auditor" }
  ): Promise<WorkspaceInvite> => {
    const row = await apiFetch<WorkspaceInvite>(withDevUser(`/workspaces/${workspaceId}/invites`), {
      method: "POST",
      body: JSON.stringify(payload),
    });
    return ensureWorkspaceInvite(row);
  },

  revokeWorkspaceInvite: async (workspaceId: number, inviteId: number): Promise<WorkspaceInvite> => {
    const row = await apiFetch<WorkspaceInvite>(
      withDevUser(`/workspaces/${workspaceId}/invites/${inviteId}/revoke`),
      {
        method: "POST",
      }
    );
    return ensureWorkspaceInvite(row);
  },

  // =========================================================
  // Administration V2 — Members and membership lifecycle
  // =========================================================

  getWorkspaceAuthorizationV2: async (workspaceId: number): Promise<AdministrationV2EffectiveAuthorization> => {
    return apiFetch<AdministrationV2EffectiveAuthorization>(
      withDevUser(`/workspaces/${workspaceId}/authorization/me`),
      { cache: "no-store" }
    );
  },

  listWorkspaceMembersV2: async (workspaceId: number): Promise<WorkspaceMemberV2[]> => {
    const result = await apiFetch<{ members?: WorkspaceMemberV2[] }>(
      withDevUser(`/workspaces/${workspaceId}/members`),
      { cache: "no-store" }
    );
    return Array.isArray(result?.members) ? result.members : [];
  },

  listWorkspaceInvitesV2: async (workspaceId: number): Promise<WorkspaceInviteV2[]> => {
    const rows = await apiFetch<WorkspaceInviteV2[]>(
      withDevUser(`/workspaces/${workspaceId}/invites`),
      { cache: "no-store" }
    );
    return Array.isArray(rows) ? rows : [];
  },

  createWorkspaceInviteV2: async (
    workspaceId: number,
    payload: WorkspaceMemberInviteV2Input
  ): Promise<WorkspaceInviteV2> => {
    return apiFetch<WorkspaceInviteV2>(
      withDevUser(`/workspaces/${workspaceId}/invites`),
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  updateWorkspaceMemberIdentityV2: async (
    workspaceId: number,
    userId: number,
    payload: { organizational_designation?: string | null; department?: string | null; membership_description?: string | null }
  ): Promise<WorkspaceMemberV2> => {
    return apiFetch<WorkspaceMemberV2>(
      withDevUser(`/workspaces/${workspaceId}/members/${userId}`),
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  updateWorkspaceMemberLifecycleV2: async (
    workspaceId: number,
    userId: number,
    payload: { membership_status: AdministrationV2MembershipStatus; reason?: string | null }
  ): Promise<WorkspaceMemberV2> => {
    return apiFetch<WorkspaceMemberV2>(
      withDevUser(`/workspaces/${workspaceId}/members/${userId}/lifecycle`),
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  },

  replaceWorkspaceMemberAccessV2: async (
    workspaceId: number,
    userId: number,
    payload: WorkspaceMemberAccessReplaceV2Input
  ): Promise<WorkspaceMemberAccessChangeResult> => {
    return apiFetch<WorkspaceMemberAccessChangeResult>(
      withDevUser(`/workspaces/${workspaceId}/members/${userId}/access`),
      { method: "PUT", body: JSON.stringify(payload) }
    );
  },

  requestWorkspaceMemberElevatedPermissionV2: async (
    workspaceId: number,
    userId: number,
    payload: {
      domain: AdministrationV2DomainKey;
      action: AdministrationV2ElevatedAction;
      scope_assignment_id: number;
      reason: string;
      expires_at?: string | null;
    },
  ) => {
    return apiFetch<{
      grant_id: number;
      workspace_id: number;
      member_user_id: number;
      requested_by_user_id: number;
      assignment_id: number;
      assignment_version: number;
      domain: AdministrationV2DomainKey;
      action: AdministrationV2ElevatedAction;
      scope_assignment_id: number;
      status: string;
      expires_at: string | null;
      assignment_preserved: boolean;
      existing_grants_mutated: boolean;
    }>(
      withDevUser(`/workspaces/${workspaceId}/members/${userId}/elevated-permissions`),
      { method: "POST", body: JSON.stringify(payload) }
    );
  },
  getWorkspaceMemberHistoryV2: async (workspaceId: number, userId: number) => {
    return apiFetch<any>(
      withDevUser(`/workspaces/${workspaceId}/members/${userId}/history`),
      { cache: "no-store" }
    );
  },


  // =========================================================
  // Administration V2 — Roles & Permissions
  // =========================================================

  getWorkspaceRolesPermissionArchitectureV2: async (workspaceId: number): Promise<AdministrationV2PermissionArchitecture> => {
    return apiFetch<AdministrationV2PermissionArchitecture>(
      withDevUser(`/workspaces/${workspaceId}/roles/permission-architecture`),
      { cache: "no-store" }
    );
  },

  listWorkspaceAccessProfilesV2: async (workspaceId: number): Promise<AdministrationV2AccessProfile[]> => {
    const result = await apiFetch<{ profiles?: AdministrationV2AccessProfile[] }>(
      withDevUser(`/workspaces/${workspaceId}/roles/profiles`),
      { cache: "no-store" }
    );
    return Array.isArray(result?.profiles) ? result.profiles : [];
  },

  createWorkspaceAccessProfileV2: async (workspaceId: number, payload: {
    profile_code: string; name: string; description?: string | null;
    domain_access: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel }>;
    change_reason: string;
  }): Promise<AdministrationV2AccessProfile> => {
    return apiFetch<AdministrationV2AccessProfile>(
      withDevUser(`/workspaces/${workspaceId}/roles/profiles`),
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  createWorkspaceAccessProfileVersionV2: async (workspaceId: number, profileId: number, payload: {
    domain_access: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel }>;
    change_reason: string;
  }): Promise<AdministrationV2AccessProfile> => {
    return apiFetch<AdministrationV2AccessProfile>(
      withDevUser(`/workspaces/${workspaceId}/roles/profiles/${profileId}/versions`),
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  publishWorkspaceAccessProfileVersionV2: async (workspaceId: number, profileId: number, versionId: number): Promise<AdministrationV2AccessProfile> => {
    return apiFetch<AdministrationV2AccessProfile>(
      withDevUser(`/workspaces/${workspaceId}/roles/profiles/${profileId}/versions/${versionId}/publish`),
      { method: "POST" }
    );
  },

  retireWorkspaceAccessProfileVersionV2: async (workspaceId: number, profileId: number, versionId: number, reason: string): Promise<AdministrationV2AccessProfile> => {
    return apiFetch<AdministrationV2AccessProfile>(
      withDevUser(`/workspaces/${workspaceId}/roles/profiles/${profileId}/versions/${versionId}/retire`),
      { method: "POST", body: JSON.stringify({ reason }) }
    );
  },

  archiveWorkspaceAccessProfileV2: async (workspaceId: number, profileId: number, reason: string): Promise<AdministrationV2AccessProfile> => {
    return apiFetch<AdministrationV2AccessProfile>(
      withDevUser(`/workspaces/${workspaceId}/roles/profiles/${profileId}/archive`),
      { method: "POST", body: JSON.stringify({ reason }) }
    );
  },

  listWorkspaceMemberAccessAssignmentsV2: async (workspaceId: number): Promise<AdministrationV2MemberAccessAssignment[]> => {
    const result = await apiFetch<{ assignments?: AdministrationV2MemberAccessAssignment[] }>(
      withDevUser(`/workspaces/${workspaceId}/roles/member-assignments`),
      { cache: "no-store" }
    );
    return Array.isArray(result?.assignments) ? result.assignments : [];
  },

  assignWorkspaceAccessProfileV2: async (workspaceId: number, userId: number, payload: {
    profile_version_id: number; reason: string;
    overrides?: Array<{ domain: AdministrationV2DomainKey; access_level: AdministrationV2AccessLevel }>;
    scopes?: AdministrationV2ScopeInput[];
  }): Promise<{ workspace_id: number; user_id: number; assignment_id: number; assignment_version: number; profile_version_id: number; assignment_source: string; assignment_status: string; elevated_permissions_inherited: false; note: string }> => {
    return apiFetch(
      withDevUser(`/workspaces/${workspaceId}/roles/members/${userId}/profile-assignments`),
      { method: "POST", body: JSON.stringify(payload) }
    );
  },

  approveWorkspaceElevatedPermissionV2: async (workspaceId: number, grantId: number, reason: string) => {
    return apiFetch<{ grant_id: number; status: string; decided_by_user_id: number; decided_at: string; decision_reason: string }>(
      withDevUser(`/workspaces/${workspaceId}/roles/elevated-permissions/${grantId}/approve`),
      { method: "POST", body: JSON.stringify({ reason }) }
    );
  },

  rejectWorkspaceElevatedPermissionV2: async (workspaceId: number, grantId: number, reason: string) => {
    return apiFetch<{ grant_id: number; status: string; decided_by_user_id: number; decided_at: string; decision_reason: string }>(
      withDevUser(`/workspaces/${workspaceId}/roles/elevated-permissions/${grantId}/reject`),
      { method: "POST", body: JSON.stringify({ reason }) }
    );
  },

  revokeWorkspaceElevatedPermissionV2: async (workspaceId: number, grantId: number, reason: string) => {
    return apiFetch<{ grant_id: number; status: string; decided_by_user_id: number; decided_at: string; decision_reason: string }>(
      withDevUser(`/workspaces/${workspaceId}/roles/elevated-permissions/${grantId}/revoke`),
      { method: "POST", body: JSON.stringify({ reason }) }
    );
  },

  // =========================================================
  // Administration V2 — IEAN
  // =========================================================

  listIEANParticipants: async (
    workspaceId: number,
    includeDisabled = false
  ): Promise<IEANParticipant[]> => {
    const query = includeDisabled
      ? "?include_disabled=true"
      : "";

    const row = await apiFetch<{
      participants?: IEANParticipant[];
    }>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/participants${query}`
      ),
      {
        cache: "no-store",
      }
    );

    return Array.isArray(row?.participants)
      ? row.participants
      : [];
  },

  createIEANParticipant: async (
    workspaceId: number,
    payload: IEANParticipantCreatePayload
  ): Promise<IEANParticipant> => {
    const row = await apiFetch<IEANParticipant>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/participants`
      ),
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );

    return row;
  },

  updateIEANParticipantStatus: async (
    workspaceId: number,
    participantId: string,
    payload: IEANParticipantStatusPayload
  ): Promise<IEANParticipant> => {
    const row = await apiFetch<IEANParticipant>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/participants/${encodeURIComponent(
          participantId
        )}/status`
      ),
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    );

    return row;
  },

  updateIEANParticipantAssurance: async (
    workspaceId: number,
    participantId: string,
    payload: IEANParticipantAssurancePayload
  ): Promise<IEANParticipant> => {
    const row = await apiFetch<IEANParticipant>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/participants/${encodeURIComponent(
          participantId
        )}/assurance`
      ),
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    );

    return row;
  },

  getIEANParticipant: async (
    workspaceId: number,
    participantId: string
  ): Promise<IEANParticipant> => {
    const participants = await api.listIEANParticipants(workspaceId);

    const participant = participants.find(
      (item) => item.participant_id === participantId
    );

    if (!participant) {
      throw new Error(
        `IEAN participant ${participantId} was not found in workspace ${workspaceId}.`
      );
    }

    return participant;
  },

  listIEANRequests: async (
    workspaceId: number,
    params?: {
      status?: IEANRequestStatus | string;
    }
  ): Promise<IEANEvidenceRequest[]> => {
    const query = new URLSearchParams();

    if (params?.status) {
      query.set("status", params.status);
    }

    const suffix = query.toString()
      ? `?${query.toString()}`
      : "";

    const row = await apiFetch<{
      requests?: IEANEvidenceRequest[];
    }>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/requests${suffix}`
      ),
      {
        cache: "no-store",
      }
    );

    return Array.isArray(row?.requests)
      ? row.requests
      : [];
  },

  createIEANRequest: async (
    workspaceId: number,
    payload: IEANRequestCreatePayload
  ): Promise<IEANEvidenceRequest> => {
    return apiFetch<IEANEvidenceRequest>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/requests`
      ),
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  getIEANRequest: async (
    workspaceId: number,
    requestId: string
  ): Promise<IEANRequestDetail> => {
    const row = await apiFetch<IEANRequestDetail>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/requests/${encodeURIComponent(
          requestId
        )}`
      ),
      {
        cache: "no-store",
      }
    );

    if (!row || !row.request) {
      throw new Error(
        "IEAN request detail response is missing the request envelope."
      );
    }

    return {
      request: row.request,
      submissions: Array.isArray(row.submissions)
        ? row.submissions
        : [],
    };
  },

  issueIEANInvitation: async (
    workspaceId: number,
    requestId: string,
    payload: IEANInvitationCreatePayload = {}
  ): Promise<IEANInvitation> => {
    const result = await apiFetch<IEANInvitation>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/requests/${encodeURIComponent(
          requestId
        )}/invite`
      ),
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          send_email: payload.send_email ?? true,
        }),
      }
    );

    /*
    * IEAN invitation URLs are token-scoped portal URLs.
    *
    * During local development the backend may still return the
    * production canonical origin. When the current frontend is running
    * on localhost, rewrite only the origin while preserving the exact
    * server-issued path/token.
    *
    * Production URLs remain unchanged.
    */
    if (result.invitation_url && typeof window !== "undefined") {
      try {
        const issuedUrl = new URL(result.invitation_url);
        const currentOrigin = window.location.origin.replace(/\/$/, "");

        const approvedOrigins = new Set([
          "http://localhost:3001",
          "http://127.0.0.1:3001",
          "https://tradingtruthlayer.com",
          "https://www.tradingtruthlayer.com",
        ]);

        if (
          approvedOrigins.has(currentOrigin) &&
          issuedUrl.pathname.startsWith("/external/iean/")
        ) {
          result.invitation_url =
            `${currentOrigin}${issuedUrl.pathname}` +
            `${issuedUrl.search}${issuedUrl.hash}`;
        }
      } catch {
        /*
        * Preserve the server-issued URL when it cannot be parsed.
        */
      }
    }

    return result;
  },

  revokeIEANRequest: async (
    workspaceId: number,
    requestId: string
  ): Promise<IEANRequestRevocationResponse> => {
    return apiFetch<IEANRequestRevocationResponse>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/requests/${encodeURIComponent(
          requestId
        )}/revoke`
      ),
      {
        method: "POST",
      }
    );
  },

  listIEANSubmissions: async (
    workspaceId: number,
    requestId?: string
  ): Promise<IEANSubmission[]> => {
    const query = requestId
      ? `?request_id=${encodeURIComponent(requestId)}`
      : "";

    const row = await apiFetch<{
      submissions?: IEANSubmission[];
    }>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/submissions${query}`
      ),
      {
        cache: "no-store",
      }
    );

    return Array.isArray(row?.submissions)
      ? row.submissions.map((submission) => ({
          ...submission,

          // Canonical field.
          content_hash:
            submission.content_hash ??
            submission.raw_payload_hash ??
            null,

          // Explicit IEAN assurance state.
          assurance_state:
            submission.assurance_state ??
            null,

          // Preserve compatibility with older payloads.
          raw_payload_hash:
            submission.raw_payload_hash ??
            submission.content_hash ??
            null,
        }))
      : [];
  },

  getIEANSubmission: async (
    workspaceId: number,
    submissionId: string,
  ): Promise<IEANSubmission> => {
    const normalizedSubmissionId = String(submissionId).trim();

    if (!normalizedSubmissionId) {
      throw new Error("IEAN submission ID is required.");
    }

    const submissions = await api.listIEANSubmissions(workspaceId);

    const submission = submissions.find(
      (item) => item.submission_id === normalizedSubmissionId,
    );

    if (!submission) {
      throw new Error(
        `IEAN submission ${normalizedSubmissionId} was not found in workspace ${workspaceId}.`,
      );
    }

    return submission;
  },

  reviewIEANSubmission: async (
    workspaceId: number,
    submissionId: string,
    payload: IEANSubmissionReviewPayload
  ): Promise<{
    submission_id: string;
    review_recorded: boolean;
    decision: string;
  }> => {
    return apiFetch<{
      submission_id: string;
      review_recorded: boolean;
      decision: string;
    }>(
      withDevUser(
        `/workspaces/${workspaceId}/iean/submissions/${encodeURIComponent(
          submissionId
        )}/review`
      ),
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  // =========================================================
  // External IEAN participant portal
  // =========================================================

  getExternalIEANInvitation: async (
    token: string
  ): Promise<IEANExternalInvitationContext> => {
    const normalizedToken = String(token).trim();
    if (!normalizedToken) {
      throw new Error("IEAN invitation token is required.");
    }

    const row = await apiFetch<
      IEANExternalInvitationContext & {
        scope?: Record<string, unknown>;
        request_status?: IEANRequestStatus | string;
      }
    >("/external/iean/invitation/context", {
      method: "POST",
      cache: "no-store",
      body: JSON.stringify({ invitation_token: normalizedToken }),
    });

    return {
      ...row,
      scope_metadata: row.scope_metadata ?? row.scope ?? {},
      request_status: row.request_status ?? undefined,
    };
  },

  acceptExternalIEANInvitation: async (
    token: string
  ): Promise<IEANExternalAcceptResponse> => {
    const normalizedToken = String(token).trim();
    if (!normalizedToken) {
      throw new Error("IEAN invitation token is required.");
    }

    return apiFetch<IEANExternalAcceptResponse>(
      "/external/iean/invitation/accept",
      {
        method: "POST",
        body: JSON.stringify({ invitation_token: normalizedToken }),
      }
    );
  },

  getExternalIEANSessionContext: async (): Promise<IEANExternalSessionContext> => {
    return apiFetch<IEANExternalSessionContext>(
      "/external/iean/session/context",
      { method: "POST", cache: "no-store" }
    );
  },

  startExternalIEANSubmission: async (
    requestId: string
  ): Promise<IEANExternalSubmissionStartResponse> => {
    if (!requestId.trim()) {
      throw new Error("IEAN request ID is required.");
    }

    return apiFetch<IEANExternalSubmissionStartResponse>(
      `/external/iean/sessions/${encodeURIComponent(requestId)}/submissions`,
      { method: "POST" }
    );
  },

  finalizeExternalIEANSubmission: async (
    requestId: string,
    submissionId: string,
    payload: Record<string, unknown>
  ): Promise<IEANExternalSubmissionFinalizeResponse> => {
    if (!requestId.trim()) {
      throw new Error("IEAN request ID is required.");
    }
    if (!submissionId.trim()) {
      throw new Error("IEAN submission ID is required.");
    }

    return apiFetch<IEANExternalSubmissionFinalizeResponse>(
      `/external/iean/sessions/${encodeURIComponent(requestId)}/submissions/${encodeURIComponent(submissionId)}/finalize`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  acceptWorkspaceInvite: async (token: string): Promise<{
    message: string;
    invite: WorkspaceInvite;
    user: AuthUser;
    membership: {
      workspace_id: number;
      user_id: number;
      role: string;
      membership_id?: number;
      membership_status?: string;
      membership_version?: number;
      access_assignment_id?: number;
      access_assignment_version?: number;
    };
    access?: AdministrationV2MemberAccess;
    v2_access_activation?: "active" | string;
  }> => {
    return apiFetch("/invites/accept", {
      method: "POST",
      body: JSON.stringify({ token: String(token).trim() }),
    });
  },

  getLatestClaimSchema: async (): Promise<ClaimSchema> => {
    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas/latest`), {
      cache: "no-store",
    });
  },

  getWorkspaceClaims: async (workspaceId: number): Promise<PublicClaimDirectoryItem[]> => {
    const rows = await apiFetch<PublicClaimDirectoryItem[]>(
      withDevUser(`/workspaces/${workspaceId}/claim-schemas`),
      {
        cache: "no-store",
      }
    );

    return Array.isArray(rows) ? rows.map(ensurePublicClaim) : [];
  },

  getClaimSchema: async (claimSchemaId: number): Promise<ClaimSchema> => {
    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas/${claimSchemaId}`), {
      cache: "no-store",
    });
  },

  updateClaimSchema: async (
    claimSchemaId: number,
    payload: ClaimSchemaUpdatePayload
  ): Promise<ClaimSchema> => {
    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas/${claimSchemaId}`), {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

    createTrade: async (workspaceId: number, payload: any): Promise<Trade> => {
      return apiFetch<Trade>(
        withDevUser(`/workspaces/${workspaceId}/trades`),
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );
    },

  updateTrade: async (
    workspaceId: number,
    tradeId: number,
    payload: any
  ): Promise<Trade> => {
    return apiFetch<Trade>(
      withDevUser(`/workspaces/${workspaceId}/trades/${tradeId}`),
      {
        method: "PATCH",   // ✅ CORRECT
        body: JSON.stringify(payload),
      }
    );
  },

  deleteTrade: async (
    workspaceId: number,
    tradeId: number
  ): Promise<{ status: string; trade_id: number }> => {
    return apiFetch<{ status: string; trade_id: number }>(
      withDevUser(`/workspaces/${workspaceId}/trades/${tradeId}`), // ✅ FIXED
      {
        method: "DELETE",
      }
    );
  },

  importTradesCsv: async (
    workspaceId: number,
    file: File,
    sourceTimezone?: string
  ): Promise<ImportCsvResult> => {
    const formData = new FormData();
    formData.append("file", file);
    if (sourceTimezone?.trim()) {
      formData.append("source_timezone", sourceTimezone.trim());
    }

    const res = await browserFetch(
      `/api${withDevUser(`/workspaces/${workspaceId}/trades/import-csv`)}`,
      { method: "POST", body: formData, cache: "no-store" }
    );

  if (!res.ok) {
    const rawText = await res.text();
    const payload = parseApiErrorPayload(rawText);
    const message =
      payload?.message ||
      payload?.detail ||
      rawText ||
      `API request failed with status ${res.status}`;

    if (res.status === 401) {
      clearStoredActiveWorkspaceId();
      clearBrowserCsrfTokenCache();
    }

    throw new ApiError(message, res.status, payload, rawText);
  }

    return res.json() as Promise<ImportCsvResult>;
  },

  // =========================================
  // PHASE 16 — BROKER IMPORT LAYER
  // =========================================

  uploadImportFile: async (
    workspaceId: number,
    file: File,
    sourceType?: ImportSourceType
  ): Promise<any> => {
    const formData = new FormData();
    formData.append("file", file);
    formData.append(
      "source_type",
      sourceType ?? "auto"
    );
    formData.append("mode", "manual");

    const res = await browserFetch(
      `/api${withDevUser(`/workspaces/${workspaceId}/imports/upload`)}`,
      { method: "POST", body: formData, cache: "no-store" }
    );

    if (!res.ok) {
      const rawText = await res.text();
      const payload = parseApiErrorPayload(rawText);

      throw new ApiError(
        payload?.message || "Import upload failed",
        res.status,
        payload,
        rawText
      );
    }

    return res.json();
  },

  // -----------------------------
  // AUTO IMPORT CONFIG
  // -----------------------------
  configureAutoImport: async (
    workspaceId: number,
    payload: {
      source_type: ImportSourceType;
      enabled: boolean;
      cadence: "hourly" | "daily";
    }
  ) => {
    return apiFetch(
      withDevUser(`/workspaces/${workspaceId}/imports/auto`),
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  // -----------------------------
  // REAL-TIME STREAM (IBKR FUTURE)
  // -----------------------------
  sendStreamEvent: async (
    workspaceId: number,
    payload: {
      source_type: ImportSourceType;
      trade: Record<string, any>;
    }
  ) => {
    return apiFetch(
      withDevUser(`/workspaces/${workspaceId}/imports/stream-event`),
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  createClaimSchema: async (payload: ClaimSchemaCreatePayload): Promise<ClaimSchema> => {
    const usage = await apiFetch<WorkspaceUsageSummary>(
      withDevUser(`/workspaces/${payload.workspace_id}/usage`),
      { cache: "no-store" }
    );

    const usedClaims = Number(usage?.usage?.claims ?? 0);

    const limitClaims = Number(usage?.limits?.claims ?? 0);

    if (usedClaims >= limitClaims && limitClaims > 0) {
      throw new Error("Claim limit reached. Upgrade required.");
    }

    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas`), {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  cloneClaimSchema: async (claimSchemaId: number): Promise<ClaimSchema> => {
    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas/${claimSchemaId}/clone`), {
      method: "POST",
    });
  },

  getClaimVersions: async (claimSchemaId: number): Promise<ClaimVersion[]> => {
    return apiFetch<ClaimVersion[]>(withDevUser(`/claim-schemas/${claimSchemaId}/versions`), {
      cache: "no-store",
    });
  },

  verifyClaimSchema: async (claimSchemaId: number): Promise<ClaimSchema> => {
    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas/${claimSchemaId}/verify`), {
      method: "POST",
    });
  },

  publishClaimSchema: async (claimSchemaId: number): Promise<ClaimSchema> => {
    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas/${claimSchemaId}/publish`), {
      method: "POST",
    });
  },

  lockClaimSchema: async (claimSchemaId: number): Promise<ClaimSchema> => {
    return apiFetch<ClaimSchema>(withDevUser(`/claim-schemas/${claimSchemaId}/lock`), {
      method: "POST",
    });
  },

    getClaimPreview: async (claimSchemaId: number): Promise<ClaimSchemaPreview> => {
    const row = await apiFetch<ClaimSchemaPreview>(
      withDevUser(`/claim-schemas/${claimSchemaId}/preview`),
      {
        cache: "no-store",
      }
    );

    return {
      ...ensureLeaderboard(row),
      issuer: ensureClaimIssuer(row.issuer),
      lineage: ensureClaimLineage(row.lineage),
    };
  },

  getClaimEquityCurve: async (claimSchemaId: number): Promise<ClaimEquityCurve> => {
    const row = await apiFetch<ClaimEquityCurve>(
      withDevUser(`/claim-schemas/${claimSchemaId}/equity-curve`),
      {
        cache: "no-store",
      }
    );

    return {
      ...row,
      curve: Array.isArray(row.curve) ? row.curve : [],
    };
  },

  getClaimTrades: async (claimSchemaId: number): Promise<ClaimTradeEvidence> => {
    const row = await apiFetch<ClaimTradeEvidence>(withDevUser(`/claim-schemas/${claimSchemaId}/trades`), {
      cache: "no-store",
    });

    return ensureClaimTradeEvidence(row);
  },

  getEvidencePack: async (claimSchemaId: number): Promise<EvidencePack> => {
    return apiFetch<EvidencePack>(withDevUser(`/claim-schemas/${claimSchemaId}/evidence-pack`), {
      cache: "no-store",
    });
  },

  getEvidenceBundle: async (claimSchemaId: number): Promise<EvidenceBundle> => {
    return apiFetch<EvidenceBundle>(withDevUser(`/claim-schemas/${claimSchemaId}/evidence-bundle`), {
      cache: "no-store",
    });
  },

  // =========================================
  // DOWNLOADS (FIXED AUTH)
  // =========================================

  downloadEvidenceBundle: async (claimSchemaId: number): Promise<void> => {
    return apiDownload(
      `/claim-schemas/${claimSchemaId}/evidence-bundle/download`,
      `evidence_bundle_${claimSchemaId}.zip`
    );
  },

  downloadClaimReport: async (claimSchemaId: number): Promise<void> => {
    return apiDownload(
      `/claim-schemas/${claimSchemaId}/report/download`,
      `claim_report_${claimSchemaId}.pdf`
    );
  },

  getPublicProfile: async (
    workspaceId: number
  ): Promise<PublicProfileResponse> => {

    const row = await apiFetch<any>(
      `/profiles/${workspaceId}`,
      {
        cache: "no-store",
      }
    );

    return ensurePublicProfileResponse({
      profile: {
        profile_id: `workspace:${workspaceId}`,

        workspace_id: Number(
          row?.profile?.workspace_id ??
          row?.workspace_id ??
          workspaceId
        ),

        name:
          row?.profile?.name ??
          row?.name ??
          `Workspace #${workspaceId}`,

        type:
          row?.profile?.type ??
          "workspace",

        network:
          row?.profile?.network ??
          "internal",

        claims_count: Number(
          row?.profile?.claims_count ??
          row?.stats?.claim_count ??
          0
        ),

        locked_claims_count: Number(
          row?.profile?.locked_claims_count ??
          row?.stats?.claim_count ??
          0
        ),

        contested_claims_count: Number(
          row?.profile?.contested_claims_count ??
          0
        ),

        average_trust_score: Number(
          row?.profile?.average_trust_score ??
          row?.stats?.avg_trust ??
          0
        ),

        average_network_score: Number(
          row?.profile?.average_network_score ??
          0
        ),

        total_net_pnl: Number(
          row?.profile?.total_net_pnl ??
          row?.stats?.total_pnl ??
          0
        ),

        trust_profile_band:
          row?.profile?.trust_profile_band ??
          "developing",
      },

      claims: Array.isArray(row?.claims)
        ? row.claims
        : [],

      claims_count: Number(
        row?.claims_count ??
        row?.stats?.claim_count ??
        0
      ),
    });
  },

  getPublicClaim: async (claimSchemaId: number): Promise<PublicClaim> => {
    const row = await apiFetch<PublicClaim>(`/public/claim-schemas/${claimSchemaId}`, {
      cache: "no-store",
    });

    return ensurePublicClaim(row);
  },

  getPublicClaims: async (): Promise<PublicClaimDirectoryItem[]> => {
    const rows = await apiFetch<PublicClaimDirectoryItem[]>(`/public/claims`, {
      cache: "no-store",
    });

    return Array.isArray(rows) ? rows.map(ensurePublicClaim) : [];
  },

  getPublicClaimByHash: async (claimHash: string): Promise<PublicVerifyResult> => {
    const row = await apiFetch<PublicVerifyResult>(`/public/verify/${claimHash}`, {
      cache: "no-store",
    });

    return {
      ...row,
      leaderboard: Array.isArray(row.leaderboard) ? row.leaderboard : [],
      scope: row.scope ?? {
        period_start: "—",
        period_end: "—",
        included_members: [],
        included_symbols: [],
        methodology_notes: "",
        visibility: "—",
      },
      lifecycle: row.lifecycle ?? {
        status: row.verification_status || "unknown",
        verified_at: null,
        published_at: null,
        locked_at: null,
      },
      issuer: ensureClaimIssuer(row.issuer),
      lineage: ensureClaimLineage(row.lineage),
      trade_set_hash: row.trade_set_hash ?? "—",
      trades: Array.isArray(row.trades)
        ? row.trades.map((item) => ensureClaimTradeScopeRow(item, "included"))
        : [],
      included_trade_count: Number(row.included_trade_count ?? 0),
      excluded_trade_count: Number(row.excluded_trade_count ?? 0),
      included_trades: Array.isArray(row.included_trades)
        ? row.included_trades.map((item) => ensureClaimTradeScopeRow(item, "included"))
        : [],
      excluded_trades: Array.isArray(row.excluded_trades)
        ? row.excluded_trades.map((item) => ensureClaimTradeScopeRow(item, "excluded"))
        : [],
      summary: row.summary
        ? {
            workspace_trade_count: Number(row.summary.workspace_trade_count ?? 0),
            included_trade_count: Number(row.summary.included_trade_count ?? 0),
            excluded_trade_count: Number(row.summary.excluded_trade_count ?? 0),
            excluded_breakdown: row.summary.excluded_breakdown ?? {},
          }
        : undefined,
      equity_curve: row.equity_curve
        ? {
            point_count: Number(row.equity_curve.point_count ?? 0),
            starting_equity: Number(row.equity_curve.starting_equity ?? 0),
            ending_equity: Number(row.equity_curve.ending_equity ?? 0),
            curve: Array.isArray(row.equity_curve.curve) ? row.equity_curve.curve : [],
          }
        : undefined,
    };
  },

    getExternalVerificationRecord: async (
    claimHash: string
  ): Promise<ExternalVerificationLookupResult> => {
    const row = await apiFetch<ExternalVerificationLookupResult | PublicVerifyResult>(
      `/public/verify/${claimHash}`,
      {
        cache: "no-store",
      }
    );

    return ensureExternalVerificationLookupResult(row);
  },

  getWorkspacePlatformReadiness: async (
    workspaceId: number
  ): Promise<PlatformReadiness> => {
    const row = await apiFetch<PlatformReadiness>(
      withDevUser(`/workspaces/${workspaceId}/platform-readiness`),
      {
        cache: "no-store",
      }
    );

    return (
      ensurePlatformReadiness(row) ?? {
        workspace_id: workspaceId,
        capabilities: {
          public_verification_enabled: false,
          public_distribution_enabled: false,
          external_verification_enabled: false,
          api_access_enabled: false,
          broker_import_enabled: false,
          webhook_ingestion_enabled: false,
        },
        integration_sources: [],
        verification_exposure_level: "internal_only",
        recommended_next_step: null,
      }
    );
  },

  getVerifyClaimByHash: async (
      claimHash: string,
  ): Promise<VerificationCertificate> => {

      const row = await apiFetch<any>(
          `/verify/${claimHash}`,
          {
              cache: "no-store",
          }
      );

      return ensureVerificationCertificate(row);

  },

    // =========================
    // Phase 9 — Claim Disputes
    // =========================

    getClaimDisputes: async (claimSchemaId: number): Promise<ClaimDispute[]> => {
      const rows = await apiFetch<ClaimDispute[]>(
        withDevUser(`/claim-schemas/${claimSchemaId}/disputes`),
        { cache: "no-store" }
      );

      return Array.isArray(rows) ? rows.map(ensureClaimDispute) : [];
    },

    createClaimDispute: async (
      claimSchemaId: number,
      payload: {
        summary: string;
        evidence_note?: string;
        challenge_type?: string;
        reason_code?: string;
      }
    ): Promise<ClaimDispute> => {
      const row = await apiFetch<ClaimDispute>(
        withDevUser(`/claim-schemas/${claimSchemaId}/disputes`),
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );

      return ensureClaimDispute(row);
    },

    updateClaimDisputeStatus: async (
      disputeId: number,
      payload: {
        status: ClaimDisputeStatus;
        resolution_note?: string;
      }
    ): Promise<ClaimDispute> => {
      const row = await apiFetch<ClaimDispute>(
        withDevUser(`/claim-disputes/${disputeId}`),
        {
          method: "PATCH",
          body: JSON.stringify(payload),
        }
      );

      return ensureClaimDispute(row);
    },

  getClaimIntegrity: async (claimSchemaId: number): Promise<ClaimIntegrityResult> => {
    return apiFetch<ClaimIntegrityResult>(
      withDevUser(`/claim-schemas/${claimSchemaId}/verify-integrity`),
      {
        cache: "no-store",
      }
    );
  },

  getLatestAuditEvents: async (workspaceId: number, limit = 20): Promise<AuditEvent[]> => {
    return apiFetch<AuditEvent[]>(
      withDevUser(`/workspaces/${workspaceId}/audit-events/latest?limit=${limit}`),
      { cache: "no-store" }
    );
  },

  getAuditEventsForEntity: async (
    workspaceId: number,
    entityType: string,
    entityId: string | number
  ): Promise<AuditEvent[]> => {
    return apiFetch<AuditEvent[]>(
      withDevUser(`/workspaces/${workspaceId}/audit-events/entity/${encodeURIComponent(entityType)}/${encodeURIComponent(String(entityId))}`),
      { cache: "no-store" }
    );
  },

  getAuditEventsForWorkspace: async (
    workspaceId: number,
    limit = 50
  ): Promise<AuditEvent[]> => {
    return apiFetch<AuditEvent[]>(
      withDevUser(`/workspaces/${workspaceId}/audit-events?limit=${limit}`),
      { cache: "no-store" }
    );
  },

  getUcsV2AuditEventsForWorkspace: async (
    workspaceId: number,
    options?: {
      claimId?: number;
      versionNumber?: number;
      eventCategory?: string;
      eventType?: string;
      limit?: number;
      beforeId?: number;
    }
  ): Promise<V2AuditEvent[]> => {
    const params = new URLSearchParams();

    if (options?.claimId !== undefined) {
      params.set("claim_id", String(options.claimId));
    }

    if (options?.versionNumber !== undefined) {
      params.set("version_number", String(options.versionNumber));
    }

    if (options?.eventCategory) {
      params.set("event_category", options.eventCategory);
    }

    if (options?.eventType) {
      params.set("event_type", options.eventType);
    }

    if (options?.limit !== undefined) {
      params.set("limit", String(options.limit));
    }

    if (options?.beforeId !== undefined) {
      params.set("before_id", String(options.beforeId));
    }

    const query = params.toString();

    return apiFetch<V2AuditEvent[]>(
      withDevUser(
        `/workspaces/${workspaceId}/ucs/audit-events${
          query ? `?${query}` : ""
        }`
      ),
      {
        cache: "no-store",
      }
    );
  },

  getWorkspacePublicClaims: async (
    workspaceId: number
  ): Promise<any[]> => {
    return apiFetch<any[]>(
      withDevUser(`/workspaces/${workspaceId}/public-claims`),
      { cache: "no-store" }
    );
  },

  getGlobalPublicClaims: async (
    minTrust = 0,
    minTrades = 0,
    sortBy: "trust" | "pnl" | "trades" = "trust"
  ): Promise<any[]> => {
    return apiFetch<any[]>(
      `/public/claims?min_trust=${minTrust}&min_trades=${minTrades}&sort_by=${sortBy}`,
      { cache: "no-store" }
    );
  },
  };

export function computeTrustScore(claim: any): number {
  if (!claim) return 0;

  let score = 0;

  if (claim.integrity_status === "valid") score += 40;

  if (claim.verification_status === "locked") score += 20;

  const trades = Number(claim.trade_count || 0);
  if (trades >= 50) score += 20;
  else if (trades >= 20) score += 15;
  else if (trades >= 10) score += 10;
  else if (trades > 0) score += 5;

  if (claim.verified_at || claim.lifecycle?.verified_at) score += 10;

  if (claim.scope?.visibility === "public") score += 10;

  return Math.min(score, 100);
}

export function computeTrustWeightedPnl(claim: any): number {
  const trustScore = computeTrustScore(claim);
  const netPnl = Number(claim?.net_pnl ?? 0);

  if (!Number.isFinite(netPnl)) return 0;
  return (netPnl * trustScore) / 100;
}

export function resolveVerificationExposureLevel(claim: any): VerificationExposureLevel {
  const visibility = String(claim?.scope?.visibility ?? claim?.visibility ?? "")
    .toLowerCase()
    .trim();

  if (visibility === "public") return "public";
  if (visibility === "unlisted") return "unlisted";

  const hasClaimHash = Boolean(String(claim?.claim_hash ?? "").trim());
  const status = String(claim?.verification_status ?? claim?.status ?? "")
    .toLowerCase()
    .trim();

  if ((status === "locked" || status === "published") && hasClaimHash) {
    return "external_distribution";
  }

  return "internal_only";
}

export async function downloadEvidenceJson(
  claimId: number
) {
  return apiDownload(
    `/claim-schemas/${claimId}/evidence-pack/download`,
    `evidence_pack_${claimId}.json`
  );
}

export async function downloadEvidenceZip(claimId: number) {
  return apiDownload(
    `/claim-schemas/${claimId}/evidence-bundle/download`,
    `evidence_bundle_${claimId}.zip`
  );
}

export async function downloadClaimReportPdf(claimId: number) {
  return apiDownload(
    `/claim-schemas/${claimId}/claim-report/download`,
    `claim_report_${claimId}.pdf`
  );
}

export async function getWorkspaceEntitlements(
    workspaceId: number,
): Promise<WorkspaceEntitlements> {

    return apiFetch<WorkspaceEntitlements>(
        `/workspaces/${workspaceId}/entitlements`,
    );

}

export async function getWorkspacePlanSimulation(
    workspaceId:number,
){
    return apiFetch(
        `/workspaces/${workspaceId}/plan-simulation`
    );
}

export async function setWorkspacePlanSimulation(
    workspaceId:number,
    plan:string,
){
    return apiFetch(
        `/workspaces/${workspaceId}/plan-simulation`,
        {
            method:"PUT",
            body:JSON.stringify({
                plan,
            }),
        },
    );
}

export async function clearWorkspacePlanSimulation(
    workspaceId:number,
){
    return apiFetch(
        `/workspaces/${workspaceId}/plan-simulation`,
        {
            method:"DELETE",
        },
    );
}

// TTL Windows Agent workspace control-plane API
export type TTLWindowsAgentRecord = {
    agent_id: string;
    agent_label: string;
    agent_version: string;
    platform: "windows";
    agent_status: "active" | "revoked";
    paired_at: string;
    last_seen_at: string | null;
    revoked_at: string | null;
    last_runtime_state: "running" | "degraded" | null;
    last_provider_count: number | null;
    last_installed_provider_count: number | null;
    last_running_provider_count: number | null;
};
export type TTLWindowsAgentPairingCode = { pairing_code_id: string; pairing_code: string; label: string; expires_at: string; shown_once: true; };
export type TTLWindowsAgentRevokeResult = { agent_id: string; revoked: boolean; };
export async function getTTLWindowsAgents(workspaceId: number): Promise<{ agents: TTLWindowsAgentRecord[] }> {
    return apiFetch<{ agents: TTLWindowsAgentRecord[] }>("/ttl-windows-agent/v1/workspaces/" + workspaceId + "/agents", { cache: "no-store" });
}
export async function createTTLWindowsAgentPairingCode(workspaceId: number, label: string): Promise<TTLWindowsAgentPairingCode> {
    return apiFetch<TTLWindowsAgentPairingCode>("/ttl-windows-agent/v1/workspaces/" + workspaceId + "/pairing-codes", { method: "POST", body: JSON.stringify({ label }), cache: "no-store" });
}
export async function revokeTTLWindowsAgent(workspaceId: number, agentId: string, reason: string): Promise<TTLWindowsAgentRevokeResult> {
    return apiFetch<TTLWindowsAgentRevokeResult>("/ttl-windows-agent/v1/workspaces/" + workspaceId + "/agents/" + encodeURIComponent(agentId) + "/revoke", { method: "POST", body: JSON.stringify({ reason }), cache: "no-store" });
}


export type DesktopAgentConnectionBindingRequest = {
    agent_id: string;
    installation_id: string;
    account_ref: string | null;
    inventory_sha256: string;
    replace_existing?: boolean;
};

export type DesktopAgentConnectionBindingResponse = {
    connection_id: string;
    bound: true;
    binding: {
        schema_version: 1;
        binding_status: "discovery_bound";
        provider_verification_status: "not_verified";
        provider_key: string;
        agent: { agent_id: string; agent_label: string | null; last_seen_at: string };
        installation: { installation_id: string; display_name: string | null; publisher: string | null; display_version: string | null };
        account: null | {
            account_ref: string;
            account_label: string;
            broker_name: string | null;
            server_name: string | null;
            environment: "demo" | "live" | "contest" | "unknown";
            currency: string | null;
            connection_state: "connected" | "disconnected" | "unknown";
            source: string | null;
        };
        provider_readiness: null | { status: string; reason_code: string; checked_at: string | null };
        inventory: { sha256: string; discovered_at: string; collected_at: string; received_at: string };
        bound_at: string;
        bound_by_user_id: number;
    };
};

export async function bindDesktopAgentToProviderConnection(
    workspaceId: number,
    connectionId: string,
    payload: DesktopAgentConnectionBindingRequest,
): Promise<DesktopAgentConnectionBindingResponse> {
    return apiFetch<DesktopAgentConnectionBindingResponse>(
        `/api/workspaces/${workspaceId}/provider-connections/${encodeURIComponent(connectionId)}/desktop-agent-binding`,
        {
            method: "POST",
            body: JSON.stringify(payload),
            cache: "no-store",
        },
    );
}

// TTL Windows Agent Stage 3 self-service device authorization and inventory.
export type TTLWindowsAgentDeviceAuthorization = {
    authorization_id: string;
    agent_label: string;
    agent_version: string;
    platform: "windows";
    public_key_fingerprint: string;
    status: "pending";
    expires_at: string;
};
export type TTLWindowsAgentDeviceApproval = {
    approved: true;
    agent_id: string;
    agent_label: string;
};
export type TTLWindowsAgentInventoryInstallation = {
    installation_id: string;
    display_name: string;
    publisher: string | null;
    display_version: string | null;
};
export type TTLWindowsAgentInventoryAccount = {
    account_ref: string;
    installation_ref?: string | null;
    account_label: string;
    broker_name: string | null;
    server_name: string | null;
    environment: "demo" | "live" | "contest" | "unknown";
    currency: string | null;
    connection_state: "connected" | "disconnected" | "unknown";
    source: string;
};
export type TTLWindowsAgentProviderReadiness = {
    status:
        | "application_not_detected"
        | "application_not_running"
        | "native_session_attachment_required"
        | "native_session_consent_required"
        | "native_runtime_unavailable"
        | "native_terminal_disconnected"
        | "native_account_not_authorized"
        | "native_session_attached"
        | "ttl_bridge_pairing_required"
        | "oauth_authorization_required"
        | "oauth_authorization_managed_by_ttl"
        | "sdk_authorization_required"
        | "sdk_authorization_managed_by_ttl"
        | "local_bridge_healthy"
        | "local_bridge_auth_required"
        | "local_bridge_unavailable"
        | "local_bridge_listener_available"
        | "dtc_listener_available"
        | "dtc_listener_unavailable";
    reason_code: string;
    checked_at: string;
};
export type TTLWindowsAgentInventoryProvider = {
    provider_key: string;
    display_name: string;
    family: "desktop";
    integration_kind: "native" | "ttl_bridge" | "oauth" | "sdk";
    status: "not_detected" | "installed" | "running";
    installation_count: number;
    running_instance_count: number;
    installations: TTLWindowsAgentInventoryInstallation[];
    readiness?: TTLWindowsAgentProviderReadiness | null;
    accounts?: TTLWindowsAgentInventoryAccount[];
};
export type TTLWindowsAgentMT5CommandOperation = "verify" | "acquire";
export type TTLWindowsAgentMT5CommandRequest = {
    installation_id: string;
    account_ref: string;
    inventory_sha256: string;
    environment: "demo" | "live";
    evidence_categories: string[];
    history_days?: number;
    provider_connection_id?: string;
};
export type TTLWindowsAgentMT5CommandReceipt = {
    command_id: string;
    command_type: "mt5.verify" | "mt5.acquire";
    status: "queued" | "pending" | "claimed" | "completed" | "failed" | "expired";
    expires_at: string;
    agent_id: string;
};
export type TTLWindowsAgentMT5CommandStatus = {
    command_id: string;
    command_type: "mt5.verify" | "mt5.acquire";
    status: "queued" | "pending" | "claimed" | "completed" | "failed" | "expired";
    created_at: string | null;
    completed_at: string | null;
    error_code: string | null;
    result: null | {
        success?: boolean;
        operation?: "verify" | "acquire";
        verified?: boolean;
        account_ref?: string;
        account_label?: string;
        broker_name?: string | null;
        server_name?: string | null;
        environment?: string;
        currency?: string | null;
        terminal_version?: string | null;
        checks?: Array<{ name: string; passed: boolean }>;
        evidence_bytes?: number;
        evidence_sha256?: string;
        ingestion_summary?: {
            synchronization_id: string;
            raw_evidence_count: number;
            registered: number;
            duplicates: number;
            failed: number;
            provider_source_context_id: string;
        };
    };
};

export async function enqueueTTLWindowsAgentMT5Command(
    workspaceId: number,
    agentId: string,
    operation: TTLWindowsAgentMT5CommandOperation,
    payload: TTLWindowsAgentMT5CommandRequest,
): Promise<TTLWindowsAgentMT5CommandReceipt> {
    return apiFetch<TTLWindowsAgentMT5CommandReceipt>(
        "/ttl-windows-agent/v1/workspaces/" + workspaceId + "/agents/" + encodeURIComponent(agentId) + "/mt5-commands/" + operation,
        {
            method: "POST",
            body: JSON.stringify(payload),
            cache: "no-store",
        },
    );
}

export async function getTTLWindowsAgentMT5CommandStatus(
    workspaceId: number,
    agentId: string,
    commandId: string,
): Promise<TTLWindowsAgentMT5CommandStatus> {
    return apiFetch<TTLWindowsAgentMT5CommandStatus>(
        "/ttl-windows-agent/v1/workspaces/" + workspaceId + "/agents/" + encodeURIComponent(agentId) + "/mt5-commands/" + encodeURIComponent(commandId),
        { cache: "no-store" },
    );
}

export type TTLWindowsAgentInventoryResponse = {
    available: boolean;
    inventory: null | {
        schema_version: 1;
        platform: "windows";
        architecture: "x86" | "x64" | "arm64" | "unknown";
        discovered_at: string;
        providers: TTLWindowsAgentInventoryProvider[];
    };
    inventory_sha256?: string;
    collected_at?: string;
    received_at?: string;
};
export async function lookupTTLWindowsAgentDeviceAuthorization(
    workspaceId: number,
    userCode: string,
): Promise<TTLWindowsAgentDeviceAuthorization> {
    return apiFetch<TTLWindowsAgentDeviceAuthorization>(
        "/ttl-windows-agent/v1/workspaces/" + workspaceId + "/device-authorizations/lookup",
        {
            method: "POST",
            body: JSON.stringify({ user_code: userCode }),
            cache: "no-store",
        },
    );
}
export async function approveTTLWindowsAgentDeviceAuthorization(
    workspaceId: number,
    userCode: string,
): Promise<TTLWindowsAgentDeviceApproval> {
    return apiFetch<TTLWindowsAgentDeviceApproval>(
        "/ttl-windows-agent/v1/workspaces/" + workspaceId + "/device-authorizations/approve",
        {
            method: "POST",
            body: JSON.stringify({ user_code: userCode }),
            cache: "no-store",
        },
    );
}
export async function getTTLWindowsAgentInventory(
    workspaceId: number,
    agentId: string,
): Promise<TTLWindowsAgentInventoryResponse> {
    return apiFetch<TTLWindowsAgentInventoryResponse>(
        "/ttl-windows-agent/v1/workspaces/" + workspaceId + "/agents/" + encodeURIComponent(agentId) + "/inventory",
        { cache: "no-store" },
    );
}
