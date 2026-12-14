import type { ProviderFormDefinition } from "../../types";

export const motiveWaveFormDefinition: ProviderFormDefinition = {
    provider: "MotiveWave",
    engine: "desktop_engine",
    title: "MotiveWave Pairing Agent",
    description:
        "Connect TTL to MotiveWave through the native Desktop Trading Engine pairing agent. TTL selects the appropriate rendezvous endpoint; the connection-scoped pairing credential is generated server-side.",
    fields: [
        {
            name: "connection_mode",
            label: "Connection Mode",
            type: "select",
            defaultValue: "local",
            options: [
                { label: "Local MotiveWave Session — Development", value: "local" },
                { label: "TTL Cloud Rendezvous — Production", value: "remote" },
            ],
            required: true,
            description:
                "Use Local on the same development machine as MotiveWave. Use TTL Cloud Rendezvous for hosted production use.",
        },
    ],
    agentWorkflow: {
        discovery: "The Agent detects MotiveWave and checks the existing local bridge listener on its fixed loopback port.",
        readiness: "A reachable listener is preliminary only; the existing bridge handshake and pairing test must verify the session.",
        authentication: "TTL keeps its existing connection-scoped MotiveWave pairing credential and local/cloud rendezvous behavior.",
    },
};

export default motiveWaveFormDefinition;
