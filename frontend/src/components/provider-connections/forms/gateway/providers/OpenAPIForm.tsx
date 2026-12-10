import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "openapi",
    engine: "gateway",
    title: "OpenAPI Gateway",
    description:
        "Configure an OpenAPI provider endpoint. The current checked-in OpenAPI adapter file is empty, so the form intentionally exposes no unsupported adapter-specific credentials.",
    fields: [
        {
            name: "base_url",
            label: "OpenAPI Base URL",
            type: "url",
            placeholder: "https://api.example.com",
            required: true,
            description:
                "Use the provider's API base URL. This is independent of the TTL deployment domain.",
        },
    ],
};

export const openApiFormDefinition = definition;
export default definition;
