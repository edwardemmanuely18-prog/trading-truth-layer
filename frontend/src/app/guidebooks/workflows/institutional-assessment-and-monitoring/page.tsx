import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Workflow 02 — Institutional Assessment and Monitoring | TTL Guidebooks",
  description:
    "Trace the use of claim evidence, governed market context, Trust Intelligence posture, temporal events and formal revalidation.",
  alternates: {
    canonical: "/guidebooks/workflows/institutional-assessment-and-monitoring",
  },
};

export default async function Workflow02GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "workflow-02-institutional-assessment-and-monitoring.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="02"
      domainTitle="Institutional Assessment and Monitoring"
      contentLabel="Workflow"
      showOperationalLink={false}
      publicReaderPath="/guidebooks/workflows/institutional-assessment-and-monitoring"
    />
  );
}