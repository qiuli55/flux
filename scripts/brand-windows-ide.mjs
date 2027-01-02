import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(new URL("../apps/desktop/package.json", import.meta.url));
const { NtExecutable, NtExecutableResource, Data, Resource } = require("resedit");
const [file, icon] = process.argv.slice(2);
const executable = NtExecutable.from(readFileSync(file), { ignoreCert: true });
const resources = NtExecutableResource.from(executable);
const groups = Resource.IconGroupEntry.fromEntries(resources.entries);
if (!groups.length) throw new Error("The IDE binary has no application icon resource.");
const images = Data.IconFile.from(readFileSync(icon)).icons.map(({ data }) => data);
const primary = groups.find(({ id }) => id === 1) ?? groups[0];
Resource.IconGroupEntry.replaceIconsForResource(resources.entries, primary.id, primary.lang, images);
for (const info of Resource.VersionInfo.fromEntries(resources.entries)) {
  for (const language of info.getAllLanguagesForStringValues()) {
    info.setStringValues(language, { FileDescription: "Flux IDE", ProductName: "Flux IDE" });
  }
  info.outputToResourceEntries(resources.entries);
}
resources.outputResource(executable);
writeFileSync(file, Buffer.from(executable.generate()));
