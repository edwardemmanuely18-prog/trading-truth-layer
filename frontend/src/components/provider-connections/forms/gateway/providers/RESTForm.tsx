import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "rest",
    engine: "gateway",
    title: "REST Gateway",
    description:
        "Configure the generic REST transport. Provider authentication, when required, is supplied by the backend credential environment.",
    fields: [
        {
            name: "base_url",
            label: "Provider Base URL",
            type: "url",
            placeholder: "https://api.example.com",
            required: true,
            description: "Use the provider REST endpoint, not the TTL frontend or backend domain.",
        },
        {
            name: "timeout",
            label: "Timeout (seconds)",
            type: "number",
            defaultValue: "30",
        },
        {
            name: "verify_ssl",
            label: "Verify TLS Certificate",
            type: "select",
            defaultValue: "true",
            options: [
                { label: "Enabled", value: "true" },
                { label: "Disabled", value: "false" },
            ],
        },
    ],
    credentialReference: {
        label: "Server-side REST credential reference (optional)",
        required: false,
        placeholder: "env://TTL_REST_PROVIDER_CREDENTIALS",
        description: "Use a backend JSON bundle for bearer tokens or API credentials. Do not paste authorization headers here.",
    },
};

export const restFormDefinition = definition;
export default definition;
