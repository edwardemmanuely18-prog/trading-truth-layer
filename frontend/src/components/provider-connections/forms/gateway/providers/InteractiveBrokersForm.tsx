import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "interactive_brokers",
    engine: "gateway",
    title: "Interactive Brokers Gateway",
    description:
        "Connect TTL directly to an already authenticated Trader Workstation (TWS) or IB Gateway socket API session. IBKR Desktop is a separate trading application and is not accepted as a TWS socket API host. TTL connects to the configured host, port and client ID; it never asks for IBKR usernames or passwords and does not require TTL Windows Agent. For a hosted TTL workspace, route the endpoint through a customer-controlled private network or VPN with tightly restricted access. Never expose the raw TWS API port publicly.",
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
