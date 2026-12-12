"use client";

import {
    useEffect,
    useState,
} from "react";

import {
    useParams,
} from "next/navigation";

import Navbar from "../../../../components/Navbar";
import Link from "next/link";
import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";
import WorkspaceAccessNotice from "../../../../components/WorkspaceAccessNotice";
import { getUserFacingWorkspaceError, resolveWorkspaceAccessError, type WorkspaceAccessError } from "../../../../lib/workspace-access-messaging";


import {

    getEvidenceAcquisitionOverview,

    type EvidenceAcquisitionOverview,

} from "../../../../lib/api";


function isNetworkOrServiceFailure(error: unknown): boolean {
    if (!error || typeof error !== "object") return false;

    const record = error as {
        name?: unknown;
        message?: unknown;
        status?: unknown;
        statusCode?: unknown;
        code?: unknown;
        payload?: unknown;
    };

    const statusValue = record.status ?? record.statusCode;
    const status = typeof statusValue === "number" ? statusValue : Number.NaN;
    if (Number.isInteger(status) && status >= 500 && status <= 599) return true;

    const payload = record.payload && typeof record.payload === "object"
        ? record.payload as Record<string, unknown>
        : null;
    const code = String(payload?.code ?? record.code ?? "").trim().toLowerCase();
    if ([
        "service_unavailable",
        "upstream_service_error",
        "gateway_timeout",
        "bad_gateway",
        "internal_server_error",
    ].includes(code)) return true;

    const name = typeof record.name === "string" ? record.name : "";
    const message = typeof record.message === "string" ? record.message : "";
    return name === "TypeError" && /failed to fetch|network request failed|fetch failed|load failed/i.test(message);
}

export default function EvidenceAcquisitionOverviewPage() {

    const params = useParams();

    const workspaceId = Number(
        params.workspaceId,
    );

    const [

        overview,

        setOverview,

    ] = useState<
        EvidenceAcquisitionOverview | null
    >(null);

    const [

        loading,

        setLoading,

    ] = useState(true);

    const [accessFailure, setAccessFailure] = useState<WorkspaceAccessError | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [serviceFailure, setServiceFailure] = useState(false);
    const [loadAttempt, setLoadAttempt] = useState(0);

    function retryLoad() {
        setLoading(true);
        setOverview(null);
        setAccessFailure(null);
        setLoadError(null);
        setServiceFailure(false);
        setLoadAttempt((current) => current + 1);
    }

    useEffect(() => {
        let active = true;

        async function load() {
            setLoading(true);
            setOverview(null);
            setAccessFailure(null);
            setLoadError(null);
            setServiceFailure(false);

            try {
                const response = await getEvidenceAcquisitionOverview(workspaceId);
                if (active) setOverview(response);
            } catch (error) {
                if (!active) return;

                const access = resolveWorkspaceAccessError(error);
                const isServiceFailure = !access && isNetworkOrServiceFailure(error);
                setAccessFailure(access);
                setServiceFailure(isServiceFailure);
                setLoadError(
                    access || isServiceFailure
                        ? null
                        : getUserFacingWorkspaceError(
                            error,
                            "Evidence Acquisition could not be loaded. Please try again or contact your workspace administrator if the issue continues.",
                        ),
                );
            } finally {
                if (active) setLoading(false);
            }
        }

        if (Number.isSafeInteger(workspaceId) && workspaceId > 0) {
            void load();
        } else {
            setOverview(null);
            setAccessFailure(null);
            setServiceFailure(false);
            setLoading(false);
            setLoadError("A valid workspace could not be identified for this request.");
        }

        return () => {
            active = false;
        };
    }, [workspaceId, loadAttempt]);

    if (loading) {

        return (

            <div className="min-h-screen bg-slate-50">

                <Navbar workspaceId={workspaceId} />

                <div className="mx-auto max-w-7xl px-6 py-10">

                    Loading Evidence Acquisition Infrastructure...

                </div>

            </div>

        );

    }

    if (!overview) {

        return (

            <div className="min-h-screen bg-slate-50">

                <Navbar workspaceId={workspaceId} />

                <div className="mx-auto max-w-7xl px-6 py-10">

                    {accessFailure ? (
                        <WorkspaceAccessNotice failure={accessFailure} />
                    ) : serviceFailure ? (
                        <WorkspacePageStateBanner
                            state={{ state: "service_unavailable", onRetry: retryLoad }}
                        />
                    ) : (
                        <div role="alert" className="rounded-2xl border border-slate-200 bg-white px-5 py-4 text-sm text-slate-800 shadow-sm">
                            <h2 className="font-semibold">Evidence Acquisition could not be loaded</h2>
                            <p className="mt-2 leading-6">{loadError ?? "The request could not be completed. Please review the request and try again."}</p>
                        </div>
                    )}

                </div>

            </div>

        );

    }

    return (

        <div className="min-h-screen bg-slate-50">

            <Navbar workspaceId={workspaceId} />

            <div className="mx-auto max-w-7xl px-6 py-10">

                {/* ====================================================== */}
                {/* Hero */}
                {/* ====================================================== */}

                <div className="mb-10">

                    <div className="text-xs uppercase tracking-[0.2em] text-slate-500">
                        INSTITUTIONAL EVIDENCE ACQUISITION INFRASTRUCTURE
                    </div>

                    <h1 className="mt-2 text-5xl font-bold">
                        Evidence Acquisition
                    </h1>

                    <p className="mt-4 max-w-5xl text-slate-600 leading-7">
                        Institutional infrastructure responsible for acquiring,
                        synchronizing, normalizing and preserving canonical
                        evidences from broker gateways, desktop trading
                        platforms, financial networks and future acquisition
                        infrastructures operating across the global capital
                        markets.
                    </p>

                    <div className="mt-5 flex flex-wrap gap-3">
                        <Link
                            href={`/workspace/${workspaceId}/institutional-evidence-connectivity`}
                            className="inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800"
                        >
                            Institutional Evidence Connectivity <span aria-hidden="true">→</span>
                        </Link>
                        <span className="self-center text-xs text-slate-500">Institution topology, source authorization and capability context</span>
                    </div>

                </div>

                {/* ====================================================== */}
                {/* Operational Summary */}
                {/* ====================================================== */}

                <div className="grid gap-4 md:grid-cols-4 mb-8">

                    <MetricCard
                        title="Connected Sources"
                        value={
                            overview.summary.connected_sources
                        }
                    />

                    <MetricCard
                        title="Registered Adapters"
                        value={
                            overview.summary.registered_adapters
                        }
                    />

                    <MetricCard
                        title="Active Synchronizations"
                        value={
                            overview.summary.active_synchronizations
                        }
                    />

                    <MetricCard
                        title="Evidence Packages"
                        value={
                            overview.summary.evidence_packages
                        }
                    />

                </div>

                {/* ====================================================== */}
                {/* Runtime */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-8">

                    <h2 className="text-3xl font-semibold">

                        Runtime

                    </h2>

                    <p className="mt-2 text-slate-500">

                        Canonical runtime responsible for
                        orchestrating institutional evidence acquisition.

                    </p>

                    <div className="mt-8 grid gap-4 md:grid-cols-5">

                        <MetricCard

                            title="Runtime State"

                            value={
                                overview.runtime.state
                            }

                        />

                        <MetricCard

                            title="Registered Engines"

                            value={
                                overview.runtime.registered_engines
                            }

                        />

                        <MetricCard

                            title="Running Engines"

                            value={
                                overview.runtime.running_engines
                            }

                        />

                        <MetricCard

                            title="Connections"

                            value={
                                overview.runtime.active_connections
                            }

                        />

                        <MetricCard

                            title="Synchronization Jobs"

                            value={
                                overview.runtime.synchronization_jobs
                            }

                        />

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Core Infrastructure */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-8">

                    <h2 className="text-3xl font-semibold">
                        Core Acquisition Infrastructure
                    </h2>

                    <p className="mt-2 text-slate-500">
                        Canonical acquisition infrastructure responsible for
                        collecting evidence from trading, financial and
                        institutional providers.
                    </p>

                    <div className="mt-8 grid gap-4 lg:grid-cols-2">

                        <InfrastructureCard
                            name="Gateway Engine"
                            description={
                                overview.engines?.gateway?.registered
                                    ? overview.engines?.gateway?.healthy
                                        ? "Gateway acquisition engine is registered and healthy."
                                        : "Gateway acquisition engine is registered but unhealthy."
                                    : "Gateway acquisition capability is not available under the current workspace entitlement."
                            }
                            status={
                                !overview.engines?.gateway
                                    ? "NOT INCLUDED"
                                    : !overview.engines?.gateway?.registered
                                    ? "NOT REGISTERED"
                                    : overview.engines?.gateway?.healthy
                                        ? "READY"
                                        : "UNHEALTHY"
                            }
                        />

                        <InfrastructureCard
                            name="Desktop Trading Engine"
                            description={
                                overview.engines?.desktop?.registered
                                    ? overview.engines?.desktop?.healthy
                                        ? "Desktop trading acquisition engine is registered and healthy."
                                        : "Desktop trading acquisition engine is registered but unhealthy."
                                    : "Desktop trading acquisition capability is not available under the current workspace entitlement."
                            }
                            status={
                                !overview.engines?.desktop
                                    ? "NOT INCLUDED"
                                    : !overview.engines?.desktop?.registered
                                    ? "NOT REGISTERED"
                                    : overview.engines?.desktop?.healthy
                                        ? "READY"
                                        : "UNHEALTHY"
                            }
                        />

                        <InfrastructureCard
                            name="Financial Engine"
                            description={
                                overview.engines?.financial?.registered
                                    ? overview.engines?.financial?.healthy
                                        ? "Financial acquisition engine is registered and healthy."
                                        : "Financial acquisition engine is registered but unhealthy."
                                    : "Financial acquisition capability is not available under the current workspace entitlement."
                            }
                            status={
                                !overview.engines?.financial
                                    ? "NOT INCLUDED"
                                    : !overview.engines?.financial?.registered
                                    ? "NOT REGISTERED"
                                    : overview.engines?.financial?.healthy
                                        ? "READY"
                                        : "UNHEALTHY"
                            }
                        />

                        <InfrastructureCard
                            name="Universal Evidence Adapter"
                            description="Canonical evidence abstraction layer shared across every acquisition engine."
                            status="READY"
                        />

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Source Summary */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-8">

                    <h2 className="text-3xl font-semibold">
                        Source Summary
                    </h2>

                    <p className="mt-2 text-slate-500">

                        Operational provider registry managed
                        by the Evidence Acquisition Runtime.

                    </p>

                </div>

                <div className="mt-8 grid gap-4 md:grid-cols-5">

                    <MetricCard

                        title="Providers"

                        value={
                            overview.providers.total
                        }

                    />

                    <MetricCard

                        title="Certified"

                        value={
                            overview.providers.certified
                        }

                    />

                    <MetricCard

                        title="Active"

                        value={
                            overview.providers.active
                        }

                    />

                    <MetricCard

                        title="Synchronizing"

                        value={
                            overview.providers.synchronizing
                        }

                    />

                    <MetricCard

                        title="Failed"

                        value={
                            overview.providers.failed
                        }

                    />

                </div>

                {/* ====================================================== */}
                {/* Acquisition Topology */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-8">

                    <h2 className="text-3xl font-semibold">
                        Acquisition Topology
                    </h2>

                    <p className="mt-2 text-slate-500">
                        Canonical topology of every institutional evidence acquisition
                        engine operating inside Trading Truth Layer.
                    </p>

                    <div className="mt-8 overflow-x-auto">

                        <table className="min-w-full border-collapse">

                            <thead>

                                <tr className="border-b">

                                    <th className="py-3 text-left">
                                        Engine
                                    </th>

                                    <th className="py-3 text-left">
                                        Registered
                                    </th>

                                    <th className="py-3 text-left">
                                        Healthy
                                    </th>

                                    <th className="py-3 text-left">
                                        Responsibility
                                    </th>

                                </tr>

                            </thead>

                            <tbody>

                                <TopologyRow
                                    name="Gateway Engine"
                                    registered={overview.engines?.gateway?.registered ?? false}
                                    healthy={overview.engines?.gateway?.healthy ?? false}
                                    responsibility="Broker APIs, REST, FIX, WebSocket, gRPC"
                                />

                                <TopologyRow
                                    name="Desktop Trading Engine"
                                    registered={overview.engines?.desktop?.registered ?? false}
                                    healthy={overview.engines?.desktop?.healthy ?? false}
                                    responsibility="MT4, MT5, IBKR, cTrader, NinjaTrader"
                                />

                                <TopologyRow
                                    name="Financial Engine"
                                    registered={overview.engines?.financial?.registered ?? false}
                                    healthy={overview.engines?.financial?.healthy ?? false}
                                    responsibility="SWIFT, Banks, Custodians, Treasury"
                                />

                            </tbody>

                        </table>

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Readiness */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8">

                    <h2 className="text-3xl font-semibold">
                        Infrastructure Readiness
                    </h2>

                    <p className="mt-2 text-slate-500">
                        Operational readiness of the institutional acquisition
                        platform.
                    </p>

                    <div className="mt-8 grid gap-6 lg:grid-cols-2">

                        <InfrastructureCard
                            name="Acquisition Bridge"
                            description={
                                overview.bridge.healthy
                                    ? "Bridge operational."
                                    : "Bridge requires attention."
                            }
                            status={
                                overview.bridge.healthy
                                    ? "HEALTHY"
                                    : "OFFLINE"
                            }
                        />

                        <InfrastructureCard
                            name="Runtime"
                            description={
                                overview.runtime.state
                            }
                            status={
                                overview.runtime.state.toUpperCase()
                            }
                        />

                        <InfrastructureCard
                            name="Provider Registry"
                            description={
                                overview.providers.total > 0
                                    ? `${overview.providers.total} providers registered`
                                    : "No providers registered."
                            }
                            status={
                                overview.providers.active > 0
                                    ? "ACTIVE"
                                    : overview.providers.total > 0
                                        ? "REGISTERED"
                                        : "EMPTY"
                            }
                        />

                        <InfrastructureCard
                            name="Universal Evidence Adapter"
                            description="Canonical evidence normalization layer."
                            status="READY"
                        />

                    </div>

                </div>

            </div>

        </div>

    );

}

function MetricCard({
    title,
    value,
}: {
    title: string;
    value: string | number;
}) {

    return (

        <div className="rounded-2xl border bg-white p-6 shadow-sm">

            <div className="text-sm text-slate-500">
                {title}
            </div>

            <div className="mt-2 text-4xl font-bold">
                {value}
            </div>

        </div>

    );

}

function InfrastructureCard({
    name,
    description,
    status,
}: {
    name: string;
    description: string;
    status: string;
}) {

    return (

        <div className="rounded-2xl border bg-slate-50 p-6">

            <div className="text-lg font-semibold">
                {name}
            </div>

            <div className="mt-3 text-sm leading-6 text-slate-600">
                {description}
            </div>

            <div
                className={`mt-6 inline-flex rounded-full px-3 py-1 text-sm font-semibold ${
                    status === "READY" ||
                    status === "HEALTHY" ||
                    status === "RUNNING" ||
                    status === "ACTIVE"
                        ? "bg-green-100 text-green-700"
                        : status === "REGISTERED"
                            ? "bg-blue-100 text-blue-700"
                            : status === "NOT REGISTERED" ||
                            status === "OFFLINE" ||
                            status === "UNHEALTHY"
                                ? "bg-amber-100 text-amber-700"
                                : "bg-slate-100 text-slate-700"
                }`}
            >
                {status}
            </div>

        </div>

    );

}

function TopologyRow({

    name,

    registered,

    healthy,

    responsibility,

}:{

    name:string;

    registered:boolean;

    healthy:boolean;

    responsibility:string;

}){

    return(

        <tr className="border-b">

            <td className="py-4 font-medium">

                {name}

            </td>

            <td>

                {registered ? "YES" : "NO"}

            </td>

            <td>

                {healthy ? "HEALTHY" : "OFFLINE"}

            </td>

            <td className="text-slate-600">

                {responsibility}

            </td>

        </tr>

    );

}