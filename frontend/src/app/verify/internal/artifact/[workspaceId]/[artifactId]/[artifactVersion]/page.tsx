import { notFound } from "next/navigation";
import InternalArtifactVerificationLookup from "@/components/public-verification/InternalArtifactVerificationLookup";

interface PageProps {
  params: Promise<{
    workspaceId: string;
    artifactId: string;
    artifactVersion: string;
  }>;
  searchParams: Promise<{
    certificate_id?: string | string[];
  }>;
}

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const TVS_CERTIFICATE_PATTERN = /^TVS2-[0-9a-f]{32}$/i;

export default async function InternalArtifactVerificationPage({
  params,
  searchParams,
}: PageProps) {
  const [{ workspaceId, artifactId, artifactVersion }, query] = await Promise.all([
    params,
    searchParams,
  ]);
  const workspace = Number(workspaceId);
  const version = Number(artifactVersion);
  const certificateValue = Array.isArray(query.certificate_id)
    ? query.certificate_id[0]
    : query.certificate_id ?? null;

  if (
    !Number.isSafeInteger(workspace) ||
    workspace <= 0 ||
    !Number.isSafeInteger(version) ||
    version <= 0 ||
    !UUID_PATTERN.test(artifactId) ||
    (certificateValue !== null && !TVS_CERTIFICATE_PATTERN.test(certificateValue))
  ) {
    notFound();
  }

  return (
    <InternalArtifactVerificationLookup
      workspaceId={workspace}
      artifactId={artifactId}
      artifactVersion={version}
      certificateId={certificateValue}
    />
  );
}
