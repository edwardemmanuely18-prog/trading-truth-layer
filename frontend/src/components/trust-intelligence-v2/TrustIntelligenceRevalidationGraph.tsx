"use client";

import { useMemo, useState, type CSSProperties } from "react";
import {
  Background,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  getSmoothStepPath,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";

type RecordValue = Record<string, unknown>;
type ImpactNodeData = {
  label: string;
  kind: string;
  state: string;
  reference: string;
  source: RecordValue;
};
type ImpactNode = Node<ImpactNodeData, "revalidationImpact">;
type ImpactEdge = Edge<{
  relationship: string;
  displayRelationship: string;
  basis: string;
  labelWidth: number;
  routeCenterY?: number;
}, "revalidationRelation">;

function isRecord(value: unknown): value is RecordValue {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function rows(value: unknown): RecordValue[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

function stringValue(value: unknown, fallback = "Not established"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return fallback;
}

function readable(value: unknown, fallback = "Not established"): string {
  return stringValue(value, fallback)
    .replace(/[_\.]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function relationshipDisplayText(value: string): string {
  // Keep the canonical relationship wording visible; do not shorten it with ellipses.
  return readable(value, "Recorded relationship").replace(/\s+/g, " ").trim();
}

function relationshipLabelWidth(label: string): number {
  // Allow long relationship names to wrap into two or more readable lines.
  return Math.min(194, Math.max(128, Math.ceil(label.length * 5.1 + 30)));
}

function kindTone(kind: string): { border: string; eyebrow: string; chip: string } {
  const normalized = kind.toUpperCase();
  if (normalized.includes("EVENT") || normalized.includes("TRIGGER")) {
    return { border: "#0891b2", eyebrow: "#0e7490", chip: "#ecfeff" };
  }
  if (normalized.includes("PILLAR")) {
    return { border: "#2563eb", eyebrow: "#1d4ed8", chip: "#eff6ff" };
  }
  if (normalized.includes("CLAIM")) {
    return { border: "#6366f1", eyebrow: "#4338ca", chip: "#eef2ff" };
  }
  if (normalized.includes("SCOPE")) {
    return { border: "#d97706", eyebrow: "#b45309", chip: "#fffbeb" };
  }
  if (normalized.includes("EVIDENCE")) {
    return { border: "#7c3aed", eyebrow: "#6d28d9", chip: "#f5f3ff" };
  }
  if (normalized.includes("ASSESSMENT") || normalized.includes("DETERMINATION") || normalized.includes("SNAPSHOT")) {
    return { border: "#475569", eyebrow: "#334155", chip: "#f1f5f9" };
  }
  if (normalized.includes("REQUEST")) {
    return { border: "#0d9488", eyebrow: "#0f766e", chip: "#f0fdfa" };
  }
  return { border: "#64748b", eyebrow: "#475569", chip: "#f8fafc" };
}

function RevalidationImpactNode({ data, selected }: NodeProps<ImpactNode>) {
  const tone = kindTone(data.kind);
  const isEvent = /EVENT|TRIGGER/i.test(data.kind);
  return (
    <div
      className={`box-border w-[260px] min-w-[260px] max-w-[260px] rounded-xl border px-4 py-3.5 shadow-[0_10px_24px_-18px_rgba(15,23,42,0.7)] ${isEvent ? "bg-cyan-50" : "bg-white"} ${selected ? "ring-2 ring-cyan-300 ring-offset-2 ring-offset-slate-950" : ""}`}
      style={{ borderColor: tone.border, borderWidth: isEvent ? 2 : 1, borderLeftWidth: isEvent ? 6 : 4 }}
    >
      <Handle type="target" position={Position.Left} className="!h-2.5 !w-2.5 !border-2 !border-white" style={{ background: tone.border }} />
      <div className="break-words text-[9px] font-bold uppercase tracking-[0.12em] leading-4" style={{ color: tone.eyebrow }}>{readable(data.kind, "Relationship node")}</div>
      <div className="mt-1.5 break-words whitespace-normal text-[13px] font-semibold leading-5 text-slate-950">{data.label}</div>
      {data.state !== "Not established" ? (
        <div className="mt-2 inline-flex max-w-full rounded-full border border-slate-200 px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-slate-600" style={{ background: tone.chip }}>
          <span className="break-words whitespace-normal">{data.state}</span>
        </div>
      ) : null}
      {data.reference !== "Not established" ? <div className="mt-2 break-all whitespace-normal text-[10px] leading-4 text-slate-500">{data.reference}</div> : null}
      <Handle type="source" position={Position.Right} className="!h-2.5 !w-2.5 !border-2 !border-white" style={{ background: tone.border }} />
    </div>
  );
}

const nodeTypes = { revalidationImpact: RevalidationImpactNode };

function RevalidationRelationEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  markerEnd,
  style,
  data,
}: EdgeProps<ImpactEdge>) {
  let edgePath: string;
  let labelX: number;
  let labelY: number;

  if (typeof data?.routeCenterY === "number") {
    // Build the route and its label from the same explicit geometry. The R8.5
    // smooth-step centerY override positioned the capsule in the reserved lane,
    // but did not reliably render a visible continuous detour path in the canvas.
    const direction = targetX >= sourceX ? 1 : -1;
    const horizontalDistance = Math.abs(targetX - sourceX);
    const lead = Math.min(30, Math.max(18, horizontalDistance * 0.08));
    const sourceTurnX = sourceX + direction * lead;
    const targetTurnX = targetX - direction * lead;
    const routeY = data.routeCenterY;

    edgePath = [
      `M ${sourceX},${sourceY}`,
      `L ${sourceTurnX},${sourceY}`,
      `L ${sourceTurnX},${routeY}`,
      `L ${targetTurnX},${routeY}`,
      `L ${targetTurnX},${targetY}`,
      `L ${targetX},${targetY}`,
    ].join(" ");
    labelX = (sourceTurnX + targetTurnX) / 2;
    labelY = routeY;
  } else {
    const smooth = getSmoothStepPath({
      sourceX,
      sourceY,
      sourcePosition,
      targetX,
      targetY,
      targetPosition,
      borderRadius: 12,
      offset: 18,
    });
    edgePath = smooth[0];
    labelX = smooth[1];
    labelY = smooth[2];
  }

  return (
    <>
      <BaseEdge id={id} path={edgePath} markerEnd={markerEnd} style={style} />
      {data?.relationship ? (
        <EdgeLabelRenderer>
          <div
            className="nodrag nopan pointer-events-auto absolute z-10 inline-flex items-center justify-center rounded-full border border-cyan-300/70 bg-slate-900 px-2.5 py-1.5 text-center text-[8px] font-bold uppercase tracking-[0.045em] leading-[12px] text-white shadow-lg ring-2 ring-[#030817]"
            title={readable(data.relationship, "Recorded relationship")}
            aria-label={`Full recorded relationship: ${readable(data.relationship, "Recorded relationship")}`}
            style={{
              left: labelX,
              top: labelY,
              width: `${data.labelWidth}px`,
              minWidth: "128px",
              maxWidth: "194px",
              transform: "translate(-50%, -50%)",
              whiteSpace: "normal",
              overflowWrap: "anywhere",
              wordBreak: "normal",
              textOverflow: "clip",
            }}
          >
            <span className="whitespace-normal break-words">{data.displayRelationship || relationshipDisplayText(data.relationship)}</span>
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </>
  );
}

const edgeTypes = { revalidationRelation: RevalidationRelationEdge };

function semanticLayer(node: RecordValue, inDegree: number): number {
  const kind = `${stringValue(node.kind, "")} ${stringValue(node.type, "")} ${stringValue(node.label, "")} ${stringValue(node.id, "")}`.toUpperCase();
  if (kind.includes("EVENT") || kind.includes("TRIGGER")) return 0;
  if (kind.includes("PILLAR")) return 1;
  if (kind.includes("CLAIM")) return 2;
  if (kind.includes("SCOPE")) return 3;
  if (kind.includes("REQUEST")) return 4;
  if (kind.includes("EVIDENCE")) return 5;
  if (kind.includes("ASSESSMENT") || kind.includes("DETERMINATION") || kind.includes("SNAPSHOT")) return 6;
  return inDegree === 0 ? 0 : 2;
}

function normalizeGraph(graph: RecordValue): { nodes: ImpactNode[]; edges: ImpactEdge[]; ignoredEdges: number; isolatedNodes: ImpactNode[]; bottomRouteMaxY: number } {
  const sourceNodes = rows(graph.nodes);
  const sourceEdges = rows(graph.edges);
  const uniqueNodes = new Map<string, RecordValue>();
  for (const node of sourceNodes) {
    const id = stringValue(node.id ?? node.node_id, "").trim();
    if (id && !uniqueNodes.has(id)) uniqueNodes.set(id, { ...node, id });
  }

  const validEndpoints: Array<{ source: string; target: string; relationship: string; basis: string; index: number }> = [];
  let ignoredEdges = 0;
  sourceEdges.forEach((edge, index) => {
    const source = stringValue(edge.source ?? edge.from, "").trim();
    const target = stringValue(edge.target ?? edge.to, "").trim();
    if (!source || !target || !uniqueNodes.has(source) || !uniqueNodes.has(target)) {
      ignoredEdges += 1;
      return;
    }
    validEndpoints.push({
      source,
      target,
      relationship: readable(edge.relation ?? edge.relationship ?? edge.label, "Recorded relationship"),
      basis: readable(edge.basis, "Canonical graph contract"),
      index,
    });
  });

  const inDegree = new Map<string, number>();
  validEndpoints.forEach((edge) => inDegree.set(edge.target, (inDegree.get(edge.target) ?? 0) + 1));
  const laneNodes = [...uniqueNodes.entries()].map(([id, source]) => ({
    id,
    source,
    lane: semanticLayer(source, inDegree.get(id) ?? 0),
  }));
  const grouped = new Map<number, typeof laneNodes>();
  laneNodes.forEach((item) => {
    const lane = grouped.get(item.lane) ?? [];
    lane.push(item);
    grouped.set(item.lane, lane);
  });

  const laneById = new Map<string, number>(laneNodes.map((item) => [item.id, item.lane] as const));
  const forwardDetourSlots = new Map<number, number>();
  const reverseDetourSlots = new Map<number, number>();
  let forwardDetourCount = 0;
  let reverseDetourCount = 0;

  // Reserve routing corridors for explicit edges that skip one or more semantic lanes.
  // Without this, an event-to-claim edge can run through the pillar node between them,
  // causing the edge's relationship capsule to appear inside that node.
  validEndpoints.forEach((edge) => {
    const sourceLane = laneById.get(edge.source) ?? 0;
    const targetLane = laneById.get(edge.target) ?? sourceLane;
    const laneDelta = targetLane - sourceLane;
    if (laneDelta > 1) {
      forwardDetourSlots.set(edge.index, forwardDetourCount);
      forwardDetourCount += 1;
    } else if (laneDelta < -1) {
      reverseDetourSlots.set(edge.index, reverseDetourCount);
      reverseDetourCount += 1;
    }
  });

  // Keep sufficient space above the first row for every forward detour label.
  const nodeTopPadding = forwardDetourCount > 0
    ? 144 + Math.max(0, forwardDetourCount - 1) * 48
    : 32;
  const positions = new Map<string, { x: number; y: number }>();
  [...grouped.entries()].sort((a, b) => a[0] - b[0]).forEach(([lane, items]) => {
    items.forEach((item, index) => {
      positions.set(item.id, { x: lane * (grouped.size >= 5 ? 470 : grouped.size >= 4 ? 460 : 480) + 24, y: index * 185 + nodeTopPadding });
    });
  });
  const maxNodeY = Math.max(0, ...[...positions.values()].map((position) => position.y));
  let bottomRouteMaxY = 0;

  const nodes: ImpactNode[] = laneNodes.map(({ id, source }) => {
    const kind = stringValue(source.kind ?? source.type, "RECORDED RELATIONSHIP");
    const label = stringValue(source.label ?? source.name, id);
    const state = readable(source.status ?? source.state ?? source.materiality);
    const reference = stringValue(
      source.event_id ?? source.request_id ?? (source.claim_id !== undefined ? `Claim ${source.claim_id}${source.version_number !== undefined ? ` · Version ${source.version_number}` : ""}` : undefined),
      "Not established",
    );
    return {
      id,
      type: "revalidationImpact",
      position: positions.get(id) ?? { x: 24, y: 24 },
      draggable: false,
      selectable: true,
      connectable: false,
      deletable: false,
      data: { label, kind, state, reference, source },
    };
  });

  const edges: ImpactEdge[] = validEndpoints.map((edge) => {
    const forwardSlot = forwardDetourSlots.get(edge.index);
    const reverseSlot = reverseDetourSlots.get(edge.index);
    const routeCenterY = forwardSlot !== undefined
      ? 42 + forwardSlot * 44
      : reverseSlot !== undefined
        ? maxNodeY + 170 + reverseSlot * 48
        : undefined;
    if (reverseSlot !== undefined) bottomRouteMaxY = Math.max(bottomRouteMaxY, (routeCenterY ?? 0) + 54);

    return {
      id: `revalidation-edge-${edge.index}-${edge.source}-${edge.target}`,
      source: edge.source,
      target: edge.target,
      type: "revalidationRelation",
      animated: false,
      data: {
        relationship: edge.relationship,
        displayRelationship: relationshipDisplayText(edge.relationship),
        basis: edge.basis,
        labelWidth: relationshipLabelWidth(relationshipDisplayText(edge.relationship)),
        routeCenterY,
      },
      markerEnd: { type: MarkerType.ArrowClosed, color: "#9fb7d3" },
      style: { stroke: "#9fb7d3", strokeWidth: 2.2 },
    };
  });
  const connectedIds = new Set<string>();
  validEndpoints.forEach((edge) => {
    connectedIds.add(edge.source);
    connectedIds.add(edge.target);
  });
  const isolatedNodes = nodes.filter((node) => !connectedIds.has(node.id));

  return { nodes, edges, ignoredEdges, isolatedNodes, bottomRouteMaxY };
}

export default function TrustIntelligenceRevalidationGraph({ graph }: { graph: RecordValue }) {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const model = useMemo(() => normalizeGraph(graph), [graph]);
  const selectedNode = model.nodes.find((node) => node.id === selectedNodeId) ?? null;
  const graphHeight = Math.max(560, Math.min(1100, Math.max(0, ...model.nodes.map((node) => node.position.y), model.bottomRouteMaxY) + 205));
  const basis = readable(graph.basis, "Canonical relationship basis not supplied");
  const limitations = Array.isArray(graph.limitations)
    ? graph.limitations.filter((item): item is string => typeof item === "string" && item.trim().length > 0)
    : [];

  if (model.nodes.length === 0) {
    return (
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Recorded nodes</div><div className="mt-1.5 text-xl font-semibold tabular-nums text-slate-950">0</div></div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Recorded relationships</div><div className="mt-1.5 text-xl font-semibold tabular-nums text-slate-950">{model.edges.length}</div></div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Graph basis</div><div className="mt-1.5 text-xs font-semibold leading-5 text-slate-800">{basis}</div></div>
        </div>
        <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50/80 px-5 py-9 text-center">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-500" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" className="h-5 w-5" stroke="currentColor" strokeWidth="1.7"><circle cx="5" cy="12" r="2.3" /><circle cx="18.5" cy="5" r="2.3" /><circle cx="18.5" cy="19" r="2.3" /><path d="m7.1 10.9 9.2-4.8M7.1 13.1l9.2 4.8" strokeDasharray="3 3" /></svg>
          </div>
          <h3 className="mt-3 text-sm font-semibold text-slate-900">No canonical impact relationships to plot</h3>
          <p className="mx-auto mt-2 max-w-2xl text-sm leading-6 text-slate-600">The live read did not return trigger, affected-claim, pillar or request nodes. A network cannot be drawn until Temporal Trust supplies recorded relationships; the interface will not infer them from limited posture or metric changes.</p>
          {limitations.length ? <div className="mx-auto mt-4 max-w-3xl rounded-xl border border-slate-200 bg-white p-3 text-left"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Source limitations</div><ul className="mt-2 space-y-1.5 text-xs leading-5 text-slate-600">{limitations.map((limitation, index) => <li key={`${limitation}-${index}`}>• {readable(limitation)}</li>)}</ul></div> : null}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-600">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1"><span className="h-2.5 w-2.5 rounded-sm border border-cyan-600 bg-cyan-100" />Event cards</span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1"><span className="h-2 w-2 rounded-full bg-blue-600" />Pillars</span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1"><span className="h-2 w-2 rounded-full bg-indigo-500" />Claims and versions</span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1"><span className="h-2 w-2 rounded-full bg-amber-600" />Recorded scopes</span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1"><span className="h-2 w-2 rounded-full bg-teal-600" />Requests</span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1"><span className="inline-flex h-4 items-center rounded-full border border-cyan-300 bg-slate-900 px-2 text-[7px] font-bold uppercase tracking-wide text-white">Affects</span>Relationship labels</span>
        </div>
        <div className="text-xs tabular-nums text-slate-500">{model.nodes.length} nodes · {model.edges.length} relationships · {model.isolatedNodes.length} unlinked records{model.ignoredEdges ? ` · ${model.ignoredEdges} unresolved edge reference(s) withheld` : ""}</div>
      </div>
      {model.edges.length === 0 ? <div className="rounded-lg border border-amber-200 bg-amber-50/80 px-3.5 py-2.5 text-xs leading-5 text-amber-950">Nodes are present, but no edge connects them in the canonical graph. They are shown as isolated records rather than connected by inferred relationships.</div> : null}
      {model.isolatedNodes.length > 0 && model.edges.length > 0 ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-900">Unlinked source records · not part of the connected impact chain</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {model.isolatedNodes.map((node) => (
              <button key={node.id} type="button" onClick={() => setSelectedNodeId(node.id)} className="rounded-lg border border-amber-300 bg-white px-3 py-2 text-left text-xs font-semibold text-amber-950 hover:bg-amber-100">
                {node.data.label}<span className="ml-2 text-[9px] font-medium uppercase tracking-wide text-amber-700">{readable(node.data.kind)}</span>
              </button>
            ))}
          </div>
          <p className="mt-2 text-[10px] leading-5 text-amber-900">These records remain inspectable. No relationship is inferred from their presence in the same workspace or time period.</p>
        </div>
      ) : null}
      <div
        className="revalidation-impact-canvas min-w-0 overflow-hidden rounded-2xl border border-slate-800 bg-[#030817] shadow-inner"
        style={{
          height: `${graphHeight}px`,
          backgroundColor: "#030817",
          "--xy-controls-button-background-color": "#071225",
          "--xy-controls-button-color": "#e2e8f0",
          "--xy-controls-button-border-color": "#334155",
          "--xy-minimap-background-color": "#071225",
          "--xy-minimap-mask-background-color": "rgba(3,8,23,0.72)",
          "--xy-minimap-mask-stroke-color": "#64748b",
          "--xy-minimap-mask-stroke-width": 1,
        } as CSSProperties}
      >
        <ReactFlow
          nodes={model.nodes}
          edges={model.edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onNodeClick={(_, node) => setSelectedNodeId(node.id)}
          onPaneClick={() => setSelectedNodeId(null)}
          fitView
          fitViewOptions={{ padding: 0.22, minZoom: 0.15, maxZoom: 0.82 }}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable
          panOnDrag
          zoomOnScroll
          zoomOnDoubleClick={false}
          minZoom={0.15}
          maxZoom={1.5}
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={22} size={1.15} color="#233752" />
          <MiniMap
            pannable
            zoomable
            nodeColor={(node) => kindTone(stringValue(node.data?.kind, "")).border}
            maskColor="rgba(3,8,23,0.72)"
            style={{ backgroundColor: "#071225", border: "1px solid #334155", borderRadius: 8 }}
          />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      {selectedNode ? (
        <div className="rounded-xl border border-cyan-200 bg-gradient-to-r from-white to-cyan-50/50 p-4">
          <div className="flex flex-wrap items-start justify-between gap-2"><div><div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-cyan-800">Selected graph record</div><div className="mt-1 text-sm font-semibold text-slate-950">{selectedNode.data.label}</div><div className="mt-1 text-xs text-slate-500">{readable(selectedNode.data.kind)}</div></div><button type="button" className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50" onClick={() => setSelectedNodeId(null)}>Clear selection</button></div>
          <div className="mt-3 grid gap-3 sm:grid-cols-3"><div><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">State</div><div className="mt-1 text-xs font-medium text-slate-800">{selectedNode.data.state}</div></div><div><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Reference</div><div className="mt-1 break-all text-xs font-medium text-slate-800">{selectedNode.data.reference}</div></div><div><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Connected relationships</div><div className="mt-1 text-xs font-medium text-slate-800">{model.edges.filter((edge) => edge.source === selectedNode.id || edge.target === selectedNode.id).length}</div></div></div>
        </div>
      ) : null}
      <div className="text-[10px] leading-5 text-slate-500">Source: {readable(graph.source, "Temporal Trust graph projection")} · Owner: {readable(graph.owner, "Temporal Trust")} · Basis: {basis}. Click a node to inspect it; relationship labels remain on their connecting edges. Long-range edges are routed through reserved corridors so labels do not overlap intervening nodes. Pan and zoom to explore the network.</div>
      {limitations.length ? <details className="rounded-lg border border-slate-200 bg-white px-3.5 py-2.5"><summary className="cursor-pointer text-xs font-semibold text-slate-700">Graph limitations</summary><ul className="mt-2 space-y-1.5 text-xs leading-5 text-slate-600">{limitations.map((limitation, index) => <li key={`${limitation}-${index}`}>• {readable(limitation)}</li>)}</ul></details> : null}
    </div>
  );
}
