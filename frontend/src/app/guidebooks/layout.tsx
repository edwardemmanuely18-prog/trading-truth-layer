import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Guidebook Centre | Trading Truth Layer",
  description:
    "Public TTL V2 guidebooks explaining institutional domains, operating workflows and professional responsibilities across Trading Truth Layer.",
  alternates: {
    canonical: "https://www.tradingtruthlayer.com/guidebooks",
  },
  openGraph: {
    type: "website",
    title: "Guidebook Centre | Trading Truth Layer",
    description:
      "Explore public Trading Truth Layer V2 domain, institutional workflow and role-based guidebooks.",
    url: "https://www.tradingtruthlayer.com/guidebooks",
    siteName: "Trading Truth Layer",
    locale: "en_US",
  },
  twitter: {
    card: "summary",
    title: "Guidebook Centre | Trading Truth Layer",
    description:
      "Public Trading Truth Layer V2 domain, workflow and professional responsibility guidebooks.",
  },
};

export default function GuidebooksLayout({ children }: { children: ReactNode }) {
  return children;
}
