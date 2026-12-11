"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type IEANExternalAcceptResponse,
  type IEANExternalInvitationContext,
  type IEANExternalSessionContext,
  type IEANExternalSubmissionFinalizeResponse,
  type IEANExternalSubmissionStartResponse,
} from "@/lib/api";

type FieldSpec = {
  key: string;
  label: string;
  required?: boolean;
  type?: "text" | "email" | "date" | "textarea";
  placeholder?: string;
  example?: string;
};

const FIELDS: Record<string, FieldSpec[]> = {
  REVIEW: [
    {
      key: "reviewer_name",
      label: "Reviewer name",
      required: true,
      placeholder: "Enter the person submitting the review",
      example: "Example: Amina Test Reviewer",
    },
    {
      key: "relationship_to_institution",
      label: "Relationship to institution",
      required: true,
      placeholder: "Describe your professional relationship to the subject",
      example:
        "Example: Independent professional reviewer with direct professional interaction with the claim subject.",
    },
    {
      key: "assessment",
      label: "Assessment",
      required: true,
      type: "textarea",
      placeholder: "State the assessment supported by your observations",
      example:
        "Example: INCONCLUSIVE — the available observations do not support a substantive conclusion for this controlled test.",
    },
    {
      key: "assessment_basis",
      label: "Assessment basis",
      required: true,
      type: "textarea",
      placeholder: "Explain the factual observations and basis for the assessment",
      example:
        "Example: Describe the observed relationship, relevant period, factual observations, and the basis on which the assessment was formed.",
    },
    {
      key: "attestation_statement",
      label: "Attestation statement",
      required: true,
      type: "textarea",
      placeholder: "Confirm that your submission is stated in good faith",
      example:
        "Example: I attest that the information supplied in this submission is stated in good faith and represents the basis described above.",
    },
    {
      key: "contact_email",
      label: "Contact email",
      type: "email",
      placeholder: "name@example.com",
      example: "Example: reviewer@example.com",
    },
  ],
  REFERENCE: [
    {
      key: "reference_provider_name",
      label: "Reference provider name",
      required: true,
      placeholder: "Enter the person providing the reference",
      example: "Example: Daniel Test Reference Provider",
    },
    {
      key: "relationship_to_institution",
      label: "Relationship to institution",
      required: true,
      placeholder: "Describe the professional relationship",
      example:
        "Example: Professional reference provider with a direct relationship to the claim subject.",
    },
    {
      key: "relationship_period",
      label: "Relationship period",
      required: true,
      placeholder: "e.g. August 2026 – October 2026",
      example: "Example: August 2026 – October 2026",
    },
    {
      key: "reference_statement",
      label: "Reference statement",
      required: true,
      type: "textarea",
      placeholder: "Provide the factual reference statement",
      example:
        "Example: Describe the professional relationship and the factual basis of the reference.",
    },
    {
      key: "attestation_statement",
      label: "Attestation statement",
      required: true,
      type: "textarea",
      placeholder: "Confirm the statement is supplied in good faith",
      example:
        "Example: I attest that this reference accurately represents my stated relationship and observations.",
    },
    {
      key: "contact_email",
      label: "Contact email",
      type: "email",
      placeholder: "name@example.com",
      example: "Example: reference@example.com",
    },
  ],
  COUNTERPARTY_RECORD: [
    {
      key: "counterparty_name",
      label: "Counterparty name",
      required: true,
      placeholder: "Enter the counterparty organization",
      example: "Example: TTL Test Counterparty",
    },
    {
      key: "representative_name",
      label: "Representative name",
      required: true,
      placeholder: "Enter the counterparty representative",
      example: "Example: Grace Test Counterparty Representative",
    },
    {
      key: "relationship_type",
      label: "Relationship type",
      required: true,
      placeholder: "Describe the counterparty relationship",
      example: "Example: PROFESSIONAL_COUNTERPARTY",
    },
    {
      key: "relationship_period",
      label: "Relationship period",
      required: true,
      placeholder: "e.g. August 2026 – October 2026",
      example: "Example: August 2026 – October 2026",
    },
    {
      key: "counterparty_statement",
      label: "Counterparty statement",
      required: true,
      type: "textarea",
      placeholder: "Describe the documented interaction and factual basis",
      example:
        "Example: Describe the nature of the interaction, relevant period, and directly observed factual experience.",
    },
    {
      key: "attestation_statement",
      label: "Attestation statement",
      required: true,
      type: "textarea",
      placeholder: "Confirm the record is stated in good faith",
      example:
        "Example: I attest that this record accurately represents the relationship and statement described above.",
    },
    {
      key: "contact_email",
      label: "Contact email",
      type: "email",
      placeholder: "name@example.com",
      example: "Example: counterparty@example.com",
    },
  ],
  EXTERNAL_VALIDATION: [
    {
      key: "validator_name",
      label: "Validator name",
      required: true,
      placeholder: "Enter the validating person or authority",
      example: "Example: David Test External Validator",
    },
    {
      key: "validation_type",
      label: "Validation type",
      required: true,
      placeholder: "State what is being validated",
      example: "Example: INSTITUTIONAL_STATUS_VALIDATION",
    },
    {
      key: "validation_status",
      label: "Validation status",
      required: true,
      placeholder: "State the externally observed validation status",
      example: "Example: VALIDATED",
    },
    {
      key: "effective_date",
      label: "Effective date",
      required: true,
      type: "date",
      example: "Example: 2026-08-01",
    },
    {
      key: "validation_statement",
      label: "Validation statement",
      required: true,
      type: "textarea",
      placeholder: "Describe what was validated and the factual basis",
      example:
        "Example: Describe the validated status, applicable period, and factual basis supporting the validation.",
    },
    {
      key: "attestation_statement",
      label: "Attestation statement",
      required: true,
      type: "textarea",
      placeholder: "Confirm that the validation information is stated in good faith",
      example:
        "Example: I attest that the validation information supplied here represents the validation record described above in good faith.",
    },
    {
      key: "contact_email",
      label: "Contact email",
      type: "email",
      placeholder: "name@example.com",
      example: "Example: validator@example.com",
    },
  ],
};

const UTC_DATE_TIME_FORMATTER = new Intl.DateTimeFormat("en-US", {
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  timeZone: "UTC",
  timeZoneName: "short",
});

function dateTime(value?: string | null) {
  if (!value) return "Not specified";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : UTC_DATE_TIME_FORMATTER.format(date);
}

function label(value: string) {
  return value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

type Submission =
  | IEANExternalSubmissionStartResponse
  | IEANExternalSubmissionFinalizeResponse;

function invitationContextFromSession(
  session: IEANExternalSessionContext,
): IEANExternalInvitationContext {
  return {
    workspace_id: session.request.workspace_id,
    request_id: session.request.request_id,
    claim_id: session.request.claim_id,
    claim_version: session.request.claim_version,
    evidence_class: session.request.evidence_class,
    purpose: session.request.purpose ?? null,
    instructions: session.request.instructions ?? null,
    period_start: session.request.period_start ?? null,
    period_end: session.request.period_end ?? null,
    scope_metadata: session.request.scope ?? {},
    status: "ACCEPTED",
    request_status: session.request.status,
    expires_at: session.request.expires_at,
    participant: {
      participant_id: session.participant.participant_id,
      name: session.participant.display_name,
      organization: session.participant.organization_name ?? null,
      participant_type: session.participant.participant_type,
      identity_assurance_level: session.participant.identity_assurance_level ?? null,
    },
  };
}

export default function IEANExternalPortalPage() {
  const [invitationToken, setInvitationToken] = useState<string | null>(null);
  const [context, setContext] =
    useState<IEANExternalInvitationContext | null>(null);
  const [submission, setSubmission] = useState<Submission | null>(null);
  const [payload, setPayload] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [accepting, setAccepting] = useState(false);
  const [starting, setStarting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const redemptionEffectStarted = useRef(false);

  useEffect(() => {
    const cleanPath = "/external/iean/redeem";

    // Retire the old path-token format. Never forward a legacy path token to
    // the API; clear the visible path and require a newly issued fragment link.
    if (window.location.pathname !== cleanPath) {
      setError("The secure invitation route is unavailable. Reopen the invitation link supplied by the issuer.");
      setLoading(false);
      return;
    }

    // React Strict Mode may replay mount effects in development. Redeem the
    // one-time fragment at most once per mounted portal instance.
    if (redemptionEffectStarted.current) return;
    redemptionEffectStarted.current = true;

    const fragment = window.location.hash.startsWith("#")
      ? window.location.hash.slice(1)
      : window.location.hash;
    const candidateToken = new URLSearchParams(fragment).get("token")?.trim() ?? "";

    // The token fragment is not sent to the server, and is removed from the
    // address bar/history before any API request or portal interaction.
    window.history.replaceState(window.history.state, "", cleanPath);

    (async () => {
      try {
        setLoading(true);
        setError(null);

        if (candidateToken) {
          setInvitationToken(candidateToken);
          const invitation = await api.getExternalIEANInvitation(candidateToken);
          setContext(invitation);

          // A host-only HttpOnly cookie restores an already accepted session.
          // Do not accept a cookie belonging to a different request.
          try {
            const activeSession = await api.getExternalIEANSessionContext();
            if (activeSession.request.request_id === invitation.request_id) {
              setContext(invitationContextFromSession(activeSession));
              setAccepted(true);
              // The invitation has already been consumed; discard it from memory.
              setInvitationToken(null);
            }
          } catch {
            // No active session yet; retain the fragment token in memory only
            // until the participant accepts the invitation.
          }
        } else {
          // Reload after fragment removal: restore only from the HttpOnly cookie.
          const activeSession = await api.getExternalIEANSessionContext();
          setContext(invitationContextFromSession(activeSession));
          setAccepted(true);
        }
      } catch {
        setInvitationToken(null);
        setError("The invitation or participant session is unavailable, expired, or already consumed. Contact the issuer for assistance.");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const fields = useMemo(
    () => (context ? FIELDS[context.evidence_class] ?? [] : []),
    [context],
  );

  useEffect(() => {
    if (!context) return;

    const initial: Record<string, string> = {};
    for (const field of fields) initial[field.key] = "";

    setPayload(initial);
  }, [context, fields]);

  async function accept() {
    try {
      setAccepting(true);
      setError(null);

      if (!invitationToken) {
        throw new Error("Open a newly issued secure IEAN invitation link.");
      }
      const result: IEANExternalAcceptResponse =
        await api.acceptExternalIEANInvitation(invitationToken);

      setInvitationToken(null);
      setContext(result.context);
      setAccepted(true);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to accept invitation.",
      );
    } finally {
      setAccepting(false);
    }
  }

  async function startSubmission() {
    if (!context || !accepted) {
      setError("A valid IEAN participant session is required.");
      return;
    }

    try {
      setStarting(true);
      setError(null);

      setSubmission(
        await api.startExternalIEANSubmission(context.request_id),
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to start submission.",
      );
    } finally {
      setStarting(false);
    }
  }

  async function finalize(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!context || !accepted || !submission) {
      setError("Start the submission before finalizing it.");
      return;
    }

    const missing = fields.find(
      (field) =>
        field.required && !String(payload[field.key] ?? "").trim(),
    );

    if (missing) {
      setError(`${missing.label} is required.`);
      return;
    }

    try {
      setSubmitting(true);
      setError(null);

      setSubmission(
        await api.finalizeExternalIEANSubmission(
          context.request_id,
          submission.submission_id,
          payload,
        ),
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to finalize submission.",
      );
    } finally {
      setSubmitting(false);
    }
  }


  if (loading) {
    return (
      <main className="min-h-screen bg-slate-50 px-4 py-10">
        <div className="mx-auto max-w-5xl rounded-[30px] border border-slate-200 bg-white p-10 text-center text-sm font-medium text-slate-700 shadow-sm">
          Resolving secure IEAN invitation…
        </div>
      </main>
    );
  }

  if (error && !context) {
    return (
      <main className="min-h-screen bg-slate-50 px-4 py-10">
        <div className="mx-auto max-w-5xl rounded-[30px] border border-rose-200 bg-white p-10 shadow-sm">
          <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-rose-700">
            IEAN invitation
          </div>
          <h1 className="mt-2 text-2xl font-semibold text-slate-950">
            Invitation unavailable
          </h1>
          <p className="mt-2 text-sm leading-6 text-slate-700">{error}</p>
        </div>
      </main>
    );
  }

  if (!context) return null;

  const scopeMetadata = context.scope_metadata ?? {};
  const metadataEntries = Object.entries(scopeMetadata);
  const submissionComplete =
    submission && String(submission.status).toUpperCase() !== "STARTED";

  return (
    <main className="min-h-screen bg-slate-50 text-slate-950">
      <div className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-6 lg:py-12">
        <section className="overflow-hidden rounded-[30px] border border-slate-200 bg-white shadow-[0_24px_70px_rgba(15,23,42,0.08)]">
          <header className="bg-slate-950 px-6 py-8 text-white sm:px-8">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-300">
              Trading Truth Layer · IEAN
            </div>

            <div className="mt-3 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
              <div>
                <h1 className="text-2xl font-semibold tracking-[-0.03em] sm:text-3xl">
                  External Evidence Participation
                </h1>
                <p className="mt-2 max-w-3xl text-sm font-medium leading-6 text-slate-200">
                  This portal provides access only to one governed evidence
                  request. It does not grant workspace membership and does not
                  expose unrelated workspace or Registry information.
                </p>
                <div className="mt-3 inline-flex items-center rounded-full border border-slate-700 bg-slate-900 px-3 py-1.5 text-[11px] font-semibold text-white">
                  System timestamps are displayed in UTC.
                </div>
              </div>

              <div className="rounded-2xl border border-slate-700 bg-slate-900 px-4 py-3">
                <div className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-900">
                  Invitation
                </div>
                <div className="mt-1 text-sm font-semibold text-white">
                  {label(String(context.status))}
                </div>
              </div>
            </div>
          </header>

          <div className="px-6 py-6 sm:px-8">
            {error ? (
              <div
                role="alert"
                className="mb-6 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium leading-6 text-rose-900"
              >
                {error}
              </div>
            ) : null}

            <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Info
                label="Evidence class"
                value={label(context.evidence_class)}
                accent="indigo"
              />
              <Info
                label="Claim"
                value={`#${context.claim_id}`}
              />
              <Info
                label="Expires"
                value={dateTime(context.expires_at)}
              />
              <Info
                label="Request"
                value={context.request_id}
                mono
              />
            </section>

            <section className="mt-6 rounded-2xl border border-indigo-100 bg-indigo-50/70 p-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-indigo-900">
                Requested contribution
              </div>
              <h2 className="mt-2 text-lg font-semibold text-slate-950">
                {context.purpose || "External evidence request"}
              </h2>

              {context.instructions ? (
                <p className="mt-2 text-sm font-medium leading-6 text-slate-700">
                  {context.instructions}
                </p>
              ) : null}
            </section>

            <div className="mt-6 grid gap-6 lg:grid-cols-[0.9fr_1.1fr]">
              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-teal-900">
                  Participation identity
                </div>

                <div className="mt-4 space-y-3">
                  <Info
                    label="Name"
                    value={context.participant.name || "Not provided"}
                  />
                  <Info
                    label="Organization"
                    value={context.participant.organization || "Not provided"}
                  />
                  <Info
                    label="Participation type"
                    value={label(context.participant.participant_type)}
                  />
                  <Info
                    label="Identity assurance"
                    value={
                      context.participant.identity_assurance_level
                        ? label(context.participant.identity_assurance_level)
                        : "Not disclosed"
                    }
                    accent="teal"
                  />
                </div>

                {!accepted ? (
                  <button
                    type="button"
                    disabled={accepting}
                    onClick={() => void accept()}
                    className="mt-5 w-full rounded-xl bg-slate-950 px-4 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-900 disabled:opacity-50"
                  >
                    {accepting
                      ? "Establishing secure session…"
                      : "Accept invitation"}
                  </button>
                ) : (
                  <div className="mt-5 rounded-xl border border-teal-200 bg-teal-50 px-3.5 py-3 text-[10px] font-semibold leading-5 text-teal-900">
                    Scoped participation session established for this request.
                  </div>
                )}
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-indigo-900">
                  Governed request scope
                </div>

                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <Info
                    label="Evidence class"
                    value={label(context.evidence_class)}
                    accent="indigo"
                  />
                  <Info
                    label="Claim"
                    value={`#${context.claim_id}`}
                  />
                  <Info
                    label="Period start"
                    value={dateTime(context.period_start)}
                  />
                  <Info
                    label="Period end"
                    value={dateTime(context.period_end)}
                  />
                  <Info
                    label="Subject reference"
                    value={context.subject_reference || "TTL will generate after request validation"}
                  />
                </div>

                <div className="mt-4 rounded-2xl border border-teal-200 bg-teal-50/70 p-4">
                  <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-teal-900">
                    Scope authority
                  </div>
                  <div className="mt-1 text-sm font-semibold text-slate-950">
                    TTL-governed request envelope
                  </div>
                  <p className="mt-1 text-xs font-medium leading-5 text-slate-700">
                    The participant should submit only evidence relevant to
                    the request, evidence class and period presented here.
                  </p>
                </div>

                {metadataEntries.length > 0 ? (
                  <details className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                    <summary className="cursor-pointer text-[10px] font-bold uppercase tracking-[0.1em] text-slate-800">
                      View read-only system scope metadata
                    </summary>
                    <pre className="mt-3 max-h-64 overflow-auto rounded-2xl bg-slate-950 p-4 text-[10px] leading-5 text-slate-200">
                      {JSON.stringify(scopeMetadata, null, 2)}
                    </pre>
                  </details>
                ) : (
                  <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                    <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-800">
                      System metadata
                    </div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">
                      No additional metadata snapshot is exposed for this
                      request.
                    </div>
                    <div className="mt-1 text-xs font-medium leading-5 text-slate-700">
                      The structured request fields above remain the governing
                      participation boundary.
                    </div>
                  </div>
                )}
              </section>
            </div>

            <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-violet-900">
                Submission workflow
              </div>

              {!submission && accepted ? (
                <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-5">
                  <div className="text-sm font-semibold text-slate-950">
                    Start governed submission
                  </div>
                  <p className="mt-1 text-xs font-medium leading-5 text-slate-700">
                    A submission record is opened before the evidence payload
                    is finalized. The payload remains bound to this request
                    and participant session.
                  </p>

                  <button
                    type="button"
                    disabled={starting || !accepted}
                    onClick={() => void startSubmission()}
                    className="mt-4 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-slate-900 disabled:opacity-50"
                  >
                    {starting ? "Starting…" : "Start submission"}
                  </button>
                </div>
              ) : null}

              {submission ? (
                <form onSubmit={finalize} className="mt-4 space-y-4">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3">
                    <div className="text-[10px] font-bold uppercase tracking-[0.11em] text-slate-900">
                      Submission identifier
                    </div>
                    <div className="mt-1 break-all font-mono text-xs font-semibold text-slate-950">
                      {submission.submission_id}
                    </div>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-3">
                    <SubmissionState
                      label="Submission state"
                      value={label(String(submission.status))}
                      tone="slate"
                    />
                    <SubmissionState
                      label="Assurance state"
                      value={
                        "assurance_state" in submission
                          ? label(
                              String(
                                submission.assurance_state ?? "Not assessed",
                              ),
                            )
                          : "Not assessed"
                      }
                      tone="teal"
                    />
                    <SubmissionState
                      label="Canonicalization"
                      value={
                        "canonicalization_state" in submission
                          ? label(
                              String(
                                submission.canonicalization_state ??
                                  "Pending UEA",
                              ),
                            )
                          : "Pending UEA"
                      }
                      tone="indigo"
                    />
                  </div>

                  <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 px-4 py-3.5">
                    <div className="text-[11px] font-bold uppercase tracking-[0.12em] text-indigo-950">
                      Submission guidance
                    </div>
                    <p className="mt-1.5 text-xs font-medium leading-5 text-indigo-950">
                      Fields marked with <span className="font-bold">*</span>{" "}
                      are required. Examples are guidance only; replace them
                      with the participant&apos;s own factual information.
                    </p>
                  </div>

                  {fields.map((field) => (
                    <label key={field.key} className="block">
                      <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-[0.11em] text-slate-900">
                        {field.label}
                        {field.required ? " *" : ""}
                      </span>

                      {field.type === "textarea" ? (
                        <textarea
                          rows={5}
                          required={field.required}
                          value={payload[field.key] ?? ""}
                          placeholder={field.placeholder}
                          onChange={(event) =>
                            setPayload((current) => ({
                              ...current,
                              [field.key]: event.target.value,
                            }))
                          }
                          className="w-full resize-y rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-950 placeholder:text-slate-400 outline-none focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
                        />
                      ) : (
                        <input
                          required={field.required}
                          type={field.type ?? "text"}
                          value={payload[field.key] ?? ""}
                          placeholder={field.placeholder}
                          onChange={(event) =>
                            setPayload((current) => ({
                              ...current,
                              [field.key]: event.target.value,
                            }))
                          }
                          className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-950 placeholder:text-slate-400 outline-none focus:border-indigo-500 focus:ring-4 focus:ring-indigo-100"
                        />
                      )}

                      {field.example ? (
                        <div className="mt-1.5 text-xs font-medium leading-5 text-slate-700">
                          {field.example}
                        </div>
                      ) : null}
                    </label>
                  ))}

                  <div className="rounded-xl border border-indigo-100 bg-indigo-50/70 px-3.5 py-3 text-xs font-medium leading-5 text-indigo-950">
                    Your information is submitted within the governed request
                    scope shown above. IEAN preserves attribution and
                    participation context; UEA and the Evidence Registry own
                    canonical evidence representation downstream.
                  </div>

                  {String(submission.status).toUpperCase() === "STARTED" ? (
                    <button
                      type="submit"
                      disabled={submitting}
                      className="w-full rounded-xl bg-slate-950 px-4 py-3 text-xs font-semibold text-white transition hover:bg-slate-900 disabled:opacity-50"
                    >
                      {submitting ? "Submitting evidence…" : "Submit evidence"}
                    </button>
                  ) : null}
                </form>
              ) : null}

              {submissionComplete ? (
                <div className="mt-5 rounded-2xl border border-teal-200 bg-teal-50/70 p-5">
                  <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-teal-900">
                    Submission integrity
                  </div>

                  <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <SubmissionState
                      label="Submission state"
                      value={label(String(submission?.status))}
                      tone="slate"
                    />
                    <SubmissionState
                      label="Assurance"
                      value={
                        "assurance_state" in submission
                          ? label(
                              String(
                                submission.assurance_state ?? "Not assessed",
                              ),
                            )
                          : "Not assessed"
                      }
                      tone="teal"
                    />
                    <SubmissionState
                      label="Canonicalization"
                      value={
                        "canonicalization_state" in submission
                          ? label(
                              String(
                                submission.canonicalization_state ??
                                  "Pending UEA",
                              ),
                            )
                          : "Pending UEA"
                      }
                      tone="indigo"
                    />
                    <SubmissionState
                      label="Content hash"
                      value={
                        "content_hash" in submission
                          ? String(
                              submission.content_hash ?? "Not available",
                            )
                          : "Not available"
                      }
                      tone="slate"
                      mono
                    />
                  </div>

                  {"canonical_evidence_id" in submission! &&
                  submission?.canonical_evidence_id ? (
                    <div className="mt-4 rounded-xl border border-teal-200 bg-white px-3.5 py-3">
                      <div className="text-[10px] font-bold uppercase tracking-[0.11em] text-slate-900">
                        Canonical evidence identifier
                      </div>
                      <code className="mt-1 block break-all font-mono text-xs font-semibold text-slate-950">
                        {submission.canonical_evidence_id}
                      </code>
                    </div>
                  ) : (
                    <div className="mt-4 rounded-xl border border-slate-200 bg-white px-3.5 py-3">
                      <div className="text-[10px] font-bold uppercase tracking-[0.11em] text-slate-900">
                        Canonical evidence
                      </div>
                      <div className="mt-1 text-xs font-medium leading-5 text-slate-700">
                        No canonical evidence identifier has been returned yet.
                        Registry linkage should be verified from the downstream
                        UEA and Evidence Registry state.
                      </div>
                    </div>
                  )}
                </div>
              ) : null}
            </section>

            <footer className="mt-6 border-t border-slate-200 pt-5 text-xs font-medium leading-5 text-slate-700">
              IEAN · governed external participation · no workspace membership ·{" "}
              <Link
                href="/how-it-works"
                className="font-semibold text-indigo-800 hover:text-slate-950"
              >
                About TTL
              </Link>
            </footer>
          </div>
        </section>
      </div>
    </main>
  );
}


function SubmissionState({
  label: fieldLabel,
  value,
  tone = "slate",
  mono = false,
}: {
  label: string;
  value: string;
  tone?: "slate" | "indigo" | "teal";
  mono?: boolean;
}) {
  const boxTone =
    tone === "teal"
      ? "border-teal-200 bg-teal-50/70"
      : tone === "indigo"
        ? "border-indigo-200 bg-indigo-50/70"
        : "border-slate-200 bg-slate-50/80";

  const labelTone =
    tone === "teal"
      ? "text-teal-900"
      : tone === "indigo"
        ? "text-indigo-900"
        : "text-slate-800";

  return (
    <div className={`rounded-xl border px-3.5 py-3 ${boxTone}`}>
      <div className={`text-[10px] font-bold uppercase tracking-[0.11em] ${labelTone}`}>
        {fieldLabel}
      </div>
      <div
        className={`mt-1.5 break-all text-xs font-semibold text-slate-950 ${
          mono ? "font-mono text-[10px]" : ""
        }`}
      >
        {value}
      </div>
    </div>
  );
}

function Info({
  label: fieldLabel,
  value,
  mono = false,
  accent = "slate",
}: {
  label: string;
  value: string;
  mono?: boolean;
  accent?: "slate" | "indigo" | "teal";
}) {
  const labelTone =
    accent === "indigo"
      ? "text-indigo-900"
      : accent === "teal"
        ? "text-teal-900"
        : "text-slate-700";

  const valueTone =
    accent === "indigo"
      ? "text-indigo-950"
      : accent === "teal"
        ? "text-teal-950"
        : "text-slate-950";

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-3">
      <div
        className={`text-[10px] font-bold uppercase tracking-[0.11em] ${labelTone}`}
      >
        {fieldLabel}
      </div>
      <div
        className={`mt-1.5 break-words text-sm font-semibold ${valueTone} ${
          mono ? "font-mono text-[10px]" : ""
        }`}
      >
        {value}
      </div>
    </div>
  );
}
