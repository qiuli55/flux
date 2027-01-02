// Run from an npm package after bundling. Only use installed, lockfile-pinned runtime
// packages. Build machines do not need to fetch license text from third-party sites.
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const read = file => readFileSync(file, "utf8").trim();
const { packages } = JSON.parse(read("package-lock.json"));
const notices = [];

for (const [dir, entry] of Object.entries(packages)) {
  if (!dir || entry.dev || (entry.optional && !existsSync(dir))) continue;
  const pkg = JSON.parse(read(join(dir, "package.json")));
  if (pkg.version !== entry.version) throw new Error(`Run npm ci to restore ${dir}`);
  const files = readdirSync(dir).filter(name =>
    /^(licen[cs]e|copying|notice|thirdpartynotices)(\.(txt|md))?$/i.test(name)
  ).sort();
  const texts = files.map(name => read(join(dir, name)));

  // The 2.3.8 tarball declares MIT but omits the text. Source and revision are in
  // THIRD_PARTY_NOTICES.md. Do not silently reuse it for a different version.
  if (pkg.name === "react-remove-scroll-bar" && pkg.version === "2.3.8" && !files.length) {
    texts.push(read("licenses/react-remove-scroll-bar.txt"));
  }
  if (!texts.length || texts.some(text => !text)) {
    throw new Error(`Missing third-party notice for ${pkg.name}@${pkg.version}`);
  }
  notices.push([`${pkg.name}@${pkg.version} (${pkg.license})`, ...texts].join("\n\n"));
}

writeFileSync("dist/THIRD_PARTY_NOTICES.txt", notices.join("\n\n" + "=".repeat(72) + "\n\n") + "\n");
console.log(`Collected ${notices.length} runtime dependency notices.`);
