import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

const readerPath = "/guidebooks/roles/reviewer-approver";

export const metadata: Metadata = {
  title: "Legacy Role — Reviewer / Approver | TTL Guidebooks",
  description: "Historical combined profile: archived for new assignments and retained for legacy assignment reconstruction.",
  alternates: {
    canonical: readerPath,
  },
};

export default async function Role04GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "role-04-reviewer-approver.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="Legacy"
      domainTitle="Reviewer / Approver (Historical)"
      contentLabel="Role"
      showOperationalLink={false}
      publicReaderPath={readerPath}
    />
  );
}
