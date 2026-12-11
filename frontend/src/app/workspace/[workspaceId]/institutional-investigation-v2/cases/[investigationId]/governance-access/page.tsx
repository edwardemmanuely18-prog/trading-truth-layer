"use client";
import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import CaseGovernanceWorkbench from "@/components/institutional-investigation-v2/governance/CaseGovernanceWorkbench";
export default function GovernanceAccessPage() {
  return <IISCaseSubpageLoader activeModule="governance-access">{({context,detail,reload}) => <CaseGovernanceWorkbench context={context} record={detail.case} onRefresh={reload} />}</IISCaseSubpageLoader>;
}
