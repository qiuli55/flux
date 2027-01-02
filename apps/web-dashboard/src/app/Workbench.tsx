import { CommandPalette } from "./commands";
import { useView } from "./router";
import { ToastHost } from "./toast";
import { readWindowMode } from "./windowMode";
import { DesktopWorkspaceProvider } from "./DesktopWorkspace";
import { platform } from "./platform";
import { TerminalWindow } from "../components/terminal/TerminalWindow";
import { ExplorerContextMenu } from "../components/explorer/ExplorerContextMenu";
import { Shell } from "../shell/Shell";
import "../styles/bot-links.css";
import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import { BotWorkOpenPage } from "../pages/BotWorkOpenPage";

/** Keep workspace/editor code out of the first-frame and login bundle. */
export default function Workbench() {
  const [view, navigate] = useView();
  const [searchParams, setSearchParams] = useSearchParams();
  const openRef = searchParams.get("bot_open");
  const closeOpen = useCallback(() => {
    setSearchParams((current) => {
      const next = new URLSearchParams(current);
      next.delete("bot_open");
      return next;
    });
  }, [setSearchParams]);
  // Resolving a locator does not select the task or alter its draft.
  const resolved = useCallback((_taskId: string) => undefined, []);
  if (readWindowMode() === "terminal") {
    return <><TerminalWindow standalone /><ToastHost /></>;
  }
  const content = <>
    {openRef ? <BotWorkOpenPage openRef={openRef} onBack={closeOpen} onResolved={resolved} /> : <Shell view={view} navigate={navigate} />}
    {view === "ide" ? <ExplorerContextMenu /> : null}
    <CommandPalette view={view} navigate={navigate} />
    <TerminalWindow />
    <ToastHost />
  </>;
  return platform.isDesktop ? <DesktopWorkspaceProvider>{content}</DesktopWorkspaceProvider> : content;
}
