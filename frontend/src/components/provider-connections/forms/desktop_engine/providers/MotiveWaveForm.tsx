import type {
    ProviderFormDefinition,
} from "../../types";

export const motiveWaveFormDefinition: ProviderFormDefinition = {
    provider: "MotiveWave",
    engine: "desktop_engine",

    title: "MotiveWave Pairing Agent",

    description:
        "Connect TTL to MotiveWave through the native Desktop Trading Engine pairing agent. TTL automatically selects the appropriate local or production rendezvous endpoint; users do not enter a bridge endpoint or download a generated bridge artifact.",

    fields: [
        {
            name: "connection_mode",

            label: "Connection Mode",

            type: "select",

            defaultValue: "local",

            options: [
                {
                    label: "Local MotiveWave Session — Development",
                    value: "local",
                },
                {
                    label: "TTL Cloud Rendezvous — Production",
                    value: "remote",
                },
            ],

            required: true,

            description:
                "Use Local for development on the same machine as MotiveWave. Use TTL Cloud Rendezvous for production/live deployments. TTL selects the endpoint from the backend provider definition; do not enter a manual bridge endpoint.",
        },

        {
            name: "pairing_token",

            label: "Rendezvous Pairing Token (optional)",

            type: "password",

            placeholder:
                "Only required when provided by TTL",

            required: false,

            description:
                "Leave blank when creating a new connection. TTL generates the connection-scoped pairing credential and returns it after creation. Supply a token only when reconnecting an existing pairing flow that explicitly issued one.",
        },
    ],
};

export default motiveWaveFormDefinition;