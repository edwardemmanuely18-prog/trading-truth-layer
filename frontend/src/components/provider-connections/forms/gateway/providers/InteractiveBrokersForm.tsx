
import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "interactive_brokers",
    engine: "gateway",
    title: "Interactive Brokers Gateway",
    description:
        "Connect TTL to an IB Gateway / TWS API session through the canonical Gateway Engine adapter.",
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
            description:
                "Use the port configured for the IB Gateway/TWS API session.",
        },
        {
            name: "client_id",
            label: "Client ID",
            type: "number",
            defaultValue: "1",
            placeholder: "1",
            required: true,
        },
        {
            name: "flex_query_id",
            label: "IBKR Flex Query ID",
            type: "text",
            placeholder: "Saved IBKR Flex Query ID",
            required: true,
            description:
                "The saved IBKR Flex Query ID used by Provider Reporting for direct API synchronization.",
        },
        {
            name: "flex_token",
            label: "IBKR Flex Web Service Token",
            type: "password",
            placeholder: "IBKR Flex Web Service token",
            required: true,
            sensitive: true,
            description:
                "Server-side IBKR Flex Web Service token. It is used only for Provider Reporting acquisition and is excluded from browser draft storage.",
        },
    ],
};

export const interactiveBrokersFormDefinition = definition;
export default definition;
