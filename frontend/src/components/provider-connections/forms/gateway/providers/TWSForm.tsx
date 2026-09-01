import type { ProviderFormDefinition } from "../../types";

const definition: ProviderFormDefinition = {
    provider: "tws",
    engine: "gateway",
    title: "Interactive Brokers TWS",
    description:
        "Configure a TWS API endpoint for the Gateway Engine. The backend TWS adapter contract is currently represented by the canonical GatewayType, while the checked-in TWS adapter source is empty; therefore no additional unsupported fields are invented.",
    fields: [],
    emptyState: (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-sm leading-6 text-amber-800">
            TWS is a registered Gateway provider, but the current checked-in
            TWS adapter does not expose a provider configuration constructor.
            The frontend intentionally waits for that backend contract before
            inventing TWS-specific fields.
        </div>
    ),
};

export const twsFormDefinition = definition;
export default definition;
