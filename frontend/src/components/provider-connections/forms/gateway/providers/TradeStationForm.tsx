import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "tradestation",
    engine: "gateway",
    title: "TradeStation",
    description:
        "Connect TTL to TradeStation through the provider-native REST and OAuth2 Gateway adapter. Supply the application credentials and refresh token issued for the TradeStation API integration.",
    fields: [
        {
            name: "client_id",
            label: "Client ID",
            placeholder: "TradeStation application client ID",
            description:
                "OAuth2 client/application identifier. Leave blank when supplied by the backend environment.",
        },
        {
            name: "client_secret",
            label: "Client Secret",
            type: "password",
            placeholder: "••••••••",
            description:
                "OAuth2 client secret. Never expose it publicly.",
        },
        {
            name: "refresh_token",
            label: "Refresh Token",
            type: "password",
            placeholder: "••••••••",
            description:
                "OAuth2 refresh token used by the adapter to obtain an access token.",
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
};

export const tradeStationGatewayFormDefinition = definition;
export default definition;
