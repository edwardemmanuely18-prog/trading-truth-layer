import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 01 — Evidence Acquisition | TTL Guidebooks",
  description: "A practical guide to connecting supported sources and collecting evidence in Trading Truth Layer.",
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
