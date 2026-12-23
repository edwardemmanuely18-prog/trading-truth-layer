import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

const readerPath = "/guidebooks/roles/auditor";

export const metadata: Metadata = {
  title: "Role 06 — Auditor | TTL Guidebooks",
  description: "Auditor: responsibilities, nine-domain access baseline, scope, decision boundaries and handoffs.",
  alternates: {
    canonical: readerPath,
  },
};

export default async function Role06GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "role-06-auditor.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="06"
      domainTitle="Auditor"
      contentLabel="Role"
      showOperationalLink={false}
      publicReaderPath={readerPath}
    />
  );
}
