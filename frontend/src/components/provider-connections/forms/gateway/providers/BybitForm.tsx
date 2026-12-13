import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "bybit",
    engine: "gateway",
    title: "Bybit V5",
    description:
        "Connect to Bybit V5 through the provider-native REST adapter. Use testnet for non-production validation or mainnet for production.",
    fields: [
        {
            name: "base_url",
            label: "REST Base URL",
            type: "url",
            defaultValue: "https://api-testnet.bybit.com",
            placeholder: "https://api-testnet.bybit.com",
            required: true,
            description: "Testnet: https://api-testnet.bybit.com · Mainnet: https://api.bybit.com",
        },
        {
            name: "recv_window",
            label: "Receive Window (ms)",
            type: "number",
            defaultValue: "5000",
        },
    ],
    credentialReference: {
        label: "Server-side Bybit credential reference",
        required: true,
        placeholder: "env://TTL_BYBIT_CREDENTIALS",
        description: "The backend environment variable contains a JSON bundle with api_key and api_secret. Do not enter either value in TTL.",
    },
};

export const bybitFormDefinition = definition;
export default definition;
