"use client";

import type { UCSClaimResponse, UCSClaimType } from "@/lib/api";
import CanonicalDerivedOutput from "./CanonicalDerivedOutput";

type ClaimTypeRendererProps = {
  claimType: UCSClaimType;
  response: UCSClaimResponse;
};

/**
 * Universal claim output renderer.
 *
 * The claim type is intentionally not used to manufacture a bespoke metric
 * set. Actual derived values come only from canonical downstream state
 * materialized for this claim version.
 */
export default function ClaimTypeRenderer({
  claimType: _claimType,
  response,
}: ClaimTypeRendererProps) {
  return <CanonicalDerivedOutput response={response} />;
}
