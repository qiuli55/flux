# Flux 跨平台桌面端设计

## 已确认的方向

Windows、macOS、Linux 共用 Electron + React + TypeScript；复用 Python 工程后端和现有 Web 工作台。优先减少长期维护，不维护第二份桌面业务界面。本机源码、依赖下载、缓存和构建产物放在 E 盘。用户已授权开始实施。

## 本次交付

构建可实际启动的跨平台桌面应用，连接既有完整工作台（项目、Solo、IDE、任务、审批、diff、终端、Skills、设置）。桌面壳提供启动进度、后端失败重试、原生目录选择、窗口菜单与快捷键、系统浏览器登录回跳、后端退出恢复与应用关闭清理。既有 Avalonia 暂保留用于迁移比较；新功能只在共享 React 工作台实现。

## 架构边界

- `apps/desktop`：Electron 主进程、受限 preload、后端进程管理、回环 HTTP/WS 服务和桌面打包。
- `apps/web-dashboard`：唯一 React 界面；新增桌面状态条，继续复用已有业务流程。
- `backend/desktop_entry.py`：开发/冻结包统一启动入口，先执行数据库迁移，再启动 FastAPI。
- `scripts/build_desktop_backend.py`：按宿主系统冻结后端，不交叉构建 Python 二进制。
- 桌面客户端和 Web 继续使用同源 `/api`、SSE、WebSocket；不复制业务规则。

## 运行与数据

桌面先显示本地启动页，同时启动受管后端。开发时使用显式配置或仓库 `.venv`；安装版使用随包后端可执行文件，缺失时明确报错。数据库默认沿用 `~/.flux/flux.db`，可用 `FLUX_DATA_DIR` 指定；Electron 配置和缓存放在该目录的 `desktop` 下。后端监听回环随机端口，桌面服务端口保存在偏好中以尽量保留浏览器存储。选择工作目录必须经过系统对话框、后端确认、偏好保存和界面通知。

## 进程与通信

主进程只暴露明确列出的 IPC：读取状态、重试服务、选目录、监听工作目录变化、监听状态。检查 IPC 发起者主 frame 的来源；页面无 Node 权限，启用 context isolation 和 sandbox。回环页面服务用 HttpOnly 会话 cookie 限制访问，验证 Host 和 Origin。API 代理保留 Host/Origin 的同源关系；SSE 不缓冲；WebSocket 透传升级和首包。新窗口仅允许工作台自身页面，外链交由系统浏览器；远程网页永不取得 preload 能力。

后端状态为 starting/ready/failed/stopped；启动和停止串行化，失败可重试，退出时等待受管后端关闭并在超时后清理进程树。关闭窗口时不遗留后端；macOS 无窗口时保留应用，重新激活可开工作台。不会终止外部连接的后端。

## 登录

复用已有账号云一次性 code 交换。桌面通过系统浏览器打开现有登录页，回到专用回环 callback；callback 校验登录 state，只接收一次，再由主进程导航回受信工作台兑换 code。回调页无 IPC。Web 登录方式保持兼容。

## 发布

Electron builder 同一份配置生成 Windows NSIS、macOS DMG、Linux AppImage。GitHub Actions 使用三种宿主系统分别构建并上传制品；不自动发布，不上传签名密钥。未配置签名时制品标为未签名；正式签名、公证和自动更新发布需要发布凭据，不能伪装完成。

## 验证与完成标准

- 自动测试覆盖静态服务路径边界、cookie/Origin 校验、API 流式转发、WS 升级、后端启动/失败/停止、配置恢复。
- Web 原有测试及生产构建通过；桌面 TypeScript 和测试通过。
- 本机用真实 Python 后端与 Electron 验证健康、打开工作台、目录变更、刷新和退出清理。
- 实际运行只在本机 Windows 验证；macOS/Linux 由构建矩阵提供验证路径，不宣称已经实机验收。

## 后续范围

在统一工作台上逐步调整项目/任务信息组织，补齐目前只存在于旧桌面端的设计和浏览器等功能。自动更新需接入正式发布源；本次提供构建分发，不启用无源更新。
