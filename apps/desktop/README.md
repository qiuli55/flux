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
- Windows：NSIS 安装器，只支持按当前用户安装，可选择安装路径；开始菜单提供「卸载 Flux」入口。
- macOS：DMG。
- Linux：优先 `.deb`，同时保留 AppImage。
- `.github/workflows/desktop-electron.yml` 提供手动触发的 Windows x64 / Linux x64 / macOS x64 与 arm64 构建，只上传 Actions 制品。

Linux x64 产物文件名由 `artifactName: Flux-${version}-${os}-${arch}.${ext}` 生成（`${os}` 为 `linux`；x64 在 `.deb` 中写作 `amd64`，在 AppImage 中写作 `x86_64`）：

- `Flux-0.1.0-linux-amd64.deb`（首选）
- `Flux-0.1.0-linux-x86_64.AppImage`（免安装备选）

Debian/Ubuntu 安装建议用 apt 直接安装本地文件，让 apt 按包内 `Depends` 自动补齐桌面运行库：

```bash
sudo apt install ./Flux-0.1.0-linux-amd64.deb
```

安装后从应用菜单启动「Flux」即可。随包内置的 PyInstaller 后端会自动启动，不依赖系统 Python，也不需要 FUSE 2。`.deb` 的依赖覆盖 GTK 3、NSS、X11/XTST、AT-SPI、ALSA、GBM 等 Electron 运行库，并用 `|` alternatives 同时兼容 Debian 13 的 t64 包名与 Debian/Ubuntu 旧包名；未声明 `libfuse2`。卸载（含 `apt purge`）不会删除用户数据（`~/.flux`、`~/.claude`、`~/.codex`）。

AppImage 仍作为免安装方式，但运行需要 FUSE 2：

```bash
# Debian / Ubuntu 22.04
sudo apt install libfuse2
# Ubuntu 24.04+ 可能是
sudo apt install libfuse2t64
```

无法安装 FUSE 2 时可直接解包运行：

```bash
./Flux-0.1.0-linux-x86_64.AppImage --appimage-extract-and-run
```

### Windows 安装与卸载

Windows 使用 NSIS 安装器，**只支持「为当前用户安装」**，安装时可以选择目录；安装模式页不会出现「为所有人安装」选项。安装后会创建桌面和开始菜单快捷方式，并在开始菜单放置「卸载 Flux」入口。设置 → 应用（或控制面板 → 程序和功能）中显示「Flux 0.1.0」，发布者为 `Flux contributors`。

安装器不支持 `/allusers`：带该参数启动时会在写入任何文件之前拒绝，并返回非 0 退出码（退出码 3）。静默安装（`/S`）时不会弹窗，只通过退出码反馈；交互安装会弹出中文提示。如果检测到旧的所有用户安装（HKLM 中仍有 Flux 的安装记录），同样会拒绝（退出码 4），需要先在「设置 → 应用」中卸载旧的所有用户安装，再重新安装当前用户版本。

卸载会在删除程序文件之前检查并关闭正在运行的 `Flux.exe` 和随包后端：只处理本安装目录下的 `$INSTDIR\resources\backend\flux-backend.exe`，先尝试正常关闭，再强制结束；不会按进程名结束其他安装目录或其他账号的 `flux-backend.exe`。如果仍然无法关闭，会显示中文提示并停止卸载，不会进入半卸载状态。找不到 PowerShell 时不会退化为按进程名结束，而是用文件占用状态判断并在无法自动结束时提示手动处理。

卸载向导欢迎页有一个默认**未勾选**的「同时删除 Flux 本地数据」复选框：

- 不勾选（默认）：只删除程序文件、桌面/开始菜单快捷方式和卸载注册表项，保留 `%USERPROFILE%\.flux`、`%APPDATA%\Flux` 和 `%LOCALAPPDATA%\Flux`。
- 勾选：额外删除当前用户的这三项固定目录：`%USERPROFILE%\.flux`（其中包含 Electron 的 `desktop\` 配置、会话、缓存和崩溃转储），以及 Electron 默认产品名/本机残留目录 `%APPDATA%\Flux`、`%LOCALAPPDATA%\Flux`。如果其中某一项本身是目录联接或目录软链，只删除链接本身，不进入目标；目标目录中的内容不会被删除。

复选框只在「为当前用户安装」且卸载器不是提权内层实例时显示。由于本安装器只支持当前用户安装，正常卸载会看到该复选框；其他情况会显示中文说明并保留本地数据，绝不会删除 `C:\ProgramData\Flux` 或其他账号的目录。卸载程序不会使用通配符，也不会删除 `%USERPROFILE%\.claude`、`%USERPROFILE%\.codex`、用户项目或自定义的 `FLUX_DATA_DIR`。覆盖安装或静默卸载（`/S`）不会删除用户数据，也不会显示该复选框；如果设置过 `FLUX_DATA_DIR`，卸载程序无法可靠得知自定义目录，需要手动删除。

Windows 上 skills 是复制的，修改后对新的运行生效。运行时会把 `%USERPROFILE%\.codex\skills` 复制到每次运行的隔离目录（跳过指向 skills 目录之外的链接/目录联接），已经在运行中的任务不会看到之后的修改。

### Linux 卸载与用户数据

`.deb` 的包名来自 `package.json` 的 `name`，当前为 `flux-desktop`（可用 `dpkg-deb -f Flux-*.deb Package` 或 `dpkg -l | grep flux` 核对）：

```bash
sudo apt remove flux-desktop
```

Linux 可执行命令名为 `flux-desktop`：程序安装在 `/opt/Flux/flux-desktop`，通过 update-alternatives 链接为 `/usr/bin/flux-desktop`。`.desktop` 文件名仍由 `package.json` 的 `desktopName`（`Flux`）决定，因此菜单项是 `/usr/share/applications/Flux.desktop`，其中 `Exec` 指向 `/opt/Flux/flux-desktop`，`Icon` 与 hicolor 下的图标文件名为 `flux-desktop`。

`.deb` 的维护者字段为 `Flux contributors`，项目主页取自 `package.json` 的 `homepage`，构建时用于填充包元数据（不写入个人邮箱）。

`apt remove` 会卸掉程序，并在 postrm 中移除 `/usr/bin/flux-desktop` 的 update-alternatives 链接、卸载并删除 `/etc/apparmor.d/flux-desktop`，同时移除 `/usr/share/applications/Flux.desktop` 菜单项和 hicolor 图标。AppArmor 配置由 postinst 从安装目录复制而来，不是 dpkg conffile，所以 `apt purge flux-desktop` 相比 `remove` 对本包基本没有额外的系统文件可删，只清除 dpkg 的配置记录。`remove` 和 `purge` 都**不会**删除家目录里的 Flux 数据，也**不会**删除 `~/.claude`、`~/.codex` 或你的项目。本项目不提供会删除 `~/.flux` 的 maintainer 脚本。

从旧版升级（旧包的可执行名为 `flux`）：升级时旧包的 postrm 会移除 `/usr/bin/flux` 的 alternatives 链接和 `/etc/apparmor.d/flux`；新包改用 `flux-desktop`，升级后命令名与 AppArmor 配置名都会更新。

数据位置：

- Linux：运行时数据在 `~/.flux`（含 `desktop/` 子目录：Electron 配置、会话、缓存和崩溃转储）。若存在 Electron 默认产品名目录 `~/.config/Flux` 或 `~/.cache/Flux`，它们可能包含默认/残留状态。
- Windows：运行时数据在 `%USERPROFILE%\.flux`（同样含 `desktop\`）。`%APPDATA%\Flux` 与 `%LOCALAPPDATA%\Flux` 是 Electron 默认产品名/本机残留目录，仅在用户明确选择删除本地数据时才删。

手动清理 Flux 自己的数据（先完全退出 Flux）：

```bash
# Linux
rm -rf ~/.flux ~/.config/Flux ~/.cache/Flux
```

```cmd
:: Windows 命令提示符（勾选卸载复选框时，卸载器也会删除这些目录）
rmdir /s /q "%USERPROFILE%\.flux"
rmdir /s /q "%APPDATA%\Flux"
rmdir /s /q "%LOCALAPPDATA%\Flux"
```

`rmdir /s` 不会跟随目录联接或目录软链：如果某个目录本身是链接，只会删除链接本身，不会删除它指向的目标。卸载器删除本地数据时使用同样的语义。

**不要删除** `~/.claude`、`~/.codex`（Windows 为 `%USERPROFILE%\.claude`、`%USERPROFILE%\.codex`），也不要删除你的项目，包括工程目录内的 `.flux/` 规范目录。如果自定义过 `FLUX_DATA_DIR`，请自行删除那个目录。没有应用内卸载按钮；macOS 使用 DMG 方式，本次不提供 macOS 卸载器。

AppImage 没有安装过程，删除 AppImage 文件本身即可卸载。数据位置与 `.deb` 相同，同样可能在 `~/.flux`（以及若存在的 `~/.config/Flux`、`~/.cache/Flux`），手动清理命令同上。如果使用 appimaged / AppImageLauncher 自动生成了桌面项或图标，可自行清理（下面的文件名以实际生成的为准）：

```bash
rm -f ~/.local/share/applications/<对应的>.desktop
rm -rf ~/.local/share/icons/hicolor/*/apps/<对应的>.png
update-desktop-database ~/.local/share/applications 2>/dev/null || true
```

这些菜单项和图标不是 Flux 用户数据；不要删除 `~/.claude`、`~/.codex` 和你的项目。我们的 AppImage 不保证会自动安装系统级菜单项。

Windows 安装、覆盖升级和卸载的真实机器验证标记为**发版后复测**；当前静态测试只检查配置和脚本，不能代替实机验收。

当前构建配置不包含发布证书，安装包未经正式签名/公证，不能当作正式发行验收。自动更新需接入签名发布源，本次未启用。三端安装包必须在各自系统生成；Windows 本机成功不能替代 macOS/Linux 实机验收。
