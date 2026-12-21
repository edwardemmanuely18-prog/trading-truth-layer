import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 05 — Trust Intelligence | TTL Guidebooks",
  description:
    "A practical guide to institutional trust synthesis, the eleven lower pillars, confidence, readiness, temporal change, revalidation and decision context in Trading Truth Layer.",
  alternates: {
    canonical: "/guidebooks/domains/trust-intelligence",
  },
};

export default async function TrustIntelligenceGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-05-trust-intelligence.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="05"
      domainTitle="Trust Intelligence"
      operationalPath="trust-intelligence"
      publicReaderPath="/guidebooks/domains/trust-intelligence"
    />
  );
}