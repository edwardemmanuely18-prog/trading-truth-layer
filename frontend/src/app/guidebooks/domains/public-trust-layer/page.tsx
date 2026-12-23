import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 07 — Public Trust Layer | TTL Guidebooks",
  description:
    "A practical guide to controlled external representations, public claim verification, evidence transparency, Trust Intelligence disclosure, publication governance and recipient access in Trading Truth Layer.",
  alternates: {
    canonical: "/guidebooks/domains/public-trust-layer",
  },
};

export default async function PublicTrustLayerGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-07-public-trust-layer.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="07"
      domainTitle="Public Trust Layer"
      operationalPath="public-trust-layer"
      publicReaderPath="/guidebooks/domains/public-trust-layer"
    />
  );
}