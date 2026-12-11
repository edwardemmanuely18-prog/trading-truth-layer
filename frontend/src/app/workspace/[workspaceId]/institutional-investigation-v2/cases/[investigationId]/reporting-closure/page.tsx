"use client";

import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import ReportingClosureWorkbench from "@/components/institutional-investigation-v2/reporting/ReportingClosureWorkbench";
import type { IISCaseRecord } from "@/lib/institutional-investigation-v2-api";

export default function ReportingClosurePage() {
  return <IISCaseSubpageLoader activeModule="reporting-closure">{({ context, detail, reload }) => (
    <ReportingClosureWorkbench
      context={context}
      caseRecord={detail.case as IISCaseRecord}
      onCaseRefresh={reload}
    />
  )}</IISCaseSubpageLoader>;
}
