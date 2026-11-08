"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8001";
const TOKEN_STORAGE_KEY = "ttl_access_token";

type GovernanceRecord = {
  id: number;
  record_type: string;
  status: string;
  actor_id?: string | null;
  title?: string | null;
  summary: string;
  reason?: string | null;
  outcome?: string | null;
  parent_record_id?: number | null;
  record_hash?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  resolved_at?: string | null;
  payload?: Record<string, unknown>;
};

type GovernanceHistory = {
  materialization_status: string;
  record_count: number;
  generated_at?: string;
  audit_timeline: GovernanceRecord[];
  reviews: GovernanceRecord[];
  disputes: GovernanceRecord[];
  challenges: GovernanceRecord[];
  approvals: GovernanceRecord[];
};

type FormType =
  | "reviews"
  | "disputes"
  | "challenges"
  | "approvals";

const REVIEW_ASSESSMENTS = [
  ["SUPPORTS_CLAIM", "Supports claim"],
  ["PARTIALLY_SUPPORTS_CLAIM", "Partially supports claim"],
  ["INCONCLUSIVE", "Inconclusive"],
  ["PARTIALLY_CONTRADICTS_CLAIM", "Partially contradicts claim"],
  ["CONTRADICTS_CLAIM", "Contradicts claim"],
] as const;

function token() {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

function formatApiDetail(detail: unknown): string {
  if (typeof detail === "string" && detail.trim()) {
    return detail.trim();
  }

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object") {
          const record = item as Record<string, unknown>;
          const message =
            typeof record.msg === "string"
              ? record.msg
              : typeof record.message === "string"
                ? record.message
                : null;
          const location = Array.isArray(record.loc)
            ? record.loc.filter(Boolean).join(" → ")
            : null;

          if (message && location) return `${location}: ${message}`;
          if (message) return message;
        }
        return null;
      })
      .filter((item): item is string => Boolean(item));

    if (messages.length) return messages.join("; ");
  }

  if (detail && typeof detail === "object") {
    try {
      return JSON.stringify(detail);
    } catch {
      return "The server returned a structured error.";
    }
  }

  return detail == null || detail === ""
    ? "The server rejected the request."
    : String(detail);
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const accessToken = token();

  const response = await fetch(
    `${API_BASE_URL}${path}`,
    {
      ...init,
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        ...(accessToken
          ? { Authorization: `Bearer ${accessToken}` }
          : {}),
        ...(init?.headers ?? {}),
      },
    },
  );

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (!response.ok) {
    const detail =
      typeof body === "object" &&
      body !== null &&
      "detail" in body
        ? (body as { detail?: unknown }).detail
        : undefined;

    throw new Error(
      formatApiDetail(detail ?? `Request failed (${response.status})`),
    );
  }

  return body as T;
}

function label(value: string) {
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatMetadataValue(value: string): string {
  return value.replace(/_/g, " ");
}

function formatDate(value?: string | null) {
  if (!value) return "Not available";

  const date = new Date(value);

  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(
        "en-GB",
        {
          dateStyle: "medium",
          timeStyle: "short",
          timeZone: "Africa/Nairobi",
        },
      ).format(date);
}

export default function ClaimGovernancePage() {
  const params = useParams<{ workspaceId: string }>();
  const search = useSearchParams();

  const workspaceId = Number(params.workspaceId);
  const claimId = Number(search.get("claim_id"));
  const version = Number(search.get("version_number"));
  const claimType = search.get("claim_type") ?? "";
  const hasGovernanceContext =
    workspaceId > 0 && claimId > 0 && version > 0;

  const [history, setHistory] =
    useState<GovernanceHistory | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");

  const query = useMemo(
    () =>
      `version_number=${encodeURIComponent(
        String(version),
      )}`,
    [version],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError("");

    try {
      const data =
        await request<GovernanceHistory>(
          `/api/workspaces/${workspaceId}/claims/${claimId}/ucs/governance/history?${query}`,
        );

      setHistory(data);
    } catch (e) {
      setError(
        e instanceof Error ? e.message : String(e),
      );
    } finally {
      setLoading(false);
    }
  }, [workspaceId, claimId, query]);

  useEffect(() => {
    if (hasGovernanceContext) {
      void load();
      return;
    }

    setLoading(false);
    setHistory(null);
    setError(
      "Governance context is missing. Open Claim Governance from a specific claim/version so claim_id and version_number are preserved in the URL.",
    );
  }, [
    hasGovernanceContext,
    load,
  ]);

  async function rematerialize() {
    if (!hasGovernanceContext) {
      setError(
        "A valid workspace, claim and version are required. Open Governance from the target claim/version first.",
      );
      return;
    }

    if (!claimType.trim()) {
      setError(
        "Claim type is missing from the Governance context. Re-open Governance from the target claim.",
      );
      return;
    }

    setBusy("materialize");
    setNotice("");
    setError("");

    try {
      await request(
        `/api/workspaces/${workspaceId}/claims/${claimId}/ucs/materialize?claim_type=${encodeURIComponent(
          claimType,
        )}&version_number=${encodeURIComponent(
          String(version),
        )}`,
        { method: "POST" },
      );

      setNotice(
        "Plane B rematerialized. TVS now reflects the persisted governance state.",
      );

      await load();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : String(e),
      );
    } finally {
      setBusy("");
    }
  }

  async function submit(
    event: FormEvent<HTMLFormElement>,
    type: FormType,
  ) {
    event.preventDefault();

    if (!hasGovernanceContext) {
      setError(
        "This Governance form is not attached to a valid claim/version. Re-open it from the target claim before submitting.",
      );
      return;
    }

    if (!claimType.trim()) {
      setError(
        "Claim type is missing from the Governance context. Re-open it from the target claim.",
      );
      return;
    }

    const formElement = event.currentTarget;

    const form = new FormData(
      formElement,
    );

    setBusy(type);
    setNotice("");
    setError("");

    try {
      const summary = String(
        form.get("summary") ?? "",
      ).trim();

      if (!summary) {
        throw new Error(
          "A governance summary is required.",
        );
      }

      const statusValue = String(
        form.get("status") ?? "",
      ).trim();

      const structuredPayload: Record<
        string,
        unknown
      > = {};

      const personName = String(
        form.get("person_name") ?? "",
      ).trim();

      const personTitle = String(
        form.get("person_title") ?? "",
      ).trim();

      const organization = String(
        form.get("organization") ?? "",
      ).trim();

      if (
        personName ||
        personTitle ||
        organization
      ) {
        structuredPayload.actor_identity = {
          name: personName || null,
          title: personTitle || null,
          organization:
            organization || null,
        };
      }

      const payload: Record<
        string,
        unknown
      > = {
        title:
          String(form.get("title") ?? "").trim() ||
          null,
        summary,
        reason:
          String(form.get("reason") ?? "").trim() ||
          null,
        outcome:
          String(form.get("outcome") ?? "").trim() ||
          null,
        payload: {
          ...structuredPayload,
          claim_type: claimType,
          version_number: version,
        },
      };

      if (type !== "reviews" && statusValue) {
        payload.status = statusValue;
      }

      if (type === "reviews") {
        const assessment = String(
          form.get("assessment") ?? "",
        ).trim().toUpperCase().replace(/-/g, "_").replace(/\s+/g, "_");

        const confidenceRaw = String(
          form.get("confidence") ?? "",
        ).trim();

        const reviewerType = String(
          form.get("reviewer_type") ?? "",
        ).trim();

        const independenceStatus = String(
          form.get("independence_status") ?? "",
        ).trim();

        const allowedAssessments = new Set([
          "SUPPORTS_CLAIM",
          "PARTIALLY_SUPPORTS_CLAIM",
          "INCONCLUSIVE",
          "PARTIALLY_CONTRADICTS_CLAIM",
          "CONTRADICTS_CLAIM",
        ]);

        const assessmentAliases: Record<string, string> = {
          SUPPORTS: "SUPPORTS_CLAIM",
          PARTIALLY_SUPPORTS: "PARTIALLY_SUPPORTS_CLAIM",
          INCONCLUSIVE: "INCONCLUSIVE",
          PARTIALLY_CONTRADICTS: "PARTIALLY_CONTRADICTS_CLAIM",
          CONTRADICTS: "CONTRADICTS_CLAIM",
        };

        const canonicalAssessment =
          assessmentAliases[assessment] ?? assessment;

        if (!allowedAssessments.has(canonicalAssessment)) {
          throw new Error(
            "Review assessment must be one of: SUPPORTS_CLAIM, PARTIALLY_SUPPORTS_CLAIM, INCONCLUSIVE, PARTIALLY_CONTRADICTS_CLAIM, CONTRADICTS_CLAIM.",
          );
        }

        const confidence = Number(confidenceRaw);

        if (
          !Number.isFinite(confidence) ||
          confidence < 0 ||
          confidence > 100
        ) {
          throw new Error(
            "Review confidence must be between 0 and 100.",
          );
        }

        if (!personName) {
          throw new Error(
            "Reviewer name is required.",
          );
        }

        if (!personTitle) {
          throw new Error(
            "Reviewer professional title is required.",
          );
        }

        // The backend UCSClaimGovernanceRequest expects structured review
        // fields at the request root. Keep the nested payload for canonical
        // persistence context, but also send the authoritative request fields
        // where the API contract reads them.
        payload.assessment = canonicalAssessment;
        payload.confidence = confidence;
        payload.person_name = personName;
        payload.person_title = personTitle;
        payload.organization = organization || null;
        payload.reviewer_type = reviewerType || null;
        payload.independence_status = independenceStatus || null;

        payload.payload = {
          ...structuredPayload,
          claim_type: claimType,
          version_number: version,
          review: {
            assessment: canonicalAssessment,
            confidence,
            reviewer: {
              name: personName,
              title: personTitle,
              organization: organization || null,
              type: reviewerType || null,
              independence_status: independenceStatus || null,
            },
          },
        };
      }

      if (!personName) {
        throw new Error(
          `${label(type.slice(0, -1))} name is required.`,
        );
      }

      if (!personTitle) {
        throw new Error(
          `${label(type.slice(0, -1))} professional title is required.`,
        );
      }

      if (
        type !== "reviews" &&
        !statusValue
      ) {
        throw new Error(
          `${label(type.slice(0, -1))} status is required.`,
        );
      }

      const createdRecord = await request<{
        id?: number;
        status?: string;
      }>(
        `/api/workspaces/${workspaceId}/claims/${claimId}/ucs/governance/${type}?${query}`,
        {
          method: "POST",
          body: JSON.stringify(payload),
        },
      );

      const recordLabel = createdRecord.id
        ? `Record #${createdRecord.id}`
        : "The governance record";

      setNotice(
        `${label(type.slice(0, -1))} recorded successfully. ${recordLabel} is persisted for claim #${claimId}, version ${version}. Rematerializing Plane B…`,
      );

      // Governance is an active input to TVS. Confirm persistence first, then
      // independently rematerialize Plane B so a rematerialization failure
      // cannot erase the operator's confirmation that the record was saved.
      setBusy("rematerialize-after-change");

      let rematerializationSucceeded = false;

      try {
        await request(
          `/api/workspaces/${workspaceId}/claims/${claimId}/ucs/materialize?claim_type=${encodeURIComponent(
            claimType,
          )}&version_number=${encodeURIComponent(
            String(version),
          )}`,
          { method: "POST" },
        );

        rematerializationSucceeded = true;
        setNotice(
          `${label(type.slice(0, -1))} recorded successfully. Plane B rematerialized and TVS now reflects the updated governance state.`,
        );
      } catch (rematerializationError) {
        setError(
          rematerializationError instanceof Error
            ? `The governance record was saved, but Plane B rematerialization failed: ${rematerializationError.message}`
            : `The governance record was saved, but Plane B rematerialization failed: ${formatApiDetail(rematerializationError)}`,
        );
      }

      if (rematerializationSucceeded) {
        formElement.reset();
      }

      await load();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : String(e),
      );
    } finally {
      setBusy("");
    }
  }

  const sections: Array<{
    type: FormType;
    title: string;
    description: string;
  }> = [
    {
      type: "reviews",
      title: "Independent Review",
      description:
        "Record an explicit institutional assessment, confidence and reviewer identity. The narrative explains the determination but does not determine its score.",
    },
    {
      type: "disputes",
      title: "Claim Dispute",
      description:
        "Record a formal dispute. Active unresolved disputes reduce Dispute Resolution; resolution removes that active penalty.",
    },
    {
      type: "challenges",
      title: "Claim Challenge",
      description:
        "Record a formal challenge. Active challenges reduce Governance until they are resolved, rejected or withdrawn.",
    },
    {
      type: "approvals",
      title: "Claim Approval",
      description:
        "Record a governance approval decision. APPROVED decisions remain explicit governance records; TVS consumes governed state but the browser does not calculate verification scores.",
    },
  ];

  return (
    <main className="min-h-screen bg-slate-50 px-5 py-8 text-slate-950">
      <div className="mx-auto max-w-7xl space-y-7">
        <header className="rounded-3xl border border-slate-300 bg-white p-7 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-5">
            <div>
              <div className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-500">
                Claim Operations
              </div>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight">
                Claim Governance
              </h1>
              <p className="mt-3 max-w-4xl text-sm leading-7 text-slate-600">
                Governance records are canonical inputs to TVS. Structured
                approvals, challenges, disputes and independent reviews are
                persisted against one claim/version and rematerialized into
                Plane B before TVS recalculates the affected components.
              </p>
            </div>

            <Link
              href={`/workspace/${workspaceId}/ucs/${claimId}?claim_type=${encodeURIComponent(
                claimType,
              )}&version_number=${version}`}
              className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
            >
              Back to Claim
            </Link>
          </div>

          <div className="mt-5 grid gap-3 md:grid-cols-4">
            <Info
              label="Claim"
              value={claimId > 0 ? `#${claimId}` : "Not supplied"}
            />
            <Info
              label="Type"
              value={
                claimType
                  ? formatMetadataValue(claimType)
                  : "Not supplied"
              }
            />
            <Info
              label="Version"
              value={
                version > 0 ? String(version) : "Not supplied"
              }
            />
            <Info
              label="History State"
              value={
                history?.materialization_status
                  ? formatMetadataValue(history.materialization_status)
                  : (hasGovernanceContext ? "Loading" : "Context required")
              }
            />
          </div>
        </header>

        {notice ? (
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm font-semibold text-emerald-900">
            {notice}
          </div>
        ) : null}

        {error ? (
          <div className="rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900">
            {error}
          </div>
        ) : null}

        {!hasGovernanceContext ? (
          <section className="rounded-3xl border border-amber-200 bg-amber-50 p-5 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-[0.16em] text-amber-900">
              Governance Context Required
            </div>
            <p className="mt-2 max-w-4xl text-sm leading-6 text-amber-950">
              This page must be opened for a specific claim and version. The current URL does not contain the canonical claim_id and version_number context required for governance persistence.
            </p>
            <div className="mt-4 flex flex-wrap gap-2 text-xs font-medium uppercase tracking-[0.1em] text-amber-900">
              <span className="rounded-full border border-amber-300 bg-white px-3 py-1.5">Workspace: {workspaceId > 0 ? workspaceId : "Not supplied"}</span>
              <span className="rounded-full border border-amber-300 bg-white px-3 py-1.5">Claim: {claimId > 0 ? claimId : "Not supplied"}</span>
              <span className="rounded-full border border-amber-300 bg-white px-3 py-1.5">Version: {version > 0 ? version : "Not supplied"}</span>
            </div>
          </section>
        ) : null}

        <section className="rounded-3xl border border-blue-200 bg-blue-50 p-5 shadow-sm">
          <div className="text-xs font-semibold uppercase tracking-[0.16em] text-blue-900">
            Governance Control Boundary
          </div>

          <p className="mt-2 max-w-5xl text-sm leading-6 text-blue-950">
            Governance records are persisted first. The materialization
            boundary then projects the exact claim/version history into TVS
            semantic contexts. TVS alone calculates the Governance,
            Independent review, challenge, dispute and approval records. Numeric verification remains owned by TVS.
          </p>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => void rematerialize()}
              disabled={busy !== "" || loading}
              className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy === "materialize"
                ? "Rematerializing…"
                : "Rematerialize Plane B"}
            </button>

            <span className="text-xs font-medium uppercase tracking-[0.12em] text-blue-800">
              Claim #{claimId} · Version {version}
            </span>
          </div>
        </section>

        <section className="grid gap-5 lg:grid-cols-2">
          {sections.map((section) => (
            <GovernanceForm
              key={section.type}
              section={section}
              busy={busy}
              onSubmit={submit}
            />
          ))}
        </section>

        <section className="rounded-3xl border border-slate-300 bg-white shadow-sm">
          <div className="border-b border-slate-300 bg-slate-100 px-6 py-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-xl font-semibold">
                  Governance History
                </h2>
                <p className="mt-1 text-sm text-slate-600">
                  Only persisted governance records for this exact
                  claim/version are shown.
                </p>
              </div>

              <button
                onClick={() => void load()}
                disabled={loading}
                className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold"
              >
                {loading
                  ? "Refreshing…"
                  : "Refresh"}
              </button>
            </div>
          </div>

          {!history ? (
            <div className="p-6 text-sm text-slate-600">
              {loading
                ? "Loading governance history…"
                : "No history available."}
            </div>
          ) : (
            <div className="space-y-6 p-6">
              <div className="grid gap-3 md:grid-cols-5">
                {(
                  [
                    "audit_timeline",
                    "reviews",
                    "disputes",
                    "challenges",
                    "approvals",
                  ] as const
                ).map((key) => (
                  <Info
                    key={key}
                    label={label(key)}
                    value={String(
                      history[key].length,
                    )}
                  />
                ))}
              </div>

              {history.record_count === 0 ? (
                <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5 text-sm text-emerald-900">
                  Governance history is materialized for
                  this exact claim/version and currently
                  contains no records.
                </div>
              ) : null}

              {history.record_count > 0 ? (
                <div className="grid gap-3 md:grid-cols-4">
                  <ControlSummary
                    label="Approved decisions"
                    value={String(
                      history.approvals.filter(
                        (record) =>
                          record.status.toUpperCase() ===
                          "APPROVED",
                      ).length,
                    )}
                    description="Positive Governance input"
                  />

                  <ControlSummary
                    label="Active challenges"
                    value={String(
                      history.challenges.filter(
                        (record) =>
                          [
                            "OPEN",
                            "OPENED",
                            "ACTIVE",
                            "PENDING",
                            "UNDER_REVIEW",
                          ].includes(
                            record.status.toUpperCase(),
                          ),
                      ).length,
                    )}
                    description="Negative Governance input"
                  />

                  <ControlSummary
                    label="Active disputes"
                    value={String(
                      history.disputes.filter(
                        (record) =>
                          [
                            "OPEN",
                            "OPENED",
                            "ACTIVE",
                            "PENDING",
                            "UNDER_REVIEW",
                          ].includes(
                            record.status.toUpperCase(),
                          ),
                      ).length,
                    )}
                    description="Negative Dispute Resolution input"
                  />

                  <ControlSummary
                    label="Independent reviews"
                    value={String(
                      history.reviews.length,
                    )}
                    description="Independent Review input"
                  />
                </div>
              ) : null}

              {(
                [
                  "audit_timeline",
                  "reviews",
                  "disputes",
                  "challenges",
                  "approvals",
                ] as const
              ).map((key) =>
                history[key].length ? (
                  <RecordTable
                    key={key}
                    title={label(key)}
                    records={history[key]}
                  />
                ) : null,
              )}
            </div>
          )}
        </section>
      </div>
    </main>
  );
}

function GovernanceForm({
  section,
  busy,
  onSubmit,
}: {
  section: {
    type: FormType;
    title: string;
    description: string;
  };
  busy: string;
  onSubmit: (
    event: FormEvent<HTMLFormElement>,
    type: FormType,
  ) => void;
}) {
  const review = section.type === "reviews";

  const submitBusy =
    busy === section.type ||
    busy === "rematerialize-after-change";

  return (
    <form
      onSubmit={(event) =>
        onSubmit(event, section.type)
      }
      className="rounded-3xl border border-slate-300 bg-white p-6 shadow-sm"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">
            {section.title}
          </h2>
          <p className="mt-2 text-sm leading-6 text-slate-600">
            {section.description}
          </p>
        </div>

        <span className="rounded-full border border-slate-300 bg-slate-100 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.12em]">
          {label(section.type)}
        </span>
      </div>

      <div className="mt-5 space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Name">
            <input
              name="person_name"
              required
              placeholder={
                review
                  ? "Reviewer full name"
                  : "Person / decision-maker full name"
              }
              className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
            />
          </Field>

          <Field label="Professional Title">
            <input
              name="person_title"
              required
              placeholder={
                review
                  ? "e.g. Senior Risk Analyst"
                  : "Role / professional title"
              }
              className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
            />
          </Field>

          <Field label="Organization">
            <input
              name="organization"
              placeholder="Organization / institution"
              className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
            />
          </Field>

          {review ? (
            <Field label="Reviewer Type">
              <select
                name="reviewer_type"
                className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
                defaultValue=""
              >
                <option value="">
                  Select reviewer type
                </option>
                <option value="INDEPENDENT">
                  Independent
                </option>
                <option value="AUDITOR">
                  Auditor
                </option>
                <option value="BROKER">
                  Broker
                </option>
                <option value="PROP_FIRM">
                  Prop Firm
                </option>
                <option value="REGULATOR">
                  Regulator
                </option>
                <option value="OTHER">
                  Other
                </option>
              </select>
            </Field>
          ) : null}

          {review ? (
            <Field label="Independence Status">
              <select
                name="independence_status"
                className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
                defaultValue=""
              >
                <option value="">
                  Select independence status
                </option>
                <option value="INDEPENDENT">
                  Independent
                </option>
                <option value="RELATED_PARTY">
                  Related Party
                </option>
                <option value="POTENTIAL_CONFLICT">
                  Potential Conflict
                </option>
              </select>
            </Field>
          ) : null}
        </div>

        {review ? (
          <div className="rounded-2xl border border-indigo-200 bg-indigo-50 p-4">
            <div className="text-xs font-semibold uppercase tracking-[0.14em] text-indigo-900">
              Review Determination
            </div>

            <p className="mt-2 text-sm leading-6 text-indigo-950">
              The reviewer explicitly classifies the assessment.
              TTL does not infer positive or negative sentiment from
              the written narrative.
            </p>

            <div className="mt-4 grid gap-4 md:grid-cols-2">
              <Field label="Overall Assessment">
                <select
                  name="assessment"
                  required
                  className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
                  defaultValue=""
                >
                  <option value="">
                    Select assessment
                  </option>
                  {REVIEW_ASSESSMENTS.map(
                    ([value, text]) => (
                      <option
                        key={value}
                        value={value}
                      >
                        {text}
                      </option>
                    ),
                  )}
                </select>
              </Field>

              <Field label="Confidence (0–100)">
                <input
                  name="confidence"
                  type="number"
                  min="0"
                  max="100"
                  step="1"
                  required
                  placeholder="e.g. 85"
                  className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
                />
              </Field>
            </div>
          </div>
        ) : (
          <Field label="Current Status">
            <select
              name="status"
              required
              className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
              defaultValue={
                section.type === "disputes" ||
                section.type === "challenges"
                  ? "OPEN"
                  : "PENDING"
              }
            >
              {section.type === "disputes" ? (
                <>
                  <option value="OPEN">
                    Open — active negative effect
                  </option>
                  <option value="UNDER_REVIEW">
                    Under Review — active negative effect
                  </option>
                </>
              ) : null}

              {section.type === "challenges" ? (
                <>
                  <option value="OPEN">
                    Open — active negative effect
                  </option>
                  <option value="UNDER_REVIEW">
                    Under Review — active negative effect
                  </option>
                </>
              ) : null}

              {section.type === "approvals" ? (
                <>
                  <option value="PENDING">
                    Pending — no positive effect
                  </option>
                  <option value="APPROVED">
                    Approved — positive Governance input
                  </option>
                  <option value="REJECTED">
                    Rejected — no positive effect
                  </option>
                  <option value="REVOKED">
                    Revoked — no positive effect
                  </option>
                </>
              ) : null}
            </select>
            {section.type === "disputes" || section.type === "challenges" ? (
              <div className="mt-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">
                Resolution is intentionally not completed in this Governance console. Active disputes and challenges remain open until the future Investigation Center records the canonical resolution.
              </div>
            ) : null}
          </Field>
        )}

        <Field label="Title">
          <input
            name="title"
            placeholder="Governance record title"
            className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
            maxLength={255}
          />
        </Field>

        <Field label="Summary">
          <textarea
            name="summary"
            required
            placeholder="Describe the governance determination or event"
            rows={4}
            maxLength={10000}
            className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
          />
        </Field>

        <Field label="Reason / Basis">
          <textarea
            name="reason"
            placeholder="Reason, methodology, issue or basis"
            rows={3}
            maxLength={10000}
            className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
          />
        </Field>

        <Field label="Outcome / Resolution">
          <textarea
            name="outcome"
            placeholder={
              review
                ? "Review conclusion or conditions"
                : "Decision, resolution or requested outcome"
            }
            rows={3}
            maxLength={10000}
            className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
          />
        </Field>

        <button
          disabled={submitBusy}
          className="rounded-xl bg-slate-950 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitBusy
            ? "Processing…"
            : `Submit ${section.title}`}
        </button>
      </div>
    </form>
  );
}

function Field({
  label: fieldLabel,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <label className="block space-y-2">
      <span className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">
        {fieldLabel}
      </span>
      {children}
    </label>
  );
}

function Info({
  label: fieldLabel,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-300 bg-slate-100 p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        {fieldLabel}
      </div>
      <div className="mt-1 text-sm font-semibold">
        {value}
      </div>
    </div>
  );
}

function ControlSummary({
  label: fieldLabel,
  value,
  description,
}: {
  label: string;
  value: string;
  description: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-300 bg-white p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        {fieldLabel}
      </div>
      <div className="mt-1 text-2xl font-semibold">
        {value}
      </div>
      <div className="mt-1 text-xs text-slate-500">
        {description}
      </div>
    </div>
  );
}

function RecordTable({
  title,
  records,
}: {
  title: string;
  records: GovernanceRecord[];
}) {
  return (
    <div className="overflow-hidden rounded-2xl border border-slate-300">
      <div className="border-b border-slate-300 bg-slate-50 px-5 py-3 text-sm font-semibold">
        {title}
      </div>

      <div className="overflow-x-auto">
        <table className="min-w-[1100px] w-full text-left text-sm">
          <thead className="bg-slate-100 text-[10px] uppercase tracking-[0.12em] text-slate-500">
            <tr>
              <th className="px-4 py-3">
                Status
              </th>
              <th className="px-4 py-3">
                Title / Summary
              </th>
              <th className="px-4 py-3">
                Professional Identity
              </th>
              <th className="px-4 py-3">
                Created
              </th>
              <th className="px-4 py-3">
                Outcome
              </th>
              <th className="px-4 py-3">
                Hash
              </th>
            </tr>
          </thead>

          <tbody>
            {records.map((record) => {
              const payload =
                record.payload ?? {};

              const reviewer =
                typeof payload.reviewer ===
                  "object" &&
                payload.reviewer !== null
                  ? (payload.reviewer as Record<
                      string,
                      unknown
                    >)
                  : null;

              const actorIdentity =
                typeof payload.actor_identity ===
                  "object" &&
                payload.actor_identity !== null
                  ? (payload.actor_identity as Record<
                      string,
                      unknown
                    >)
                  : null;

              const identity =
                reviewer ?? actorIdentity;

              const identityText = identity
                ? [
                    identity.name,
                    identity.title,
                    identity.organization,
                  ]
                    .filter(Boolean)
                    .map(String)
                    .join(" · ")
                : record.actor_id ??
                  "Not supplied";

              return (
                <tr
                  key={record.id}
                  className="border-t border-slate-200 align-top"
                >
                  <td className="px-4 py-4">
                    <span className="rounded-full border border-slate-300 bg-white px-2.5 py-1 text-[10px] font-semibold uppercase">
                      {label(record.status)}
                    </span>
                  </td>

                  <td className="px-4 py-4">
                    <div className="font-semibold">
                      {record.title ||
                        `Record #${record.id}`}
                    </div>

                    <div className="mt-1 max-w-[420px] leading-5 text-slate-600">
                      {record.summary}
                    </div>

                    {reviewer?.assessment ? (
                      <div className="mt-2 text-xs font-semibold uppercase tracking-[0.08em] text-indigo-700">
                        {label(
                          String(
                            reviewer.assessment,
                          ),
                        )}
                        {reviewer.confidence !==
                        undefined
                          ? ` · ${String(
                              reviewer.confidence,
                            )}% confidence`
                          : ""}
                      </div>
                    ) : null}
                  </td>

                  <td className="px-4 py-4 text-slate-600">
                    {identityText}
                  </td>

                  <td className="whitespace-nowrap px-4 py-4 text-slate-600">
                    {formatDate(
                      record.created_at,
                    )}
                  </td>

                  <td className="max-w-[320px] px-4 py-4 text-slate-600">
                    {record.outcome ||
                      "Not recorded"}
                  </td>

                  <td className="break-all px-4 py-4 font-mono text-xs text-slate-500">
                    {record.record_hash ||
                      "Not available"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export {};
