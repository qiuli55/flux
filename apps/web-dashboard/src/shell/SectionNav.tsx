/** Addressable secondary navigation for existing page sections. */
export function SectionNav<T extends string>({
  value,
  onChange,
  items,
}: {
  value: T;
  onChange: (next: T) => void;
  items: readonly { value: T; label: string }[];
}) {
  return (
    <nav className="flx-sections" aria-label="页面分区">
      {items.map((item) => (
        <button
          key={item.value}
          type="button"
          aria-current={item.value === value ? "page" : undefined}
          onClick={() => onChange(item.value)}
        >
          {item.label}
        </button>
      ))}
    </nav>
  );
}
