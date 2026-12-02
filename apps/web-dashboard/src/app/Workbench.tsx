import { CommandPalette } from "./commands";
import { useView } from "./router";
import { ToastHost } from "./toast";
import { readWindowMode } from "./windowMode";
import { HumanTerminalPanel } from "../components/terminal/HumanTerminalPanel";
import { TerminalWindow } from "../components/terminal/TerminalWindow";
import { ExplorerContextMenu } from "../components/explorer/ExplorerContextMenu";
import { PhoneQueueIndicator } from "../desktop/PhoneQueueIndicator";
import { Shell } from "../shell/Shell";

/** Keep workspace/editor code out of the first-frame and login bundle. */
export default function Workbench() {
  const [view, navigate] = useView();
  if (readWindowMode() === "terminal") {
    return <><TerminalWindow standalone /><ToastHost /></>;
  }
  return <>
    <Shell view={view} navigate={navigate} />
    {view === "ide" ? <ExplorerContextMenu /> : null}
    <CommandPalette view={view} navigate={navigate} />
    <TerminalWindow />
    {view === "ide" ? <HumanTerminalPanel /> : null}
    <PhoneQueueIndicator />
    <ToastHost />
  </>;
}
