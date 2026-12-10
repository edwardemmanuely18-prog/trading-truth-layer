"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { useParams } from "next/navigation";

import Navbar from "../../../../components/Navbar";
import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";
import {
    resolveEvidenceRegistryPageFailure,
    type EvidenceRegistryPageFailure,
} from "../../../../components/evidence-registry/evidenceRegistryPageState";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";

import {
    api,
    type V2EvidencePackage,
    type V2EvidencePackagePage,
} from "../../../../lib/api";

const PACKAGE_PAGE_SIZE = 25;

type PackagePagination = V2EvidencePackagePage["pagination"];
type PackageReadScope = {
    workspaceId: number;
    page: number;
};

function isObjectRecord(value: unknown): value is Record<string, unknown> {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function isNonNegativeInteger(value: unknown): value is number {
    return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function isNullableString(value: unknown): value is string | null {
    return value === null || typeof value === "string";
}

/**
 * A package page is displayable only when the server response belongs to the
 * requested workspace and page and matches the existing 25-package contract.
 */
function isValidPackagePageResponse(
    value: unknown,
    requestedWorkspaceId: number,
    requestedPage: number,
): value is V2EvidencePackagePage {
    if (!isObjectRecord(value) || value.workspace_id !== requestedWorkspaceId) return false;
    if (!Array.isArray(value.packages) || !isObjectRecord(value.pagination)) return false;

    const pagination = value.pagination;
    if (
        pagination.page !== requestedPage ||
        pagination.page_size !== PACKAGE_PAGE_SIZE ||
        !isNonNegativeInteger(pagination.total_packages) ||
        !isNonNegativeInteger(pagination.total_pages) ||
        typeof pagination.has_previous !== "boolean" ||
        typeof pagination.has_next !== "boolean"
    ) {
        return false;
    }

    if (value.packages.length > PACKAGE_PAGE_SIZE) return false;

    return value.packages.every((item) =>
        isObjectRecord(item) &&
        typeof item.synchronization_batch === "string" &&
        item.synchronization_batch.trim().length > 0 &&
        isNonNegativeInteger(item.record_count) &&
        isNullableString(item.synchronization_session) &&
        isNullableString(item.provider_name) &&
        isNullableString(item.provider_platform) &&
        isNullableString(item.broker_account_id) &&
        isNullableString(item.first_registered_at) &&
        isNullableString(item.last_registered_at),
    );
}

function formatDate(
    value: string | null,
    timezone: string,
    locale: string,
    dateFormat: string,
) {
    if (!value) return "—";
    return formatWorkspaceDateTime(
        value,
        timezone,
        { dateStyle: "medium", timeStyle: "short" },
        locale,
        dateFormat,
    );
}

function displayValue(value: unknown) {
    if (value === null || value === undefined || value === "") return "—";
    return String(value);
}

function EvidencePackagesFailureNotice({
    failure,
    onRetry,
}: {
    failure: EvidenceRegistryPageFailure;
    onRetry: () => void;
}) {
    if (failure.kind === "authorization") {
        return (
            <WorkspacePageStateBanner
                state={{ state: "authorization_restricted" }}
                context={failure.context}
            />
        );
    }

    if (failure.kind === "plan") {
        return (
            <WorkspacePageStateBanner
                state={{ state: "plan_unavailable" }}
                context={failure.context}
            />
        );
    }

    if (failure.kind === "service") {
        return (
            <WorkspacePageStateBanner
                state={{
                    state: "service_unavailable",
                    onRetry,
                    nextStep: "Retry loading this Evidence Packages page.",
                }}
                context={failure.context}
            />
        );
    }

    return (
        <section
            role="status"
            aria-live="polite"
            data-evidence-registry-neutral="packages"
            className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-slate-800"
        >
            <h2 className="text-sm font-semibold">Package registry response not verified</h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">{failure.context}</p>
        </section>
    );
}

export default function EvidencePackagesPage() {
    const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
    const params = useParams<{ workspaceId: string }>();
    const workspaceId = Number(params.workspaceId);

    const [packages, setPackages] = useState<V2EvidencePackage[]>([]);
    const [pagination, setPagination] = useState<PackagePagination | null>(null);
    const [snapshotScope, setSnapshotScope] = useState<PackageReadScope | null>(null);
    const snapshotScopeRef = useRef<string | null>(null);

    const [page, setPage] = useState(1);
    const [loading, setLoading] = useState(true);
    const [pageFailure, setPageFailure] = useState<EvidenceRegistryPageFailure | null>(null);
    const [pageFailureScope, setPageFailureScope] = useState<string | null>(null);
    const [workspaceProblem, setWorkspaceProblem] = useState<string | null>(null);
    const requestSequenceRef = useRef(0);

    const currentScopeKey = `${workspaceId}:${page}`;

    const clearSnapshot = useCallback(() => {
        snapshotScopeRef.current = null;
        setPackages([]);
        setPagination(null);
        setSnapshotScope(null);
    }, []);

    const loadPackages = useCallback(async (requestedPage: number) => {
        const requestId = ++requestSequenceRef.current;
        const requestedScopeKey = `${workspaceId}:${requestedPage}`;
        const sameSnapshotScope = snapshotScopeRef.current === requestedScopeKey;

        setPage(requestedPage);
        setLoading(true);

        if (!sameSnapshotScope) {
            clearSnapshot();
            setPageFailure(null);
            setPageFailureScope(null);
        }

        try {
            const response = await api.getV2EvidencePackagesPage(
                workspaceId,
                requestedPage,
                PACKAGE_PAGE_SIZE,
            );

            if (requestId !== requestSequenceRef.current) return;

            if (!isValidPackagePageResponse(response, workspaceId, requestedPage)) {
                setPageFailure({
                    kind: "neutral",
                    context: "The Evidence Registry returned a package page that did not match the requested workspace, page, or expected package structure. Package data remains hidden until the response can be verified.",
                });
                setPageFailureScope(requestedScopeKey);
                clearSnapshot();
                return;
            }

            setPackages(response.packages);
            setPagination(response.pagination);
            setSnapshotScope({ workspaceId, page: requestedPage });
            snapshotScopeRef.current = requestedScopeKey;
            setPageFailure(null);
            setPageFailureScope(null);
        } catch (error) {
            if (requestId !== requestSequenceRef.current) return;
            console.error(error);
            const failure = resolveEvidenceRegistryPageFailure(error);
            setPageFailure(failure);
            setPageFailureScope(requestedScopeKey);

            // Preserve a snapshot only for a transient failure of this exact
            // workspace/page request. All other failure classes invalidate it.
            if (failure.kind !== "service" || !sameSnapshotScope) {
                clearSnapshot();
            }
        } finally {
            if (requestId === requestSequenceRef.current) setLoading(false);
        }
    }, [workspaceId, clearSnapshot]);

    useEffect(() => {
        requestSequenceRef.current += 1;
        snapshotScopeRef.current = null;
        setPackages([]);
        setPagination(null);
        setSnapshotScope(null);
        setPageFailure(null);
        setPageFailureScope(null);
        setPage(1);

        if (!Number.isInteger(workspaceId) || workspaceId <= 0) {
            setWorkspaceProblem("The workspace identifier is invalid. Open Evidence Packages from a valid workspace.");
            setLoading(false);
            return () => {
                requestSequenceRef.current += 1;
            };
        }

        setWorkspaceProblem(null);
        void loadPackages(1);

        return () => {
            // Discard late responses after a workspace change or unmount.
            requestSequenceRef.current += 1;
        };
    }, [workspaceId, loadPackages]);

    const hasCurrentSnapshot =
        snapshotScope?.workspaceId === workspaceId &&
        snapshotScope?.page === page &&
        pagination !== null;
    const visiblePackages = hasCurrentSnapshot ? packages : [];
    const visiblePagination = hasCurrentSnapshot ? pagination : null;
    const visibleFailure = pageFailureScope === currentScopeKey ? pageFailure : null;

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar workspaceId={workspaceId} />

            <main className="mx-auto max-w-7xl px-6 py-10">
                <div className="mb-8">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                        Evidence Registry
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-6">
                        <div>
                            <h1 className="text-4xl font-bold text-slate-950">
                                Synchronization Packages
                            </h1>

                            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
                                Institutional synchronization-backed evidence
                                packages grouped by canonical synchronization
                                batch for controlled inspection, audit, and
                                downstream verification workflows.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={() => void loadPackages(page)}
                            disabled={loading || Boolean(workspaceProblem)}
                            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            <RefreshCw className={loading ? "h-4 w-4 animate-spin" : "h-4 w-4"} />
                            Refresh
                        </button>
                    </div>
                </div>

                {workspaceProblem && (
                    <section role="status" aria-live="polite" className="mb-6 rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4">
                        <div className="text-sm font-semibold text-slate-800">Workspace context not verified</div>
                        <p className="mt-1 text-sm text-slate-600">{workspaceProblem}</p>
                    </section>
                )}

                {visibleFailure && (
                    <div className="mb-6">
                        <EvidencePackagesFailureNotice
                            failure={visibleFailure}
                            onRetry={() => void loadPackages(page)}
                        />
                        {visibleFailure.kind === "service" && hasCurrentSnapshot && (
                            <p className="mt-2 text-xs text-slate-500">
                                Showing the last successfully retrieved package page for this workspace and page.
                            </p>
                        )}
                    </div>
                )}

                <section className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
                    <div className="px-6 py-6">
                        <div className="mb-5">
                            <div className="text-sm font-semibold text-slate-950">
                                Synchronization Packages
                            </div>

                            <div className="mt-1 text-xs text-slate-500">
                                {visiblePagination?.total_packages.toLocaleString() ?? "—"}{" "}
                                package{visiblePagination?.total_packages === 1 ? "" : "s"}
                            </div>
                        </div>

                        <div className="mb-5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm leading-6 text-slate-600">
                            Each package below represents a canonical
                            synchronization batch containing evidence
                            registered during the same acquisition cycle.
                            Package governance classifications such as
                            verification, investigation, or reporting are
                            not yet assigned by the registry.
                        </div>

                        {loading && !hasCurrentSnapshot ? (
                            <div className="py-16 text-center text-sm text-slate-500">
                                Loading evidence packages...
                            </div>
                        ) : !hasCurrentSnapshot ? (
                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-16 text-center">
                                <div className="text-sm font-semibold text-slate-900">
                                    Package data not yet verified
                                </div>
                                <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">
                                    The registry has not returned a verified package page for this workspace and page. An empty registry will be shown only after a valid response confirms it.
                                </p>
                            </div>
                        ) : visiblePackages.length === 0 ? (
                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-16 text-center">
                                <div className="text-sm font-semibold text-slate-900">
                                    No synchronization packages found
                                </div>
                                <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">
                                    No synchronization batch with registered
                                    canonical evidence has been found for this
                                    workspace.
                                </p>
                            </div>
                        ) : (
                            <div className="overflow-x-auto rounded-xl border border-slate-200">
                                <table className="min-w-full">
                                    <thead className="bg-slate-50">
                                        <tr className="border-b border-slate-200">
                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Synchronization Batch
                                            </th>
                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Provider
                                            </th>
                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Account
                                            </th>
                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Evidence
                                            </th>
                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Session
                                            </th>
                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Latest Registered
                                            </th>
                                        </tr>
                                    </thead>

                                    <tbody>
                                        {visiblePackages.map((item) => (
                                            <tr
                                                key={item.synchronization_batch}
                                                className="border-b border-slate-100 last:border-b-0 hover:bg-slate-50"
                                            >
                                                <td className="px-5 py-4">
                                                    <div className="font-mono text-xs font-semibold text-slate-900">
                                                        {item.synchronization_batch}
                                                    </div>
                                                </td>
                                                <td className="px-5 py-4">
                                                    <div className="text-sm font-semibold text-slate-900">
                                                        {displayValue(item.provider_name)}
                                                    </div>
                                                    <div className="mt-1 text-xs text-slate-500">
                                                        {displayValue(item.provider_platform)}
                                                    </div>
                                                </td>
                                                <td className="px-5 py-4 font-mono text-xs text-slate-700">
                                                    {displayValue(item.broker_account_id)}
                                                </td>
                                                <td className="px-5 py-4">
                                                    <span className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700">
                                                        {item.record_count} records
                                                    </span>
                                                </td>
                                                <td className="px-5 py-4 font-mono text-[11px] text-slate-600">
                                                    {displayValue(item.synchronization_session)}
                                                </td>
                                                <td className="px-5 py-4 whitespace-nowrap text-xs text-slate-600">
                                                    {formatDate(
                                                        item.last_registered_at,
                                                        workspaceTimezone,
                                                        workspaceLocale,
                                                        workspaceDateFormat,
                                                    )}
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </div>
                </section>

                {visiblePagination && visiblePagination.total_pages > 1 && (
                    <div className="mt-5 flex items-center justify-between border-t border-slate-200 pt-4">
                        <div className="text-xs text-slate-500">
                            Page {visiblePagination.page} of {visiblePagination.total_pages} · {visiblePagination.total_packages.toLocaleString()} packages
                        </div>

                        <div className="flex gap-2">
                            <button
                                type="button"
                                disabled={loading || !visiblePagination.has_previous}
                                onClick={() => void loadPackages(visiblePagination.page - 1)}
                                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-40"
                            >
                                Previous
                            </button>
                            <button
                                type="button"
                                disabled={loading || !visiblePagination.has_next}
                                onClick={() => void loadPackages(visiblePagination.page + 1)}
                                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-40"
                            >
                                Next
                            </button>
                        </div>
                    </div>
                )}
            </main>
        </div>
    );
}
