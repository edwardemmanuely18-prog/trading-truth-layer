import {
  DEFAULT_V2_WORKSPACE_TIMEZONE,
  resolveV2WorkspaceTimezone,
} from "../src/components/claim-operations/v2WorkspaceTimezone";

function expectEqual(actual: string, expected: string, label: string): void {
  if (actual !== expected) throw new Error(`${label}: expected ${expected}, received ${actual}`);
}

expectEqual(resolveV2WorkspaceTimezone({
  sections: { evidence_timeline: { display_timezone: "Africa/Dar_es_Salaam" } },
}), "Africa/Dar_es_Salaam", "V2 section timezone is authoritative");

expectEqual(resolveV2WorkspaceTimezone({
  sections: { evidence_timeline: { display_timezone: "Africa/Dar_es_Salaam" } },
  evidence_timeline: { display_timezone: "UTC" },
}), "Africa/Dar_es_Salaam", "canonical V2 section wins over compatibility root");

expectEqual(resolveV2WorkspaceTimezone({
  evidence_timeline: { display_timezone: "UTC" },
}), "UTC", "V2 root timezone is retained when section is absent");

expectEqual(resolveV2WorkspaceTimezone({
  sections: { evidence_timeline: { display_timezone: "Not/A_Real_Zone" } },
}), DEFAULT_V2_WORKSPACE_TIMEZONE, "invalid V2 timezone falls back safely");

expectEqual(resolveV2WorkspaceTimezone({
  preferences: { timezone: "UTC" },
}), DEFAULT_V2_WORKSPACE_TIMEZONE, "legacy V1 settings are not consumed");

expectEqual(resolveV2WorkspaceTimezone(null), DEFAULT_V2_WORKSPACE_TIMEZONE, "unmaterialized V2 claim uses EAT default");

console.log("V2 workspace-timezone regression checks passed");
