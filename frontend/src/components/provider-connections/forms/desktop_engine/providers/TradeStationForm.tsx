import type { ProviderFormDefinition } from "../../types";

export const tradeStationFormDefinition: ProviderFormDefinition = {
    provider: "TradeStation",
    engine: "desktop_engine",
    title: "TradeStation Desktop Connection",
    description:
        "Use the supported TradeStation desktop authentication integration. OAuth client secrets and access tokens are provisioned by the backend; the selected account remains connection-scoped metadata.",
    fields: [
        {
            name: "client_id",
            label: "OAuth Client ID",
            placeholder: "Provider-issued public application ID",
            required: true,
        },
        {
            name: "account_id",
            label: "Account ID (optional)",
            placeholder: "Leave blank for provider discovery",
        },
    ],
    credentialReference: {
        label: "Server-side TradeStation credential reference",
        required: true,
        placeholder: "env://TTL_TRADESTATION_CREDENTIALS",
        description:
            "The backend bundle contains the provider OAuth secret and token material required by the adapter. No client secret, access token or refresh token is entered in TTL.",
    },
};

export default tradeStationFormDefinition;
