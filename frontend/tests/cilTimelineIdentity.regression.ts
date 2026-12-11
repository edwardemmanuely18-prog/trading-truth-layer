import { buildTimelineEntryRenderIdentities } from "../src/components/claim-operations/timelineEntryIdentity";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

const sharedEventId = "CIL-EVIDENCE:CE-2889A68FD6BB4206ABCA06CB59777833";

const distinctRepresentations = [
  {
    event_id: sharedEventId,
    registry_object_id: "CE-2889A68FD6BB4206ABCA06CB59777833",
    evidence_type: "SUPPORTING_DOCUMENT",
    event_kind: "DOCUMENT_REGISTERED",
    source_system_id: "IEC_SOURCE_A",
    source_event_time: "2026-10-03T09:00:00+03:00",
    title: "October governance document",
    status: "ELIGIBLE_REGISTRY_EVIDENCE",
    requirement_ids: ["governance.framework"],
  },
  {
    event_id: sharedEventId,
    registry_object_id: "CE-2889A68FD6BB4206ABCA06CB59777833",
    evidence_type: "SUPPORTING_DOCUMENT",
    event_kind: "DOCUMENT_REVIEWED",
    source_system_id: "IEC_SOURCE_A",
    source_event_time: "2026-10-08T11:30:00+03:00",
    title: "October governance document review",
    status: "ELIGIBLE_REGISTRY_EVIDENCE",
    requirement_ids: ["governance.framework", "governance.review"],
  },
];

const identities = buildTimelineEntryRenderIdentities(distinctRepresentations);
assert(identities.length === 2, "Both materialized timeline representations must be retained.");
assert(identities[0].eventId === sharedEventId && identities[1].eventId === sharedEventId, "Canonical event ID must remain unchanged for graph correlation.");
assert(identities[0].renderKey !== identities[1].renderKey, "Rows sharing an event ID but carrying different event facts must receive distinct React keys.");

const exactDuplicates = [distinctRepresentations[0], distinctRepresentations[0]];
const duplicateIdentities = buildTimelineEntryRenderIdentities(exactDuplicates);
assert(duplicateIdentities[0].renderKey !== duplicateIdentities[1].renderKey, "Exact duplicate rows must remain distinct in the render list without a duplicate React key.");
assert(
  JSON.stringify(duplicateIdentities) === JSON.stringify(buildTimelineEntryRenderIdentities(exactDuplicates)),
  "Render keys must be deterministic across rerenders for the same snapshot order.",
);

const noEventIdRows = [
  { registry_object_id: "REG-1", evidence_type: "DOCUMENT", title: "Document A" },
  { registry_object_id: "REG-2", evidence_type: "DOCUMENT", title: "Document B" },
];
const noEventIds = buildTimelineEntryRenderIdentities(noEventIdRows);
assert(noEventIds[0].renderKey !== noEventIds[1].renderKey, "Rows without event IDs must still receive distinct stable render keys.");
assert(noEventIds.every((entry) => entry.eventId === ""), "Render identity must not invent a canonical event ID.");

console.log("CIL timeline identity regression checks passed.");
