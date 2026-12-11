"use client";

import EntitlementPageGate from "../../../../components/entitlement/EntitlementPageGate";
import WorkspaceSettingsV2Page from "../../../../components/settings-v2/WorkspaceSettingsV2Page";

export default function WorkspaceSettingsPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.page.settings.access"
      featureLabel="Workspace Settings"
    >
      <WorkspaceSettingsV2Page />
    </EntitlementPageGate>
  );
}
