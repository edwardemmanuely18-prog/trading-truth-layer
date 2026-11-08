/**
 * Canonicalizes the graph's node inventory for rendering only.
 *
 * node_id is the relationship graph's canonical primary identity. Repeated
 * records with the same node_id must resolve to one visual node so SVG keys,
 * positions and edge endpoints remain one-to-one. The original graph payload
 * is not mutated or rewritten; callers receive duplicate diagnostics and can
 * disclose that repeated projections were consolidated for presentation.
 */
export type GraphNodeIdentityInput = {
  node_id: string;
};

type GraphNodeCanonicalFields = {
  node_type?: unknown;
  label?: unknown;
  registry_object_id?: unknown;
};

export type CanonicalGraphNodeInventory<T extends GraphNodeIdentityInput> = {
  nodes: T[];
  duplicateProjectionCount: number;
  duplicateNodeIds: string[];
  conflictingDuplicateNodeIds: string[];
};

export function canonicalizeGraphNodeInventory<T extends GraphNodeIdentityInput>(
  records: readonly T[],
): CanonicalGraphNodeInventory<T> {
  const byId = new Map<string, T>();
  const duplicateNodeIds = new Set<string>();
  const conflictingDuplicateNodeIds = new Set<string>();
  let duplicateProjectionCount = 0;

  for (const node of records) {
    const nodeId = String(node.node_id ?? "").trim();
    if (!nodeId) continue;

    const existing = byId.get(nodeId);
    if (!existing) {
      byId.set(nodeId, node);
      continue;
    }

    duplicateProjectionCount += 1;
    duplicateNodeIds.add(nodeId);

    const existingFields = existing as T & GraphNodeCanonicalFields;
    const incomingFields = node as T & GraphNodeCanonicalFields;
    const canonicalFieldsConflict =
      (Boolean(existingFields.node_type) && Boolean(incomingFields.node_type) && existingFields.node_type !== incomingFields.node_type)
      || (Boolean(existingFields.label) && Boolean(incomingFields.label) && existingFields.label !== incomingFields.label)
      || (Boolean(existingFields.registry_object_id) && Boolean(incomingFields.registry_object_id)
        && existingFields.registry_object_id !== incomingFields.registry_object_id);
    if (canonicalFieldsConflict) conflictingDuplicateNodeIds.add(nodeId);
  }

  return {
    nodes: Array.from(byId.values()),
    duplicateProjectionCount,
    duplicateNodeIds: Array.from(duplicateNodeIds).sort(),
    conflictingDuplicateNodeIds: Array.from(conflictingDuplicateNodeIds).sort(),
  };
}
