import type { NextConfig } from "next";

const backendBase =
  process.env.TTL_BACKEND_ORIGIN ||
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  process.env.NEXT_PUBLIC_API_BASE ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://localhost:8001";

const normalizedBackendBase = backendBase.replace(/\/+$/, "");

const nextConfig: NextConfig = {
  devIndicators: false,
  distDir: process.env.TTL_NEXT_DIST_DIR || ".next",
  experimental: {
    // Temporary local development safeguard while the TI workspace reader is optimized.
    proxyTimeout: process.env.NODE_ENV === "development" ? 600_000 : undefined,
  },
  async headers() {
    return [
      {
        source: "/external/iean/:path*",
        headers: [
          { key: "Cache-Control", value: "no-store, max-age=0" },
          { key: "Pragma", value: "no-cache" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Content-Type-Options", value: "nosniff" },
        ],
      },
    ];
  },
  async rewrites() {
    return [
      // Keep this specific API alias before the general /api proxy. The frontend
      // also has real Next.js pages under /aurum/*, so the backend API must use
      // the collision-free /api/aurum/* namespace.
      { source: "/api/aurum/:path*", destination: `${normalizedBackendBase}/aurum/:path*` },
      { source: "/auth/:path*", destination: `${normalizedBackendBase}/auth/:path*` },
      // PTL artifact generation can exceed Vercel's 120-second external rewrite limit.
      // Route list/create through a bounded Next.js function instead of the external proxy.
      { source: "/api/workspaces/:workspaceId/public-trust-layer/artifacts", destination: "/api/internal/ptl-artifact-gateway/:workspaceId" },
      { source: "/api/:path*", destination: `${normalizedBackendBase}/api/:path*` },
    ];
  },
};

export default nextConfig;
