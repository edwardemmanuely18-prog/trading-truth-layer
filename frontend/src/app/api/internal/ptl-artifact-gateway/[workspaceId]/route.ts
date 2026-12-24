import { proxyPTLArtifactRequest } from "@/lib/ptl-artifact-proxy";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// The PTL allocator artifact assembled in production took 120.68 seconds.
// The project function default is 300 seconds, so route this request through a
// server function rather than Vercel's 120-second external rewrite proxy.
export const maxDuration = 300;

type RouteContext = {
  params: Promise<{ workspaceId: string }>;
};

function backendOrigin(): string {
  return (
    process.env.TTL_BACKEND_ORIGIN ||
    process.env.NEXT_PUBLIC_API_BASE_URL ||
    process.env.NEXT_PUBLIC_API_BASE ||
    process.env.NEXT_PUBLIC_API_URL ||
    ""
  );
}

async function forward(
  request: Request,
  context: RouteContext,
): Promise<Response> {
  const { workspaceId } = await context.params;
  return proxyPTLArtifactRequest(request, workspaceId, backendOrigin());
}

export async function GET(
  request: Request,
  context: RouteContext,
): Promise<Response> {
  return forward(request, context);
}

export async function POST(
  request: Request,
  context: RouteContext,
): Promise<Response> {
  return forward(request, context);
}
