# Cross-platform Electron Desktop Implementation Plan

> **For agentic workers:** Execute inline in this session. The user authorized implementation; do not add another approval round or spawn agents.

**Goal:** Deliver a running Electron desktop using the shared React workbench and managed Python backend on Windows, with native builds for macOS and Linux.

**Architecture:** A small Electron host owns the backend and an authenticated loopback origin. The unchanged business flows run in the existing React renderer. A frozen backend entry and three-host CI provide installable distribution.

**Tech Stack:** Electron, TypeScript, React/Vite, Node HTTP, electron-builder, Python/FastAPI, PyInstaller.

**Spec:** `docs/superpowers/specs/2026-11-30-electron-desktop-design.md`

## Global Constraints

- Windows、macOS、Linux 共用 Electron + React + TypeScript。
- 本机源码、依赖下载、缓存和构建产物放在 E 盘。
- Desktop does not duplicate backend business rules or Web UI.
- No publishing, signing keys, or invented verification claims.

## File structure

- `apps/desktop/package.json`, `tsconfig.json`, `electron-builder.yml`: dependencies, scripts, compile/build targets.
- `apps/desktop/src/config.ts`: persisted workbench port, workspace, window bounds, path resolution.
- `apps/desktop/src/backend.ts`: lifecycle/state/log tail for the owned child process.
- `apps/desktop/src/server.ts`: static SPA, authenticated API/WS forwarding and login callback.
- `apps/desktop/src/main.ts`, `preload.cts`: native window/menu and narrow bridge.
- `apps/desktop/src/contracts.ts`: shared state/IPC types.
- `apps/desktop/resources/boot.html`: local startup and recovery UI.
- `apps/desktop/test/*.test.mjs`: meaningful host tests using real HTTP/child processes.
- `apps/web-dashboard/src/desktop/*`: bridge types and desktop lifecycle banner.
- `backend/desktop_entry.py`: migration + server entry.
- `scripts/build_desktop_backend.py`: backend freeze.
- `.github/workflows/desktop-electron.yml`: manual three-host build.
- `apps/desktop/README.md`: setup, running, data paths and packaging.

## Task 1: Host and backend lifecycle

- [ ] Add desktop TypeScript project and shared state contract.
- [ ] Add tests using `node:test` with temporary directories and a real child fixture. Assert readiness, crash state, retry, clean shutdown, and persisted configuration.
- [ ] Implement config and backend host with bounded log tail, cancellation, no-shell spawn, startup timeout, and owned-process cleanup.
- [ ] Add Python entry that uses `alembic.config.Config` with an explicit migration directory before `uvicorn.run`.
- [ ] Run `npm --prefix apps/desktop run build` and `npm --prefix apps/desktop test`.

## Task 2: Same-origin renderer and native integration

- [ ] Add HTTP tests for absent cookie (403), valid cookie (200), traversal (404), API forwarding, SSE chunks, callback state, and WebSocket handshake.
- [ ] Implement the authenticated loopback server. Preserve origin/host through API and WS forwarding; never expose arbitrary upstream URLs.
- [ ] Implement sandboxed preload and sender-validated IPC. Wire system folder dialog to the existing PUT workspace/root API; persist only after success.
- [ ] Implement startup/retry page, native menus, external-browser login, window restoration, and graceful quit.
- [ ] Add renderer lifecycle banner and desktop-aware AuthGate without changing normal browser navigation.
- [ ] Run desktop tests and existing Web tests/build.

## Task 3: Distribution and real-app validation

- [ ] Add a Python freeze script collecting Flux modules, migrations, and required runtime packages.
- [ ] Add builder targets for Windows NSIS, macOS DMG, and Linux AppImage, and a manual Actions matrix with artifact upload only.
- [ ] Document E-drive cache settings and commands to develop/package.
- [ ] Build and launch on Windows with an isolated E-drive data directory and the existing Python environment.
- [ ] Verify real health/API access, renderer display and shutdown cleanup. Build a Windows unpacked distribution and exercise it with the frozen backend if tooling permits.
- [ ] Record exact completed checks and remaining platform/signing limitations.

## Test commands

```powershell
npm --prefix apps/desktop run build
npm --prefix apps/desktop test
npm --prefix apps/web-dashboard test
npm --prefix apps/web-dashboard run build
```

Host tests are compiled TypeScript imports under Node's native runner; no Electron GUI is needed. GUI validation is separate and uses the actual Electron executable, not mock pages.
