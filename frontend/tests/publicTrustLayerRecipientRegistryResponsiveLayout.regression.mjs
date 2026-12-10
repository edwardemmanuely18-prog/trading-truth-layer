import assert from "node:assert/strict";
import fs from "node:fs";

const source = fs.readFileSync(
  "src/components/public-trust-layer/RecipientRegistryManager.tsx",
  "utf8",
);

function check(name, condition) {
  assert.ok(condition, name);
  console.log(`PASS | ${name}`);
}

check(
  "Registration table no longer forces a 980px minimum width",
  !source.includes("min-w-[980px]") && source.includes('className="w-full table-fixed border-collapse text-left text-xs"'),
);
check(
  "Five columns have explicit proportional widths",
  /<colgroup><col style=\{\{ width: "22%" \}\} \/><col style=\{\{ width: "20%" \}\} \/><col style=\{\{ width: "14%" \}\} \/><col style=\{\{ width: "16%" \}\} \/><col style=\{\{ width: "28%" \}\} \/><\/colgroup>/.test(source),
);
check(
  "Register retains bounded vertical scrolling without horizontal scrollbar",
  source.includes("max-h-[460px] overflow-y-auto overflow-x-hidden"),
);
check(
  "Recipient names and canonical references can wrap within table cells",
  source.includes("[overflow-wrap:anywhere]") && source.includes("min-w-0 break-all px-2 py-3"),
);
check(
  "Lifecycle badge and action controls can wrap within narrow columns",
  source.includes("inline-flex max-w-full whitespace-normal break-words") && source.includes("flex min-w-0 flex-wrap gap-1.5"),
);
check(
  "Expanded verification panel is constrained to its table cell",
  source.includes("min-w-0 p-2 sm:p-3") && source.includes("w-full min-w-0 max-w-full space-y-3"),
);
check(
  "Evidence reference, version, hash and Provider Source Context remain displayed",
  source.includes("selectedEvidence.canonicalEvidenceId") && source.includes("selectedEvidence.evidenceVersion") && source.includes("selectedEvidence.evidenceSha256") && source.includes("selectedEvidence.providerSourceContextId"),
);
check(
  "Verification still submits only after canonical evidence selection and reason entry",
  source.includes("!selectedEvidence || !verifyReason.trim()") && source.includes("value={verifyReason}") && source.includes("onClick={() => void runVerify(registration)}"),
);
check(
  "Suspend and revoke controls remain wired to their existing transitions",
  source.includes('runTransition(registration, "suspend")') && source.includes('runTransition(registration, "revoke")'),
);
check(
  "Registration event count and chain-integrity details remain present",
  source.includes("registration.event_count") && source.includes("registration.event_chain_integrity"),
);
check(
  "Workspace registration filtering and row rendering remain intact",
  source.includes("filteredRegistrations.map((registration)") && source.includes("registryAudienceFilter") && source.includes("registryLifecycleFilter"),
);

console.log("PTL Recipient Registry responsive layout regression: PASS (11 assertions)");