import type { Metadata } from "next";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 01 — Evidence Acquisition | TTL Guidebooks",
  description: "Evidence Acquisition guidebook for the Trading Truth Layer platform.",
};

export default function EvidenceAcquisitionGuidebookPage() {
  return <Domain01GuidebookReader />;
}
