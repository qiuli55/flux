import { useEffect, useState } from "react";

const LATIN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";

function scrambleChar(ch: string): string {
  if (/\s/.test(ch)) return ch;
  if (/[0-9]/.test(ch)) return String(Math.floor(Math.random() * 10));
  if (/[a-z]/.test(ch)) return LATIN[26 + Math.floor(Math.random() * 26)]!;
  if (/[A-Z]/.test(ch)) return LATIN[Math.floor(Math.random() * 26)]!;
  return LATIN[Math.floor(Math.random() * 52)]!;
}

function scramble(text: string): string {
  return Array.from(text, scrambleChar).join("");
}

/** 跟随系统「减少动效」偏好；组件内解码与其保持一致。 */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () =>
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(query.matches);
    query.addEventListener?.("change", onChange);
    return () => query.removeEventListener?.("change", onChange);
  }, []);

  return reduced;
}

/**
 * 文字逐字解码：新文字先显示乱码，再按进度收敛到目标文本。
 * 减少动效时直接显示最终文字；解码过程中给读屏保留完整文本。
 */
export function DecodedText({
  text,
  durationMs = 520,
}: {
  text: string;
  durationMs?: number;
}) {
  const reduced = usePrefersReducedMotion();
  const [output, setOutput] = useState(() => (reduced ? text : scramble(text)));

  useEffect(() => {
    if (reduced || typeof requestAnimationFrame !== "function") {
      setOutput(text);
      return;
    }
    let cancelled = false;
    let frame = 0;
    const started = performance.now();

    const step = (now: number) => {
      if (cancelled) return;
      const progress = Math.min(1, (now - started) / Math.max(1, durationMs));
      if (progress >= 1) {
        setOutput(text);
        return;
      }
      const fixed = Math.floor(progress * text.length);
      setOutput(
        text.slice(0, fixed) + scramble(text.slice(fixed)),
      );
      frame = requestAnimationFrame(step);
    };

    setOutput(scramble(text));
    frame = requestAnimationFrame(step);
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
    };
  }, [text, durationMs, reduced]);

  if (reduced || output === text) return <>{text}</>;

  return (
    <>
      <span aria-hidden="true">{output}</span>
      <span className="rr-sr-only">{text}</span>
    </>
  );
}
