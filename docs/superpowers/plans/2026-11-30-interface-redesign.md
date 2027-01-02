# Flux interface implementation plan

> Execute tasks inline in this session; no subagent tool is available.

**Goal:** Rebuild existing workbench surfaces with consistent, high quality interactions and no business scope changes.

**Architecture:** Shared React workbench and Electron host over existing FastAPI. Central tokens/platform adapter, feature modules, accessible primitives.

**Tech Stack:** React, TypeScript, Vite, React Router, TanStack Query, Radix Dialog, Monaco, xterm, Electron.

**Spec:** `docs/superpowers/specs/2026-11-30-interface-redesign.md`

## Constraints

Preserve uncommitted work and every capability. No API/permission changes. Cover Windows/Linux/Web and secondary surfaces. Warm paper/graphite/brick branding; green is semantic only. Interaction correctness takes priority over decoration.

## Tasks

- [x] Inventory routes/tabs/native-only capabilities in `docs/interface-coverage.md`.
- [x] Replace tokens; centralize platform facts and preferences.
- [x] Rebuild shell/navigation and 18 addressable existing secondary sections; preserve deployment prefixes.
- [x] Recompose overview/tasks and preserve selected task on navigation.
- [x] Rebuild shared execution, code/review, assistant, resources, billing, diagnostics and settings presentation.
- [x] Add Radix focus handling and theme menus/pickers/terminal windows/login/startup.
- [x] Align Monaco/xterm; lazy-load workspaces.
- [x] Align retained Avalonia resources and showcase tokens without removing capabilities (not full native runtime acceptance).
- [x] Run available tests/builds and rendered interactions; record verified limits in `docs/interface-coverage.md`.

## Remaining acceptance work

These items remain open; the checked implementation tasks do not mean cross-platform completion.

- [ ] Build/install Windows NSIS and Linux AppImage on their target systems; run the real interface smoke on Linux.
- [ ] Compile and exercise Avalonia with a .NET SDK; verify every retained native-only screen before any migration/removal decision.
- [x] Resolve the existing Windows Human Terminal ConPTY backend gap (ConPTY + Job Object in `backend/flux/core/terminal/conpty.py` / `windows_pty.py`; Windows tests and a real-window check in `interface-smoke.mjs`). Privilege/PTY semantics were implemented, not simulated or hidden.
- [ ] Restore missing original showcase `src/data/mock.ts` / `src/data/review.ts`, then build/render its independent routes.
- [ ] Complete cloud/model-backed and full review/Git/rollback business regression in a suitable isolated acceptance environment.

## Current evidence

Frontend: 112 tests in 15 files; production build passed. Desktop test command: 12 passed (10 host tests + 2 native palette static checks). File-operation backend tests: 28 passed; 11 Human PTY tests skipped on Windows. AXAML: 18 files XML-parsed, not compiled. Real Electron/FastAPI and no-preload Edge checks covered 9 routes and 18 secondary sections, selected task, Monaco, file rename/delete, Agent Terminal output, modal focus, narrow key forms and responsive navigation. Artifacts are under `apps/desktop/artifacts/interface/`.

No commits, pushes or releases were made. Existing user edits remain in place on `feat/electron-desktop`.

## Checks

`npm --prefix apps/web-dashboard test`; `npm --prefix apps/web-dashboard run build`; `npm --prefix apps/desktop test`; `npm --prefix apps/showcase-web run build`. Render every main route/secondary tab; check task selection, preferences, modal focus return, pending/error states and narrow layouts. Mock visual tests never count as real backend verification.
