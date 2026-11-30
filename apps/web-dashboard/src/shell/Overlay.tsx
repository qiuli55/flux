import { useRef, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Icon } from "./Icon";

interface OverlayProps {
  open: boolean;
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  large?: boolean;
}

function Surface({
  open,
  title,
  onClose,
  children,
  footer,
  large,
  drawer,
}: OverlayProps & { drawer?: boolean }) {
  const opener = useRef<HTMLElement | null>(null);
  const previousOpen = useRef(false);
  // Capture before portal children mount: their autoFocus may run before Radix's focus event.
  if (open && !previousOpen.current) {
    opener.current = document.activeElement as HTMLElement | null;
  }
  previousOpen.current = open;
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fx-overlay" />
        <Dialog.Content
          className={
            drawer
              ? "fx-drawer"
              : `fx-modal fx-modal-position${large ? " fx-lg" : ""}`
          }
          aria-describedby={undefined}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            const destination = opener.current?.isConnected
              ? opener.current
              : document.getElementById("workspace-content");
            destination?.focus();
          }}
        >
          <div className="fx-modal-head">
            <Dialog.Title className="fx-section-title">{title}</Dialog.Title>
            <Dialog.Close className="fx-iconbtn" aria-label="关闭">
              <Icon name="close" />
            </Dialog.Close>
          </div>
          <div className="fx-modal-body">{children}</div>
          {footer ? <div className="fx-modal-foot">{footer}</div> : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function Modal(props: OverlayProps) {
  return <Surface {...props} />;
}
export function Drawer(props: Omit<OverlayProps, "large">) {
  return <Surface {...props} drawer />;
}
