"""Desktop backend entry: migrate the selected database, then serve on loopback.

``--desktop-input`` 是一个独立模式：只跑一次桌面输入注入（读 stdin JSON、写 stdout
JSON），不迁移数据库、也不启动 uvicorn。正式安装包用它替代对系统 Python 的依赖。
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    # 端口只在启动服务时必填；--desktop-input 模式不需要。
    parser.add_argument("--port", type=int)
    parser.add_argument(
        "--desktop-input",
        action="store_true",
        help="只执行一次桌面输入注入（stdin JSON → stdout JSON），不启动服务",
    )
    parser.add_argument(
        "--check-desktop-runtime",
        action="store_true",
        help="在临时目录验证随包 DSH SDK 和终端运行时",
    )
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def run_desktop_input() -> None:
    from flux.desktop_input import main as desktop_input_main

    desktop_input_main()


def check_desktop_runtime() -> None:
    import sys
    import time
    from tempfile import TemporaryDirectory

    from deepseek_harness import DeepSeekHarness
    from deepseek_harness_runtime import bundled_runtime_path

    from flux.core.agent_runtime.platforms import secure_file

    with TemporaryDirectory(prefix="flux-runtime-check-") as scratch:
        patch = Path(scratch) / "packaging-check.yml"
        patch.write_text("[]\n", encoding="utf-8")
        if not secure_file(patch):
            raise PermissionError("Cannot protect the DSH packaging-check overlay")
        with DeepSeekHarness(
            dsh_bin=str(bundled_runtime_path()),
            cwd=scratch,
            dsh_home=str(Path(scratch) / "dsh"),
            patches=(str(patch),),
            api_key="flux-local-packaging-check",
            base_url="http://127.0.0.1:9",
        ):
            print("Bundled DSH SDK handshake OK")
        if sys.platform == "win32":
            from flux.core.terminal.windows_pty import WindowsPty

            pty = WindowsPty(scratch, 80, 24)
            try:
                pty.resize(100, 30)
                pty.write("echo flux-conpty-rea^dy\r")
                deadline = time.monotonic() + 12
                output = bytearray()
                while time.monotonic() < deadline:
                    chunk = pty.read()
                    if chunk is None:
                        break
                    output.extend(chunk)
                    if b"flux-conpty-ready" in output:
                        break
                    time.sleep(0.05)
                if b"flux-conpty-ready" not in output:
                    raise RuntimeError("Bundled ConPTY did not return the expected shell output")
                print("Bundled ConPTY input, output and resize OK")
            finally:
                pty.close()


def serve(port: int) -> None:
    # Environment is supplied by the desktop host before importing Flux settings.
    from alembic import command
    from alembic.config import Config

    migrations = Path(__file__).resolve().parent / "migrations"
    config = Config()
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")

    import sys
    import threading

    import uvicorn

    from flux.main import app

    loop = "flux.core.windows_asyncio:desktop_event_loop" if sys.platform == "win32" else "auto"
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level=os.environ.get("FLUX_LOG_LEVEL", "info").lower(),
            proxy_headers=False,
            loop=loop,
        )
    )

    def watch_parent() -> None:
        # EOF also means the desktop process disappeared; do not leave an orphan server.
        if sys.stdin is not None:
            sys.stdin.readline()
            server.should_exit = True

    threading.Thread(target=watch_parent, daemon=True).start()
    server.run()


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.desktop_input:
        run_desktop_input()
        return
    if args.check_desktop_runtime:
        check_desktop_runtime()
        return
    if args.port is None:
        parser.error("--port is required unless --desktop-input is used")
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    serve(args.port)


if __name__ == "__main__":
    main()
