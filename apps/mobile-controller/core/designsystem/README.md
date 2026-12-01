# :core:designsystem

纸间视觉方向的设计令牌与无状态组件库（FE-01）。模块不依赖 `:core:model`，
组件参数只用原始类型或本模块的数据类；颜色只能取 `FluxTheme.colors`。

## 令牌

* 唯一来源：设计侧 `规范/设计令牌.json`。
* 仓库副本：`tokens/design-tokens.json`（逐字复制，唯一补充是 `color.scrim`）。
* 构建时由 `generateFluxTokens`（`build-logic`）读取副本，生成
  `build/generated/fluxTokens/kotlin/.../token/FluxColorTokens.kt`
  （`LightFluxColors` / `DarkFluxColors`）。**禁止手改生成文件**。
* 浅色、深色缺任一颜色令牌时生成任务直接失败；`TokensMatchJsonTest`
  逐项比对 JSON 与运行时实例。

## 字体

`FluxFonts.sans = FontFamily.Default`（系统中文无衬线，不打包）；
`FluxFonts.serif` 是打包的 Noto Serif SC 子集（400 / 700），用于内容标题、
空态标题、文档 H1/H2。

重新生成子集（需要 `fontTools`，本机字体位于 `/usr/share/fonts/opentype/noto`）：

```bash
cd apps/mobile-controller
python3 -I core/designsystem/tools/subset_serif.py
```

脚本从 `NotoSerifCJK-Regular.ttc` / `-Bold.ttc` 中取 familyName 含
`Noto Serif CJK SC` 的字体（索引 2），保留：

1. GB2312 一级常用字 3755 个；
2. ASCII 可打印字符；
3. 中文标点；
4. 规格 01 中出现的全部汉字。

输出 `src/main/res/font/noto_serif_sc_regular.otf` 与 `noto_serif_sc_bold.otf`，
每个文件不超过 3 MiB（超限时退化为「一级字 + 规格汉字」）。子集外的字回退
系统衬线字体。许可证全文见 `src/main/assets/licenses/noto-serif-sc-OFL.txt`。

## 主题

```kotlin
FluxTheme(mode = ThemeMode.SYSTEM) {
    val colors = FluxTheme.colors
    val type = FluxTheme.type
}
```

`ThemeController` 只定义接口；持久化（`theme.mode`）归 FE-04。切换主题只更换
`FluxColors` 实例，不重建 Activity。状态栏 / 导航栏图标用
`FluxSystemBarsEffect()` 跟随主题。Material3 `colorScheme` 仅供第三方组件兼容，
业务代码不要读取 `MaterialTheme.colorScheme`。

## 组件

组件按 01 第 6 节分文件放在 `component/`：

| 文件 | 对应小节 |
|---|---|
| `button/FluxButtons.kt` | 6.1 |
| `chip/FluxChips.kt` | 6.2 |
| `card/FluxCards.kt` | 6.3 |
| `header/FluxHeaders.kt` | 6.4 |
| `nav/FluxBottomNav.kt` | 6.5 |
| `input/FluxInputs.kt` | 6.6 |
| `list/FluxListRows.kt` | 6.7 |
| `composer/ComposerSurface.kt` | 6.8（仅外观与插槽） |
| `overlay/FluxOverlays.kt` | 6.9 |
| `message/FluxMessages.kt` | 6.10（静态外观） |
| `icon/FluxIcons.kt` | 4.3 |
| `feedback/` | 骨架、Toast、离线条 |

调试构建的 `ComponentGalleryScreen`（`src/debug`）按浅色 / 深色渲染每个组件的
七种状态，便于对照 `规范/03_组件与状态_浅色.png`、`_深色.png`。
