import { CommandPalette } from "./commands";
import { useView } from "./router";
import { ToastHost } from "./toast";
import { readWindowMode } from "./windowMode";
import { DesktopWorkspaceProvider } from "./DesktopWorkspace";
import { platform } from "./platform";
import { TerminalWindow } from "../components/terminal/TerminalWindow";
import { ExplorerContextMenu } from "../components/explorer/ExplorerContextMenu";
import { Shell } from "../shell/Shell";

/** Keep workspace/editor code out of the first-frame and login bundle. */
export default function Workbench() {
  const [view, navigate] = useView();
  if (readWindowMode() === "terminal") {
    return <><TerminalWindow standalone /><ToastHost /></>;
  }
  const content = <>
    <Shell view={view} navigate={navigate} />
    {view === "ide" ? <ExplorerContextMenu /> : null}
    <CommandPalette view={view} navigate={navigate} />
    <TerminalWindow />
    <ToastHost />
  </>;
  return platform.isDesktop ? <DesktopWorkspaceProvider>{content}</DesktopWorkspaceProvider> : content;
}
