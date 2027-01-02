import { useRef, useState } from "react";
import { getAuth, sameAccount } from "../../api/auth";
import { api } from "../../api/client";
import { toast } from "../../app/toast";

export interface AttachmentItem { id: string; name: string; size: number; path?: string; mime?: string }

/** Menu only. Let each composer own its single input, upload state and attachment list. */
export function ComposerMenu({ busy, disabled, onPick, onOpenTools }: {
  busy: boolean;
  disabled?: boolean;
  onPick: () => void;
  onOpenTools: () => void;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  const select = (action: () => void) => {
    if (menu.current) menu.current.open = false;
    action();
  };
  return (
    <details ref={menu} className="s-compose-menu">
      <summary aria-label="添加附件或工具">+</summary>
      <div className="s-compose-menu-popover">
        <button type="button" disabled={busy || disabled} onClick={() => select(onPick)}>
          {busy ? "正在上传…" : "添加附件"}
        </button>
        <button type="button" onClick={() => select(onOpenTools)}>工具与上下文</button>
      </div>
    </details>
  );
}

export function ComposerAttachmentMenu({ attachments, onChange, onOpenTools, modelSelect }: {
  attachments: AttachmentItem[];
  onChange: (items: AttachmentItem[]) => void;
  onOpenTools: () => void;
  modelSelect?: React.ReactNode;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="s-compose-attachments">
      <ComposerMenu busy={busy} onPick={() => inputRef.current?.click()} onOpenTools={onOpenTools} />
      <input ref={inputRef} type="file" multiple hidden onChange={async (event) => {
        const files = [...(event.target.files ?? [])];
        event.target.value = "";
        if (!files.length) return;
        const owner = getAuth();
        setBusy(true);
        try {
          const uploaded: AttachmentItem[] = [];
          for (const file of files.slice(0, Math.max(0, 5 - attachments.length))) {
            if (!sameAccount(owner, getAuth())) return;
            const result = await api.uploadAttachment(file);
            uploaded.push({ id: result.id, name: result.name, size: result.size, path: result.path, mime: result.mime ?? file.type });
          }
          if (sameAccount(owner, getAuth())) onChange([...attachments, ...uploaded]);
        } catch (error) {
          toast(error instanceof Error ? error.message : "附件上传失败", "error");
        } finally { setBusy(false); }
      }} />
      {attachments.length > 0 ? <div className="s-compose-attachment-list">
        {attachments.map((file) => <span key={file.id}>{file.name}<button type="button" aria-label={`移除附件 ${file.name}`} onClick={() => onChange(attachments.filter((item) => item.id !== file.id))}>×</button></span>)}
      </div> : null}
      {modelSelect}
    </div>
  );
}
