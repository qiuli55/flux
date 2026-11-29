"""官方 CLI 子进程的最小必要环境。

Flux 进程自身可能带着宿主机 / 部署环境的大量密钥（云厂商、其它供应商 API key 等）。
Cursor / Antigravity 这类「由 Flux 拉起的官方 CLI」只需要能运行的基础变量，没必要
看到 Flux 的整份环境。这里给出一个保守白名单：

- 进程运行必需：`PATH`、`HOME` / `USERPROFILE`、临时目录、`LANG` / `LC_*`、`TZ`、`TERM`；
- Windows 额外保留 `SYSTEMROOT` / `WINDIR` / `COMSPEC` / `PATHEXT` 等系统定位变量；
- 其余（`AWS_SECRET_ACCESS_KEY`、无关的 `*_API_KEY` / `*_SECRET` / `*_TOKEN`）一律不带。

调用方随后显式追加自己需要写入的变量（如 `NO_OPEN_BROWSER`、`PWD`、Flux runtime env）。
本模块只提供白名单，不改变其它 runtime 既有的 `os.environ` 语义。
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from flux.core.agent_runtime.platforms import IS_WINDOWS

#: POSIX / 两平台通用的基础变量（Windows 上键名不区分大小写，按大写比较）
_BASE_ENV_KEYS: frozenset[str] = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "TZ",
        "TERM",
        "TMPDIR",
        "TMP",
        "TEMP",
        "PWD",
        # 官方 CLI 存取自己的配置 / 凭据（含桌面 keyring）时需要的非机密定位变量
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
    }
)

#: Windows 上进程与系统库定位所必需的变量
_WINDOWS_ENV_KEYS: frozenset[str] = frozenset(
    {
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "USERPROFILE",
        "USERNAME",
        "APPDATA",
        "LOCALAPPDATA",
        "HOMEDRIVE",
        "HOMEPATH",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMDATA",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "OS",
    }
)


def minimal_subprocess_env(
    source: Mapping[str, str] | None = None,
    *,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """返回白名单过滤后的环境副本；`extra` 在过滤后显式覆盖 / 追加。

    注意：白名单里没有 `FLUX_*`。Flux 自己写入子进程的变量应由调用方通过 `extra`
    或后续 `env.update(...)` 显式加入，避免把宿主机上无关的 Flux 密钥带进去。
    """
    src = os.environ if source is None else source
    allowed = _BASE_ENV_KEYS | (_WINDOWS_ENV_KEYS if IS_WINDOWS else frozenset())
    env: dict[str, str] = {}
    for key, value in src.items():
        upper = key.upper()
        if upper in allowed or upper.startswith("LC_"):
            env[key] = value
    if extra:
        env.update(extra)
    return env


__all__ = ["minimal_subprocess_env"]
