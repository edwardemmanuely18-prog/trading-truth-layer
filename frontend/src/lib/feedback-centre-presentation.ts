export type FeedbackCapabilityGroup =
  | "Case operations"
  | "Product governance"
  | "Security permissions"
  | "Access governance";

type CapabilityPresentation = {
  label: string;
  description: string;
  group: FeedbackCapabilityGroup;
  sensitive: boolean;
};

const CAPABILITIES: Record<string, CapabilityPresentation> = {
  "feedback.triage": {
    label: "Feedback triage",
    description: "Review incoming submissions, assess their relevance and move new cases into the correct workflow.",
    group: "Case operations",
    sensitive: false,
  },
  "feedback.assign": {
    label: "Staff assignment",
    description: "Assign feedback cases to an appropriate staff member or operations team.",
    group: "Case operations",
    sensitive: false,
  },
  "feedback.investigate": {
    label: "Feedback investigation",
    description: "Investigate reports, record private case notes and document findings.",
    group: "Case operations",
    sensitive: false,
  },
  "feedback.respond": {
    label: "Customer responses",
    description: "Send customer-visible replies and progress updates from the Feedback Centre.",
    group: "Case operations",
    sensitive: false,
  },
  "feedback.decide": {
    label: "Case decisions and resolution",
    description: "Record formal outcomes, publish decision summaries and resolve feedback cases.",
    group: "Case operations",
    sensitive: false,
  },
  "feedback.manage": {
    label: "Product and roadmap coordination",
    description: "Manage links between feedback, engineering work and product-roadmap relationships.",
    group: "Product governance",
    sensitive: false,
  },
  "feedback.analytics.read": {
    label: "Feedback analytics",
    description: "View reporting, trends, workload summaries and feedback intelligence.",
    group: "Product governance",
    sensitive: false,
  },
  "feedback.security.read": {
    label: "Restricted security feedback — read",
    description: "Read security-restricted submissions and related investigation context.",
    group: "Security permissions",
    sensitive: true,
  },
  "feedback.security.manage": {
    label: "Restricted security feedback — manage",
    description: "Manage security-restricted cases and their protected operational workflow.",
    group: "Security permissions",
    sensitive: true,
  },
  "feedback.access.manage": {
    label: "Staff access administration",
    description: "Onboard TTL staff, review access requests, assign capabilities, set expiry and revoke platform access.",
    group: "Access governance",
    sensitive: true,
  },
};

export const FEEDBACK_CAPABILITY_GROUP_ORDER: FeedbackCapabilityGroup[] = [
  "Case operations",
  "Product governance",
  "Security permissions",
  "Access governance",
];

export function humanizeFeedbackValue(value: string | null | undefined): string {
  return String(value || "Unspecified")
    .replace(/[._-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function feedbackCapabilityLabel(code: string): string {
  return CAPABILITIES[code]?.label || humanizeFeedbackValue(code);
}

export function feedbackCapabilityDescription(code: string, fallback?: string): string {
  return CAPABILITIES[code]?.description || fallback || "Request this capability when it is required for your TTL responsibilities.";
}

export function feedbackCapabilityGroup(code: string): FeedbackCapabilityGroup {
  return CAPABILITIES[code]?.group || "Case operations";
}

export function feedbackCapabilityIsSensitive(code: string, fallback = false): boolean {
  return CAPABILITIES[code]?.sensitive ?? fallback;
}

const ACCESS_STATUS_LABELS: Record<string, string> = {
  ACTIVE: "Active",
  INACTIVE: "Not active",
  PENDING: "Pending review",
  REJECTED: "Declined",
  REVOKED: "Revoked",
  EXPIRED: "Expired",
  BOOTSTRAP: "First reviewer",
  MANAGER: "Access manager",
};

export function feedbackAccessStatusLabel(value: string): string {
  return ACCESS_STATUS_LABELS[value.toUpperCase()] || humanizeFeedbackValue(value);
}

export function feedbackWorkflowStatusLabel(value: string | null | undefined): string {
  const labels: Record<string, string> = {
    RECEIVED: "Received",
    TRIAGE: "Triage",
    UNDER_REVIEW: "Under review",
    INVESTIGATION: "Investigation",
    AWAITING_SUBMITTER: "Waiting for customer",
    ACTION_TRACKING: "Action tracking",
    RESOLVED: "Resolved",
    DUPLICATE: "Duplicate",
    CLOSED: "Closed",
  };
  return labels[String(value || "").toUpperCase()] || humanizeFeedbackValue(value);
}

export function feedbackPriorityLabel(value: string | null | undefined): string {
  const labels: Record<string, string> = {
    P0: "Critical",
    P1: "High",
    P2: "Normal",
    P3: "Low",
  };
  const key = String(value || "").toUpperCase();
  return labels[key] || (value ? humanizeFeedbackValue(value) : "Not set");
}

export function feedbackDecisionLabel(value: string | null | undefined): string {
  const labels: Record<string, string> = {
    UNDECIDED: "Undecided",
    ACCEPTED: "Accepted",
    PLANNED: "Planned",
    DEFERRED: "Deferred",
    DECLINED: "Declined",
    CANNOT_REPRODUCE: "Unable to reproduce",
    OUT_OF_SCOPE: "Outside current scope",
    DUPLICATE: "Duplicate",
  };
  return labels[String(value || "").toUpperCase()] || humanizeFeedbackValue(value);
}

export function feedbackSentimentLabel(value: string | null | undefined): string {
  const labels: Record<string, string> = {
    positive: "Positive",
    negative: "Negative",
    neutral: "Neutral",
    mixed: "Mixed",
    unspecified: "Not specified",
  };
  return labels[String(value || "").toLowerCase()] || humanizeFeedbackValue(value);
}
export function feedbackAssessmentStatusLabel(value: string | null | undefined): string {
  const labels: Record<string, string> = {
    PENDING_HUMAN: "Awaiting human review",
    CONFIRMED: "Confirmed",
    REJECTED: "Declined",
  };
  return labels[String(value || "").toUpperCase()] || humanizeFeedbackValue(value);
}
