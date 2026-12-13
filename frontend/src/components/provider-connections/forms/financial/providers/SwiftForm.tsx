import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "swift",
    engine: "financial",
    title: "SWIFT Financial Provider",
    description:
        "Connect to the provider-issued SWIFT API endpoint. The OAuth client secret is provisioned on the backend; only public identifiers and endpoint metadata are entered here.",
    fields: [
        {
            name: "token_url",
            label: "OAuth Token URL",
            type: "url",
            placeholder: "Provider-issued OAuth token URL",
            required: true,
            description: "Explicit provider-issued OAuth token endpoint. TTL does not infer or invent this endpoint.",
        },
        {
            name: "client_id",
            label: "OAuth Client ID",
            type: "text",
            placeholder: "Provider-issued public client ID",
            required: true,
        },
        {
            name: "api_base_url",
            label: "API Base URL",
            type: "url",
            placeholder: "Provider-issued SWIFT API base URL",
            required: true,
        },
        {
            name: "timeout",
            label: "Request Timeout (seconds)",
            type: "number",
            defaultValue: "30",
            required: true,
        },
    ],
    credentialReference: {
        label: "Server-side SWIFT credential reference",
        required: true,
        placeholder: "env://TTL_SWIFT_CREDENTIALS",
        description:
            "The backend environment variable contains a JSON bundle with client_secret. This page never asks for a password, client secret, access token or refresh token.",
    },
};

export const swiftFormDefinition = definition;
export default definition;
