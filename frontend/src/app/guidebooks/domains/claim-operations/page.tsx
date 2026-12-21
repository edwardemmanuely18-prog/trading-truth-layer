import type { Metadata } from "next";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 03 — Claim Operations | TTL Guidebooks",
  description: "A practical guide to defining institutional claims, reviewing evidence, governing decisions and using the Claim Operations lifecycle in Trading Truth Layer.",
  alternates: {
    canonical: "/guidebooks/domains/claim-operations",
  },
};

export default async function ClaimOperationsGuidebookPage() {
  const documentText = await readFile(
    join(process.cwd(), "public", "guidebooks", "domain-03-claim-operations.md"),
    "utf8",
  );

  return (
    <Domain01GuidebookReader
      documentText={documentText}
      domainNumber="03"
      domainTitle="Claim Operations"
      operationalPath="claim-operations"
      publicReaderPath="/guidebooks/domains/claim-operations"
    />
  );
}