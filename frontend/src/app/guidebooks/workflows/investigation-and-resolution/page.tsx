import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Workflow 03 — Investigation and Resolution | TTL Guidebooks",
  description:
    "Follow governed intake, authority, evidence coordination, reconstruction, findings, actions, reporting and closure.",
  alternates: {
    canonical: "/guidebooks/workflows/investigation-and-resolution",
  },
};

export default async function Workflow03GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "workflow-03-investigation-and-resolution.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="03"
      domainTitle="Investigation and Resolution"
      contentLabel="Workflow"
      showOperationalLink={false}
      publicReaderPath="/guidebooks/workflows/investigation-and-resolution"
    />
  );
}