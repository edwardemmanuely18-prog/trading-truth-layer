import type { ProviderFormDefinition } from "../../types";

export const tradingTechnologiesFormDefinition: ProviderFormDefinition = {
    provider: "Trading Technologies",
    engine: "desktop_engine",
    title: "Trading Technologies Desktop Connection",
    description:
        "Configure only the non-secret account scope here. API keys and private credentials must be provisioned in the backend runtime.",
    fields: [
        {
            name: "account_id",
            label: "Account ID (optional)",
            placeholder: "Optional / adapter-discovered",
        },
    ],
    credentialReference: {
        label: "Server-side Trading Technologies credential reference",
        required: true,
        placeholder: "env://TTL_TRADING_TECHNOLOGIES_CREDENTIALS",
        description:
            "Backend-managed bundle for the provider API key and secret. TTL never requests those values in the browser.",
    },
    agentWorkflow: {
        discovery: "The Agent detects TT Desktop and its supported process names.",
        readiness: "Application detection does not imply an authenticated SDK session.",
        authentication: "API keys and private credentials remain provisioned in TTL’s backend runtime; the existing TT SDK adapter remains authoritative.",
    },
};

export default tradingTechnologiesFormDefinition;
