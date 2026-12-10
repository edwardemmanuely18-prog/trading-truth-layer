import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "rest",
    engine: "gateway",
    title: "REST Gateway",
    description:
        "Configure the generic REST transport adapter. The provider endpoint is separate from the TTL application domain.",
    fields: [
        {
            name: "base_url",
            label: "Base URL",
            type: "url",
            placeholder: "https://api.example.com",
            required: true,
            description:
                "Enter the provider REST endpoint, not the TTL frontend/backend domain.",
        },
        {
            name: "authentication",
            label: "Authorization Header",
            type: "password",
            placeholder: "Bearer <token>",
            required: false,
        },
        {
            name: "timeout",
            label: "Timeout (sec)",
            type: "number",
            defaultValue: "30",
            required: false,
        },
        {
            name: "verify_ssl",
            label: "Verify TLS Certificate",
            type: "select",
            defaultValue: "true",
            required: false,
            options: [
                { label: "Yes", value: "true" },
                { label: "No", value: "false" },
            ],
        },
    ],
};

export const restFormDefinition = definition;
export default definition;
