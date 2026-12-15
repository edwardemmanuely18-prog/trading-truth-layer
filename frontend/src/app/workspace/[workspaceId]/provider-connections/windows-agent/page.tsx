import WindowsAgentControlPlaneClient, {
    type PublishedWindowsAgentRelease,
} from "@/components/provider-connections/WindowsAgentControlPlaneClient";

export const dynamic = "force-dynamic";

const RELEASES_API =
    "https://api.github.com/repos/edwardemmanuely18-prog/trading-truth-layer/releases?per_page=20";

async function getPublishedWindowsAgentRelease(): Promise<PublishedWindowsAgentRelease | null> {
    try {
        const response = await fetch(RELEASES_API, {
            headers: {
                Accept: "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            cache: "no-store",
        });
        if (!response.ok) return null;

        const releases: Array<{
            tag_name?: string;
            draft?: boolean;
            prerelease?: boolean;
            published_at?: string | null;
            html_url?: string;
            assets?: Array<{
                name?: string;
                size?: number;
                browser_download_url?: string;
            }>;
        }> = await response.json();

        const release = releases.find((candidate) => {
            if (
                candidate.draft ||
                candidate.prerelease ||
                !candidate.published_at ||
                !/^ttl-agent-v[0-9]+\.[0-9]+\.[0-9]+(?:[-.][0-9A-Za-z.-]+)?$/.test(candidate.tag_name || "")
            ) return false;

            const assets = new Set((candidate.assets || []).map((asset) => asset.name));
            return (
                assets.has("TTLWindowsAgent-Setup-x64.exe") &&
                assets.has("TTLWindowsAgent-Setup-x64.exe.sha256") &&
                assets.has("BUILD-TYPE.txt")
            );
        });

        if (!release) return null;
        const assets = release.assets || [];
        const installer = assets.find((asset) => asset.name === "TTLWindowsAgent-Setup-x64.exe");
        const checksum = assets.find((asset) => asset.name === "TTLWindowsAgent-Setup-x64.exe.sha256");
        const buildType = assets.find((asset) => asset.name === "BUILD-TYPE.txt");
        if (!installer?.browser_download_url || !checksum?.browser_download_url || !buildType?.browser_download_url) return null;

        const safeGitHubDownload = (value: string) => {
            try {
                const url = new URL(value);
                return url.protocol === "https:" && url.hostname === "github.com";
            } catch {
                return false;
            }
        };
        if (
            !safeGitHubDownload(installer.browser_download_url) ||
            !safeGitHubDownload(checksum.browser_download_url) ||
            !safeGitHubDownload(buildType.browser_download_url)
        ) {
            return null;
        }

        // A release is customer-downloadable only when the marker explicitly
        // records successful Authenticode signing and the checksum is valid.
        const [checksumResponse, buildTypeResponse] = await Promise.all([
            fetch(checksum.browser_download_url, { cache: "no-store" }),
            fetch(buildType.browser_download_url, { cache: "no-store" }),
        ]);
        if (!checksumResponse.ok || !buildTypeResponse.ok) return null;

        const [checksumText, buildTypeText] = await Promise.all([
            checksumResponse.text(),
            buildTypeResponse.text(),
        ]);
        if (buildTypeText.trim() !== "signed-release") return null;

        const checksumMatch = checksumText.trim().match(
            /^([a-f0-9]{64})\s+TTLWindowsAgent-Setup-x64\.exe$/,
        );
        if (!checksumMatch || !installer.size || installer.size <= 0) return null;

        return {
            version: (release.tag_name || "").replace(/^ttl-agent-v/, ""),
            tag_name: release.tag_name || "",
            published_at: release.published_at || "",
            release_url: release.html_url || "",
            installer_url: installer.browser_download_url,
            checksum_url: checksum.browser_download_url,
            sha256: checksumMatch[1],
            installer_size: installer.size,
        };
    } catch {
        return null;
    }
}

export default async function WindowsAgentControlPlanePage({
    params,
}: {
    params: Promise<{ workspaceId: string }>;
}) {
    const [{ workspaceId: workspaceIdRaw }, release] = await Promise.all([
        params,
        getPublishedWindowsAgentRelease(),
    ]);
    const workspaceId = Number(workspaceIdRaw);
    const internalWorkspaceIds = new Set(
        (process.env.TTL_WINDOWS_AGENT_INTERNAL_VALIDATION_WORKSPACE_IDS || "")
            .split(",")
            .map((value) => Number(value.trim()))
            .filter((value) => Number.isSafeInteger(value) && value > 0),
    );
    const internalValidationEnabled =
        Number.isSafeInteger(workspaceId) &&
        workspaceId > 0 &&
        internalWorkspaceIds.has(workspaceId) &&
        Boolean(process.env.TTL_GITHUB_ACTIONS_READ_TOKEN) &&
        Boolean(process.env.TTL_WINDOWS_AGENT_INTERNAL_VALIDATION_ARTIFACT_ID);

    return (
        <WindowsAgentControlPlaneClient
            release={release}
            internalValidationEnabled={internalValidationEnabled}
        />
    );
}
