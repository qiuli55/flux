export function agentDisplayName(name: string): string {
  const trimmed = name.trim();
  if (trimmed.toLowerCase() === "flux-builtin") return "flux";
  return trimmed.replace(/-agent$/i, "");
}
