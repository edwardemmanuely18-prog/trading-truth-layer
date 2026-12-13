import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "fix",
    engine: "gateway",
    title: "FIX Gateway Session",
    description:
        "Configure the non-secret FIX session identity. Any FIX logon username/password or certificate material must be provisioned on the backend.",
    fields: [
        { name: "host", label: "FIX Host", placeholder: "fix.broker.example.com", required: true },
        { name: "port", label: "FIX Port", type: "number", placeholder: "443", required: true },
        { name: "sender_comp_id", label: "SenderCompID", placeholder: "TTLCLIENT", required: true },
        { name: "target_comp_id", label: "TargetCompID", placeholder: "BROKER", required: true },
        { name: "begin_string", label: "FIX BeginString", defaultValue: "FIX.4.4", required: true },
        { name: "heartbeat_interval", label: "Heartbeat Interval (sec)", type: "number", defaultValue: "30" },
    ],
    credentialReference: {
        label: "Server-side FIX logon credential reference (optional)",
        required: false,
        placeholder: "env://TTL_FIX_SESSION_CREDENTIALS",
        description: "Use this when the broker requires FIX logon credentials or certificate material. Those values are never submitted through this form.",
    },
};

export const fixFormDefinition = definition;
export default definition;
