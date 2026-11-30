# 界面重构覆盖与验收

更新日期：2026-11-30。当前为共享工作台的已验证重构版本，**不是所有平台和所有业务流程均已验收完成**。

范围仅限界面、导航和交互。沿用已有业务 API、权限和数据结构，不增加业务能力，不删除已有客户端。保留本次开始前的未提交 Electron 工作；未提交、推送或发布本次修改。

## 技术与维护边界

Web、Windows/Linux Electron 使用同一份 React + TypeScript + Vite 页面。React Router 管理路由与二级分区，TanStack Query 用于概览/壳层查询，Radix Dialog 统一弹窗焦点；Monaco、xterm 和 Python/FastAPI 后端继续沿用。

主界面采用纸白、石墨和砖红，不使用蓝紫渐变、绿黑或金黑品牌色；成功/错误、代码差异仍使用必要的语义状态色。主题、字体、密度与动效通过语义令牌管理；平台判断与桌面桥接统一在 `apps/web-dashboard/src/app/platform.ts`。

Avalonia 的原生专属能力尚未全部迁入 React，因此仍保留该客户端。其资源、默认浅色、字体、间距与主要表面已对齐；视图模型中原有的荧光色/暗底差异配色收敛到 `Services/UiPalette.cs`，与共享令牌做静态一致性检查。设计画布中的用户稿件颜色不变。这不等于全部原生页面已经重新编排或运行验收。

## 功能保留清单

下表是保留范围，**不是逐项业务回归通过的声明**。

| 页面/表面 | 保留的二级功能 |
| --- | --- |
| 工作概览 | 项目、最近任务、待审查变更、运行状态；使用真实数据，不伪造身份与统计 |
| 任务看板 | 项目筛选、六种任务状态、打开选中的任务 |
| 任务执行 | 流水线/单 Agent、创建/切换 Bot、项目、Agent 与安装、确认/决策/计划、执行/取消、审查、工具/浏览/设计/上下文入口、历史与附件 |
| 代码与审查 | 文件树/右键操作、搜索/替换、快速打开、标签/保存、LSP/补全/问题、差异/审查、接受/拒绝/应用、回滚/恢复、Git 暂存/取消暂存/提交、Agent 对话、面板调整 |
| Human Terminal | PTY 会话/标签/分屏、重连/输入/尺寸、复制/粘贴/搜索/独立窗口；Windows 后端限制见下文 |
| Agent Terminal | 会话、命令/输出、Stop/Force Stop、独立窗口；关闭观察窗口不停止会话 |
| 项目助理 | 项目、监督工单/计划/进程/搜索/设置/报告 |
| 能力资源 | Agents/Skills/Connectors、来源扫描、被拦截候选与原因、导入 |
| 成本中心 | 概览、用量、定价/套餐、刷新与详情 |
| 系统诊断 | 健康/就绪、运行时接线、注册表、CLI 安装 |
| 设置 | 外观、工作区、密钥库创建/编辑/启停/删除与掩码、关于/偏好重置 |
| 登录 | 云登录、回调、续期、错误/重试、桌面系统浏览器入口 |
| 桌面壳 | 启动/日志/重试、原生目录选择、菜单/快捷键、状态恢复/退出 |
| 保留的 Avalonia | 浏览器导航/搜索/历史/代理；设计导入/屏幕/图层/AI/导出/预览/修订；账户/登录/退出；外部 IDE 启动 |
| 独立 Showcase | 保留现有演示路由/交互，复用主工作台令牌；构建缺失项见下文 |

## 已验证的页面与交互

Windows 上启动真实 Electron 与 FastAPI，渲染以下 9 条主路由：`overview`、`solo`、`ide`、`tasks`、`assistant`、`skills`、`billing`、`diagnostics`、`settings`。

18 个可寻址二级分区使用 `?section=`，支持浏览器前进/后退；无前缀和带部署前缀的路由解析有单元测试覆盖。

| 主页面 | 已渲染的二级分区 |
| --- | --- |
| 项目助理 | `tickets`、`events`、`reports`、`settings` |
| 能力资源 | `all`、`agent`、`skill`、`connector` |
| 成本中心 | `plans`、`prices`、`runs` |
| 系统诊断 | `health`、`runtime`、`installations` |
| 设置 | `appearance`、`workspace`、`keys`、`about` |

真实后端交互检查包括：

- 从概览打开指定任务，确认执行页标题和任务上下文一致；新建任务入口打开创建弹窗。
- 工具抽屉打开/关闭后保留原二级页面，不因挂载位置变化丢失工具状态。
- 在独立测试工作区创建文件，打开实际 Monaco 编辑器，通过 Shift+F10/右键重命名，经明确确认后删除；检查弹窗内容宽度。
- Agent Terminal 执行 `echo flux-interface-check`，通过 SSE 收到实际输出；Escape 只关闭窗口，不终止会话。
- 工作目录菜单、命令面板、主题切换；取消重置偏好后焦点返回原按钮。
- 600/800/960 像素宽度下检查导航和工具入口，移动导航 Escape 返回入口按钮。
- 窄窗口打开密钥表单、切换供应商并显示兼容协议字段；确认弹窗不越出视口，取消后返回添加按钮。测试不保存密钥。
- 使用安装的 Edge，以没有 Electron preload 桥接的浏览器页面渲染 9 条主路由。该检查复用本地测试会话与后端代理，**不代替远程 Web 部署、云登录或跨域验收**。

组件回归测试另外覆盖：弹窗自动聚焦及焦点恢复、列表选择键盘操作、忙碌防重入、文件操作失败保留名称并重试、中文输入法回车不误提交、密钥表单持续错误提示/保留输入/保存中禁止误关、终端失败恢复命令和关闭后的实际入口聚焦。

## 验证命令与结果

| 检查 | 结果 |
| --- | --- |
| `npm --prefix apps/web-dashboard test` | 16 个文件，117 项通过（含新增顶栏加载、键盘、失败恢复和主题测试） |
| `npm --prefix apps/web-dashboard run build` | TypeScript 与 Vite 生产构建通过；Monaco 大分块及 LSP 静态/动态导入提示仍存在 |
| `npm --prefix apps/desktop test` | 17 项通过：原有 12 项，加顶栏平台配置/主题白名单/菜单参数/图标格式/资源鉴权检查；原生资源静态检查不代替 .NET 编译 |
| `node apps/desktop/test/chrome-smoke.mjs` | Windows 原生菜单弹出、Ctrl+O、40px 顶栏、浅深主题、125% 缩放、最大化/恢复、启动页、独立终端布局、无 preload 浏览器检查通过 |
| `node apps/desktop/test/smoke.mjs` | 真实后端启动、健康、原生目录桥接、刷新、诊断、退出通过；目录对话框选择由测试驱动提供 |
| `node apps/desktop/test/interface-smoke.mjs` | 真实后端路由/二级分区/编辑器/文件操作/Agent Terminal/浏览器检查通过，无页面异常或桌面 HTTP 错误响应 |
| 后端 `pytest tests/test_project_files_api.py tests/test_project_files_operations.py tests/test_human_pty.py -ra` | 28 项通过、11 项按 Windows 平台条件跳过 |
| Avalonia AXAML XML 解析 | 18 个文件通过，仅证明 XML 合法，不是 Avalonia 编译验收 |
| Git 空白检查 | 通过；保留原工作区已有 CRLF，检查时启用 `cr-at-eol` |
| `npm --prefix apps/showcase-web run build` | 未通过：缺少原有 `src/data/mock.ts` 与 `src/data/review.ts`，连带类型推断失败；当前工作区与 HEAD 均无这两个文件 |

真实窗口截图位于 `apps/desktop/artifacts/interface/`：包括工作概览、任务执行、代码编辑、创建任务、文件重命名、Agent 终端、浅色/深色设置和窄窗口。测试数据库及文件只写入该目录的 `data-*` 独立目录，不触碰用户工作区或真实密钥。

Windows 上自动化截图曾受窗口遮挡/页面捕获时序影响而超时；两个桌面脚本现共用 Electron 原生 `capturePage` 捕获实际页面，并保留所有交互断言，重新运行均已通过。Web 截图仍由无桌面桥接的真实浏览器生成。

## 顶栏与品牌更新

本轮顶部与品牌更新：Windows/Linux 改为一体化顶栏，仍保留系统原生窗口按钮和原有菜单功能；启动/登录/主界面/独立终端使用同一份桌面顶栏资源。SVG 母版生成 PNG/ICO/ICNS，工作台、favicon、启动/登录及保留的 Avalonia 图标已同步。Windows 桌面开发快捷方式的图标已更新，启动参数未变。页面截图不包含系统绘制的 caption 按钮，不能用其代替贴靠、多显示器和 DPI 人工验收；Linux 尚未实机测试，Avalonia 图标仅完成源资源接入。

## 尚未完成的验收与平台限制

- **Linux 实机与安装包**：当前验证机是 Windows；尚未生成/安装 Linux AppImage 或 Windows NSIS，未做正式签名发布。构建配置/工作流存在，不代表安装验收通过。
- **Windows Human Terminal**：现有 `backend/flux/core/terminal/pty_service.py` 明确拒绝 Windows PTY，需 ConPTY 后端才能实现同等能力。本次保留入口和真实报错，不替换为模拟终端，也不把 Agent Terminal 测试当作 PTY 测试。
- **Avalonia 原生功能**：当前环境无 .NET SDK，未完成编译、浏览器/设计/账户/IDE 启动的实机验收；原生专属功能未宣称已全部迁入共享 React 页面。
- **Showcase 源文件缺失**：没有删除演示页面或补造数据来掩盖构建失败。需要恢复其原始数据模块后再验收独立演示站。
- **外部服务与业务回归**：未调用真实云登录、付费模型、AI 设计生成或真实生产 Git 提交/回滚，未对全部审查分支与错误场景逐项端到端测试。后端断开、LSP 未配置、DSH 未启用等状态按真实状态展示。

达到“全端全部重构并验收”仍需逐项关闭上述缺口；不能仅凭截图、单测或 Windows 开发运行成功做全量完成声明。
