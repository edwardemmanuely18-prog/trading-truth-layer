import type { Metadata } from "next";
import type { PublicLegalDocument } from "./types";

const SITE_URL = "https://www.tradingtruthlayer.com";

export function createPublicLegalPageMetadata(document: PublicLegalDocument): Metadata {
  const canonical = `${SITE_URL}${document.routePath}`;
  const effective = document.lifecycleStatus === "EFFECTIVE";

  return {
    title: document.title,
    description: document.summary,
    alternates: { canonical },
    robots: { index: effective, follow: true, noarchive: !effective },
    openGraph: {
      type: "article",
      title: document.title,
      description: document.summary,
      url: canonical,
      siteName: "Trading Truth Layer",
      locale: "en_US",
    },
    twitter: {
      card: "summary",
      title: document.title,
      description: document.summary,
    },
  };
}
