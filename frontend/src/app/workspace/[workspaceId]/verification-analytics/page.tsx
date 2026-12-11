"use client";

import { use } from "react";
import { useEffect, useState } from "react";

import {
    useRouter,
} from "next/navigation";

import Navbar from "../../../../components/Navbar";
import WorkspaceRequestFailureNotice from "../../../../components/WorkspaceRequestFailureNotice";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTimeWithPreferences } from "../../../../lib/workspace-time";

import {
  getVerificationAnalytics,
} from "../../../../lib/api";

type Props = {
  params: Promise<{
    workspaceId: string;
  }>;
};

export default function Page(
  { params }: Props
) {

  const resolvedParams =
    use(params);

  const workspaceId =
    Number(
      resolvedParams.workspaceId
    );

  const router = useRouter();
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const workspaceDatePreferences = { timezone, locale: locale || "en-US", dateFormat };

  const [data, setData] =
    useState<any>(null);

  const [loading, setLoading] =
    useState(true);

  const [requestFailure, setRequestFailure] = useState<unknown>(null);

  const [feedLimit, setFeedLimit] =
    useState(20);

  useEffect(() => {

    async function load() {

      setRequestFailure(null);

      try {

        const response =
          await getVerificationAnalytics(
            workspaceId
          );

        setData(response);

      } catch (err: any) {

          if (
              err?.payload?.code === "page_locked" ||
              err?.payload?.upgrade_required === true
          ) {
              router.replace(`/workspace/${workspaceId}/billing?upgrade=true`);
              return;
          }

          setRequestFailure(err);

      } finally {

          setLoading(false);

      }

    }

    if (!Number.isNaN(workspaceId)) {

      load();

    }

  }, [workspaceId]);

  if (requestFailure) {
    return (
      <div className="min-h-screen bg-slate-50">
        <Navbar />
        <main className="mx-auto max-w-7xl px-6 py-10">
          <WorkspaceRequestFailureNotice error={requestFailure} areaLabel="Verification Analytics" />
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50">

      <Navbar />

      <div className="mx-auto max-w-7xl px-6 py-10">

        <div className="mb-8">

          <div className="text-xs uppercase tracking-widest text-slate-500">
            Trust Intelligence
          </div>

          <h1 className="mt-2 text-4xl font-bold">
            Verification Analytics
          </h1>

          <p className="mt-3 text-slate-600">
            Institutional visibility into
            workspace verification coverage,
            claim lifecycle progression,
            verification governance,
            publication readiness,
            and Trading Verification System (TVS)
            adoption across the workspace.
          </p>

        </div>

        {loading && (

          <div className="rounded-xl border bg-white p-6">
            Loading verification analytics...
          </div>

        )}

        {!loading && data && (

          <>

            {/* KPI CARDS */}

            <div className="mb-8 grid gap-4 md:grid-cols-3 xl:grid-cols-6">

              <div className="rounded-xl border bg-white p-5">
                <div className="text-sm text-slate-500">
                  Total Claims
                </div>
                <div className="mt-2 text-3xl font-bold">
                  {data.lifecycle.draft +
                   data.lifecycle.verified +
                   data.lifecycle.published +
                   data.lifecycle.locked}
                </div>
              </div>

              <div className="rounded-xl border bg-white p-5">
                <div className="text-sm text-slate-500">
                  Draft Claims
                </div>
                <div className="mt-2 text-3xl font-bold">
                  {data.lifecycle.draft}
                </div>
              </div>

              <div className="rounded-xl border bg-white p-5">
                <div className="text-sm text-slate-500">
                  Verified Claims
                </div>
                <div className="mt-2 text-3xl font-bold">
                  {data.lifecycle.verified}
                </div>
              </div>

              <div className="rounded-xl border bg-white p-5">
                <div className="text-sm text-slate-500">
                  Published Claims
                </div>
                <div className="mt-2 text-3xl font-bold">
                  {data.lifecycle.published}
                </div>
              </div>

              <div className="rounded-xl border bg-white p-5">
                <div className="text-sm text-slate-500">
                  Locked Claims
                </div>
                <div className="mt-2 text-3xl font-bold">
                  {data.lifecycle.locked}
                </div>
              </div>

              <div className="rounded-xl border bg-white p-5">
                <div className="text-sm text-slate-500">
                  Verification Coverage
                </div>
                <div className="mt-2 text-3xl font-bold">
                  {data.coverage.verification}%
                </div>
              </div>

            </div>

            {/* DISTRIBUTIONS */}

            <div className="mb-8 grid gap-6 lg:grid-cols-2">

              <div className="rounded-xl border bg-white p-6">

                <h2 className="text-xl font-semibold">
                  Lifecycle Distribution
                </h2>

                <div className="mt-6 space-y-4">

                  <div className="flex justify-between">
                    <span>Draft</span>
                    <span className="font-semibold">
                      {data.lifecycle.draft}
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span>Verified</span>
                    <span className="font-semibold">
                      {data.lifecycle.verified}
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span>Published</span>
                    <span className="font-semibold">
                      {data.lifecycle.published}
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span>Locked</span>
                    <span className="font-semibold">
                      {data.lifecycle.locked}
                    </span>
                  </div>

                </div>

              </div>

              <div className="rounded-xl border bg-white p-6">

                <h2 className="text-xl font-semibold">
                  Visibility Distribution
                </h2>

                <div className="mt-6 space-y-4">

                  <div className="flex justify-between">
                    <span>Public Claims</span>
                    <span className="font-semibold">
                      {data.visibility.public}
                    </span>
                  </div>

                  <div className="flex justify-between">
                    <span>Private Claims</span>
                    <span className="font-semibold">
                      {data.visibility.private}
                    </span>
                  </div>

                </div>

              </div>

            </div>

            {/* ACTIVITY FEED */}

            <div className="rounded-xl border bg-white overflow-hidden">

              <div className="border-b px-6 py-4">

                <h2 className="text-xl font-semibold">
                  Verification Activity Feed
                </h2>

              </div>

              <div className="max-h-[420px] overflow-y-auto">

              <table className="w-full">

                <thead className="sticky top-0 bg-slate-100 z-10">

                  <tr>

                    <th className="p-4 text-left">
                      Claim
                    </th>

                    <th className="p-4 text-left">
                      Status
                    </th>

                    <th className="p-4 text-left">
                      Visibility
                    </th>

                    <th className="p-4 text-left">
                      Verified
                    </th>

                    <th className="p-4 text-left">
                      Published
                    </th>

                    <th className="p-4 text-left">
                      Locked
                    </th>

                  </tr>

                </thead>

                <tbody>

                  {[...data.claims]
                      .sort(
                          (a, b) =>
                              new Date(
                                  b.locked_at ??
                                  b.published_at ??
                                  b.verified_at ??
                                  0
                              ).getTime()
                              -
                              new Date(
                                  a.locked_at ??
                                  a.published_at ??
                                  a.verified_at ??
                                  0
                              ).getTime()
                      )
                      .slice(0, feedLimit)
                      .map(
                    (event: any) => (

                      <tr
                        key={event.id}
                        className="border-t"
                      >

                        <td className="p-4">
                          {event.name}
                        </td>

                        <td className="p-4">
                          {event.status}
                        </td>

                        <td className="p-4">
                          {event.visibility}
                        </td>

                        <td className="p-4">
                          {event.verified_at
                            ? formatWorkspaceDateTimeWithPreferences(
                                event.verified_at,
                                workspaceDatePreferences,
                                { year: "numeric", month: "short", day: "2-digit" },
                              )
                            : "-"}
                        </td>

                        <td className="p-4">
                          {event.published_at
                            ? formatWorkspaceDateTimeWithPreferences(
                                event.published_at,
                                workspaceDatePreferences,
                                { year: "numeric", month: "short", day: "2-digit" },
                              )
                            : "-"}
                        </td>

                        <td className="p-4">
                          {event.locked_at
                            ? formatWorkspaceDateTimeWithPreferences(
                                event.locked_at,
                                workspaceDatePreferences,
                                { year: "numeric", month: "short", day: "2-digit" },
                              )
                            : "-"}
                        </td>

                      </tr>

                    )
                  )}

                </tbody>

              </table>

              </div>

              {data.claims?.length >
                feedLimit && (

                <div className="border-t p-4">

                  <button
                    onClick={() =>
                      setFeedLimit(
                        prev => prev + 20
                      )
                    }
                    className="rounded-lg border px-4 py-2"
                  >
                    Load More
                  </button>

                </div>

              )}

            </div>

          </>

        )}

      </div>

    </div>
  );
}