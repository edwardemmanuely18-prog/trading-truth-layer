import type { NextConfig } from "next";

const backendBase =
  process.env.NEXT_PUBLIC_API_BASE ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://localhost:8000";

const normalizedBackendBase = backendBase.replace(/\/+$/, "");

const nextConfig: NextConfig = {
  // Hide the persistent development activity badge; compilation and errors remain active.
  devIndicators: false,
  // Opt-in isolated build output for local IEC browser E2E. Default remains .next.
  distDir: process.env.TTL_NEXT_DIST_DIR || ".next",
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${normalizedBackendBase}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
