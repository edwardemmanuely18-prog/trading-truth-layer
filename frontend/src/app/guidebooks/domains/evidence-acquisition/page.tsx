import type { Metadata } from "next";
import Domain01GuidebookReader from "@/components/guidebooks/Domain01GuidebookReader";

export const metadata: Metadata = {
  title: "Domain 01 — Evidence Acquisition | TTL Guidebooks",
  description: "Public review preview of the Trading Truth Layer V2 Evidence Acquisition domain guidebook.",
};

export default function EvidenceAcquisitionGuidebookPage() {
  return <Domain01GuidebookReader />;
}
