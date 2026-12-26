import { apiFetch } from "./api";

export type FeedbackIntelligenceOverview = {
  period_days: number;
  total_feedback: number | null;
  unresolved_feedback: number | null;
  by_status: Record<string, number>;
  by_type: Record<string, number>;
  reported_sentiment: Record<string, number>;
  daily_trend: Array<{ date: string; count: number }>;
  minimum_bucket_size: number;
  small_buckets_suppressed: boolean;
  excludes_security_privacy: true;
};

export type FeedbackIntelligenceProductArea = {
  product_area_code: string;
  product_area_label: string;
  feedback_count: number;
  unresolved_count: number | null;
  reported_sentiment: Record<string, number>;
};

export type FeedbackIntelligenceProductAreas = {
  period_days: number;
  minimum_bucket_size: number;
  small_areas_suppressed: boolean;
  small_sentiment_buckets_suppressed: boolean;
  areas: FeedbackIntelligenceProductArea[];
  excludes_security_privacy: true;
};

export type FeedbackIntelligenceCluster = {
  cluster_reference: string;
  product_area_code: string;
  feedback_type_code: string;
  item_count: number;
  first_seen: string;
  last_seen: string;
  reported_sentiment: Record<string, number>;
  similarity_score: number;
};

export type FeedbackIntelligenceRecurring = {
  period_days: number;
  minimum_cluster_size: number;
  minimum_bucket_size: number;
  candidate_limit: number;
  scanned_items: number | null;
  small_sample_suppressed: boolean;
  truncated: boolean;
  clusters: FeedbackIntelligenceCluster[];
  excludes_security_privacy: true;
  returns_item_text_or_ids: false;
};

export type FeedbackIntelligenceAssessment = {
  assessment_id: string;
  feedback_id: string;
  public_reference: string;
  feedback_type_code: string;
  product_area_code: string;
  suggested_sentiment_code: string | null;
  confidence: number | null;
  review_state: "PENDING_HUMAN";
  created_at: string;
};

const ROOT = "/platform/feedback/v1/intelligence";

export async function getFeedbackIntelligenceOverview(days: number) {
  return apiFetch<FeedbackIntelligenceOverview>(ROOT + "/overview?days=" + days, {
    method: "GET",
    cache: "no-store",
  });
}

export async function getFeedbackIntelligenceProductAreas(days: number) {
  return apiFetch<FeedbackIntelligenceProductAreas>(ROOT + "/product-areas?days=" + days, {
    method: "GET",
    cache: "no-store",
  });
}

export async function getFeedbackIntelligenceRecurring(days: number) {
  return apiFetch<FeedbackIntelligenceRecurring>(ROOT + "/recurring?days=" + days + "&min_cluster_size=3", {
    method: "GET",
    cache: "no-store",
  });
}

export async function runFeedbackSentimentAssessments(periodDays: number, limit = 50) {
  return apiFetch<{
    created_count: number;
    skipped_existing_count: number;
    model_identifier: string;
    prompt_version: string;
    review_state: "PENDING_HUMAN";
    reported_sentiment_overwritten: false;
    assessments: Array<{
      feedback_id: string;
      suggested_sentiment_code: string;
      confidence: number;
      similar_feedback_count: number;
    }>;
  }>(ROOT + "/assessments/run", {
    method: "POST",
    body: JSON.stringify({ period_days: periodDays, limit }),
  });
}

export async function listPendingFeedbackAssessments(limit = 50) {
  return apiFetch<{ assessments: FeedbackIntelligenceAssessment[] }>(
    ROOT + "/assessments/pending?limit=" + limit,
    { method: "GET", cache: "no-store" },
  );
}

export async function reviewFeedbackIntelligenceAssessment(
  assessmentId: string,
  reviewState: "CONFIRMED" | "REJECTED",
) {
  return apiFetch<{
    assessment_id: string;
    feedback_id: string;
    review_state: "CONFIRMED" | "REJECTED";
    reviewed_by_user_id: number;
    reviewed_at: string;
    reported_sentiment_overwritten: false;
  }>(ROOT + "/assessments/" + encodeURIComponent(assessmentId) + "/review", {
    method: "POST",
    body: JSON.stringify({ review_state: reviewState }),
  });
}
