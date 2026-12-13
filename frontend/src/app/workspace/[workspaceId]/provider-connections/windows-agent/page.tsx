import WindowsAgentControlPlaneClient from "@/components/provider-connections/WindowsAgentControlPlaneClient";

function resolveBackendOrigin(): string | null {
    const raw = process.env.TTL_BACKEND_ORIGIN || process.env.NEXT_PUBLIC_API_BASE_URL || process.env.NEXT_PUBLIC_API_BASE || process.env.NEXT_PUBLIC_API_URL || "";
    if (!raw.trim()) return null;
    try {
        const parsed = new URL(raw.trim());
        const localHttp = parsed.protocol === "http:" && ["localhost", "127.0.0.1", "::1"].includes(parsed.hostname.toLowerCase());
        if ((parsed.protocol !== "https:" && !localHttp) || parsed.username || parsed.password || parsed.search || parsed.hash || (parsed.pathname !== "" && parsed.pathname !== "/")) return null;
        return parsed.origin;
    } catch { return null; }
}

export default function WindowsAgentControlPlanePage() {
    return <WindowsAgentControlPlaneClient apiBaseUrl={resolveBackendOrigin()} />;
}
