"use client";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Navbar from "@/components/Navbar";
import {
  api,
  type IEANIdentityAssuranceState,
  type IEANParticipant,
  type IEANParticipantStatus,
  type IEANParticipantType,
} from "@/lib/api";
import WorkspaceAccessNotice from "@/components/WorkspaceAccessNotice";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import { resolveWorkspaceAccessError, type WorkspaceAccessError } from "@/lib/workspace-access-messaging";
import IEANControlShell from "@/components/administration-v2/IEANControlShell";
import IEANMetricCard from "@/components/administration-v2/IEANMetricCard";
import IEANStatusBadge from "@/components/administration-v2/IEANStatusBadge";

const PARTICIPANT_OPTIONS: Array<{
  value: IEANParticipantType;
  label: string;
  description: string;
}> = [
  {
    value: "REVIEWER",
    label: "External Reviewer",
    description: "Independent reviewer or assessor",
  },
  {
    value: "REFERENCE_PROVIDER",
    label: "Reference Provider",
    description: "Provider of a professional reference",
  },
  {
    value: "COUNTERPARTY_REPRESENTATIVE",
    label: "Counterparty Representative",
    description: "Representative of an external counterparty",
  },
  {
    value: "EXTERNAL_VALIDATOR",
    label: "External Validator",
    description: "Independent external validation role",
  },
];

const ASSURANCE_OPTIONS: Array<{
  value: IEANIdentityAssuranceState;
  label: string;
}> = [
  { value: "DECLARED", label: "Declared" },
  { value: "LINK_POSSESSION_CONFIRMED", label: "Link possession confirmed" },
  { value: "ORGANIZATION_DECLARED", label: "Organization declared" },
  { value: "ORGANIZATION_ASSURED", label: "Organization assured" },
];

function label(value: string) {
  return value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function assuranceTone(value: IEANIdentityAssuranceState) {
  switch (value) {
    case "ORGANIZATION_ASSURED":
      return "border-teal-200 bg-teal-50 text-teal-800";
    case "ORGANIZATION_DECLARED":
      return "border-blue-200 bg-blue-50 text-blue-800";
    case "LINK_POSSESSION_CONFIRMED":
      return "border-indigo-200 bg-indigo-50 text-indigo-800";
    default:
      return "border-slate-200 bg-slate-50 text-slate-700";
  }
}

function IEANParticipantsPageContent() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  const [rows, setRows] = useState<IEANParticipant[]>([]);
  const [search, setSearch] = useState("");
  const [includeDisabled, setIncludeDisabled] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [requestFailure, setRequestFailure] = useState<unknown | null>(null);
  const [requestFailureFallback, setRequestFailureFallback] = useState("Unable to load the external participant registry.");
  const [accessFailure, setAccessFailure] = useState<WorkspaceAccessError | null>(null);
  const [form, setForm] = useState({
    participant_type: "REVIEWER" as IEANParticipantType,
    display_name: "",
    organization_name: "",
    email: "",
  });

  function applyFailure(failure: unknown, fallback: string) {
    const access = resolveWorkspaceAccessError(failure);
    setAccessFailure(access);
    setError(null);
    setRequestFailure(access ? null : failure);
    setRequestFailureFallback(fallback);
  }

  async function refresh() {
    if (!Number.isInteger(workspaceId) || workspaceId <= 0) return;

    try {
      setLoading(true);
      setError(null);
      setRequestFailure(null);
      setAccessFailure(null);
      setRows(await api.listIEANParticipants(workspaceId, includeDisabled));
    } catch (err) {
      applyFailure(err, "Unable to load the external participant registry.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, [workspaceId, includeDisabled]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();

    return rows
      .slice()
      .sort((left, right) =>
        left.name.localeCompare(right.name, undefined, {
          sensitivity: "base",
        }),
      )
      .filter((row) => {
        if (!query) return true;

        return [
          row.name,
          row.organization ?? "",
          row.email,
          row.participant_id,
          row.participant_type,
          row.status,
          row.identity_assurance_state,
        ]
          .join(" ")
          .toLowerCase()
          .includes(query);
      });
  }, [rows, search]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const name = form.display_name.trim();
    const email = form.email.trim();

    if (!name) {
      setError("Participant name is required.");
      return;
    }

    if (!email) {
      setError("Participant email is required.");
      return;
    }

    try {
      setBusy("create");
      setError(null);
      setRequestFailure(null);
      setAccessFailure(null);
      setMessage(null);

      const row = await api.createIEANParticipant(workspaceId, {
        participant_type: form.participant_type,
        display_name: name,
        organization_name: form.organization_name.trim() || null,
        email,
      });

      setMessage(`Participant ${row.name} has been registered.`);
      setForm({
        participant_type: "REVIEWER",
        display_name: "",
        organization_name: "",
        email: "",
      });
      await refresh();
    } catch (err) {
      applyFailure(err, "Unable to register the external participant.");
    } finally {
      setBusy(null);
    }
  }

  async function changeStatus(
    row: IEANParticipant,
    status: IEANParticipantStatus,
  ) {
    if (
      status !== "ACTIVE" &&
      !window.confirm(
        `${status === "DISABLED" ? "Disable" : "Suspend"} ${row.name}?`,
      )
    ) {
      return;
    }

    try {
      setBusy(`status:${row.participant_id}`);
      setError(null);
      setRequestFailure(null);
      setAccessFailure(null);
      setMessage(null);

      await api.updateIEANParticipantStatus(
        workspaceId,
        row.participant_id,
        { status },
      );

      setMessage(`${row.name} is now ${status.toLowerCase()}.`);
      await refresh();
    } catch (err) {
      applyFailure(err, "Unable to update participant status.");
    } finally {
      setBusy(null);
    }
  }

  async function changeAssurance(
    row: IEANParticipant,
    level: IEANIdentityAssuranceState,
  ) {
    if (level === row.identity_assurance_state) return;

    try {
      setBusy(`assurance:${row.participant_id}`);
      setError(null);
      setRequestFailure(null);
      setAccessFailure(null);
      setMessage(null);

      await api.updateIEANParticipantAssurance(
        workspaceId,
        row.participant_id,
        { level },
      );

      setMessage(`Identity assurance updated for ${row.name}.`);
      await refresh();
    } catch (err) {
      applyFailure(err, "Unable to update identity assurance.");
    } finally {
      setBusy(null);
    }
  }

  const metrics = useMemo(() => {
    const active = rows.filter((row) => row.status === "ACTIVE").length;
    const suspended = rows.filter((row) => row.status === "SUSPENDED").length;
    const disabled = rows.filter((row) => row.status === "DISABLED").length;
    const assured = rows.filter(
      (row) => row.identity_assurance_state === "ORGANIZATION_ASSURED",
    ).length;

    return { active, suspended, disabled, assured };
  }, [rows]);

  const selectedType = PARTICIPANT_OPTIONS.find(
    (option) => option.value === form.participant_type,
  );

  if (!Number.isInteger(workspaceId) || workspaceId <= 0) {
    return (
      <main className="min-h-screen bg-slate-50 p-6 text-sm text-rose-700">
        A valid workspace identifier is required.
      </main>
    );
  }

  return (
    <>
      <Navbar workspaceId={workspaceId} />

      <IEANControlShell
        workspaceId={workspaceId}
        title="External Participant Registry"
        subtitle="Govern external participant identity and availability without granting workspace membership or conflating identity assurance with evidence verification."
      >
        {accessFailure ? <WorkspaceAccessNotice failure={accessFailure} title="Participant access is restricted" compact /> : null}
        {requestFailure ? (
          <WorkspaceRequestFailureNotice
            error={requestFailure}
            areaLabel="external participant registry"
            fallbackMessage={requestFailureFallback}
            onRetry={() => void refresh()}
          />
        ) : null}
        {error ? <Notice tone="error">{error}</Notice> : null}
        {message ? <Notice tone="success">{message}</Notice> : null}

        <section className="mb-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <IEANMetricCard
            label="Active participants"
            value={metrics.active}
            descriptor="Eligible for governed request assignment"
          />
          <IEANMetricCard
            label="Suspended"
            value={metrics.suspended}
            descriptor="Temporarily unavailable for new participation"
          />
          <IEANMetricCard
            label="Disabled"
            value={metrics.disabled}
            descriptor="Retained as historical administrative records"
          />
          <IEANMetricCard
            label="Organization assured"
            value={metrics.assured}
            descriptor="Participants at the highest current identity-assurance state"
          />
        </section>

        <div className="grid gap-6 xl:grid-cols-[360px_minmax(0,1fr)]">
          <section className="rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-indigo-600">
              Participant onboarding
            </div>
            <div className="mt-1 flex items-start justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold text-slate-950">
                  Register external actor
                </h2>
                <p className="mt-1 text-xs leading-5 text-slate-700">
                  Create an attributable participant record before issuing any
                  evidence request.
                </p>
              </div>
              <span className="rounded-full border border-indigo-100 bg-indigo-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-indigo-700">
                Controlled
              </span>
            </div>

            <form onSubmit={create} className="mt-5 space-y-4">
              <FieldSelect
                label="Participant type"
                value={form.participant_type}
                options={PARTICIPANT_OPTIONS}
                onChange={(value) =>
                  setForm((current) => ({
                    ...current,
                    participant_type: value as IEANParticipantType,
                  }))
                }
              />

              {selectedType ? (
                <div className="rounded-xl border border-indigo-100 bg-indigo-50/60 px-3.5 py-3 text-xs leading-5 text-indigo-950">
                  <div className="font-semibold">{selectedType.label}</div>
                  <div className="text-indigo-950">{selectedType.description}</div>
                </div>
              ) : null}

              <Input
                label="Name"
                required
                value={form.display_name}
                onChange={(value) =>
                  setForm((current) => ({ ...current, display_name: value }))
                }
              />
              <Input
                label="Organization"
                value={form.organization_name}
                onChange={(value) =>
                  setForm((current) => ({
                    ...current,
                    organization_name: value,
                  }))
                }
              />
              <Input
                label="Email"
                required
                type="email"
                value={form.email}
                onChange={(value) =>
                  setForm((current) => ({ ...current, email: value }))
                }
              />

              <button
                type="submit"
                disabled={busy !== null}
                className="w-full rounded-xl bg-slate-950 px-4 py-3 text-xs font-semibold text-white shadow-[0_12px_24px_rgba(2,6,23,0.14)] transition hover:bg-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy === "create" ? "Registering…" : "Register participant"}
              </button>
            </form>

            <div className="mt-5 rounded-xl border border-teal-100 bg-teal-50/70 px-3.5 py-3 text-xs leading-5 text-teal-950">
              <div className="font-semibold">Identity assurance boundary</div>
              <div className="mt-1 text-teal-950">
                Administrative confidence in the participant is tracked
                separately from assurance of any evidence the participant may
                submit.
              </div>
            </div>
          </section>

          <section className="min-w-0 rounded-[24px] border border-slate-200 bg-white p-5 shadow-[0_18px_50px_rgba(15,23,42,0.05)]">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
              <div>
                <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-teal-700">
                  Institutional registry
                </div>
                <h2 className="mt-1 text-lg font-semibold text-slate-950">
                  External participants
                </h2>
                <p className="mt-1 text-xs leading-5 text-slate-700">
                  One record per external participant, with explicit
                  lifecycle and identity-assurance state.
                </p>
              </div>

              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search participant…"
                  className="w-full rounded-xl border border-slate-300 px-3 py-2.5 text-xs outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100 sm:w-56"
                />
                <label className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-[10px] font-semibold text-slate-700">
                  <input
                    type="checkbox"
                    checked={includeDisabled}
                    onChange={(event) =>
                      setIncludeDisabled(event.target.checked)
                    }
                    className="accent-indigo-600"
                  />
                  Include disabled
                </label>
                <button
                  type="button"
                  onClick={() => void refresh()}
                  disabled={loading}
                  className="rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-[10px] font-semibold text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50 disabled:opacity-50"
                >
                  {loading ? "Refreshing…" : "Refresh"}
                </button>
              </div>
            </div>

            <div className="mt-5 overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/40">
              <div className="max-h-[620px] overflow-y-auto">
                <table className="w-full text-left">
                  <thead className="sticky top-0 z-20 bg-slate-950 text-white">
                    <tr className="text-[10px] font-bold uppercase tracking-[0.13em]">
                      <th className="px-4 py-3">Participant governance records</th>
                    </tr>
                  </thead>

                  <tbody>
                    {filtered.map((row) => (
                      <tr key={row.participant_id} className="border-b border-slate-200 last:border-0">
                        <td className="p-3">
                          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                            <div className="flex flex-col gap-3 border-b border-slate-200 px-4 py-3.5 lg:flex-row lg:items-center lg:justify-between">
                              <div className="min-w-0">
                                <div className="truncate text-sm font-semibold text-slate-950">
                                  {row.name}
                                </div>
                                <div className="mt-1 truncate text-xs font-medium text-slate-700">
                                  {row.organization || "Independent participant"} · {row.email}
                                </div>
                              </div>

                              <IEANStatusBadge value={row.status} compact />
                            </div>

                            <div className="grid gap-3 border-b border-slate-200 bg-slate-50/80 px-4 py-3 md:grid-cols-3">
                              <RecordField
                                label="Participant type"
                                value={label(row.participant_type)}
                              />
                              <RecordField
                                label="Identity assurance"
                                value={label(row.identity_assurance_state)}
                                tone="teal"
                              />
                              <RecordField
                                label="Participant identifier"
                                value={row.participant_id}
                                mono
                              />
                            </div>

                            <div className="flex flex-col gap-3 px-4 py-3.5 lg:flex-row lg:items-center lg:justify-between">
                              <div className="max-w-2xl text-xs font-medium leading-5 text-slate-700">
                                Identity assurance records the administrative confidence established for this participant; it does not establish evidence validity.
                              </div>

                              <div className="flex flex-wrap items-center justify-end gap-2">
                                <select
                                  aria-label={`Update identity assurance for ${row.name}`}
                                  value={row.identity_assurance_state}
                                  disabled={busy !== null || row.status === "DISABLED"}
                                  onChange={(event) =>
                                    void changeAssurance(
                                      row,
                                      event.target.value as IEANIdentityAssuranceState,
                                    )
                                  }
                                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-[10px] font-semibold text-slate-800 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
                                >
                                  {ASSURANCE_OPTIONS.map((option) => (
                                    <option key={option.value} value={option.value}>
                                      {option.label}
                                    </option>
                                  ))}
                                </select>

                                {row.status === "ACTIVE" ? (
                                  <>
                                    <button
                                      type="button"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        void changeStatus(row, "SUSPENDED")
                                      }
                                      className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-[10px] font-semibold text-amber-900 transition hover:bg-amber-100 disabled:opacity-50"
                                    >
                                      Suspend
                                    </button>
                                    <button
                                      type="button"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        void changeStatus(row, "DISABLED")
                                      }
                                      className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-[10px] font-semibold text-rose-900 transition hover:bg-rose-100 disabled:opacity-50"
                                    >
                                      Disable
                                    </button>
                                  </>
                                ) : (
                                  <button
                                    type="button"
                                    disabled={busy !== null}
                                    onClick={() =>
                                      void changeStatus(row, "ACTIVE")
                                    }
                                    className="rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-2 text-[10px] font-semibold text-teal-900 transition hover:bg-teal-100 disabled:opacity-50"
                                  >
                                    Activate
                                  </button>
                                )}
                              </div>
                            </div>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {loading ? (
                  <div className="border-t border-slate-100 px-4 py-12 text-center text-sm font-medium text-slate-700">
                    Loading participant registry…
                  </div>
                ) : null}

                {!loading && !filtered.length ? (
                  <div className="border-t border-slate-100 px-4 py-12 text-center">
                    <div className="text-sm font-semibold text-slate-800">
                      No matching external participants
                    </div>
                    <div className="mt-1 text-xs font-medium text-slate-700">
                      Adjust the search or include-disabled filter.
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          </section>
        </div>
      </IEANControlShell>
    </>
  );
}

function Input({
  label: fieldLabel,
  value,
  onChange,
  type = "text",
  required = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  required?: boolean;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.14em] text-slate-700">
        {fieldLabel}
        {required ? " *" : ""}
      </span>
      <input
        required={required}
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
      />
    </label>
  );
}

function FieldSelect({
  label: fieldLabel,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: Array<{ value: string; label: string }>;
  onChange: (value: string) => void;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.14em] text-slate-700">
        {fieldLabel}
      </span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none transition focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function RecordField({
  label: fieldLabel,
  value,
  mono = false,
  tone = "slate",
}: {
  label: string;
  value: string;
  mono?: boolean;
  tone?: "slate" | "teal";
}) {
  return (
    <div>
      <div className="text-[10px] font-bold uppercase tracking-[0.11em] text-slate-900">
        {fieldLabel}
      </div>
      <div
        className={`mt-1.5 break-words text-xs font-semibold ${
          mono ? "font-mono text-[10px]" : ""
        } ${tone === "teal" ? "text-teal-800" : "text-slate-900"}`}
      >
        {value}
      </div>
    </div>
  );
}

function Notice({
  children,
  tone,
}: {
  children: string;
  tone: "error" | "success";
}) {
  return (
    <div
      role="alert"
      className={`mb-4 rounded-2xl border px-4 py-3 text-sm ${
        tone === "error"
          ? "border-rose-200 bg-rose-50 text-rose-800"
          : "border-teal-200 bg-teal-50 text-teal-800"
      }`}
    >
      {children}
    </div>
  );
}


export default function IEANParticipantsPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.iean.access"
      featureLabel="IEAN participants"
    >
      <IEANParticipantsPageContent />
    </EntitlementPageGate>
  );
}
