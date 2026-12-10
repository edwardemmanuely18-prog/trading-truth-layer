import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "swift",
    engine: "financial",
    title: "SWIFT",
    description:
        "Connect TTL to the provider-native SWIFT Financial Infrastructure Engine adapter. Supply the exact provider-issued OAuth and API endpoint configuration for the selected environment.",
    fields: [
        {
            name: "token_url",
            label: "OAuth Token URL",
            type: "url",
            placeholder: "Provider-issued OAuth token URL",
            required: true,
            description:
                "Required provider-issued OAuth token endpoint. TTL does not infer or invent this endpoint.",
        },
        {
            name: "client_id",
            label: "Client ID",
            type: "text",
            placeholder: "Provider-issued client ID",
            required: true,
            description:
                "OAuth client identifier issued for the SWIFT integration.",
        },
        {
            name: "client_secret",
            label: "Client Secret",
            type: "password",
            placeholder: "••••••••••••",
            required: true,
            description:
                "OAuth client secret. Keep this value confidential; it is sent only to the backend connection workflow.",
        },
        {
            name: "api_base_url",
            label: "API Base URL",
            type: "url",
            placeholder: "Provider-issued SWIFT API base URL",
            required: true,
            description:
                "Explicit provider API base URL. TTL does not synthesize a SWIFT demo or sandbox endpoint.",
        },
        {
            name: "timeout",
            label: "Request Timeout (seconds)",
            type: "number",
            defaultValue: "30",
            placeholder: "30",
            required: true,
            description:
                "HTTP/API timeout used by the SWIFT connector. The backend validates this value.",
        },
    ],
};

export const swiftFormDefinition = definition;
export default definition;
