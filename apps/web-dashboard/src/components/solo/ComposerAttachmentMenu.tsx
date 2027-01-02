import { useRef, useState } from "react";
import { api } from "../../api/client";
import { toast } from "../../app/toast";

export interface AttachmentItem { id: string; name: string; size: number; path?: string; mime?: string }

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
      <details className="s-compose-menu">
        <summary aria-label="添加附件或工具">+</summary>
        <div className="s-compose-menu-popover">
          <button type="button" disabled={busy} onClick={() => inputRef.current?.click()}>{busy ? "正在上传…" : "添加附件"}</button>
          <button type="button" onClick={onOpenTools}>工具与上下文</button>
        </div>
      </details>
      <input ref={inputRef} type="file" multiple hidden onChange={async (event) => {
        const files = [...(event.target.files ?? [])];
        event.target.value = "";
        if (!files.length) return;
        setBusy(true);
        try {
          const uploaded: AttachmentItem[] = [];
          for (const file of files.slice(0, Math.max(0, 5 - attachments.length))) {
            const result = await api.uploadAttachment(file);
            uploaded.push({ id: result.id, name: result.name, size: result.size, path: result.path, mime: result.mime ?? file.type });
          }
          onChange([...attachments, ...uploaded]);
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
