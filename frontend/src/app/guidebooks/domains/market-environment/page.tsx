import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 04 — Market Environment | TTL Guidebooks",
  description: "A practical guide to governed market-data sources, acquisition, temporal records, deterministic analytics, dimension states and claim-specific market context in Trading Truth Layer.",
  alternates: {
    canonical: "/guidebooks/domains/market-environment",
  },
};

export default async function MarketEnvironmentGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-04-market-environment.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="04"
      domainTitle="Market Environment"
      operationalPath="market-environment"
      publicReaderPath="/guidebooks/domains/market-environment"
    />
  );
}