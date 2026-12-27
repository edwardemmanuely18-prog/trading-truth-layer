import type { ReactNode } from "react";
import FeedbackStaffWorkspaceShell from "@/components/feedback-centre/FeedbackStaffWorkspaceShell";

export const metadata = {
  title: "TTL Staff Workspace | Trading Truth Layer",
  robots: { index: false, follow: false },
};

export default function FeedbackOperationsLayout({ children }: { children: ReactNode }) {
  return <FeedbackStaffWorkspaceShell>{children}</FeedbackStaffWorkspaceShell>;
}
