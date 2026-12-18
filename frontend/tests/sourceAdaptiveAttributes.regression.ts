import {
  formatSourceAdaptiveValue,
  getDisplayOnlySourceAttributes,
} from "../src/components/claim-operations/sourceAdaptiveAttributes";

const accepted = getDisplayOnlySourceAttributes([
  {
    field: "tracking_error",
    display_label: "Tracking Error",
    source_reported_value: 0.012,
    display_only: true,
    requirement_eligible: false,
  },
  {
    field: "confidence_interval",
    source_reported_value: { lower: 0.02, upper: 0.05 },
    display_only: true,
    requirement_eligible: false,
  },
  {
    field: "promoted_metric",
    source_reported_value: 0.9,
    display_only: true,
    requirement_eligible: true,
  },
  {
    field: "not_explicitly_display_only",
    source_reported_value: 1,
    display_only: false,
    requirement_eligible: false,
  },
  {
    field: "missing_value",
    display_only: true,
    requirement_eligible: false,
  },
]);

if (accepted.length !== 2) throw new Error("Only explicitly display-only source attributes should be accepted.");
if (accepted[0].field !== "tracking_error") throw new Error("Source field identity was not preserved.");
if (accepted[0].requirement_eligible !== false) throw new Error("Adaptive attributes must remain requirement-ineligible.");
if (formatSourceAdaptiveValue(0.012) !== "0.012") throw new Error("Numeric source values should remain exact.");
if (formatSourceAdaptiveValue("VaR 99%") !== "VaR 99%") throw new Error("Source strings should not be humanized.");
if (!formatSourceAdaptiveValue({ lower: 0.02, upper: 0.05 }).includes('"lower"')) {
  throw new Error("Structured source values should render as JSON.");
}

console.log("Source-adaptive attribute presentation tests passed.");
