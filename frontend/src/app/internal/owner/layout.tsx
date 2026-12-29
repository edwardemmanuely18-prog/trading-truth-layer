import type { ReactNode } from "react";
import PlatformOwnerControlCentreShell from "@/components/platform-owner/PlatformOwnerControlCentreShell";

export const metadata = {
  title: "TTL Platform Control Centre | Trading Truth Layer",
  robots: { index: false, follow: false },
};

export default function PlatformOwnerLayout({ children }: { children: ReactNode }) {
  return <PlatformOwnerControlCentreShell>{children}</PlatformOwnerControlCentreShell>;
}
