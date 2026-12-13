import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "binance",
    engine: "gateway",
    title: "Binance Spot",
    description:
        "Connect to Binance Spot through the provider-native REST v3 adapter. Choose Demo or Live using the environment selector; private API credentials remain on the backend.",
    fields: [
        {
            name: "base_url",
            label: "REST Base URL",
            type: "url",
            defaultValue: "https://demo-api.binance.com",
            placeholder: "https://demo-api.binance.com",
            required: true,
            description: "Demo: https://demo-api.binance.com · Live: https://api.binance.com",
        },
        {
            name: "market_symbols",
            label: "Market Symbols (optional)",
            placeholder: "BTCUSDT,ETHUSDT",
            description: "Comma-separated Spot symbols used to bound market-data acquisition.",
        },
    ],
    credentialReference: {
        label: "Server-side Binance credential reference",
        required: true,
        placeholder: "env://TTL_BINANCE_CREDENTIALS",
        description: "The backend environment variable contains a JSON bundle with api_key and api_secret. Neither value is entered or stored in the browser.",
    },
};

export const binanceFormDefinition = definition;
export default definition;
