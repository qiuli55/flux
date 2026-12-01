"""开发机兼容入口：真正的注入实现已迁到 ``flux.desktop_input``。

正式安装包不再调用这个脚本，而是用打包好的 ``flux-backend --desktop-input``
（与本地后端同一套 PyInstaller 运行时）。这里保留薄包装，方便旧脚本 / 手工调试。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_BACKEND = _REPO_ROOT / "backend"
if _BACKEND.is_dir() and str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from flux.desktop_input import main

if __name__ == "__main__":
    main()
