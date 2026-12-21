export type ComposerAction = "send" | "stop" | "stopping" | "uploading" | "creating" | "disabled";

export function composerAction({
  hasContent,
  sendEnabled,
  canStop,
  stopBusy,
  uploading,
  creating,
}: {
  hasContent: boolean;
  sendEnabled: boolean;
  canStop: boolean;
  stopBusy: boolean;
  uploading: boolean;
  creating: boolean;
}): ComposerAction {
  if (stopBusy) return "stopping";
  if (uploading) return "uploading";
  if (creating) return "creating";
  if (canStop && !hasContent) return "stop";
  return sendEnabled ? "send" : "disabled";
}
