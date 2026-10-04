"use client";

import CanonicalDerivedOutput from "./CanonicalDerivedOutput";
import type { UCSClaimResponse } from "@/lib/api";

export default function IdentityClaimView({
  state,
}: {
  state: UCSClaimResponse["state"];
}) {
  return <CanonicalDerivedOutput response={{ state } as UCSClaimResponse} />;
}