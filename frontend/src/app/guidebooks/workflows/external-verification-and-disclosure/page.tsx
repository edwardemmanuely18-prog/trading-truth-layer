import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Workflow 04 — External Verification and Disclosure | TTL Guidebooks",
  description:
    "Understand exact-version public verification, bounded disclosure, independent publication approvals and recipient access.",
  alternates: {
    canonical: "/guidebooks/workflows/external-verification-and-disclosure",
  },
};

export default async function Workflow04GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "workflow-04-external-verification-and-disclosure.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="04"
      domainTitle="External Verification and Disclosure"
      contentLabel="Workflow"
      showOperationalLink={false}
      publicReaderPath="/guidebooks/workflows/external-verification-and-disclosure"
    />
  );
}