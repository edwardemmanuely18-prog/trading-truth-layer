"use client";

import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import EvidenceCoordinationWorkbench from "@/components/institutional-investigation-v2/governance/EvidenceCoordinationWorkbench";

export default function EvidenceCoordinationPage() {
  return (
    <IISCaseSubpageLoader activeModule="evidence-coordination">
      {({ context, detail, reload }) => (
        <EvidenceCoordinationWorkbench
          context={context}
          caseClassification={String(detail.case.case_classification || "RESTRICTED")}
          reloadCase={reload}
        />
      )}
    </IISCaseSubpageLoader>
  );
}
