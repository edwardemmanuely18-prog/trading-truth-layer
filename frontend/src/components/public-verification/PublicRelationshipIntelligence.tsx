"use client";

import { useMemo, useState } from "react";

type PublicRecord = Record<string, unknown>;

export type PublicRelationshipProjection = {
  materialization_status?: string | null;
  supports?: unknown[];
  consumed_by?: unknown[];
  depends_on?: unknown[];
  source_nodes?: PublicRecord[];
  processing_nodes?: PublicRecord[];
  institutional_consumers?: unknown[];
  relationship_edges?: PublicRecord[];
  relationship_summary?: string | null;
  verification_certificate?: string | null;
  intelligence_version?: string | null;
};

type RelationshipFamily =
  | "ALL"
  | "DECISION & REQUIREMENTS"
  | "EVIDENCE & LINEAGE"
  | "PROCESSING & GOVERNANCE"
  | "OTHER RELATIONSHIPS";

const FAMILY_FILTERS: Exclude<RelationshipFamily, "ALL">[] = [
  "DECISION & REQUIREMENTS",
  "EVIDENCE & LINEAGE",
  "PROCESSING & GOVERNANCE",
  "OTHER RELATIONSHIPS",
];

function isRecord(value: unknown): value is PublicRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function field(record: PublicRecord, names: string[]): unknown {
  for (const name of names) {
    const value = record[name];
    if (value !== null && value !== undefined && value !== "") return value;
  }
  return null;
}

function readable(value: unknown, depth = 0): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value).replace(/_/g, " ").replace(/\s+/g, " ").trim();
  }
  if (Array.isArray(value)) {
    const entries = value.map((item) => readable(item, depth + 1)).filter((item) => item && item !== "Not supplied");
    return entries.length ? entries.join(" · ") : "Not supplied";
  }
  if (isRecord(value)) {
    const candidate = field(value, ["name", "label", "title", "display_name", "canonical_name", "type", "id", "key"]);
    if (candidate !== null && depth < 2) return readable(candidate, depth + 1);
    const parts = Object.entries(value)
      .filter(([, item]) => item !== null && item !== undefined && item !== "")
      .slice(0, 6)
      .map(([key, item]) => `${humanizeKey(key)}: ${readable(item, depth + 1)}`);
    return parts.length ? parts.join(" · ") : "Not supplied";
  }
  return "Not supplied";
}

function humanizeKey(key: string): string {
  return key.replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
}

function hasValue(value: unknown): boolean {
  return value !== null && value !== undefined && value !== "" && !(Array.isArray(value) && value.length === 0);
}

function shortTimestamp(value: unknown): string {
  if (typeof value !== "string" && typeof value !== "number") return readable(value);
  const raw = String(value).trim();
  const parsed = Number.isFinite(Number(raw)) && raw !== ""
    ? new Date(Math.abs(Number(raw)) < 1e11 ? Number(raw) * 1000 : Number(raw))
    : new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return `${new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(parsed)} EAT (UTC+03:00)`;
}

function nodeTitle(node: PublicRecord, index: number, fallback: string): string {
  return readable(field(node, ["name", "display_name", "title", "label", "provider_name", "domain", "canonical_name", "id", "node_id"])) === "Not supplied"
    ? `${fallback} ${index + 1}`
    : readable(field(node, ["name", "display_name", "title", "label", "provider_name", "domain", "canonical_name", "id", "node_id"]));
}

function nodeFamily(node: PublicRecord): string {
  return readable(field(node, ["type", "node_type", "family", "category", "kind", "entity_type"]));
}

function nodeState(node: PublicRecord): string {
  return readable(field(node, ["state", "status", "materialization_state", "availability_state", "eligibility_state"]));
}

function edgeSource(edge: PublicRecord): string {
  return readable(field(edge, ["source_name", "source_label", "source", "from", "source_node", "subject", "canonical_source"]));
}

function edgeTarget(edge: PublicRecord): string {
  return readable(field(edge, ["target_name", "target_label", "target", "to", "target_node", "object", "canonical_target"]));
}

function edgeRelationship(edge: PublicRecord): string {
  return readable(field(edge, ["relationship", "predicate", "relationship_type", "type", "label", "canonical_relationship"])) === "Not supplied"
    ? "Explicit relationship"
    : readable(field(edge, ["relationship", "predicate", "relationship_type", "type", "label", "canonical_relationship"]));
}

function edgeState(edge: PublicRecord): string {
  return readable(field(edge, ["state", "status", "materialized_state", "relationship_state"]));
}

function edgeFamily(edge: PublicRecord): Exclude<RelationshipFamily, "ALL"> {
  const haystack = [edgeRelationship(edge), edgeSource(edge), edgeTarget(edge)].join(" ").toLowerCase();
  if (/decision|requirement|assess|authority|policy|eligib/.test(haystack)) return "DECISION & REQUIREMENTS";
  if (/evidence|lineage|registry|source reference|metric|supports|depends/.test(haystack)) return "EVIDENCE & LINEAGE";
  if (/process|calculat|analy[sz]|verif|govern|materializ|consumer|publish|trust intelligence/.test(haystack)) return "PROCESSING & GOVERNANCE";
  return "OTHER RELATIONSHIPS";
}

function RelationshipCount({ label, value, detail }: { label: string; value: number; detail: string }) {
  return (
    <div className="rounded-2xl border border-slate-700 bg-slate-950/70 p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">{label}</div>
      <div className="mt-2 text-2xl font-semibold tracking-tight text-white">{value.toLocaleString("en-US")}</div>
      <div className="mt-1 text-xs leading-5 text-slate-400">{detail}</div>
    </div>
  );
}

function NodeDetails({ node, index, fallback }: { node: PublicRecord; index: number; fallback: string }) {
  const title = nodeTitle(node, index, fallback);
  const state = nodeState(node);
  const canonicalId = field(node, ["id", "node_id", "canonical_id", "source_id"]);
  const description = field(node, ["description", "summary", "purpose", "responsibility", "role"]);
  return (
    <details className="group rounded-xl border border-slate-700 bg-slate-900/70 p-3">
      <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3">
        <span className="min-w-0 break-words text-sm font-semibold text-white">{title}</span>
        <span className="rounded-full border border-slate-600 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-300">{state}</span>
      </summary>
      {hasValue(description) || hasValue(canonicalId) ? (
        <div className="mt-3 grid gap-2 border-t border-slate-700 pt-3 sm:grid-cols-2">
          {hasValue(description) ? <div className="rounded-lg bg-slate-950/70 p-3"><div className="text-[9px] uppercase tracking-[0.16em] text-slate-500">Description / responsibility</div><div className="mt-1 break-words text-xs leading-5 text-slate-200">{readable(description)}</div></div> : null}
          {hasValue(canonicalId) ? <div className="rounded-lg bg-slate-950/70 p-3"><div className="text-[9px] uppercase tracking-[0.16em] text-slate-500">Canonical identifier</div><code className="mt-1 block break-all text-[11px] leading-5 text-slate-200">{String(canonicalId)}</code></div> : null}
        </div>
      ) : null}
    </details>
  );
}

function NodeFamilies({ nodes }: { nodes: PublicRecord[] }) {
  const grouped = useMemo(() => {
    const groups = new Map<string, PublicRecord[]>();
    nodes.forEach((node) => {
      const family = nodeFamily(node);
      const label = family === "Not supplied" ? "Unclassified source node" : family;
      groups.set(label, [...(groups.get(label) ?? []), node]);
    });
    return Array.from(groups.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [nodes]);

  if (!grouped.length) {
    return <div className="rounded-2xl border border-slate-700 bg-slate-950/60 p-4 text-sm text-slate-400">No source/acquisition nodes are present in this public relationship projection.</div>;
  }

  return (
    <div className="grid min-w-0 gap-3 lg:grid-cols-2">
      {grouped.map(([family, familyNodes]) => (
        <details key={family} className="group min-w-0 overflow-hidden rounded-2xl border border-slate-700 bg-slate-950/60">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 p-4">
            <div className="min-w-0"><div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Source family</div><div className="mt-1 break-words text-sm font-semibold text-white">{family}</div></div>
            <div className="flex shrink-0 items-center gap-2"><span className="rounded-lg border border-slate-600 bg-slate-900 px-2.5 py-1.5 text-[10px] font-semibold text-slate-200">{familyNodes.length} nodes</span><span className="text-xs text-slate-400 group-open:rotate-180">⌄</span></div>
          </summary>
          <div className="space-y-2 border-t border-slate-700 p-3">
            {familyNodes.map((node, index) => <NodeDetails key={`${family}-${String(field(node, ["id", "node_id", "name"]) ?? index)}`} node={node} index={index} fallback="Source node" />)}
          </div>
        </details>
      ))}
    </div>
  );
}

function ConsumerCard({ consumer, index }: { consumer: unknown; index: number }) {
  const record = isRecord(consumer) ? consumer : null;
  const name = record
    ? readable(field(record, ["name", "label", "consumer", "title", "display_name", "id", "key"]))
    : readable(consumer);
  const detail = record ? field(record, ["description", "purpose", "role", "context", "contract"]) : null;
  const state = record ? field(record, ["state", "status", "materialization_state"]) : null;
  return (
    <div className="min-w-0 rounded-xl border border-slate-700 bg-slate-950/60 p-4" key={`${name}-${index}`}>
      <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0 break-words text-sm font-semibold text-white">{name === "Not supplied" ? `Consumer ${index + 1}` : name}</div>{hasValue(state) ? <span className="rounded-full border border-slate-600 px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-300">{readable(state)}</span> : null}</div>
      {hasValue(detail) ? <p className="mt-2 break-words text-xs leading-5 text-slate-400">{readable(detail)}</p> : <p className="mt-2 text-xs leading-5 text-slate-500">Declared institutional consumer in the canonical relationship state.</p>}
      {record ? <details className="mt-3 rounded-lg border border-slate-700 px-3 py-2"><summary className="cursor-pointer text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-400">Consumer metadata</summary><div className="mt-2 space-y-2">{Object.entries(record).filter(([, value]) => hasValue(value)).map(([key, value]) => <div key={key} className="grid gap-1 border-t border-slate-800 pt-2 sm:grid-cols-[140px_minmax(0,1fr)]"><span className="text-[10px] uppercase tracking-[0.12em] text-slate-500">{humanizeKey(key)}</span><span className="break-words text-xs leading-5 text-slate-300">{readable(value)}</span></div>)}</div></details> : null}
    </div>
  );
}

function RelationshipEdgeCard({ edge, index }: { edge: PublicRecord; index: number }) {
  const source = edgeSource(edge);
  const target = edgeTarget(edge);
  const relationship = edgeRelationship(edge);
  const status = edgeState(edge);
  const id = field(edge, ["edge_id", "id", "canonical_id", "relationship_id"]);
  const basis = field(edge, ["basis", "relationship_basis", "evidence_basis", "provenance_basis"]);
  const direction = field(edge, ["direction", "edge_direction"]);
  const generated = field(edge, ["generated_at", "created_at", "materialized_at", "timestamp"]);
  const detailFields: Array<[string, unknown]> = [
    ["Canonical source", field(edge, ["canonical_source", "source_id", "source_ref"])],
    ["Canonical relationship", field(edge, ["canonical_relationship", "relationship_type", "predicate", "type"])],
    ["Canonical target", field(edge, ["canonical_target", "target_id", "target_ref"])],
    ["Relationship basis", basis],
    ["Evidence basis", field(edge, ["evidence_basis", "evidence_ref", "evidence_reference"])],
    ["Direction", direction],
    ["Materialized state", status === "Not supplied" ? null : status],
    ["Generated at", generated],
    ["Edge identifier", id],
  ].filter((entry): entry is [string, unknown] => hasValue(entry[1]));

  return (
    <article className="min-w-0 overflow-hidden rounded-2xl border border-slate-700 bg-slate-950/60" key={String(id ?? `${source}-${relationship}-${target}-${index}`)}>
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-700 bg-slate-900/70 px-4 py-3">
        <div className="min-w-0"><div className="text-[9px] font-semibold uppercase tracking-[0.17em] text-slate-500">{edgeFamily(edge)}</div><div className="mt-1 break-words text-sm font-semibold text-white">{relationship}</div></div>
        <span className="shrink-0 rounded-full border border-slate-600 bg-slate-950 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-300">{status}</span>
      </header>
      <div className="grid min-w-0 gap-2 p-3 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] sm:items-stretch sm:p-4">
        <div className="min-w-0 rounded-xl border border-slate-700 bg-slate-900/70 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Source</div><div className="mt-2 break-words [overflow-wrap:anywhere] text-sm font-medium leading-6 text-slate-100">{source}</div></div>
        <div className="flex items-center justify-center text-xl text-indigo-300" aria-label="directed relationship">→</div>
        <div className="min-w-0 rounded-xl border border-slate-700 bg-slate-900/70 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Target</div><div className="mt-2 break-words [overflow-wrap:anywhere] text-sm font-medium leading-6 text-slate-100">{target}</div></div>
      </div>
      {detailFields.length ? <details className="mx-3 mb-3 rounded-xl border border-slate-700 bg-slate-900/50 sm:mx-4 sm:mb-4"><summary className="cursor-pointer px-3 py-2.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-300">Inspect canonical edge details</summary><div className="grid gap-2 border-t border-slate-700 p-3 sm:grid-cols-2">{detailFields.map(([label, value]) => {
        const isTimestamp = /generated at/i.test(label) || (typeof value === "string" && /(created_at|updated_at|generated_at|timestamp)$/i.test(label));
        return <div key={label} className="min-w-0 rounded-lg bg-slate-950/80 p-3"><div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{label}</div><div className="mt-1 break-words [overflow-wrap:anywhere] text-xs leading-5 text-slate-200">{isTimestamp ? shortTimestamp(value) : readable(value)}</div>{isTimestamp && (typeof value === "string" || typeof value === "number") ? <code className="mt-1 block break-all text-[9px] text-slate-500">Exact stored value: {String(value)}</code> : null}</div>;
      })}</div></details> : null}
    </article>
  );
}

export default function PublicRelationshipIntelligence({
  relationships,
}: {
  relationships: PublicRelationshipProjection;
}) {
  const sourceNodes = relationships.source_nodes ?? [];
  const processingNodes = relationships.processing_nodes ?? [];
  const consumers = relationships.institutional_consumers ?? [];
  const edges = relationships.relationship_edges ?? [];
  const [search, setSearch] = useState("");
  const [family, setFamily] = useState<RelationshipFamily>("ALL");
  const [state, setState] = useState("ALL");
  const [pageState, setPageState] = useState({ filterKey: "", page: 1 });
  const pageSize = 12;
  const filterKey = JSON.stringify([search, family, state]);
  const page = pageState.filterKey === filterKey ? pageState.page : 1;
  const setPage = (nextPage: number | ((currentPage: number) => number)) => {
    setPageState((previous) => {
      const currentPage = previous.filterKey === filterKey ? previous.page : 1;
      return {
        filterKey,
        page: typeof nextPage === "function" ? nextPage(currentPage) : nextPage,
      };
    });
  };

  const states = useMemo(() => Array.from(new Set(edges.map(edgeState).filter((value) => value !== "Not supplied"))).sort(), [edges]);
  const counts = useMemo(() => {
    const initial: Record<string, number> = Object.fromEntries(FAMILY_FILTERS.map((name) => [name, 0]));
    edges.forEach((edge) => { initial[edgeFamily(edge)] = (initial[edgeFamily(edge)] ?? 0) + 1; });
    return initial;
  }, [edges]);
  const filteredEdges = useMemo(() => edges.filter((edge) => {
    const matchesFamily = family === "ALL" || edgeFamily(edge) === family;
    const matchesState = state === "ALL" || edgeState(edge) === state;
    const haystack = JSON.stringify(edge).toLowerCase();
    const matchesSearch = !search.trim() || haystack.includes(search.trim().toLowerCase());
    return matchesFamily && matchesState && matchesSearch;
  }), [edges, family, state, search]);

  const pageCount = Math.max(1, Math.ceil(filteredEdges.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const visibleEdges = filteredEdges.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const sourceFamilies = new Set(sourceNodes.map(nodeFamily)).size;
  const materialization = readable(relationships.materialization_status);

  return (
    <div className="min-w-0 overflow-hidden rounded-3xl bg-[#030817] text-white shadow-sm">
      <div className="border-b border-slate-800 p-5 sm:p-7">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0"><div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-indigo-300">Canonical public projection</div><h3 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">Relationship intelligence</h3><p className="mt-2 max-w-4xl text-sm leading-6 text-slate-300">Source families, processing ownership, explicit edges and declared consumers for this exact locked claim version. The public view does not infer or recalculate relationships.</p></div>
          <div className="flex flex-wrap gap-2"><span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-200">{materialization}</span>{relationships.intelligence_version ? <span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-300">Model {readable(relationships.intelligence_version)}</span> : null}</div>
        </div>
      </div>

      <div className="grid gap-3 border-b border-slate-800 p-4 sm:grid-cols-2 xl:grid-cols-4 sm:p-5">
        <RelationshipCount label="Source families" value={sourceFamilies} detail={`${sourceNodes.length} explicit acquisition / evidence nodes.`} />
        <RelationshipCount label="Processing owners" value={processingNodes.length} detail="Materialized processing and verification domains." />
        <RelationshipCount label="Relationship edges" value={edges.length} detail="Explicit canonical semantic edges." />
        <RelationshipCount label="Institutional consumers" value={consumers.length} detail="Declared downstream consumer contexts." />
      </div>

      <div className="space-y-7 p-4 sm:p-6">
        <section>
          <div className="mb-3 flex flex-wrap items-end justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.17em] text-indigo-300">Evidence / acquisition</div><h4 className="mt-1 text-base font-semibold text-white">Source families</h4></div><span className="text-xs text-slate-400">{sourceNodes.length} nodes · grouped by canonical type</span></div>
          <NodeFamilies nodes={sourceNodes} />
        </section>

        <section>
          <div className="mb-3 flex flex-wrap items-end justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.17em] text-indigo-300">Processing / verification</div><h4 className="mt-1 text-base font-semibold text-white">Processing ownership</h4></div><span className="text-xs text-slate-400">{processingNodes.length} domains</span></div>
          {processingNodes.length ? <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">{processingNodes.map((node, index) => <NodeDetails key={String(field(node, ["id", "node_id", "name"]) ?? index)} node={node} index={index} fallback="Processing domain" />)}</div> : <div className="rounded-2xl border border-slate-700 bg-slate-950/60 p-4 text-sm text-slate-400">No processing or verification owner was included in this public projection.</div>}
        </section>

        <section>
          <div className="mb-3 flex flex-wrap items-end justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.17em] text-indigo-300">Institutional consumers</div><h4 className="mt-1 text-base font-semibold text-white">Declared downstream consumers</h4></div><span className="text-xs text-slate-400">{consumers.length} consumers</span></div>
          {consumers.length ? <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">{consumers.map((consumer, index) => <ConsumerCard key={index} consumer={consumer} index={index} />)}</div> : <div className="rounded-2xl border border-slate-700 bg-slate-950/60 p-4 text-sm text-slate-400">No institutional consumers were declared in this public projection.</div>}
          {(relationships.depends_on?.length || relationships.supports?.length || relationships.consumed_by?.length) ? <div className="mt-3 grid gap-3 lg:grid-cols-3">{([ ["Depends on", relationships.depends_on], ["Supports", relationships.supports], ["Consumed by", relationships.consumed_by] ] as Array<[string, unknown[] | undefined]>).filter(([, items]) => Boolean(items?.length)).map(([label, items]) => <div key={label} className="rounded-xl border border-slate-700 bg-slate-950/60 p-4"><div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</div><div className="mt-2 space-y-2">{(items ?? []).map((item, index) => <div key={index} className="break-words [overflow-wrap:anywhere] rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 text-xs leading-5 text-slate-200">{readable(item)}</div>)}</div></div>)}</div> : null}
        </section>

        <section className="min-w-0 border-t border-slate-800 pt-6">
          <div className="flex flex-wrap items-end justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.17em] text-indigo-300">Canonical relationship edges</div><h4 className="mt-1 text-base font-semibold text-white">Semantic relationship register</h4><p className="mt-1 max-w-3xl text-xs leading-5 text-slate-400">Inspect source → relation → target. Search and filters operate only on edges provided by the locked public projection.</p></div><span className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-300">{filteredEdges.length} matching / {edges.length} total</span></div>

          {edges.length ? <>
            <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,1fr)_220px_200px]">
              <label className="block"><span className="mb-1.5 block text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Search relationships</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Source, target, relation, basis, ID…" className="w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2.5 text-sm text-white outline-none placeholder:text-slate-500 focus:border-indigo-400 focus:ring-2 focus:ring-indigo-400/20" /></label>
              <label className="block"><span className="mb-1.5 block text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Relationship family</span><select value={family} onChange={(event) => setFamily(event.target.value as RelationshipFamily)} className="w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2.5 text-sm text-white outline-none focus:border-indigo-400"><option value="ALL">All families</option>{FAMILY_FILTERS.map((item) => <option key={item} value={item}>{item} ({counts[item]})</option>)}</select></label>
              <label className="block"><span className="mb-1.5 block text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Materialized state</span><select value={state} onChange={(event) => setState(event.target.value)} className="w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2.5 text-sm text-white outline-none focus:border-indigo-400"><option value="ALL">All states</option>{states.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
            </div>
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/70 px-4 py-3 text-xs text-slate-400"><span>Showing <strong className="text-white">{filteredEdges.length ? (currentPage - 1) * pageSize + 1 : 0}–{Math.min(currentPage * pageSize, filteredEdges.length)}</strong> of <strong className="text-white">{filteredEdges.length}</strong> matching edges.</span><div className="flex items-center gap-3"><button type="button" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={currentPage <= 1} className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 disabled:cursor-not-allowed disabled:opacity-40">Previous</button><span>{currentPage} / {pageCount}</span><button type="button" onClick={() => setPage((value) => Math.min(pageCount, value + 1))} disabled={currentPage >= pageCount} className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 disabled:cursor-not-allowed disabled:opacity-40">Next</button></div></div>
            {visibleEdges.length ? <div className="mt-3 grid min-w-0 gap-3 xl:grid-cols-2">{visibleEdges.map((edge, index) => <RelationshipEdgeCard key={String(field(edge, ["edge_id", "id", "canonical_id", "relationship_id"]) ?? `${(currentPage - 1) * pageSize + index}`)} edge={edge} index={(currentPage - 1) * pageSize + index} />)}</div> : <div className="mt-3 rounded-2xl border border-slate-700 bg-slate-950/60 p-5 text-sm text-slate-400">No canonical edges match the current search and filters.</div>}
          </> : <div className="mt-4 rounded-2xl border border-slate-700 bg-slate-950/60 p-5 text-sm text-slate-400">No explicit semantic relationship edges are recorded for this locked claim version.</div>}
        </section>
        {relationships.relationship_summary ? <div className="border-t border-slate-800 pt-5 text-sm leading-6 text-slate-300">{readable(relationships.relationship_summary)}</div> : null}
        <div className="border-t border-slate-800 pt-4 text-[11px] leading-5 text-slate-500">Public relationship view · Exact locked claim version · Display-only projection. Edges and source records are not inferred or rewritten here.</div>
      </div>
    </div>
  );
}
