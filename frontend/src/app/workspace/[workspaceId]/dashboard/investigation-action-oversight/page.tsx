import WorkspaceV2Placeholder from "@/components/WorkspaceV2Placeholder";

export default function WorkspaceV2PlaceholderPage() {
  return (
    <WorkspaceV2Placeholder
      domainLabel={"Dashboard"}
      title={"Investigation & Action Oversight"}
      summary={"Portfolio-level oversight of authorized investigations, findings, recommendations and action status."}
      responsibility={"Consume only IIS outputs approved for the current principal and workspace scope. Case workpapers, restricted findings and assignment controls remain owned by IIS."}
      statusLabel={"Approved subdomain structure; implementation pending"}
      statusDescription={"The subdomain is part of the approved Dashboard V2 structure. Its detailed blueprint, canonical source contracts and functional implementation have not yet been delivered."}
      upstreamDomains={[
  "Institutional Investigation Centre (IIS)",
  "Claim Operations",
  "Administration"
]}
      plannedResponsibilities={[
  "Show permitted case portfolio state.",
  "Summarize authorized findings and action progress.",
  "Surface overdue actions and unresolved governance dependencies without exposing restricted workpapers."
]}
      relatedLinks={[]}
    />
  );
}
