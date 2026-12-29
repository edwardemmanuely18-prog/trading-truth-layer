import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "interactive_brokers",
    engine: "gateway",
    title: "Interactive Brokers Gateway",
    description:
        "Connect TTL directly to an authenticated Trader Workstation (TWS) or IB Gateway socket API session. IBKR Desktop is not a supported TWS API host. TTL never asks for IBKR usernames or passwords and does not use TTL Windows Agent. For hosted TTL, the configured endpoint must be reachable through a customer-managed private network or VPN that actually connects to the TTL service; do not expose the raw TWS API port to the public internet. A 127.0.0.1 host refers to the TTL server, not your personal computer.",
    fields: [
        {
            name: "host",
            label: "Gateway Host",
            defaultValue: "127.0.0.1",
            placeholder: "127.0.0.1",
            required: true,
        },
        {
            name: "port",
            label: "Gateway Port",
            type: "number",
            defaultValue: "4002",
            placeholder: "4002",
            required: true,
            description: "Use the port configured in IB Gateway or TWS API settings.",
        },
        {
            name: "client_id",
            label: "API Client ID",
            type: "number",
            defaultValue: "1",
            placeholder: "1",
            required: true,
        },
    ],
};

export const interactiveBrokersFormDefinition = definition;
export default definition;
