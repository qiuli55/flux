"""Check (or sync) Flux MIT copies and verify the notices in a packaged Android app."""

import argparse
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MOBILE = ROOT / "apps/mobile-controller"
APP = MOBILE / "app/src/main/assets"
DESIGN = MOBILE / "core/designsystem/src/main/assets"
COPIES = (
    ROOT / "backend/LICENSE",
    ROOT / "apps/vscode-extension/LICENSE",
    ROOT / "apps/web-dashboard/public/LICENSE.txt",
    ROOT / "apps/showcase-web/public/LICENSE.txt",
    ROOT / "integrations/openclaw-flux/LICENSE",
    APP / "licenses/Flux-MIT.txt",
)
PACKAGES = (
    "apps/desktop",
    "apps/showcase-web",
    "apps/vscode-extension",
    "apps/web-dashboard",
    "backend/flux/core/agent_runtime/sdk_workers/opencode",
    "integrations/openclaw-flux",
)
NOTICES = {
    "licenses/Flux-MIT.txt": APP,
    "licenses/Apache-2.0.txt": APP,
    "licenses/Android-dependencies.txt": APP,
    "licenses/protobuf-BSD-3-Clause.txt": APP,
    "licenses/opencode-MIT.txt": APP,
    "licenses/noto-serif-sc-OFL.txt": DESIGN,
    "AGENT_ICONS_ATTRIBUTION.md": APP,
}


def check_sources(sync: bool) -> None:
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    if not license_text.startswith(
        "MIT License\n\nCopyright (c) "
    ) or not license_text.endswith("SOFTWARE.\n"):
        raise SystemExit("Check the root MIT license before copying it")
    for path in COPIES:
        if sync:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(license_text.encode("utf-8"))
        if not path.is_file() or path.read_text(encoding="utf-8") != license_text:
            raise SystemExit(
                f"Stale {path.relative_to(ROOT)}. Run scripts/check_licenses.py --sync"
            )
    for package in PACKAGES:
        path = ROOT / package
        metadata = json.loads((path / "package.json").read_text(encoding="utf-8"))
        if metadata.get("license") != "MIT":
            raise SystemExit(f"Check license in {package}/package.json")
        lock = path / "package-lock.json"
        if lock.is_file():
            root = json.loads(lock.read_text(encoding="utf-8"))["packages"][""]
            if root.get("license") != "MIT":
                raise SystemExit(
                    f"Check root package license in {package}/package-lock.json"
                )
    for name, directory in NOTICES.items():
        if not (directory / name).read_bytes().strip():
            raise SystemExit(f"Empty notice: {name}")
    print(f"Checked MIT copies ({len(COPIES)}) and package metadata ({len(PACKAGES)})")


def check_apk(path: Path) -> None:
    with ZipFile(path) as apk:
        for name, directory in NOTICES.items():
            member = f"assets/{name}"
            if (
                member not in apk.namelist()
                or apk.read(member) != (directory / name).read_bytes()
            ):
                raise SystemExit(f"Missing or incorrect notice in APK: {member}")
    print(f"Checked {len(NOTICES)} notices in {path.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument(
        "--sync", action="store_true", help="Refresh only Flux's MIT copies"
    )
    options.add_argument(
        "--apk", type=Path, help="Verify the actual APK against source assets"
    )
    args = parser.parse_args()
    check_sources(args.sync)
    if args.apk:
        check_apk(args.apk)
