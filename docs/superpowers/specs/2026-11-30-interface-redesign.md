# Flux unified interface redesign

Approved: React/TypeScript/Vite, Electron on Windows/Linux, existing Python backend. Warm paper, graphite and brick red. No gradient, green/black or gold/black branding.

Rebuild navigation, composition and components across every page, secondary tab, dialog, drawer, menu, loading/error/empty state, editor, terminal, authentication and startup. Preserve business functionality, API behavior, permissions and data. Add no business capabilities. Existing sections may become secondary pages.

Interaction priorities: actual selected task opens; forms preserve input and explain errors; async actions cannot double-submit; loading does not masquerade as empty data; focus is contained/restored in modals; navigation supports keyboard/back/forward/deep links; responsive panels remain reachable; reduced motion is respected. No fabricated user identities or statistics.

Preserve uncommitted Electron work. Work in place, do not commit/publish automatically. Shared React screens are primary. Keep Avalonia and its native-only browser/design/account/IDE capabilities until verified parity; restyle its resources. Showcase shares tokens.

Use semantic tokens, React Router, TanStack Query, Radix dialogs, lazy workspace loading and a centralized platform adapter. Baseline 95 frontend tests pass. Verify builds/tests, route/tab coverage, task selection, keyboard focus, responsive rendering and actual desktop runtime where available. Clearly distinguish mock checks and real backend checks.
