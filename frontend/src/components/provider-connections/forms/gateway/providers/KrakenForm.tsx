import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "kraken",
    engine: "gateway",
    title: "Kraken Spot",
    description:
        "Connect TTL to Kraken Spot through the provider-native REST evidence acquisition adapter. Kraken's private API uses an API key plus API-Sign authentication.",
    fields: [
        {
            name: "api_key",
            label: "API Key",
            type: "password",
            placeholder: "Kraken API key",
            description:
                "Kraken API key. Leave blank when the backend environment is configured to supply the credential.",
        },
        {
            name: "api_secret",
            label: "Private API Secret",
            type: "password",
            placeholder: "••••••••",
            description:
                "Kraken private API secret used to generate API-Sign.",
        },
        {
            name: "base_url",
            label: "REST Base URL",
            type: "url",
            defaultValue: "https://api.kraken.com",
            placeholder: "https://api.kraken.com",
            required: true,
        },
    ],
};

export const krakenFormDefinition = definition;
export default definition;
