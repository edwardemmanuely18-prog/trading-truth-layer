import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "binance",
    engine: "gateway",
    title: "Binance Spot",
    description:
        "Connect TTL to Binance Spot through the provider-native REST v3 evidence acquisition adapter. Use the Binance Demo endpoint for Demo credentials or the live endpoint for production credentials.",
    fields: [
        {
            name: "api_key",
            label: "API Key",
            type: "password",
            placeholder: "Binance API key",
            description:
                "HMAC API key. Leave blank when the backend environment is configured to supply the credential.",
        },
        {
            name: "api_secret",
            label: "API Secret",
            type: "password",
            placeholder: "••••••••",
            description:
                "HMAC secret corresponding to the API key. Never expose this credential publicly.",
        },
        {
            name: "base_url",
            label: "REST Base URL",
            type: "url",
            defaultValue: "https://demo-api.binance.com",
            placeholder: "https://demo-api.binance.com",
            required: true,
            description:
                "Demo Mode: https://demo-api.binance.com · Live: https://api.binance.com",
        },
        {
            name: "market_symbols",
            label: "Market Symbols",
            placeholder: "BTCUSDT,ETHUSDT",
            description:
                "Optional comma-separated Spot symbols used to bound market-data acquisition.",
        },
    ],
};

export const binanceFormDefinition = definition;
export default definition;
