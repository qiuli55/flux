# Flux Electron 桌面端

Windows、macOS、Linux 使用同一个 React 工作台。桌面壳管理窗口、原生目录选择和本地 Python 服务，工程业务继续位于 `backend/flux`。旧 Avalonia 客户端已逐步淘汰，仅作历史保留；新功能与界面演进全部以本 Electron 版本为准。

## 开发

需要 Node.js 22+、Python 3.12，以及已有后端运行依赖。所有命令从仓库根执行。

```powershell
# Windows：缓存、下载、临时文件、开发数据都放在仓库 .cache，仓库在 E 盘即全部在 E 盘。
.\scripts\desktop-dev.ps1 -Task install
.\scripts\desktop-dev.ps1 -Task start -PythonPath 'E:\path\to\venv\Scripts\python.exe' -GitPath 'E:\Dev\git\cmd\git.exe'
```

Python 未显式指定时使用仓库 `.venv`。Git 需安装并加入 PATH，便携版可用 `-GitPath` 或 `FLUX_GIT_PATH` 指定。可自行准备 Python 环境：

```powershell
$env:PIP_CACHE_DIR = "$PWD\.cache\pip"
$env:TEMP = "$PWD\.cache\tmp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force $env:TEMP
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
```

Linux/macOS：

```bash
export npm_config_cache="$PWD/.cache/npm"
export ELECTRON_CACHE="$PWD/.cache/electron"
export ELECTRON_BUILDER_CACHE="$PWD/.cache/electron-builder"
export FLUX_DATA_DIR="$PWD/.cache/desktop-data"
export FLUX_PYTHON_PATH="$PWD/.venv/bin/python"
npm --prefix apps/desktop ci
npm --prefix apps/web-dashboard ci
npm --prefix apps/web-dashboard run build
npm --prefix apps/desktop start
```

正式模式沿用账号云登录。在完全离线的本地开发/自动测试中可显式设置 `FLUX_CLOUD_LOGIN_REQUIRED=0`；默认不会替用户关闭登录。

## Flux IDE 工作台

IDE 模式顶栏右侧「外部工具」菜单里的「同窗 IDE」会在当前窗口打开完整的 Code - OSS 工作台（进入后顶栏显示「Flux 审核界面」一键返回）。左侧提供活动栏和文件树，底部可打开集成终端。带着任务进入时，右侧会打开该任务的 Flux 对话。从 Solo 的「在 IDE 审核」进入某条提案后再打开同窗 IDE，会直接带入这条提案的 Diff。切回 Solo 后可继续当前任务，输入草稿和同一目录的编辑器标签页会保留。

Solo 和 IDE 按提案显示审核、落盘和验证状态。测试失败且工作区已恢复时，可在原 Solo 任务点「带着验证结果继续修复」。Flux 会把提案编号、测试输出、回滚结果和已确认条件带到下一轮。若要换执行者，先从该任务的「执行 Agent」菜单切换，再发起修复。IDE 的审核窗口可以退回范围外的提案，并填写原因。

打包工作流将 [Code - OSS 托管脚本](../../scripts/build_flux_ide_web.sh) 准备好的运行时和 Flux 扩展一起装入 Electron。开发时可运行 `bash scripts/build_flux_ide_web.sh linux-x64`（按系统替换目标），或用 `FLUX_EMBEDDED_IDE_PATH` 指向已准备的运行时。首次打开目录时按 Code - OSS 的提示决定是否信任该目录。工作台使用独立配置和仅监听回环地址的本地扩展宿主。

## 原生 Flux IDE

IDE 模式顶栏右侧「外部工具」菜单里的「打开 Flux IDE」可把当前工作目录、项目和任务交给基于 VSCodium 的原生工作台。要在原生编辑器查看指定提案，从 Solo 进入这条提案的 Diff，再点「在 Flux IDE 查看 Diff」。原生窗口会打开只读的改前、改后虚拟文档，并在旁边显示该任务的 Flux 对话。

使用 [Flux IDE 打包脚本](../../scripts/build_flux_ide.sh) 生成预装 Flux 扩展的独立工作台。打 Windows 包前先运行 `npm --prefix apps/desktop ci`，以便将 Flux 图标写入可执行文件。将解压后的 `flux-ide` 放到 `FLUX_DATA_DIR/ide/flux-ide`，或者将 `FLUX_IDE_PATH` 指向已装有 Flux 扩展的 `VSCodium.exe` 或 `codium`。开发版也能发现脚本生成的 `build/flux-ide-<平台>-<架构>/flux-ide`。Flux 启动的独立窗口使用自己的用户配置目录，并通过回环地址连接本次运行的本地后端。

Windows 开发启动脚本会检查源码、配置和锁文件：缺少构建产物或源码更新时才构建；未改代码时直接启动 Electron，不再每次重新打包前端。手动执行 `npm --prefix apps/web-dashboard run build` / `npm --prefix apps/desktop run build` 仍可强制重建。旧的本机快捷方式如果显式写了 `FLUX_CLOUD_LOGIN_REQUIRED=0`，会继续跳过登录，需要改为 `1` 才能查看正式登录页。

## 启动与账号登录

桌面加载 React 与本地服务并行进行。静态 HTML 首帧、React 等待页、独立启动页使用同一套小体积品牌动画；正常启动不显示迁移、连接或日志文字，不设置最低等待时长。后端真正 ready 后才挂载登录和工作区的 API 消费者。启动失败时保留重试与折叠诊断，运行中掉线不会卸载工作区或丢掉输入。减少动态效果设置会停用动画。

SQLite 迁移沿用完整 Alembic 链，使用 WAL 和明确的 DDL 事务，不跳迁移、不关闭同步落盘；中途失败回滚，修复后可以重试。测试覆盖新库全表结构、重复启动、旧版本业务数据保留和故障注入后的回滚。

Web 和桌面共用正常的邮箱/用户名密码表单，直接适配现有账号云的 `POST /api/auth/login/token`，经本地 `/api/v1/cloud/login` 转发，不新增用户库或认证权威。上游密码请求必须 HTTPS；密码不落盘、不记日志、不回显在校验错误中。只保存既有会话令牌，保持原密码兼容性和云端限流/停用规则。系统浏览器授权、注册、找回密码和原回跳机制仍保留；单次回跳 code 成功或失败后都会从地址移除，原页面及二级分区保持不变。

Windows 开发运行实测：全新数据目录进入工作台由约 33.9 秒降到约 4.4–5.0 秒；重复启动约 2.6 秒。首次指新建用户数据目录，并非重启系统后的严格冷缓存基准；不含开发构建时间，也未使用真实云账号。当前重复启动没有宣称相较原先约 2.4–2.6 秒有明显提速。安装包和 Linux/macOS 仍需单独验收。

## 数据与窗口

- 不指定 `FLUX_DATA_DIR` 时沿用 `~/.flux`（与旧客户端相同的数据库位置）。
- Electron 配置、浏览器会话、缓存和崩溃转储位于 `<FLUX_DATA_DIR>/desktop`。
- `desktop-dev.ps1` 使用仓库 `.cache/desktop-data`，不会触碰已有用户数据。
- Python 迁移失败时显示真实日志，可重试；服务运行中退出会出现恢复提示。
- Windows/Linux 关闭最后一个窗口后退出；macOS 按系统习惯保留应用，Cmd+Q 完整退出。
- 菜单“文件 → 打开工作目录”或 Ctrl/Cmd+O 调用系统目录对话框。
- 回环页面只接受当前 Electron 会话；页面没有 Node.js 权限。系统浏览器中的登录 callback 只接受一次性 state。

## 窗口与品牌资源

Windows/Linux 使用 40px 一体化顶栏，系统原生窗口按钮保留。原有四组菜单通过原生弹出菜单展示，快捷键不依赖 React 页面；支持 F10、Alt+F/E/V/H 和左右方向键。启动页、登录页、主工作台及独立 Agent Terminal 共用 `resources/chrome.js` / `chrome.css`。macOS 保留系统窗口与全局菜单；Web 不加载桌面顶栏。浏览器缩放通过 Window Controls Overlay 的尺寸变量与菜单坐标转换适配。

标识母版只有一份：`apps/web-dashboard/public/brand/flux-mark.svg`。工作台及浏览器直接使用 SVG，操作系统图标由它生成并随源码保留，因此日常启动和打包不需要额外的图标依赖。更改母版后执行：

```bash
npm --prefix apps/desktop run build:brand
```

该命令使用现有 `playwright-core` 和本机 Chrome/Chromium/Edge（可设置 `FLUX_BRAND_BROWSER`），不下载浏览器；生成 PNG、多尺寸 ICO、ICNS，以及保留的 Avalonia 图标。Windows 打包启用了可执行文件图标资源编辑；这不代表已配置代码签名证书或完成安装验收。

独立顶栏检查：构建后，沿用下方真实后端测试的环境变量，运行 `node apps/desktop/test/chrome-smoke.mjs`。它验证原生菜单弹出、Ctrl+O、主题、125% 缩放、最大化/恢复、启动页、独立终端布局，以及无桌面桥接的浏览器页面。页面截图位于 `apps/desktop/artifacts/chrome/`；页面捕获不包含操作系统绘制的按钮。Windows 贴靠面板、多显示器/DPI 和 Linux 桌面环境仍需人工实机验收。

## 自动化测试

```bash
npm --prefix apps/desktop test
npm --prefix apps/web-dashboard test
npm --prefix apps/web-dashboard run build
```

实际窗口测试（启动真实后端，不需要另外下载浏览器）：

```powershell
$env:TEMP = 'E:\flux-cache\tmp'
$env:TMP = $env:TEMP
$env:FLUX_PYTHON_PATH = 'E:\path\to\venv\Scripts\python.exe'
npm --prefix apps/desktop run build
node apps/desktop/test/smoke.mjs
```

`smoke.mjs` 在临时数据目录中完成真实启动、健康检查、Solo/IDE 导航、原生目录桥接、页面刷新、诊断页和退出验证。目录对话框选择结果由驱动提供，后端请求是真实调用。截图在 `apps/desktop/artifacts/`。CI/headless Linux 可使用 `xvfb-run -a node apps/desktop/test/smoke.mjs`（需系统 Electron 运行依赖）。

`node apps/desktop/test/embedded-ide-smoke.mjs` 验证同一窗口内打开工作区文件、右侧任务对话、底部集成终端、Solo 草稿恢复和 Flux PTY 的命令输出。Windows 打包流程将 `FLUX_SMOKE_EXECUTABLE` 指向解包目录中的 `Flux.exe` 运行这项检查。

完整界面交互检查（先构建前端与桌面壳）：

```powershell
npm --prefix apps/web-dashboard run build
npm --prefix apps/desktop run build
$env:FLUX_PYTHON_PATH = 'E:\path\to\venv\Scripts\python.exe'
$env:FLUX_GIT_PATH = 'E:\path\to\git.exe'
# 可选：不设置时自动寻找系统 Edge/Chrome/Chromium，不会下载浏览器。
# $env:FLUX_SMOKE_BROWSER = 'C:\path\to\chrome.exe'
node apps/desktop/test/interface-smoke.mjs
node apps/desktop/test/login-smoke.mjs
node apps/desktop/test/startup-smoke.mjs --label=current --runs=3
```

`interface-smoke.mjs` 覆盖 9 个主页面、18 个二级分区、选中任务、工具抽屉状态、Monaco、文件重命名/确认删除、Agent Terminal 真实命令、弹窗焦点恢复和窄窗口。会启动一个无 preload 桥接的系统浏览器检查 Web 页面；浏览器复用本地测试会话，不代替云登录/远程 Web 部署验收。Linux headless 同样可用 `xvfb-run -a` 启动。

`login-smoke.mjs` 使用隔离数据和模拟登录/兑换响应，覆盖真实窗口中的启动失败/恢复、安静动画、减少动态效果、Web/桌面表单、窄屏、密码失败/重试、Enter、密码显示、浏览器入口、过期回跳、原路由保留和保存会话后的刷新。不会向账号云提交真实或测试密码。`startup-smoke.mjs` 在一个新数据目录连续启动三次，报告首帧与工作台可交互耗时，计时 JSON 和截图位于 `artifacts/startup/`。

此测试把数据、测试文件与截图隔离在 `apps/desktop/artifacts/interface/`，不使用默认 `~/.flux`。密钥表单只打开检查，不保存真实密钥；不调用付费模型。Human Terminal 段会打开真实终端（Windows ConPTY / POSIX pty），执行命令并核对实际输出，再停止会话。验证记录与已知平台限制见 [`docs/interface-coverage.md`](../../docs/interface-coverage.md)。旧 Avalonia 的原生专属能力仍保留，尚未全部迁入新工作台。

两个桌面脚本共用 `test/capture.mjs` 调用 Electron 原生页面捕获，避免 Windows 窗口遮挡使截图等待超时。建议实际窗口检查串行运行。`npm test` 中的两项原生配色一致性检查只读源文件，不能代替 Avalonia 的 .NET 编译和运行验收。

## 安装包

先在目标系统冻结后端，再构建桌面包。安装版使用随包的可执行后端，不依赖用户安装 Python。

```bash
python -m pip install -r backend/requirements.txt 'pyinstaller>=6,<7'
python scripts/build_desktop_backend.py
npm --prefix apps/desktop run pack
npm --prefix apps/desktop run package -- --publish never
```

- 后端：`apps/desktop/runtime/flux-backend/`
- 安装包：`apps/desktop/release/`
- Windows：NSIS 安装器，可选择安装路径。
- macOS：DMG。
- Linux：AppImage。
- `.github/workflows/desktop-electron.yml` 提供手动触发的 Windows x64 / Linux x64 / macOS x64 与 arm64 构建，只上传 Actions 制品。

当前构建配置不包含发布证书，安装包未经正式签名/公证，不能当作正式发行验收。自动更新需接入签名发布源，本次未启用。三端安装包必须在各自系统生成；Windows 本机成功不能替代 macOS/Linux 实机验收。
