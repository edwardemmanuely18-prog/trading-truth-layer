import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "websocket",
    engine: "gateway",
    title: "WebSocket Gateway",
    description:
        "Configure the generic WebSocket transport adapter for provider streaming and event acquisition.",
    fields: [
        {
            name: "url",
            label: "WebSocket URL",
            type: "url",
            placeholder: "wss://stream.example.com",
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
            name: "reconnect",
            label: "Automatic Reconnect",
            type: "select",
            defaultValue: "true",
            required: false,
            options: [
                { label: "Enabled", value: "true" },
                { label: "Disabled", value: "false" },
            ],
        },
        {
            name: "reconnect_delay",
            label: "Reconnect Delay (sec)",
            type: "number",
            defaultValue: "5",
            required: false,
        },
    ],
};

export const webSocketFormDefinition = definition;
export default definition;
