import { IISLoadingState } from "@/components/institutional-investigation-v2/shared/IISStates";

export default function InvestigationWorkspaceLoading() {
  return <main className="mx-auto max-w-[1500px] px-4 py-8 sm:px-6 lg:px-8"><IISLoadingState label="Loading investigation workspace" /></main>;
}
