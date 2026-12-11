"use client";
import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import AuthorityPlanningWorkbench from "@/components/institutional-investigation-v2/authority/AuthorityPlanningWorkbench";
export default function AuthorityScopePage() {
  return <IISCaseSubpageLoader activeModule="scope-plan">{({context,detail,reload}) => <AuthorityPlanningWorkbench context={context} record={detail.case} onCaseRefresh={reload} />}</IISCaseSubpageLoader>;
}
