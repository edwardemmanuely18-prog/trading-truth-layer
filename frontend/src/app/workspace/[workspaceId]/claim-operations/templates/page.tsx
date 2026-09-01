"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";

import { api } from "@/lib/api";
import ClaimOperationsPageShell, {
  Badge,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";

type TemplateRecord = Record<string, unknown>;

const TEMPLATE_TYPES = [
  "monthly",
  "quarterly",
  "annual",
  "portfolio",
  "fund",
  "strategy",
  "copy_trading",
  "broker",
  "allocator",
  "institutional",
  "custom",
];

export default function ClaimTemplatesV2Page() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  const [templates, setTemplates] = useState<
    TemplateRecord[]
  >([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [templateType, setTemplateType] =
    useState("custom");
  const [methodology, setMethodology] =
    useState("");
  const [visibility, setVisibility] =
    useState("private");
  const [creating, setCreating] =
    useState(false);

  async function loadTemplates() {
    try {
      setLoading(true);
      setError("");

      const result =
        await api.getClaimPresets(workspaceId);

      setTemplates(
        Array.isArray(result)
          ? (result as unknown as TemplateRecord[])
          : []
      );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Unable to load the template registry."
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadTemplates();
  }, [workspaceId]);

  async function createTemplate() {
    if (!name.trim() || !methodology.trim()) {
      setError(
        "Template name and methodology are required."
      );
      return;
    }

    try {
      setCreating(true);
      setError("");

      await api.createClaimTemplate({
        workspace_id: workspaceId,
        name: name.trim(),
        description: description.trim(),
        template_type: templateType,
        included_member_ids_json: [],
        included_symbols_json: [],
        excluded_trade_ids_json: [],
        methodology_notes: methodology.trim(),
        visibility,
        active: true,
      });

      setName("");
      setDescription("");
      setMethodology("");

      await loadTemplates();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Unable to create the template."
      );
    } finally {
      setCreating(false);
    }
  }

  const systemCount = templates.filter(
    (template) =>
      String(
        template.scope ??
          template.source ??
          "system"
      ).toLowerCase() === "system"
  ).length;

  const activeCount = templates.filter(
    (template) =>
      template.active !== false
  ).length;

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="templates"
      eyebrow="Institutional Blueprint Registry"
      title="Templates"
      description="Standardize complete institutional claim blueprints. V2 keeps the proven V1 template workflow but expands the meaning of a template beyond saved trade-form values."
    >
      <div className="grid gap-4 md:grid-cols-4">
        <Metric
          label="Total Templates"
          value={String(templates.length)}
        />
        <Metric
          label="System Templates"
          value={String(systemCount)}
        />
        <Metric
          label="Workspace Templates"
          value={String(
            Math.max(
              templates.length - systemCount,
              0
            )
          )}
        />
        <Metric
          label="Active Templates"
          value={String(activeCount)}
        />
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-[0.85fr_1.35fr]">
        <Panel
          title="Create Institutional Blueprint"
          description="The current backend template contract can store reusable scope and methodology. UCS V2 can later extend the template payload with the full canonical requirement profile."
        >
          <div className="space-y-4">
            <Field
              label="Template Name"
              value={name}
              onChange={setName}
              placeholder="Quarterly Institutional Review"
            />

            <div>
              <label className="text-sm font-semibold text-slate-800">
                Template Type
              </label>
              <select
                value={templateType}
                onChange={(event) =>
                  setTemplateType(
                    event.target.value
                  )
                }
                className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm"
              >
                {TEMPLATE_TYPES.map((value) => (
                  <option
                    key={value}
                    value={value}
                  >
                    {value}
                  </option>
                ))}
              </select>
            </div>

            <TextArea
              label="Description"
              value={description}
              onChange={setDescription}
              placeholder="What recurring institutional workflow does this blueprint standardize?"
            />

            <TextArea
              label="Methodology Notes"
              value={methodology}
              onChange={setMethodology}
              placeholder="Define methodology, evidence scope, governance expectations and recurring review logic."
            />

            <div>
              <label className="text-sm font-semibold text-slate-800">
                Visibility
              </label>
              <select
                value={visibility}
                onChange={(event) =>
                  setVisibility(
                    event.target.value
                  )
                }
                className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm"
              >
                <option value="private">
                  Private
                </option>
                <option value="unlisted">
                  Unlisted
                </option>
                <option value="public">
                  Public
                </option>
              </select>
            </div>

            {error ? (
              <div className="rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
                {error}
              </div>
            ) : null}

            <button
              type="button"
              disabled={creating}
              onClick={() => void createTemplate()}
              className="rounded-2xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white disabled:opacity-50"
            >
              {creating
                ? "Creating..."
                : "Create Blueprint"}
            </button>
          </div>
        </Panel>

        <Panel
          title="Template Registry"
          description="Templates are complete institutional blueprints intended to reduce repetitive claim-authoring work."
        >
          {loading ? (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map(
                (_, index) => (
                  <div
                    key={index}
                    className="h-24 animate-pulse rounded-2xl bg-slate-100"
                  />
                )
              )}
            </div>
          ) : templates.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-8 text-center text-sm text-slate-500">
              No templates are registered for this workspace.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-[0.14em] text-slate-400">
                    <th className="px-4 py-3">
                      Template
                    </th>
                    <th className="px-4 py-3">
                      Type
                    </th>
                    <th className="px-4 py-3">
                      Scope
                    </th>
                    <th className="px-4 py-3">
                      Status
                    </th>
                    <th className="px-4 py-3 text-right">
                      Action
                    </th>
                  </tr>
                </thead>

                <tbody>
                  {templates.map(
                    (template, index) => (
                      <tr
                        key={String(
                          template.id ??
                            index
                        )}
                        className="border-b border-slate-100 last:border-0"
                      >
                        <td className="px-4 py-4">
                          <div className="font-semibold text-slate-900">
                            {String(
                              template.name ??
                                "Unnamed Template"
                            )}
                          </div>
                          <div className="mt-1 max-w-lg text-xs leading-5 text-slate-500">
                            {String(
                              template.description ??
                                template.methodology_notes ??
                                "Institutional blueprint"
                            )}
                          </div>
                        </td>

                        <td className="px-4 py-4 text-slate-600">
                          {String(
                            template.template_type ??
                              "custom"
                          )}
                        </td>

                        <td className="px-4 py-4 text-slate-600">
                          {String(
                            template.scope ??
                              template.source ??
                              "System"
                          )}
                        </td>

                        <td className="px-4 py-4">
                          <Badge
                            value={
                              template.active === false
                                ? "Inactive"
                                : "Active"
                            }
                            tone={
                              template.active === false
                                ? "warning"
                                : "success"
                            }
                          />
                        </td>

                        <td className="px-4 py-4 text-right">
                          {template.id ? (
                            <Link
                              href={`/workspace/${workspaceId}/claim-operations/builder?templateId=${encodeURIComponent(
                                String(
                                  template.id
                                )
                              )}`}
                              className="rounded-xl bg-slate-950 px-3 py-2 text-xs font-semibold text-white"
                            >
                              Use Template
                            </Link>
                          ) : (
                            <span className="text-xs text-slate-400">
                              No ID
                            </span>
                          )}
                        </td>
                      </tr>
                    )
                  )}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <div className="mt-6 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="text-xl font-semibold text-slate-950">
          Institutional Template Lifecycle
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-5">
          {[
            ["1", "Create Blueprint"],
            ["2", "Governance Review"],
            ["3", "Save Registry"],
            ["4", "Apply to Builder"],
            ["5", "Verification Lifecycle"],
          ].map(([number, label]) => (
            <div
              key={number}
              className="rounded-2xl border border-slate-200 bg-slate-50 p-4"
            >
              <div className="text-xs font-semibold text-slate-400">
                {number}
              </div>
              <div className="mt-2 text-sm font-semibold text-slate-800">
                {label}
              </div>
            </div>
          ))}
        </div>

        <div className="mt-5 rounded-2xl border border-blue-200 bg-blue-50 p-5 text-sm leading-7 text-blue-900/80">
          The current template persistence contract remains compatible with
          reusable V1 scope/methodology fields. Future V2 blueprint extensions
          should add the full UCS requirement profile without changing the
          underlying Claim Operations ownership boundary.
        </div>
      </div>

      <div className="mt-6">
        <Link
          href={`/workspace/${workspaceId}/claim-operations/builder`}
          className="inline-flex rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white"
        >
          Open UCS V2 Claim Builder →
        </Link>
      </div>
    </ClaimOperationsPageShell>
  );
}

function Field({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
}) {
  return (
    <label className="block">
      <span className="text-sm font-semibold text-slate-800">
        {label}
      </span>
      <input
        value={value}
        onChange={(event) =>
          onChange(event.target.value)
        }
        placeholder={placeholder}
        className="mt-2 w-full rounded-2xl border border-slate-300 px-4 py-3 text-sm"
      />
    </label>
  );
}

function TextArea({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
}) {
  return (
    <label className="block">
      <span className="text-sm font-semibold text-slate-800">
        {label}
      </span>
      <textarea
        value={value}
        onChange={(event) =>
          onChange(event.target.value)
        }
        rows={5}
        placeholder={placeholder}
        className="mt-2 w-full rounded-2xl border border-slate-300 px-4 py-3 text-sm leading-6"
      />
    </label>
  );
}
