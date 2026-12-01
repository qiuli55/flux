"""本机桌面宿主：在线登记、命令往返与桌面分享范围。"""

from flux.core.desktop_host.service import (
    BROWSER_COMMAND_KINDS,
    DESKTOP_COMMAND_KINDS,
    DESKTOP_OFFLINE_MESSAGE,
    DESKTOP_SHARE_REQUIRED_MESSAGE,
    INPUT_ACTIONS,
    SHARE_KINDS,
    DesktopCommand,
    DesktopHostService,
    ShareRegion,
    clamp_point,
    parse_share_region,
)

__all__ = [
    "BROWSER_COMMAND_KINDS",
    "DESKTOP_COMMAND_KINDS",
    "DESKTOP_OFFLINE_MESSAGE",
    "DESKTOP_SHARE_REQUIRED_MESSAGE",
    "INPUT_ACTIONS",
    "SHARE_KINDS",
    "DesktopCommand",
    "DesktopHostService",
    "ShareRegion",
    "clamp_point",
    "parse_share_region",
]
