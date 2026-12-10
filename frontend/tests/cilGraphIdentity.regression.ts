import { canonicalizeGraphNodeInventory } from "../src/components/claim-operations/relationshipGraphIdentity";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

const first = {
  node_id: "CIL-EVIDENCE:CE-2889A68FD6BB4206ABCA06CB59777833",
  node_type: "REGISTRY_EVIDENCE",
  label: "October evidence record",
  registry_object_id: "CE-2889A68FD6BB4206ABCA06CB59777833",
  detail: { evidence_type: "SUPPORTING_DOCUMENT", source: "IEC" },
};
const repeated = {
  ...first,
  detail: { evidence_type: "SUPPORTING_DOCUMENT", source: "IEC", additional_context: "Second projection" },
};
const distinct = {
  node_id: "CIL-EVIDENCE:CE-DISTINCT",
  node_type: "REGISTRY_EVIDENCE",
  label: "Different evidence record",
  registry_object_id: "CE-DISTINCT",
  detail: {},
};

const result = canonicalizeGraphNodeInventory([first, repeated, distinct]);
assert(result.nodes.length === 2, "A canonical node ID must be rendered once.");
assert(result.duplicateProjectionCount === 1, "Repeated projection count must remain visible.");
assert(result.duplicateNodeIds[0] === first.node_id, "Duplicate canonical identity must be reported.");
assert(result.conflictingDuplicateNodeIds.length === 0, "Equivalent canonical node fields must not be marked as conflicting.");
assert(result.nodes[0] === first, "The existing canonical node record must remain the visual representative.");

const conflicting = canonicalizeGraphNodeInventory([first, { ...first, label: "Conflicting label" }]);
assert(conflicting.nodes.length === 1, "Conflicting representations of one canonical node must not produce duplicate visual nodes.");
assert(conflicting.conflictingDuplicateNodeIds.includes(first.node_id), "Conflicting canonical fields must be reported, not silently treated as equivalent.");

console.log("CIL graph identity regression checks passed.");
