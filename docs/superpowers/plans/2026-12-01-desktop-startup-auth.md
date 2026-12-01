# Desktop startup and cloud login implementation plan

> **For agentic workers:** Execute task-by-task with regression tests and review. No subagent tools are available in this session; implementation runs inline and independent diagnostics use parallel tools.

**Goal:** Repair desktop zoom, reduce launch-to-interactive time, provide a quiet brand animation, and implement a real login using deployed Flux Cloud contracts.

**Architecture:** Retain Electron + shared React + managed FastAPI. Prepare the renderer and backend concurrently; gate auth until the backend is ready. Adapt existing cloud-native login and retain browser authorization, code exchange and refresh.

**Tech Stack:** TypeScript, Electron, React, CSS/SVG, FastAPI, Vitest, node:test, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-30-electron-desktop-design.md`, amended by approved in-chat startup/login requirements on 2026-12-01. The deployed cloud already supports `/api/auth/login/token`.

## Global Constraints

- Preserve business functionality, native menus, shortcuts, terminals, workspace actions, recovery and diagnostics.
- Reuse the existing cloud authority; never copy passwords, server secrets, user tables or private cloud source into the repo.
- No server changes, deployment, service restart, shared-branch push or force push during implementation.
- Warm paper, graphite and terracotta; no forbidden AI color schemes.
- No technical startup progress text, artificial animation delay, skipped migrations or auth bypass. Failures retain retry and expandable diagnostics.
- Respect reduced motion, keyboard access, focus and original login-password compatibility.
- Validate on Windows; report Linux/macOS real-device limitations.

### Task 1: Window chrome zoom

**Files:** `apps/desktop/resources/chrome.js`, `apps/desktop/resources/chrome.css`, `apps/desktop/test/chrome-smoke.mjs`, `apps/web-dashboard/desktop-chrome.test.tsx`.

**Interface:** Shared `flux-window-bar` geometry serves boot, login, workbench and terminal windows.

- [x] Capture host zoom and renderer overlay geometry in the failure branch before screenshots.
- [x] Add a regression for stale native geometry; retain `Math.abs(top * 1.25 - 40) < 2`. The original intermittent failure did not recur during initial diagnostics; do not claim a definitive reproduction.
- [x] Synchronize overlay geometry and remove listeners on disconnect.
- [x] Run the focused chrome tests and unchanged-strength chrome smoke, including three repeated restore/theme/zoom combinations and popup bounds.

### Task 2: Concurrent startup and quiet animation

**Files:** `apps/desktop/src/main.ts`, `backend/desktop_entry.py`, `apps/desktop/resources/boot.html`, `apps/desktop/resources/boot.js`, `apps/desktop/src/server.ts`, `apps/web-dashboard/index.html`, `apps/web-dashboard/src/App.tsx`; add focused startup components/styles/tests and `apps/desktop/test/startup-smoke.mjs`.

**Interface:** Existing `getState()` and `onStateChanged()` control starting/ready/failed/stopped. Auth and workspace mount only when ready; static HTML provides the first frame before React.

- [x] Measure baseline fresh-data and repeat launch with isolated data, using `performance.now()` to first visible content and interactive workspace.
- [x] Test pending animation without visible progress text; auth children stay unmounted until ready. Failed state provides retry and diagnostics.
- [x] Load renderer concurrently with backend; remove redundant navigation and reuse `from flux.main import app` instead of constructing FastAPI twice. Preserve early quit/reopen/retry.
- [x] Share small CSS/SVG animation across static HTML and React. Use `prefers-reduced-motion: reduce`; never wait for a minimum duration.
- [x] Compare before/after launch numbers with the same harness and verify failure/retry and shutdown.
- [x] Profile SQLite migrations before adopting WAL plus explicit transactional DDL. Verify full schema parity, idempotency, fault rollback/retry and business data preservation from an older revision. Keep every migration and default synchronous durability.
- [x] Avoid React's extra lazy-boundary reveal when desktop code is already prefetched. Keep Web's initial login bundle separate.
- [x] Add `scripts/desktop-build-state.ps1` and `test/dev-launcher.test.mjs`; modify `scripts/desktop-dev.ps1` to rebuild only missing/stale outputs. Verify fresh, edited, removed/renamed and missing-source/output cases without opening user data.

### Task 3: Existing cloud-native login

**Files:** `backend/flux/cloud/session.py`, `backend/flux/api/v1/cloud.py`, `apps/web-dashboard/src/api/auth.ts`, `apps/web-dashboard/src/app/AuthGate.tsx`, `apps/web-dashboard/src/desktop/desktop.css`; add backend and frontend covering tests.

**Interface:** Local `POST /api/v1/cloud/login` forwards `{identifier,password}` to deployed `/api/auth/login/token` via HTTPS, returning the same envelope as exchange/refresh. Passwords are never persisted. Existing `beginLogin()` and state-checked callbacks remain supported.

- [x] Use HTTP mocks, not production account/login writes. Assert the upstream path and body match the deployed contract.
- [x] Match deployed validation: identifier 3-255, password 1-128. Preserve safe upstream 401/403/429 messages and handle network errors without logging credentials.
- [x] Test storage round trips with the actual camelCase `CloudAuth` shape and absolute expiry. A transient session-status failure must not permit entry.
- [x] Implement labeled email/username/password fields, autocomplete, Enter submission, password visibility, retained identifier, duplicate-submit prevention and inline errors. Clear password on success; unmount removes credential fields/state without persistence.
- [x] Retain browser authorization, registration and recovery access. Show waiting/return states and preserve requested local route.
- [x] Test desktop/Web, authenticated/no-cloud/login-required/error outcomes, failed login and retry, expired callback codes, private storage and refresh-network failures.

### Task 4: Integrated acceptance

**Files:** `apps/desktop/test/startup-smoke.mjs`, `apps/desktop/test/chrome-smoke.mjs`, `apps/desktop/README.md`, `docs/interface-coverage.md`.

- [x] Run Web/desktop suites, production build, backend cloud/auth tests and real startup/chrome/interface/login smoke.
- [x] Capture startup/login/failure/workspace images; inspect layout and verify a plain browser has no native chrome.
- [x] Record actual before/after timing, cloud contract and platform limitations; review final diff and stop owned processes.
- [x] Complete changes on `fix/desktop-startup-auth`; integrate into local `main` only after verification and the user's explicit merge request.

## Progress

- Baseline: Web 117/117 and desktop 17/17 tests pass.
- Chrome smoke previously timed out twice at 125%; unchanged-flow diagnostics passed once. Do not infer flakiness; collect failure geometry.
- SSH inspection confirmed `/opt/flux-cloud` and the existing native-login contract. No server writes were performed.
- Final checks: Web 138 pass, desktop 18 pass, selected backend 35 pass / 2 Windows PTY skips; production build and Ruff pass.
- Merge acceptance: Web 138 pass, desktop 18 pass, full backend 1753 pass / 24 platform skips, production build and Ruff pass. Repeated Windows login, chrome, interface and lifecycle smoke pass. Full backend suite uses a dedicated terminal and fully qualified `USERNAME` from `whoami` to avoid this machine's ambiguous short account name; no application code or permission assertions changed for the test environment.
- Final runtime: startup, chrome (including repeated 125% transitions), 9 primary routes / 18 secondary sections, file/editor/terminal interactions, browser-without-preload and mocked login smoke pass.
- Baseline fresh-data first-content / interactive: 2100 / 33857 ms. Verified: 2580 / 5046 ms. Verified repeats: first content 266 / 275 ms, interactive 2585 / 2575 ms. Initial Electron/profile setup varies; claim fresh-data interactive improvement (~85%), not a universal first-frame or warm-start speedup.
- Diagnostic migration time: rollback journal ~30 s, WAL ~9.5 s, explicit transactional DDL + WAL ~1.1 s. No skipped revisions or weaker sync settings.
- Existing desktop shortcut was inspected: it launches Electron directly, not the build script. Its old login-disabled flag was changed from 0 to 1 after a recoverable `.cache/shortcut-backups/` backup; no app launch or production login was performed.
- No new dependencies, cloud secrets or deployments in this repair. The user subsequently requested verified integration into local `main`; preserve the repair branch. Linux/macOS real-device, signed installation and real-account authorization remain external acceptance work.
