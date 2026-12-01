import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { Icon } from "./Icon";

export interface Option<T extends string> {
  value: T;
  label: string;
  meta?: string;
  icon?: ReactNode;
}
interface Props<T extends string> {
  value: T;
  options: Option<T>[];
  onChange: (value: T) => void;
  placeholder?: string;
  label?: string;
  up?: boolean;
  width?: number | string;
}

/** Keep focus on the combobox so arrows and Enter never submit another form. */
export function Select<T extends string>({
  value,
  options,
  onChange,
  placeholder = "请选择",
  label,
  up,
  width,
}: Props<T>) {
  const [open, setOpen] = useState(false);
  const [hover, setHover] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const current = options.find((option) => option.value === value);
  const show = () => {
    setHover(
      Math.max(
        0,
        options.findIndex((option) => option.value === value),
      ),
    );
    setOpen(true);
  };
  const select = (option: Option<T>) => {
    onChange(option.value);
    setOpen(false);
    trigger.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  useEffect(() => {
    if (open)
      document
        .getElementById(`${menuId}-${hover}`)
        ?.scrollIntoView?.({ block: "nearest" });
  }, [open, hover, menuId]);

  const keyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape" || event.key === "Tab") {
      setOpen(false);
      return;
    }
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      if (!open) {
        show();
        return;
      }
      setHover((index) =>
        event.key === "Home"
          ? 0
          : event.key === "End"
            ? options.length - 1
            : Math.max(
                0,
                Math.min(
                  options.length - 1,
                  index + (event.key === "ArrowDown" ? 1 : -1),
                ),
              ),
      );
    }
    if (open && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      if (options[hover]) select(options[hover]);
    }
  };

  return (
    <div
      ref={box}
      className={`fx-select${open ? " fx-open" : ""}`}
      style={{ width }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node))
          setOpen(false);
      }}
    >
      <button
        ref={trigger}
        type="button"
        role="combobox"
        aria-label={label ?? placeholder}
        aria-expanded={open}
        aria-controls={menuId}
        aria-haspopup="listbox"
        aria-activedescendant={
          open && options[hover] ? `${menuId}-${hover}` : undefined
        }
        className="fx-select-trigger"
        onKeyDown={keyDown}
        onClick={() => (open ? setOpen(false) : show())}
      >
        {current?.icon}
        <span className="fx-ellipsis">{current?.label ?? placeholder}</span>
        <Icon name="chevdown" className="fx-icon-sm fx-chev" />
      </button>
      {open ? (
        <div
          id={menuId}
          role="listbox"
          aria-label={label ?? placeholder}
          className={`fx-select-menu${up ? " fx-up" : ""}`}
        >
          {options.map((option, index) => (
            <button
              key={option.value}
              id={`${menuId}-${index}`}
              type="button"
              role="option"
              tabIndex={-1}
              aria-selected={option.value === value}
              className={`fx-select-opt${option.value === value ? " fx-active" : ""}${hover === index ? " fx-highlight" : ""}`}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setHover(index)}
              onClick={() => select(option)}
            >
              {option.icon}
              <span className="fx-ellipsis">{option.label}</span>
              {option.meta ? (
                <span className="fx-meta">{option.meta}</span>
              ) : null}
              {option.value === value ? (
                <Icon name="check" className="fx-icon-sm" />
              ) : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
