import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "fix",
    engine: "gateway",
    title: "FIX Gateway Connection",
    description:
        "Configure the canonical FIX session used by the Gateway Engine. Provider/session identity is supplied here; TTL deployment routing remains outside the provider form.",
    fields: [
        {
            name: "host",
            label: "FIX Host",
            placeholder: "broker.example.com",
            required: true,
        },
        {
            name: "port",
            label: "FIX Port",
            type: "number",
            placeholder: "443",
            required: true,
        },
        {
            name: "sender_comp_id",
            label: "SenderCompID",
            placeholder: "TTLCLIENT",
            required: true,
        },
        {
            name: "target_comp_id",
            label: "TargetCompID",
            placeholder: "BROKER",
            required: true,
        },
        {
            name: "begin_string",
            label: "FIX BeginString",
            defaultValue: "FIX.4.4",
            placeholder: "FIX.4.4",
            required: true,
        },
        {
            name: "heartbeat_interval",
            label: "Heartbeat Interval (sec)",
            type: "number",
            defaultValue: "30",
            required: false,
        },
        {
            name: "username",
            label: "Username",
            required: false,
        },
        {
            name: "password",
            label: "Password",
            type: "password",
            required: false,
        },
    ],
};

export const fixFormDefinition = definition;
export default definition;
