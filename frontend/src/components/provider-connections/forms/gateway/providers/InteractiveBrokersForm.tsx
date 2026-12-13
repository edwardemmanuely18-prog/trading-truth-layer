import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "interactive_brokers",
    engine: "gateway",
    title: "Interactive Brokers Gateway",
    description:
        "Connect TTL to an already authenticated IB Gateway or Trader Workstation API session. Authenticate in the customer-side IBKR application; TTL never asks for IBKR usernames or passwords.",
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
