"use client";

import type { ReactNode } from "react";
import type { UCSClaimResponse, UCSClaimType } from "@/lib/api";

import TradingClaimView from "./TradingClaimView";
import IdentityClaimView from "./IdentityClaimView";
import InfrastructureClaimView from "./InfrastructureClaimView";
import FinancialClaimView from "./FinancialClaimView";
import RiskClaimView from "./RiskClaimView";
import GovernanceClaimView from "./GovernanceClaimView";
import DueDiligenceClaimView from "./DueDiligenceClaimView";
import TransparencyClaimView from "./TransparencyClaimView";
import IntegrityClaimView from "./IntegrityClaimView";
import ComplianceClaimView from "./ComplianceClaimView";
import ReputationClaimView from "./ReputationClaimView";
import TrustIntelligenceClaimView from "./TrustIntelligenceClaimView";

type ClaimTypeRendererProps = {
  claimType: UCSClaimType;
  response: UCSClaimResponse;
  processedOutputs?: ReactNode;
};

export default function ClaimTypeRenderer({
  claimType,
  response,
  processedOutputs,
}: ClaimTypeRendererProps) {
  switch (claimType) {
    case "TRADING":
      return (
        <TradingClaimView
          response={response}
          processedOutputs={processedOutputs}
        />
      );

    case "IDENTITY":
      return <IdentityClaimView response={response} />;

    case "INFRASTRUCTURE":
      return <InfrastructureClaimView response={response} />;

    case "FINANCIAL":
      return <FinancialClaimView response={response} />;

    case "RISK":
      return <RiskClaimView response={response} />;

    case "GOVERNANCE":
      return <GovernanceClaimView response={response} />;

    case "DUE_DILIGENCE":
      return <DueDiligenceClaimView response={response} />;

    case "TRANSPARENCY":
      return <TransparencyClaimView response={response} />;

    case "INTEGRITY":
      return <IntegrityClaimView response={response} />;

    case "COMPLIANCE":
      return <ComplianceClaimView response={response} />;

    case "REPUTATION":
      return <ReputationClaimView response={response} />;

    case "TRUST_INTELLIGENCE":
      return <TrustIntelligenceClaimView response={response} />;

    default:
      return null;
  }
}