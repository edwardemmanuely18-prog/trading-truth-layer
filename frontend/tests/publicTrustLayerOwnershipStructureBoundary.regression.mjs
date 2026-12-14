import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const presentation = readFileSync(
  "src/components/public-trust-layer/InstitutionalProfilePresentation.tsx",
  "utf8",
);
const coverage = readFileSync(
  "src/components/public-trust-layer/InstitutionalProfileSectionCoverage.tsx",
  "utf8",
);

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

check(
  presentation.includes("Institution-linked strategies"),
  "The institution/fund/strategy relationship panel uses a lifecycle-neutral label",
);
check(
  !presentation.includes("Confirmed strategies"),
  "The misleading confirmed-strategy label is absent",
);
check(
  presentation.includes('relationship.relationship_type === "INSTITUTION_MANAGES_FUND"'),
  "Existing institution-to-fund relationship semantics remain unchanged",
);
check(
  presentation.includes('relationship.relationship_type === "FUND_HAS_STRATEGY"'),
  "Existing fund-to-strategy relationship semantics remain unchanged",
);
check(
  presentation.includes('relationship.relationship_type === "INSTITUTION_MANAGES_STRATEGY"'),
  "Existing direct institution-to-strategy relationship semantics remain unchanged",
);
check(
  coverage.includes("These are subject relationships, not proof of legal ownership or beneficial control; they represent governed institution/fund/strategy associations only."),
  "PTL subject links are explicitly distinguished from legal ownership evidence",
);
check(
  coverage.includes("Entity Discovery preserves raw source relationship assertions with Registry evidence references"),
  "Entity Discovery's evidence-linked raw observations are represented accurately",
);
check(
  coverage.includes("does not assign legal semantics or turn them into accepted PTL relationships"),
  "Raw source assertions are not represented as accepted legal relationships",
);
check(
  coverage.includes("remain unassessed here—not evidence of absence"),
  "Missing ownership projection is not presented as evidence that ownership does not exist",
);
check(
  coverage.includes("Read-only crosswalk"),
  "Section crosswalk remains read-only",
);
check(
  coverage.includes("They do not change canonical claim pillar assignments"),
  "Crosswalk does not alter canonical pillar authority",
);

console.log(`PTL Ownership & Structure boundary regression: PASS (${assertions} assertions)`);
