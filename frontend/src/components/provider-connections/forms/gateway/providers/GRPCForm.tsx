import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "grpc",
    engine: "gateway",
    title: "gRPC Gateway",
    description:
        "Configure the generic gRPC transport adapter. Provider service methods are resolved by the backend adapter layer.",
    fields: [
        {
            name: "host",
            label: "gRPC Host",
            placeholder: "grpc.example.com",
            required: true,
        },
        {
            name: "port",
            label: "gRPC Port",
            type: "number",
            placeholder: "443",
            required: true,
        },
        {
            name: "secure",
            label: "TLS",
            type: "select",
            defaultValue: "true",
            required: false,
            options: [
                { label: "Enabled", value: "true" },
                { label: "Disabled", value: "false" },
            ],
        },
    ],
};

export const grpcFormDefinition = definition;
export default definition;
