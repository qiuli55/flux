/** One vector master serves the web, desktop chrome and generated OS icons. */
export function BrandMark({ className = "" }: { className?: string }) {
  return <img className={className} src={`${import.meta.env.BASE_URL}brand/flux-mark.svg`} alt="" aria-hidden="true" width="36" height="36" draggable={false} />;
}
