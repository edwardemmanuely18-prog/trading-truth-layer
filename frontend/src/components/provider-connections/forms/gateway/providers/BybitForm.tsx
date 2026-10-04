import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "bybit",
    engine: "gateway",
    title: "Bybit",
    description:
        "Connect TTL to Bybit V5 through the provider-native REST evidence acquisition adapter. Use the testnet endpoint for a non-production connection or the mainnet endpoint for live credentials.",
    fields: [
        {
            name: "api_key",
            label: "API Key",
            type: "password",
            placeholder: "Bybit API key",
            description:
                "Bybit API key. Leave blank when the backend environment is configured to supply the credential.",
        },
        {
            name: "api_secret",
            label: "API Secret",
            type: "password",
            placeholder: "••••••••",
            description:
                "Bybit API secret corresponding to the API key.",
        },
        {
            name: "base_url",
            label: "REST Base URL",
            type: "url",
            defaultValue: "https://api-testnet.bybit.com",
            placeholder: "https://api-testnet.bybit.com",
            required: true,
            description:
                "Testnet: https://api-testnet.bybit.com · Mainnet: https://api.bybit.com",
        },
        {
            name: "recv_window",
            label: "Receive Window",
            type: "number",
            defaultValue: "5000",
            placeholder: "5000",
            description:
                "Signed-request receive window in milliseconds.",
        },
    ],
};

export const bybitFormDefinition = definition;
export default definition;
