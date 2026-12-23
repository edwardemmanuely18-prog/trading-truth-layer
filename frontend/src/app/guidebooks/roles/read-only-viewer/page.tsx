import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

const readerPath = "/guidebooks/roles/read-only-viewer";

export const metadata: Metadata = {
  title: "Role 07 — Read-only Viewer | TTL Guidebooks",
  description: "Read-only Viewer: responsibilities, nine-domain access baseline, scope, decision boundaries and handoffs.",
  alternates: {
    canonical: readerPath,
  },
};

export default async function Role07GuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "role-07-read-only-viewer.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="07"
      domainTitle="Read-only Viewer"
      contentLabel="Role"
      showOperationalLink={false}
      publicReaderPath={readerPath}
    />
  );
}
