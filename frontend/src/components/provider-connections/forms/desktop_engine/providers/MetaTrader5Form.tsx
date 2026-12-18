import type { ProviderFormDefinition } from "../../types";

export const metaTrader5FormDefinition: ProviderFormDefinition = {
    provider: "MetaTrader 5",
    engine: "desktop_engine",
    title: "MetaTrader 5 — Native Windows Agent",
    description:
        "Connect the approved TTL Windows Agent to an existing, running MetaTrader 5 terminal. Select the exact installation and account discovered on that computer. TTL never asks for or stores the broker password, and the Agent attaches only after the Windows user explicitly enables read-only session discovery.",
    fields: [],
    agentWorkflow: {
        discovery:
            "The approved Agent discovers distinct MT5 installations and running terminals on the selected Windows computer. The connection is bound to one exact installation and one opaque account reference.",
        readiness:
            "Native session discovery is disabled by default. The Windows user must explicitly enable read-only discovery locally. Installation detection alone is not session or account verification.",
        authentication:
            "The Agent attaches to the already-running MT5 session without submitting a login or password. Broker credentials are never entered in the browser, sent to TTL, or stored by the Agent.",
    },
};

export default metaTrader5FormDefinition;
