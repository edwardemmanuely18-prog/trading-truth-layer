import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

const readerPath = "/guidebooks/roles/workspace-owner";

export const metadata: Metadata = {
  title: "Role 01 — Workspace Owner | TTL Guidebooks",
  description: "Workspace Owner: responsibilities, nine-domain access baseline, scope, decision boundaries and handoffs.",
  alternates: {
    canonical: readerPath,
  },
};

export default async function Role01GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "role-01-workspace-owner.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="01"
      domainTitle="Workspace Owner"
      contentLabel="Role"
      showOperationalLink={false}
      publicReaderPath={readerPath}
    />
  );
}
