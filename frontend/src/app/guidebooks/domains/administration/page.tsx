import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 08 — Administration | TTL Guidebooks",
  description:
    "A practical guide to workspace membership, nine-domain access, scoped assignments, access profiles, elevated permissions, institutional settings, data governance, workspace lifecycle and governed external evidence participation.",
  alternates: {
    canonical: "/guidebooks/domains/administration",
  },
};

export default async function AdministrationGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-08-administration.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="08"
      domainTitle="Administration"
      operationalPath="administration"
      publicReaderPath="/guidebooks/domains/administration"
    />
  );
}