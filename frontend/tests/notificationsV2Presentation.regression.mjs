import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const presentation = fs.readFileSync(path.join(frontend, "src/lib/notifications-v2-presentation.tsx"), "utf8");
const center = fs.readFileSync(path.join(frontend, "src/components/notifications-v2/NotificationCenter.tsx"), "utf8");

for (const marker of [
  "PlugZap", "FileCheck2", "ShieldCheck", "Users", "FileChartColumn",
  "CreditCard", "MessageSquare", "ShieldAlert", "Activity",
]) assert.ok(presentation.includes(marker), `missing notification icon category ${marker}`);

assert.ok(presentation.includes("sourceDomain") && presentation.includes("sourceEventType"));
assert.ok(presentation.includes('domain === "provider_reporting"'));
assert.ok(presentation.includes('category: "Provider reports"'));
assert.ok(presentation.includes('domain === "temporal_trust"'));
assert.ok(presentation.includes('category: "Temporal Trust"'));
assert.ok(presentation.includes('claim_operations: "claims"'));
assert.ok(presentation.includes("severity"), "severity must control icon treatment separately from category");
assert.ok(center.includes("getNotificationEventPresentation(") && center.includes("item.source_domain") && center.includes("item.source_event_type"));
assert.ok(center.includes("presentation.Icon"));
assert.ok(center.includes("recipient_state === \"UNREAD\" ? \"ring-1 ring-blue-200\" : \"\""));
assert.ok(center.includes("aria-label={presentation.accessibleLabel}"));
assert.ok(!center.includes("CircleAlert"), "unread state must not replace the event-category icon");
assert.ok(!center.includes("recipient_state === \"UNREAD\" ? <CircleAlert"), "read/unread state must not determine icon identity");

console.log("NOTIFICATIONS_V2_EVENT_AWARE_PRESENTATION=PASS");
