import type { ProviderFormDefinition } from "../../types";

export const multiChartsFormDefinition: ProviderFormDefinition = {
    provider: "MultiCharts",
    engine: "desktop_engine",

    title: "MultiCharts Desktop Bridge",

    description:
        "Connect Trading Truth Layer to MultiCharts through the native MultiCharts .NET bridge. TTL automatically discovers the connected terminal, broker, server and account information.",

    fields: [],
};

export default multiChartsFormDefinition;