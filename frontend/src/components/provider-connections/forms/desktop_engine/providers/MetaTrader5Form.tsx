import type { ProviderFormDefinition } from "../../types";

export const metaTrader5FormDefinition: ProviderFormDefinition = {
    provider: "MetaTrader 5",
    engine: "desktop_engine",
    title: "MetaTrader 5 — Secure Runtime Credentials",
    description:
        "Connect to the customer-side MetaTrader 5 terminal. Broker login details and passwords must be provisioned in the backend credential environment; TTL never asks for or stores them in the browser. The local Windows runtime discovers the installed terminal.",
    fields: [
        {
            name: "terminal_path",
            label: "Terminal Executable (optional)",
            placeholder: "Automatically discover terminal64.exe",
            description:
                "Leave blank when MT5 is installed in its standard location on the Windows acquisition runtime.",
        },
    ],
    credentialReference: {
        label: "Server-side MT5 credential reference",
        required: true,
        placeholder: "env://TTL_MT5_CREDENTIALS",
        description:
            "The backend environment variable contains a JSON bundle with login, password and server. Secrets are resolved only inside the backend; this reference is not saved in a browser draft.",
    },
};

export default metaTrader5FormDefinition;
