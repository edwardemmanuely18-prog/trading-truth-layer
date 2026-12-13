"use client";

import { useMemo, useState } from "react";
import type {
  IECProviderConnection,
  IECSourceNode,
  IECSourceRelationship,
} from "@/lib/api";

type RelationshipStyle = {
  label: string;
  color: string;
  borderColor: string;
  backgroundColor: string;
  dash: string;
};

const RELATIONSHIP_STYLES: Record<string, RelationshipStyle> = {
  SAME_ACCOUNT_FAMILY: {
    label: "Same account family",
    color: "#0284c7",
    borderColor: "#bae6fd",
    backgroundColor: "#f0f9ff",
    dash: "5 3",
  },
  CONTROLLED_BY: {
    label: "Controlled by",
    color: "#7c3aed",
    borderColor: "#ddd6fe",
    backgroundColor: "#f5f3ff",
    dash: "2 3",
  },
  REPORTS_TO: {
    label: "Reports to",
    color: "#059669",
    borderColor: "#a7f3d0",
    backgroundColor: "#ecfdf5",
    dash: "8 3",
  },
  OWNED_BY: {
    label: "Owned by",
    color: "#c2410c",
    borderColor: "#fed7aa",
    backgroundColor: "#fff7ed",
    dash: "6 2 1 2",
  },
  CUSTODY_RELATIONSHIP: {
    label: "Custody relationship",
    color: "#db2777",
    borderColor: "#fbcfe8",
    backgroundColor: "#fdf2f8",
    dash: "3 2",
  },
  SAME_PROVIDER: {
    label: "Same provider",
    color: "#0d9488",
    borderColor: "#99f6e4",
    backgroundColor: "#f0fdfa",
    dash: "10 3",
  },
  OTHER_DOCUMENTED: {
    label: "Other / documented",
    color: "#64748b",
    borderColor: "#cbd5e1",
    backgroundColor: "#f8fafc",
    dash: "5 4",
  },
};

function normalizeRelationshipType(value?: string | null): string {
  const normalized = (value || "OTHER_DOCUMENTED")
    .trim()
    .toUpperCase()
    .replace(/[\s-]+/g, "_");
  return normalized === "OTHER" ? "OTHER_DOCUMENTED" : normalized;
}

function relationshipStyle(value?: string | null): RelationshipStyle {
  return RELATIONSHIP_STYLES[normalizeRelationshipType(value)] ?? RELATIONSHIP_STYLES.OTHER_DOCUMENTED;
}

function humanize(value?: string | null): string {
  if (!value) return "Not reported";
  return value
    .trim()
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .toLowerCase()
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function SourceNodeCard({
  node,
  sourceNodeId,
  role,
  connection,
  selected,
  onSelect,
}: {
  node?: IECSourceNode;
  sourceNodeId: string;
  role: "Source" | "Related source" | "Provider node";
  connection?: IECProviderConnection;
  selected: boolean;
  onSelect: (sourceNodeId: string) => void;
}) {
  if (!node) {
    return (
      <div className="min-w-0 rounded-xl border border-dashed border-amber-300 bg-amber-50/70 p-4">
        <span className="inline-flex rounded-md border border-amber-200 bg-white px-2 py-1 text-[9px] font-bold uppercase tracking-[0.12em] text-amber-800">
          Unresolved endpoint
        </span>
        <p className="mt-2 text-sm font-semibold text-slate-800">Source node unavailable</p>
        <code className="mt-1 block break-all text-[10px] text-slate-500">{sourceNodeId}</code>
      </div>
    );
  }

  const connected = Boolean(connection?.connected);
  const connectionLabel = connection
    ? connected ? "Connected" : "Disconnected"
    : humanize(node.state);
  const dotClass = connection
    ? connected ? "bg-emerald-500" : "bg-amber-500"
    : node.state.toUpperCase() === "ACTIVE" ? "bg-cyan-500" : "bg-slate-400";

  return (
    <button
      type="button"
      onClick={() => onSelect(node.source_node_id)}
      aria-pressed={selected}
      aria-label={`Select ${role.toLowerCase()} ${node.source_label} for source identity details`}
      title={`${node.source_label} · ${node.psc_id}`}
      className={`group min-w-0 rounded-xl border bg-slate-950 p-4 text-left shadow-sm transition hover:border-cyan-400 hover:bg-slate-900 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:ring-offset-2 ${selected ? "border-amber-400 ring-2 ring-amber-200" : "border-slate-800"}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[9px] font-bold uppercase tracking-[0.15em] text-cyan-200">{role}</span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.06] px-2 py-1 text-[9px] font-semibold text-slate-200">
          <span className={`h-1.5 w-1.5 rounded-full ${dotClass}`} />
          {connectionLabel}
        </span>
      </div>
      <p className="mt-3 break-words text-sm font-semibold leading-5 text-white">{node.source_label}</p>
      <p className="mt-1 text-[9px] font-medium uppercase tracking-[0.1em] text-slate-400">{humanize(node.source_category)}</p>
      <div className="mt-3 border-t border-white/10 pt-2">
        <span className="block text-[8px] font-bold uppercase tracking-[0.12em] text-slate-500">PSC identity</span>
        <code className="mt-1 block break-all text-[10px] leading-4 text-slate-300">{node.psc_id || "Not attached"}</code>
      </div>
    </button>
  );
}

function RelationshipConnector({ style }: { style: RelationshipStyle }) {
  return (
    <div className="flex min-w-0 flex-col items-center justify-center gap-2 py-1 lg:px-2">
      <span
        className="max-w-full rounded-lg border px-3 py-2 text-center text-[10px] font-bold leading-4"
        style={{
          color: style.color,
          borderColor: style.borderColor,
          backgroundColor: style.backgroundColor,
        }}
      >
        {style.label}
      </span>
      <svg aria-hidden="true" viewBox="0 0 112 18" className="hidden h-5 w-full max-w-[112px] lg:block">
        <path d="M2 9 H101" stroke={style.color} strokeWidth="2" strokeDasharray={style.dash} fill="none" />
        <path d="M94 2 L106 9 L94 16" stroke={style.color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" fill="none" />
      </svg>
      <svg aria-hidden="true" viewBox="0 0 20 28" className="h-6 w-5 lg:hidden">
        <path d="M10 1 V20" stroke={style.color} strokeWidth="2" strokeDasharray={style.dash} fill="none" />
        <path d="M4 16 L10 25 L16 16" stroke={style.color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" fill="none" />
      </svg>
      <span className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">Declared direction</span>
    </div>
  );
}

export default function CanonicalSourceRelationships({
  nodes,
  relationships,
  connections,
  institutionalSystemCount,
  formatEffectiveDate,
}: {
  nodes: IECSourceNode[];
  relationships: IECSourceRelationship[];
  connections: IECProviderConnection[];
  institutionalSystemCount: number;
  formatEffectiveDate: (value?: string | null) => string;
}) {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [isExpanded, setIsExpanded] = useState(true);

  const nodeById = useMemo(
    () => new Map(nodes.map((node) => [node.source_node_id, node])),
    [nodes],
  );
  const connectionById = useMemo(
    () => new Map(connections.map((connection) => [connection.id, connection])),
    [connections],
  );
  const linkedNodeIds = useMemo(() => {
    const ids = new Set<string>();
    for (const relationship of relationships) {
      ids.add(relationship.source_node_id);
      ids.add(relationship.related_source_node_id);
    }
    return ids;
  }, [relationships]);
  const unlinkedNodes = useMemo(
    () => nodes.filter((node) => !linkedNodeIds.has(node.source_node_id)),
    [nodes, linkedNodeIds],
  );
  const selectedNode = selectedNodeId ? nodeById.get(selectedNodeId) ?? null : null;
  const selectedConnection = selectedNode?.connection_id
    ? connectionById.get(selectedNode.connection_id)
    : undefined;
  const relationshipTypes = Array.from(
    new Set(relationships.map((relationship) => normalizeRelationshipType(relationship.relationship_type))),
  );

  return (
    <section className="mb-8 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm" aria-label="Canonical source relationships">
      <header className="flex flex-col gap-4 border-b border-slate-200 px-5 py-5 sm:px-6 lg:flex-row lg:items-end lg:justify-between">
        <div className="min-w-0">
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-cyan-800">Topology map · persisted institutional semantics</div>
          <h2 className="mt-1 text-lg font-semibold tracking-tight text-slate-950">Canonical source relationships</h2>
          <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">
            Each pathway follows the recorded direction from source to related source. Only relationships persisted in this institution profile are displayed.
          </p>
        </div>
        <div className="flex max-w-full flex-wrap items-center gap-2 text-[10px] font-semibold text-slate-600" aria-label="Relationship type legend">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-200 bg-cyan-50 px-2.5 py-1 text-cyan-800">
            <span className="h-1.5 w-1.5 rounded-full bg-cyan-600" />
            PSC-backed node
          </span>
          {relationshipTypes.map((relationshipType) => {
            const style = relationshipStyle(relationshipType);
            return (
              <span
                key={relationshipType}
                className="inline-flex items-center rounded-full border px-2.5 py-1"
                style={{
                  color: style.color,
                  borderColor: style.borderColor,
                  backgroundColor: style.backgroundColor,
                }}
              >
                {style.label}
              </span>
            );
          })}
        </div>
      </header>

      <div className="px-4 pt-4 sm:px-6">
        <button
          type="button"
          aria-expanded={isExpanded}
          aria-controls="canonical-source-relationships-content"
          onClick={() => setIsExpanded((current) => !current)}
          className="flex w-full items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white/90 px-3 py-2 text-left text-[11px] font-semibold text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
        >
          <span>{isExpanded ? "Collapse canonical source relationships" : "Expand canonical source relationships"}</span>
          <span aria-hidden="true" className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-slate-100 text-sm font-bold text-slate-600">{isExpanded ? "−" : "+"}</span>
        </button>
      </div>

      <div id="canonical-source-relationships-content" hidden={!isExpanded}>
      <div className="space-y-5 p-4 sm:p-6">
        {nodes.length === 0 ? (
          <div className="grid min-h-[170px] place-items-center rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 py-8 text-center">
            <div>
              <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-xl border border-dashed border-slate-300 text-sm font-bold text-slate-400">∅</div>
              <h3 className="mt-3 text-sm font-semibold text-slate-800">Topology has no mapped provider nodes</h3>
              <p className="mt-1 text-xs text-slate-500">Attach an existing PSC-backed source to populate the topology.</p>
            </div>
          </div>
        ) : relationships.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-5">
            <p className="text-sm font-semibold text-slate-800">No source relationships have been declared</p>
            <p className="mt-1 text-xs leading-5 text-slate-500">Provider identities remain visible below. No connectors are inferred from shared providers, institution names or other metadata.</p>
          </div>
        ) : (
          <div className="space-y-3" aria-label="Persisted directed relationship pathways">
            {relationships.map((relationship) => {
              const source = nodeById.get(relationship.source_node_id);
              const related = nodeById.get(relationship.related_source_node_id);
              const style = relationshipStyle(relationship.relationship_type);
              return (
                <article key={relationship.relationship_id} className="rounded-2xl border border-slate-200 bg-slate-50/70 p-3 sm:p-4">
                  <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(0,1fr)_150px_minmax(0,1fr)] lg:items-center">
                    <SourceNodeCard
                      node={source}
                      sourceNodeId={relationship.source_node_id}
                      role="Source"
                      connection={source?.connection_id ? connectionById.get(source.connection_id) : undefined}
                      selected={Boolean(source && selectedNodeId === source.source_node_id)}
                      onSelect={setSelectedNodeId}
                    />
                    <RelationshipConnector style={style} />
                    <SourceNodeCard
                      node={related}
                      sourceNodeId={relationship.related_source_node_id}
                      role="Related source"
                      connection={related?.connection_id ? connectionById.get(related.connection_id) : undefined}
                      selected={Boolean(related && selectedNodeId === related.source_node_id)}
                      onSelect={setSelectedNodeId}
                    />
                  </div>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-2 text-[9px] text-slate-500">
                    <span>Relationship ID <code className="font-mono text-slate-600">{relationship.relationship_id}</code></span>
                    <span>Effective from {formatEffectiveDate(relationship.effective_from)}</span>
                  </div>
                </article>
              );
            })}
          </div>
        )}

        {unlinkedNodes.length > 0 && (
          <section className="rounded-xl border border-slate-200 bg-white p-4" aria-label="Unlinked provider source nodes">
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Unlinked provider nodes</h3>
                <p className="mt-1 text-[10px] leading-4 text-slate-500">Persisted source identities with no declared relationship edge in this profile.</p>
              </div>
              <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[9px] font-bold text-slate-600">{unlinkedNodes.length} unlinked</span>
            </div>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {unlinkedNodes.map((node) => (
                <SourceNodeCard
                  key={node.source_node_id}
                  node={node}
                  sourceNodeId={node.source_node_id}
                  role="Provider node"
                  connection={node.connection_id ? connectionById.get(node.connection_id) : undefined}
                  selected={selectedNodeId === node.source_node_id}
                  onSelect={setSelectedNodeId}
                />
              ))}
            </div>
          </section>
        )}

        {selectedNode && (
          <section className="rounded-xl border border-amber-200 bg-amber-50/80 p-4" role="status" aria-live="polite">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-amber-800">Selected source node</div>
                <h3 className="mt-1 break-words text-base font-semibold text-slate-950">{selectedNode.source_label}</h3>
                <p className="mt-1 text-xs text-slate-600">{humanize(selectedNode.source_category)} · {selectedConnection ? selectedConnection.connected ? "Connected" : "Disconnected" : humanize(selectedNode.state)}</p>
              </div>
              <button type="button" onClick={() => setSelectedNodeId(null)} className="rounded-lg border border-amber-300 bg-white px-3 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100">
                Close node details
              </button>
            </div>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <div className="min-w-0 rounded-lg border border-amber-200/80 bg-white p-3">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Provider source context</div>
                <div className="mt-1 break-all font-mono text-xs text-slate-800">{selectedNode.psc_id || "Not recorded"}</div>
              </div>
              <div className="min-w-0 rounded-lg border border-amber-200/80 bg-white p-3">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Source node ID</div>
                <div className="mt-1 break-all font-mono text-xs text-slate-800">{selectedNode.source_node_id}</div>
              </div>
              <div className="min-w-0 rounded-lg border border-amber-200/80 bg-white p-3">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Provider connection</div>
                <div className="mt-1 break-all font-mono text-xs text-slate-800">{selectedNode.connection_id || "Not linked"}</div>
              </div>
            </div>
          </section>
        )}

        <section className="overflow-hidden rounded-xl border border-slate-200 bg-white" aria-label="Declared relationships register">
          <div className="border-b border-slate-200 px-4 py-3">
            <h3 className="text-sm font-semibold text-slate-950">Declared Relationships Register</h3>
            <p className="mt-1 text-[10px] leading-4 text-slate-500">The complete persisted source, relationship type, related source and effective-date record. Missing endpoints are reported, not silently omitted.</p>
          </div>
          {relationships.length === 0 ? (
            <div className="px-4 py-8 text-center text-xs text-slate-500">No relationship records are persisted for this profile.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-[760px] w-full border-collapse">
                <thead className="bg-slate-50">
                  <tr className="text-left text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">
                    <th className="px-4 py-3">Source</th>
                    <th className="px-4 py-3">Relationship</th>
                    <th className="px-4 py-3">Related source</th>
                    <th className="px-4 py-3">Effective from</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {relationships.map((relationship) => {
                    const source = nodeById.get(relationship.source_node_id);
                    const related = nodeById.get(relationship.related_source_node_id);
                    const style = relationshipStyle(relationship.relationship_type);
                    return (
                      <tr key={relationship.relationship_id} className="align-top">
                        <td className="max-w-[240px] px-4 py-3">
                          <div className="break-words text-xs font-semibold text-slate-900">{source?.source_label || "Source node unavailable"}</div>
                          <code className="mt-1 block break-all text-[9px] text-slate-500">{source?.psc_id || relationship.source_node_id}</code>
                        </td>
                        <td className="px-4 py-3">
                          <span className="inline-flex max-w-[190px] rounded-lg border px-2.5 py-2 text-[10px] font-bold leading-4"
                            style={{ color: style.color, borderColor: style.borderColor, backgroundColor: style.backgroundColor }}>
                            {style.label}
                          </span>
                        </td>
                        <td className="max-w-[240px] px-4 py-3">
                          <div className="break-words text-xs font-semibold text-slate-900">{related?.source_label || "Related source unavailable"}</div>
                          <code className="mt-1 block break-all text-[9px] text-slate-500">{related?.psc_id || relationship.related_source_node_id}</code>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-600">{formatEffectiveDate(relationship.effective_from)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      <footer className="grid gap-3 border-t border-slate-200 bg-slate-50/70 p-4 sm:grid-cols-3 sm:px-6">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Provider nodes</div>
          <div className="mt-1 text-sm font-semibold text-slate-900">{nodes.length} mapped</div>
        </div>
        <div>
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Declared relationships</div>
          <div className="mt-1 text-sm font-semibold text-slate-900">{relationships.length} persisted</div>
        </div>
        <div>
          <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Institution-owned interfaces</div>
          <div className="mt-1 text-sm font-semibold text-slate-900">{institutionalSystemCount} registered <span className="font-normal text-slate-500">· separate lane, no edge inferred</span></div>
        </div>
      </footer>
      <div className="border-t border-slate-200 px-5 py-3 text-[10px] leading-5 text-slate-500 sm:px-6">
        A declared relationship is persisted topology metadata; it does not independently establish legal ownership, control, custody, source independence or claim sufficiency.
      </div>
      </div>
    </section>
  );
}
