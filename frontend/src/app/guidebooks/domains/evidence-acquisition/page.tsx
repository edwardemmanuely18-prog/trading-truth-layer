import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 01 — Evidence Acquisition | TTL Guidebooks",
  description: "Evidence Acquisition guidebook for the Trading Truth Layer platform.",
  alternates: {
    canonical: "/guidebooks/domains/evidence-acquisition",
  },
};

export default async function EvidenceAcquisitionGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-01-evidence-acquisition.md"),
    "utf8",
  );

  return <Domain01GuidebookReader documentText={documentText} />;
}
