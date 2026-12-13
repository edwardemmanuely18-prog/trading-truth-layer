import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "kraken",
    engine: "gateway",
    title: "Kraken Spot",
    description:
        "Connect to Kraken Spot through the provider-native REST adapter. Private API authentication is supplied by the backend credential environment.",
    fields: [
        {
            name: "base_url",
            label: "REST Base URL",
            type: "url",
            defaultValue: "https://api.kraken.com",
            placeholder: "https://api.kraken.com",
            required: true,
        },
    ],
    credentialReference: {
        label: "Server-side Kraken credential reference",
        required: true,
        placeholder: "env://TTL_KRAKEN_CREDENTIALS",
        description: "The backend environment variable contains a JSON bundle with api_key and api_secret. Neither value is entered in TTL.",
    },
};

export const krakenFormDefinition = definition;
export default definition;
