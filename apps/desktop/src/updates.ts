const repository = "qiuli55/flux";
const stableVersion = /^(?:desktop[-/])?v?(\d+)\.(\d+)\.(\d+)$/i;

export interface DesktopUpdate {
  version: string;
  url: string;
}

const platforms: Partial<Record<NodeJS.Platform, [string, string]>> = {
  win32: ["win", "exe"],
  linux: ["linux", "AppImage"],
  darwin: ["mac", "dmg"],
};

export function selectDesktopUpdate(
  releases: unknown, currentVersion: string, platform: NodeJS.Platform, architecture: string,
): DesktopUpdate | null {
  const current = stableVersion.exec(currentVersion)?.slice(1).map(Number);
  const target = platforms[platform];
  if (!current || !target || !Array.isArray(releases)) return null;
  const [os, extension] = target;
  const arch = architecture === "x64" && platform === "linux" ? "(?:x64|x86_64)" : architecture;
  if (!["x64", "arm64", "(?:x64|x86_64)"].includes(arch)) return null;
  const newer = (version: number[], previous: number[]) => {
    const index = version.findIndex((number, i) => number !== previous[i]);
    return index >= 0 && version[index] > previous[index];
  };
  let best = current;
  let update: DesktopUpdate | null = null;
  for (const release of releases) {
    if (!release || release.draft !== false || release.prerelease !== false) continue;
    const tag = typeof release.tag_name === "string" ? release.tag_name : "";
    const parts = stableVersion.exec(tag)?.slice(1);
    if (!parts || !newer(parts.map(Number), best) || !Array.isArray(release.assets)) continue;
    const name = new RegExp(`^Flux-${parts.join("[.]")}-${os}-${arch}[.]${extension}$`, "i");
    for (const asset of release.assets) {
      if (!asset || typeof asset.name !== "string" || !name.test(asset.name)) continue;
      const url = `https://github.com/${repository}/releases/download/${encodeURIComponent(tag)}/${asset.name}`;
      if (asset.browser_download_url !== url) continue;
      best = parts.map(Number);
      update = { version: parts.join("."), url };
      break;
    }
  }
  return update;
}

export async function checkDesktopUpdate(
  version: string, platform: NodeJS.Platform, architecture: string,
): Promise<DesktopUpdate | null> {
  const response = await fetch(`https://api.github.com/repos/${repository}/releases?per_page=30`, {
    headers: { Accept: "application/vnd.github+json", "User-Agent": "Flux-Desktop" },
    signal: AbortSignal.timeout(12_000),
  });
  if (!response.ok) throw new Error("暂时无法检查 GitHub 更新");
  return selectDesktopUpdate(await response.json(), version, platform, architecture);
}
