import type { ReactNode } from "react";

import type { ResearchStepIcon as ResearchStepIconName } from "./types";

const STEP_PATHS: Record<ResearchStepIconName, ReactNode> = {
  search: (
    <>
      <circle cx="7" cy="7" r="4.6" />
      <path d="m10.4 10.4 3.2 3.2" />
    </>
  ),
  reviews: (
    <>
      <rect x="2.5" y="2" width="11" height="12" rx="2" />
      <path d="M5 5.5h6M5 8h6M5 10.5h3.5" />
    </>
  ),
  table: (
    <>
      <rect x="2" y="2.5" width="12" height="11" rx="1.6" />
      <path d="M2 6.2h12M6.2 6.2v7.3" />
    </>
  ),
  clock: (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="M8 4.6V8l2.4 1.6" />
    </>
  ),
  tag: (
    <>
      <path d="M2.6 8.4V3.2h5.2l5.6 5.6-5.2 5.2z" />
      <circle cx="5.4" cy="5.9" r="1" />
    </>
  ),
  shield: (
    <>
      <path d="M8 1.8 13 3.6v4.2c0 3-2.1 5.2-5 6.4-2.9-1.2-5-3.4-5-6.4V3.6z" />
      <path d="m5.8 8 1.6 1.6 3-3.2" />
    </>
  ),
};

export function ResearchStepIcon({ name }: { name: ResearchStepIconName }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {STEP_PATHS[name]}
    </svg>
  );
}

export function ResearchHeaderIcon() {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M3.5 5h6M3.5 8.5h4" />
      <circle cx="12.2" cy="11.2" r="3.4" />
      <path d="m14.7 13.7 2.3 2.3" />
    </svg>
  );
}

export function CheckBadge() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="8" cy="8" r="8" fill="currentColor" />
      <path
        d="m4.6 8.2 2.3 2.3 4.5-4.8"
        fill="none"
        stroke="var(--tn-on-accent)"
        strokeWidth={1.8}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function PillCheck() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={2.2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="m3.5 8.5 3 3 6-6.5" />
    </svg>
  );
}

export function ChevronIcon() {
  return (
    <svg
      viewBox="0 0 14 14"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="m5.5 3.5 4 3.5-4 3.5" />
    </svg>
  );
}

export function SplitIcon() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M4 2v12M4 6.5h2.5a2 2 0 0 1 2 2V11M4 6.5h2.5a2 2 0 0 0 2-2V3" />
      <path d="M7.2 9.6 8.5 11l1.3-1.4" />
    </svg>
  );
}
