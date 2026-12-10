"use client";

import { useMemo, useState } from "react";
import { asRecord, isRecord, stringValue, titleCase } from "./TrustIntelligenceUtils";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import type { DomainPayload } from "./TrustIntelligenceDataBoundary";

type Edge = Record<string, unknown>;

type RelationshipRow = {
  id: string;
  source: string;
  relation: string;
  target: string;
  basis: string;
  period: string;
  periodExact: string;
  causalInference: string;
  state: string;
  interpretation: string;
  owner: string;
  reference: string;
  raw: Edge;
};

const RELATION_STYLES: Record<string, { label: string; line: string; chip: string }> = {
  CANONICAL: { label: "Canonical", line: "bg-slate-950", chip: "border-slate-200 bg-slate-50 text-slate-700" },
  DERIVED_DETERMINISTIC: { label: "Derived deterministic", line: "bg-slate-500", chip: "border-slate-200 bg-white text-slate-600" },
  SHARED_SCOPE: { label: "Shared scope", line: "bg-blue-500", chip: "border-blue-200 bg-blue-50 text-blue-700" },
  SHARED_SUBJECT: { label: "Shared subject", line: "bg-cyan-500", chip: "border-cyan-200 bg-cyan-50 text-cyan-700" },
  SHARED_STRATEGY: { label: "Shared strategy", line: "bg-violet-500", chip: "border-violet-200 bg-violet-50 text-violet-700" },
  BENCHMARK_RELATION: { label: "Benchmark", line: "bg-amber-500", chip: "border-amber-200 bg-amber-50 text-amber-700" },
  CONCURRENT_CHANGE: { label: "Concurrent change", line: "bg-rose-500", chip: "border-rose-200 bg-rose-50 text-rose-700" },
  ANALYZED_BY: { label: "Analyzed by", line: "bg-teal-500", chip: "border-teal-200 bg-teal-50 text-teal-700" },
  VERIFIED_BY: { label: "Verified by", line: "bg-emerald-500", chip: "border-emerald-200 bg-emerald-50 text-emerald-700" },
  MONITORED_BY: { label: "Monitored by", line: "bg-indigo-500", chip: "border-indigo-200 bg-indigo-50 text-indigo-700" },
  SOURCE_REPORTED_METRIC: { label: "IEC source-reported metric", line: "bg-indigo-600", chip: "border-indigo-200 bg-indigo-50 text-indigo-800" },
};

const DEFAULT_RELATION_STYLE = {
  label: "Governed relationship",
  line: "bg-slate-400",
  chip: "border-slate-200 bg-slate-50 text-slate-600",
};

function text(value: unknown, fallback = "Not supplied"): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function normalizeRelation(value: unknown): string {
  return String(value ?? "RELATIONSHIP")
    .trim()
    .toUpperCase()
    .replace(/[-\s]+/g, "_");
}

function displayNode(value: unknown): string {
  const raw = String(value ?? "").trim();
  if (!raw) return "Not supplied";
  return titleCase(raw.replace(/^PILLAR:/, "").replaceAll("_", " "));
}

function formatRelationshipTime(value: unknown, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  const raw = String(value).trim();
  const parsed = typeof value === "number"
    ? new Date(value < 10_000_000_000 ? value * 1000 : value)
    : new Date(raw);
  if (!Number.isFinite(parsed.getTime())) return raw;
  const includesTime = typeof value === "number" || /T|\d{1,2}:\d{2}/.test(raw);
  return includesTime
    ? presentation.formatDateTime(value, {
        day: "2-digit",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        timeZoneName: "short",
      }, raw)
    : presentation.formatDate(value, raw);
}

function periodLabel(value: unknown, presentation: ReturnType<typeof useTIWorkspacePresentation>): { display: string; exact: string } {
  if (typeof value === "string" || typeof value === "number") {
    const exact = String(value);
    return { display: formatRelationshipTime(value, presentation), exact };
  }
  const period = asRecord(value);
  const start = period.period_start ?? period.start ?? period.from;
  const end = period.period_end ?? period.end ?? period.to;
  if (start || end) {
    const exact = `${text(start, "?")} → ${text(end, "?")}`;
    return { display: `${formatRelationshipTime(start, presentation)} → ${formatRelationshipTime(end, presentation)}`, exact };
  }
  const observed = period.observed_at ?? period.generated_at ?? period.as_of ?? period.timestamp;
  if (observed !== undefined && observed !== null) {
    return { display: formatRelationshipTime(observed, presentation), exact: String(observed) };
  }
  return { display: "No explicit period", exact: "No explicit period" };
}

function wrapNodeLabel(value: unknown, maxCharacters = 27, maxLines = 4): string[] {
  const normalized = displayNode(value);
  const words = normalized.split(/\s+/).filter(Boolean);
  const chunks: string[] = [];
  for (const word of words) {
    if (word.length <= maxCharacters) {
      chunks.push(word);
    } else {
      for (let offset = 0; offset < word.length; offset += maxCharacters) {
        chunks.push(word.slice(offset, offset + maxCharacters));
      }
    }
  }
  const lines: string[] = [];
  let current = "";
  for (const part of chunks) {
    const candidate = current ? `${current} ${part}` : part;
    if (candidate.length > maxCharacters && current) {
      lines.push(current);
      current = part;
    } else {
      current = candidate;
    }
  }
  if (current) lines.push(current);
  if (lines.length > maxLines) {
    const clipped = lines.slice(0, maxLines);
    clipped[maxLines - 1] = `${clipped[maxLines - 1].replace(/[.…]+$/, "")}…`;
    return clipped;
  }
  return lines.length ? lines : ["Not supplied"];
}

function sourceEdges(data: DomainPayload): Edge[] {
  const result: Edge[] = [];

  const graph = asRecord(asRecord(data.graphs).analytical_relationship_graph);
  const graphEdges = graph.edges;
  if (Array.isArray(graphEdges)) {
    for (const edge of graphEdges) {
      if (isRecord(edge)) result.push({ ...edge });
    }
  }

  const topLevel = data.pillar_relationships;
  if (Array.isArray(topLevel)) {
    for (const edge of topLevel) {
      if (isRecord(edge)) result.push({ ...edge });
    }
  }

  const analytical = asRecord(data.analytical_intelligence);
  const iec = asRecord(analytical.iec_source_metrics);
  const iecItems = Array.isArray(iec.items) ? iec.items : [];
  for (const rawItem of iecItems) {
    if (!isRecord(rawItem)) continue;
    const evidenceId = String(rawItem.evidence_id ?? "").trim();
    const claimId = rawItem.claim_id;
    const versionNumber = rawItem.version_number;
    if (!evidenceId || claimId === null || claimId === undefined || versionNumber === null || versionNumber === undefined) continue;
    result.push({
      edge_id: `IEC_SOURCE_METRIC:${evidenceId}:${claimId}:V${versionNumber}`,
      source: `CLAIM:${claimId}:V${versionNumber}`,
      target: `IEC_SOURCE_METRIC:${evidenceId}`,
      edge_type: "SOURCE_REPORTED_METRIC",
      source_owner: "IEC_CLAIM_OPERATIONS",
      basis: "EXPLICIT_IEC_SOURCE_METRIC_INVENTORY_CANONICAL_CLAIM_ATTACHMENT",
      period: { observed_at: rawItem.reported_at ?? rawItem.generated_at },
      source_reference: evidenceId,
      state: rawItem.claim_disposition ?? rawItem.scope_status ?? "CURRENT",
      interpretation: `IEC source-reported metric ${String(rawItem.label ?? rawItem.native_key ?? rawItem.source_metric_key ?? evidenceId)} is attached to this canonical claim/version. Presence does not establish independent verification.`,
      causal_inference: "NOT_PERFORMED",
      pillar: rawItem.pillar,
      evidence_id: evidenceId,
      source_reported_not_independently_verified: true,
    });
  }

  const profiles = isRecord(data.pillar_intelligence) ? data.pillar_intelligence : {};
  for (const [pillar, rawProfile] of Object.entries(profiles)) {
    if (!isRecord(rawProfile)) continue;
    const relationships = rawProfile.relationships;
    if (!Array.isArray(relationships)) continue;
    for (const edge of relationships) {
      if (!isRecord(edge)) continue;
      result.push({
        ...edge,
        source: edge.source ?? `PILLAR:${pillar}`,
        pillar,
      });
    }
  }

  return result;
}

function normalizeEdges(data: DomainPayload, presentation: ReturnType<typeof useTIWorkspacePresentation>): RelationshipRow[] {
  const rows: RelationshipRow[] = [];
  const seen = new Set<string>();
  for (const edge of sourceEdges(data)) {
    const relation = normalizeRelation(edge.edge_type ?? edge.relationship ?? edge.relation ?? "RELATIONSHIP");
    const source = text(edge.source ?? edge.from, "Unknown source");
    const target = text(edge.target ?? edge.to, "Unknown target");
    const basis = text(edge.basis ?? edge.analytics_basis ?? edge.verification_basis, "Canonical relationship projection");
    const periodValue = edge.timeframe ?? edge.period ?? edge;
    const formattedPeriod = periodLabel(periodValue, presentation);
    const period = formattedPeriod.display;
    const periodExact = formattedPeriod.exact;
    const causalInference = String(edge.causal_inference ?? edge.causalInference ?? "").trim() || "NOT_PERFORMED";
    const state = text(edge.state, "CURRENT");
    const interpretation = text(edge.interpretation ?? edge.description, "Governed relationship carried by Institutional Trust.");
    const owner = text(edge.source_owner ?? edge.owner ?? edge.analytics_owner ?? edge.verification_owner ?? edge.producer, "Not supplied");
    const reference = text(edge.relationship_id ?? edge.source_reference ?? edge.source_record_id ?? edge.claim_id, "Not supplied");
    const id = String(edge.edge_id ?? `${source}|${relation}|${target}|${basis}|${period}|${owner}|${reference}`);
    if (seen.has(id)) continue;
    seen.add(id);
    rows.push({ id, source, relation, target, basis, period, periodExact, causalInference, state, interpretation, owner, reference, raw: edge });
  }
  const preferred = new Set([
    "SOURCE_REPORTED_METRIC",
    "CANONICAL",
    "DERIVED_DETERMINISTIC",
    "SHARED_SCOPE",
    "SHARED_SUBJECT",
    "SHARED_STRATEGY",
    "BENCHMARK_RELATION",
    "CONCURRENT_CHANGE",
  ]);
  rows.sort((a, b) => {
    const ap = preferred.has(a.relation) ? 0 : 1;
    const bp = preferred.has(b.relation) ? 0 : 1;
    return ap - bp || a.relation.localeCompare(b.relation) || a.source.localeCompare(b.source) || a.target.localeCompare(b.target);
  });
  return rows;
}

export default function TrustIntelligenceAnalyticalRelationshipGraph({ data }: { data: DomainPayload }) {
  const presentation = useTIWorkspacePresentation();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [relationFilter, setRelationFilter] = useState("ALL");
  const [ownerFilter, setOwnerFilter] = useState("ALL");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const rows = useMemo(() => normalizeEdges(data, presentation), [data, presentation]);
  const iecSummary = asRecord(asRecord(data.analytical_intelligence).iec_source_metrics);
  const iecItemsTruncated = iecSummary.items_truncated === true;
  const iecItemsTotal = Number(iecSummary.items_total ?? 0);
  const iecItemsReturned = Number(iecSummary.items_returned ?? 0);
  const relationOptions = useMemo(() => Array.from(new Set(rows.map((row) => row.relation))).sort(), [rows]);
  const ownerOptions = useMemo(() => Array.from(new Set(rows.map((row) => row.owner))).sort(), [rows]);
  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return rows.filter((row) => {
      if (relationFilter !== "ALL" && row.relation !== relationFilter) return false;
      if (ownerFilter !== "ALL" && row.owner !== ownerFilter) return false;
      if (!needle) return true;
      return [row.source, row.target, row.relation, row.owner, row.basis, row.period, row.reference, row.interpretation]
        .join(" ").toLowerCase().includes(needle);
    });
  }, [rows, relationFilter, ownerFilter, search]);
  const pageSize = 20;
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, pageCount - 1);
  const pageRows = filtered.slice(safePage * pageSize, (safePage + 1) * pageSize);
  const visible = filtered.slice(0, 16);
  const selected = filtered.find((row) => row.id === selectedId) ?? filtered.find((row) => row.id === hoveredId) ?? null;

  const graph = useMemo(() => {
    const sourceNodes = Array.from(new Set(visible.map((row) => row.source)));
    const targetNodes = Array.from(new Set(visible.map((row) => row.target)));
    const leftX = 190;
    const rightX = 890;
    const nodeWidth = 220;
    const lineHeight = 12;
    const layoutNodes = (nodes: string[]) => {
      const positions = new Map<string, { y: number; height: number; lines: string[] }>();
      let cursor = 24;
      for (const node of nodes) {
        const lines = wrapNodeLabel(node);
        const height = Math.max(42, lines.length * lineHeight + 16);
        const y = cursor + height / 2;
        positions.set(node, { y, height, lines });
        cursor += height + 16;
      }
      return { positions, extent: cursor + 12 };
    };
    const sourceLayout = layoutNodes(sourceNodes);
    const targetLayout = layoutNodes(targetNodes);
    const height = Math.max(300, sourceLayout.extent, targetLayout.extent);
    const edges = visible.map((row) => ({
      row,
      x1: leftX + nodeWidth / 2,
      y1: sourceLayout.positions.get(row.source)?.y ?? 24,
      x2: rightX - nodeWidth / 2,
      y2: targetLayout.positions.get(row.target)?.y ?? 24,
    }));
    return {
      sourceNodes,
      targetNodes,
      sourcePositions: sourceLayout.positions,
      targetPositions: targetLayout.positions,
      nodeWidth,
      lineHeight,
      height,
      edges,
      leftX,
      rightX,
    };
  }, [visible]);

  const resetPage = (callback: (value: string) => void) => (value: string) => {
    setPage(0);
    callback(value);
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-[0_14px_34px_-28px_rgba(15,23,42,0.45)] sm:p-6">
      <div className="border-b border-slate-100 pb-4">
        <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-600">Institutional relationship intelligence</div>
        <h2 className="mt-1 text-sm font-semibold text-slate-950">Cross-pillar analytical relationship graph</h2>
        <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">
          Governed nodes and edges connect canonical pillar, analytical-owner, verification, IEC source-metric and claim-intelligence relationships. Causal influence is never inferred. The network is a compact visual sample; the register below exposes the returned relationship population through filtering and pagination.
        </p>
        {iecItemsTruncated ? <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-900">IEC source-metric relationship sample is bounded: {iecItemsReturned.toLocaleString("en-US")} of {iecItemsTotal.toLocaleString("en-US")} inventory items are present in this projection. The remaining inventory records must be inspected through the originating Claim Operations records; they are not represented as absent.</p> : null}
      </div>

      <div className="mt-4 grid gap-2 md:grid-cols-[minmax(0,1fr)_minmax(11rem,0.7fr)_minmax(11rem,0.7fr)]">
        <label className="min-w-0 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-700">Search relationships
          <input value={search} onChange={(event) => { setSearch(event.target.value); setPage(0); }} placeholder="Claim, node, basis, reference…" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-[13px] font-normal normal-case tracking-normal text-slate-900 outline-none focus:border-cyan-500" />
        </label>
        <label className="min-w-0 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-700">Relationship class
          <select value={relationFilter} onChange={(event) => { setRelationFilter(event.target.value); setPage(0); }} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-[13px] font-normal normal-case tracking-normal text-slate-900">
            <option value="ALL">All relationship classes</option>
            {relationOptions.map((item) => <option key={item} value={item}>{(RELATION_STYLES[item] ?? DEFAULT_RELATION_STYLE).label}</option>)}
          </select>
        </label>
        <label className="min-w-0 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-700">Source owner
          <select value={ownerFilter} onChange={(event) => { setOwnerFilter(event.target.value); setPage(0); }} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-[13px] font-normal normal-case tracking-normal text-slate-900">
            <option value="ALL">All source owners</option>
            {ownerOptions.map((item) => <option key={item} value={item}>{titleCase(item)}</option>)}
          </select>
        </label>
      </div>

      {visible.length ? (
        <>
          <div className="mt-5 overflow-hidden rounded-2xl border border-slate-200 bg-slate-950 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-[10px] font-medium uppercase tracking-[0.10em] text-slate-300">
              <span>Compact governed relationship network</span>
              <span>{filtered.length.toLocaleString("en-US")} matching · {visible.length} graph edges · {rows.length.toLocaleString("en-US")} total</span>
            </div>
            <svg viewBox={`0 0 1080 ${graph.height}`} className="h-auto w-full" role="img" aria-label="Compact cross-pillar analytical relationship graph">
              <defs><marker id="ti-rel-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0,0 L7,3.5 L0,7 z" fill="rgb(100 116 139)" /></marker></defs>
              {graph.edges.map(({ row, x1, y1, x2, y2 }) => {
                const style = RELATION_STYLES[row.relation] ?? DEFAULT_RELATION_STYLE;
                const active = selectedId === row.id || hoveredId === row.id;
                const stroke = active ? "rgb(56 189 248)" : row.relation === "CONCURRENT_CHANGE" ? "rgb(251 113 133)" : "rgb(71 85 105)";
                return <g key={row.id} onMouseEnter={() => setHoveredId(row.id)} onMouseLeave={() => setHoveredId(null)} onClick={() => setSelectedId((current) => current === row.id ? null : row.id)} className="cursor-pointer">
                  <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={stroke} strokeWidth={active ? 2.4 : 1.2} strokeDasharray={row.relation === "CONCURRENT_CHANGE" ? "5 5" : undefined} markerEnd="url(#ti-rel-arrow)" />
                  <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="transparent" strokeWidth="14" />
                  <title>{`${displayNode(row.source)} → ${displayNode(row.target)} · ${style.label}`}</title>
                </g>;
              })}
              {graph.sourceNodes.map((node) => {
                const position = graph.sourcePositions.get(node)!;
                const firstBaseline = position.y - ((position.lines.length - 1) * graph.lineHeight) / 2 + 3;
                return <g key={`source-${node}`}>
                  <rect x={graph.leftX - graph.nodeWidth / 2} y={position.y - position.height / 2} width={graph.nodeWidth} height={position.height} rx="10" fill="rgb(15 23 42)" stroke="rgb(56 189 248 / 0.48)" />
                  <text x={graph.leftX} y={firstBaseline} textAnchor="middle" fontSize="9" fontWeight="600" fill="rgb(226 232 240)" className="pointer-events-none">
                    {position.lines.map((line, lineIndex) => <tspan key={`${node}:${lineIndex}`} x={graph.leftX} dy={lineIndex === 0 ? 0 : graph.lineHeight}>{line}</tspan>)}
                  </text>
                  <title>{displayNode(node)}</title>
                </g>;
              })}
              {graph.targetNodes.map((node) => {
                const position = graph.targetPositions.get(node)!;
                const firstBaseline = position.y - ((position.lines.length - 1) * graph.lineHeight) / 2 + 3;
                return <g key={`target-${node}`}>
                  <rect x={graph.rightX - graph.nodeWidth / 2} y={position.y - position.height / 2} width={graph.nodeWidth} height={position.height} rx="10" fill="rgb(15 23 42)" stroke="rgb(45 212 191 / 0.48)" />
                  <text x={graph.rightX} y={firstBaseline} textAnchor="middle" fontSize="9" fontWeight="600" fill="rgb(226 232 240)" className="pointer-events-none">
                    {position.lines.map((line, lineIndex) => <tspan key={`${node}:${lineIndex}`} x={graph.rightX} dy={lineIndex === 0 ? 0 : graph.lineHeight}>{line}</tspan>)}
                  </text>
                  <title>{displayNode(node)}</title>
                </g>;
              })}
            </svg>
          </div>
          <div className="mt-4 flex flex-wrap gap-1.5">{Array.from(new Set(visible.map((row) => row.relation))).map((relation) => { const style = RELATION_STYLES[relation] ?? DEFAULT_RELATION_STYLE; return <span key={relation} className={`rounded-md border px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${style.chip}`}>{style.label}</span>; })}</div>
        </>
      ) : <div className="mt-5 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-7 text-center text-xs text-slate-500">No relationships match the current filters. Clear the search or select a different relationship class or owner.</div>}

      {selected ? <div className="mt-4 rounded-xl border border-cyan-200 bg-cyan-50/50 px-4 py-3">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-cyan-700">Selected relationship</div><div className="mt-1 text-sm font-semibold text-slate-950">{displayNode(selected.source)} → {displayNode(selected.target)}</div></div><span className="rounded-md border border-cyan-200 bg-white px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-cyan-800">{(RELATION_STYLES[selected.relation] ?? DEFAULT_RELATION_STYLE).label}</span></div>
        <div className="mt-3 grid min-w-0 gap-3 text-[12px] text-slate-600 sm:grid-cols-2 xl:grid-cols-3">
          <div className="min-w-0"><span className="font-semibold text-slate-500">Owner</span><div className="mt-1 whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-900">{titleCase(selected.owner)}</div></div>
          <div className="min-w-0"><span className="font-semibold text-slate-500">Basis</span><div className="mt-1 whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-900">{titleCase(selected.basis)}</div></div>
          <div className="min-w-0"><span className="font-semibold text-slate-500">Period</span><div className="mt-1 whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-900" title={selected.periodExact}>{selected.period}</div></div>
          <div className="min-w-0"><span className="font-semibold text-slate-500">Source reference</span><div className="mt-1 whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-900">{selected.reference}</div></div>
          <div className="min-w-0"><span className="font-semibold text-slate-500">Causal inference</span><div className="mt-1 whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-900">{titleCase(selected.causalInference)}</div></div>
          <div className="min-w-0 sm:col-span-2 xl:col-span-3"><span className="font-semibold text-slate-500">Interpretation</span><div className="mt-1 whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-900">{titleCase(selected.interpretation)}</div></div>
        </div>
      </div> : null}

      <div className="mt-6 overflow-hidden rounded-xl border border-slate-200">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
          <div><h3 className="text-sm font-semibold text-slate-900">Canonical relationship register</h3><p className="mt-0.5 text-[11px] leading-5 text-slate-600">All returned relationships remain inspectable; this register is not limited to the graph sample.</p></div>
          <span className="text-[11px] font-semibold tabular-nums text-slate-600">{filtered.length.toLocaleString("en-US")} matching of {rows.length.toLocaleString("en-US")}</span>
        </div>
        {pageRows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[980px] table-fixed text-left text-[12px]"><colgroup><col style={{ width: "29%" }} /><col style={{ width: "14%" }} /><col style={{ width: "15%" }} /><col style={{ width: "30%" }} /><col style={{ width: "12%" }} /></colgroup><thead className="bg-white text-[10px] uppercase tracking-[0.1em] text-slate-500"><tr><th className="px-3 py-2">Relationship</th><th className="px-3 py-2">Class</th><th className="px-3 py-2">Owner</th><th className="px-3 py-2">Basis / period</th><th className="px-3 py-2">Inspection</th></tr></thead><tbody className="divide-y divide-slate-100">{pageRows.map((row) => <tr key={row.id} className={selectedId === row.id ? "bg-cyan-50/60" : "bg-white hover:bg-slate-50"}><td className="px-3 py-2.5 align-top"><div className="whitespace-normal break-words [overflow-wrap:anywhere] font-semibold leading-5 text-slate-800">{displayNode(row.source)} → {displayNode(row.target)}</div><div className="mt-1 whitespace-normal break-words [overflow-wrap:anywhere] text-[11px] leading-4 text-slate-500">{row.interpretation}</div></td><td className="px-3 py-2.5 align-top whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-600">{(RELATION_STYLES[row.relation] ?? DEFAULT_RELATION_STYLE).label}</td><td className="px-3 py-2.5 align-top whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-600">{titleCase(row.owner)}</td><td className="px-3 py-2.5 align-top"><div className="whitespace-normal break-words [overflow-wrap:anywhere] leading-5 text-slate-600">{titleCase(row.basis)}</div><div className="mt-1 whitespace-normal break-words text-[11px] leading-4 text-slate-500" title={row.periodExact}>{row.period}</div></td><td className="px-3 py-2.5 align-top"><button type="button" onClick={() => setSelectedId((current) => current === row.id ? null : row.id)} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[10px] font-semibold text-slate-700 hover:border-cyan-400 hover:text-cyan-800">{selectedId === row.id ? "Selected" : "Inspect"}</button></td></tr>)}</tbody></table></div> : <div className="px-4 py-6 text-center text-xs text-slate-500">No matching canonical relationship records.</div>}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-4 py-3 text-[11px] text-slate-600"><span>Page {safePage + 1} of {pageCount} · {pageRows.length} records shown</span><div className="flex gap-2"><button type="button" disabled={safePage === 0} onClick={() => setPage((value) => Math.max(0, value - 1))} className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-semibold disabled:cursor-not-allowed disabled:opacity-40">Previous</button><button type="button" disabled={safePage >= pageCount - 1} onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))} className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-semibold disabled:cursor-not-allowed disabled:opacity-40">Next</button></div></div>
      </div>
    </section>
  );
}
