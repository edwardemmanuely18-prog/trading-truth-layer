import type { ProviderFormDefinition } from "../../types";

export const metaTrader4FormDefinition: ProviderFormDefinition = {
    provider: "MetaTrader 4",
    engine: "desktop_engine",

    title: "MetaTrader 4 Desktop Bridge",

    description:
        "MetaTrader 4 connects through the Trading Truth Layer Desktop Trading Engine bridge. No MT4 username, password, broker server, terminal path, or bridge endpoint is required from the user. Create the connection, download the personalized bridge, install it in MT4, then verify the paired terminal.",

    fields: [],

    emptyState: (
        <div className="rounded-2xl border border-blue-200 bg-blue-50 p-6">
            <div className="text-lg font-semibold text-slate-900">
                MT4 Bridge Setup
            </div>

            <p className="mt-2 leading-7 text-slate-600">
                MT4 broker credentials are not entered into TTL. Your
                MetaTrader 4 terminal remains responsible for broker
                authentication. After you create the Provider Connection, TTL
                generates a personalized bridge artifact for that connection.
                The connection-scoped pairing credential is embedded in the
                download, so you do not copy, paste, or edit a token manually.
            </p>

            <div className="mt-5 grid gap-3 md:grid-cols-3">
                <div className="rounded-xl bg-white p-4">
                    <div className="font-semibold text-slate-900">
                        1. Create Connection
                    </div>

                    <div className="mt-1 text-sm leading-6 text-slate-600">
                        Create this MT4 Provider Connection first. TTL provisions
                        a connection-scoped bridge credential on the server.
                    </div>
                </div>

                <div className="rounded-xl bg-white p-4">
                    <div className="font-semibold text-slate-900">
                        2. Download & Install
                    </div>

                    <div className="mt-1 text-sm leading-6 text-slate-600">
                        Download the personalized <span className="font-medium text-slate-800">TTLBridge.mq4</span>,
                        place it in MT4 <span className="font-medium text-slate-800">MQL4/Experts</span>,
                        compile it, and attach it to the intended terminal/account.
                    </div>
                </div>

                <div className="rounded-xl bg-white p-4">
                    <div className="font-semibold text-slate-900">
                        3. Verify Connection
                    </div>

                    <div className="mt-1 text-sm leading-6 text-slate-600">
                        After the bridge is attached, run the normal TTL
                        verification gates. TTL discovers the terminal,
                        account, broker, server and terminal context from the
                        authenticated MT4 session.
                    </div>
                </div>
            </div>

            <div className="mt-5 rounded-xl border border-blue-200 bg-white p-4">
                <div className="font-semibold text-slate-900">
                    No token copying required
                </div>

                <div className="mt-1 text-sm leading-6 text-slate-600">
                    TTL does not display the MT4 bridge credential in the UI.
                    The personalized bridge download already contains the
                    connection-scoped credential required for pairing.
                </div>
            </div>
        </div>
    ),
};

export default metaTrader4FormDefinition;
