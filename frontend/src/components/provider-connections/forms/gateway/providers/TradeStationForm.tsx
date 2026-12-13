import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "tradestation",
    engine: "gateway",
    title: "TradeStation Gateway",
    description:
        "Connect through the provider-native REST and OAuth2 Gateway adapter. The OAuth client secret and refresh token are managed on the backend.",
    fields: [
        {
            name: "client_id",
            label: "OAuth Client ID",
            placeholder: "Provider-issued public application ID",
            required: true,
        },
        {
            name: "api_base",
            label: "REST API Base URL",
            type: "url",
            defaultValue: "https://api.tradestation.com/v3",
            placeholder: "https://api.tradestation.com/v3",
            required: true,
        },
    ],
    credentialReference: {
        label: "Server-side TradeStation credential reference",
        required: true,
        placeholder: "env://TTL_GATEWAY_TRADESTATION_CREDENTIALS",
        description: "Backend JSON bundle with client_secret and refresh_token. No OAuth secret or token is entered in TTL.",
    },
};

export const tradeStationGatewayFormDefinition = definition;
export default definition;
