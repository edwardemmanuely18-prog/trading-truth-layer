import type { ProviderFormDefinition } from "../../types";

export const multiChartsFormDefinition: ProviderFormDefinition = {
    provider: "MultiCharts",
    engine: "desktop_engine",
    title: "MultiCharts Desktop Connection",
    description:
        "Connect through the TTL MultiCharts native desktop bridge. TTL manages the local bridge endpoint automatically. Specify the native MultiCharts account when more than one account is available.",
    fields: [
        {
            name: "account_id",
            label: "MultiCharts Account ID",
            placeholder: "Enter the native MultiCharts account ID",
            required: true,
            description:
                "Use the exact account identifier exposed by the active MultiCharts trading profile. A separate TTL connection should be created for each account you want to synchronize.",
        },
    ],
};

export default multiChartsFormDefinition;
