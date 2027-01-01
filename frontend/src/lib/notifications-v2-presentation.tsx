import {
  Activity,
  Bell,
  CreditCard,
  FileCheck2,
  FileChartColumn,
  MessageSquare,
  PlugZap,
  ShieldAlert,
  ShieldCheck,
  Users,
  type LucideIcon,
} from "lucide-react";

export type NotificationSeverityValue = "INFO" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL" | null;

export type NotificationEventPresentation = {
  Icon: LucideIcon;
  category: string;
  accessibleLabel: string;
  containerClass: string;
};

const SEVERITY_CONTAINER_CLASS: Record<Exclude<NotificationSeverityValue, null>, string> = {
  CRITICAL: "border-rose-200 bg-rose-50 text-rose-800",
  HIGH: "border-orange-200 bg-orange-50 text-orange-800",
  MEDIUM: "border-amber-200 bg-amber-50 text-amber-800",
  LOW: "border-sky-200 bg-sky-50 text-sky-800",
  INFO: "border-slate-200 bg-slate-50 text-slate-700",
};

function resolveEventIcon(sourceDomain: string, sourceEventType: string): { Icon: LucideIcon; category: string } {
  const domain = String(sourceDomain || "").trim().toLowerCase();
  const eventType = String(sourceEventType || "").trim().toUpperCase();

  if (eventType.includes("SECURITY") || eventType.includes("ELEVATED_PERMISSION") || eventType.includes("CREDENTIAL")) {
    return { Icon: ShieldAlert, category: "Security" };
  }
  if (eventType.includes("EVIDENCE")) return { Icon: FileCheck2, category: "Evidence" };
  if (eventType.includes("CLAIM") || eventType.includes("VERIFICATION")) return { Icon: ShieldCheck, category: "Claims and verification" };
  if (domain === "temporal_trust") {
    return { Icon: Activity, category: "Temporal Trust" };
  }
  if (domain === "provider_reporting") {
    return { Icon: FileChartColumn, category: "Provider reports" };
  }
  if (eventType.includes("REPORT") || eventType.includes("CERTIFICATE") || eventType.includes("PUBLICATION")) {
    return { Icon: FileChartColumn, category: "Reports and publication" };
  }
  if (eventType.includes("BILLING") || eventType.includes("PAYMENT") || eventType.includes("INVOICE") || eventType.includes("SUBSCRIPTION")) {
    return { Icon: CreditCard, category: "Billing" };
  }
  if (eventType.includes("FEEDBACK") || eventType.includes("CUSTOMER_RESPONSE")) {
    return { Icon: MessageSquare, category: "Feedback" };
  }
  if (domain === "provider_connections" || eventType.includes("PROVIDER_CONNECTION_SYNC")) {
    return { Icon: PlugZap, category: "Provider connection" };
  }
  if (domain === "market_environment" || eventType.includes("MARKET_ENVIRONMENT")) {
    return { Icon: Activity, category: "Market activity" };
  }
  if (
    eventType.includes("WORKSPACE_INVITATION")
    || eventType.includes("WORKSPACE_MEMBER")
    || eventType.includes("ACCESS_PROFILE")
    || domain === "administration"
  ) {
    return { Icon: Users, category: "Administration" };
  }
  if (domain === "public_trust_layer") return { Icon: ShieldCheck, category: "Public Trust" };
  if (domain === "billing") return { Icon: CreditCard, category: "Billing" };
  return { Icon: Bell, category: "Notification" };
}

export function getNotificationEventPresentation(
  sourceDomain: string,
  sourceEventType: string,
  severity: NotificationSeverityValue,
): NotificationEventPresentation {
  const resolved = resolveEventIcon(sourceDomain, sourceEventType);
  return {
    ...resolved,
    accessibleLabel: `${resolved.category} notification`,
    containerClass: severity ? SEVERITY_CONTAINER_CLASS[severity] : "border-slate-200 bg-slate-50 text-slate-600",
  };
}

// Kept as an explicit, tested icon contract so UI categories cannot silently drift.
export const NOTIFICATION_EVENT_ICON_CATEGORIES = Object.freeze({
  provider_connections: "provider",
  provider_reporting: "provider_reports",
  claim_operations: "claims",
  temporal_trust: "temporal_trust",
  market_environment: "market_activity",
  evidence: "evidence",
  administration: "administration",
  feedback_centre: "feedback",
  public_trust_layer: "public_trust",
  claims: "claims",
  billing: "billing",
  security: "security",
});
