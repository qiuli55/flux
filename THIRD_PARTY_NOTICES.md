# Flux 第三方声明

[MIT 许可证](https://github.com/qiuli55/flux/blob/main/LICENSE)适用于 Flux 自有代码和随附文档。第三方软件、字体、标识及其版权声明保留各自的条款。产品名称和图标用于识别相应的运行时或集成，不表示其权利人对 Flux 的认可或背书。

## 随仓库提供的资源

| 资源 | 来源与许可 | 仓库中的文件 |
| --- | --- | --- |
| Noto Serif CJK SC Regular、Bold | [Noto CJK](https://github.com/notofonts/noto-cjk)，SIL Open Font License 1.1 | [版权与许可全文](apps/mobile-controller/core/designsystem/src/main/assets/licenses/noto-serif-sc-OFL.txt) |
| OpenCode 图标 | [OpenCode](https://github.com/sst/opencode)，保留上游 MIT 声明。图形取自官方 favicon，去掉背景并转换为 Android 矢量资源 | [上游 MIT 全文](apps/mobile-controller/app/src/main/assets/licenses/opencode-MIT.txt) |
| Gradle Wrapper | [Gradle 8.9](https://github.com/gradle/gradle/tree/v8.9.0)，Apache License 2.0 | [Wrapper](apps/mobile-controller/gradle/wrapper/) 和 [Apache 2.0 全文](apps/mobile-controller/app/src/main/assets/licenses/Apache-2.0.txt) |

Android 中的 Claude Code 和 Codex 使用 [Flux 自绘的运行时标记](apps/mobile-controller/app/src/main/assets/AGENT_ICONS_ATTRIBUTION.md)。这些标记用于区分 Agent，产品名称及商标归相应权利人所有。

## 构建时引入的软件

在桌面安装目录内阅读时，可打开[仓库中的完整声明](https://github.com/qiuli55/flux/blob/main/THIRD_PARTY_NOTICES.md)访问源码链接。

- Android 的[正式版依赖清单](apps/mobile-controller/app/src/main/assets/licenses/Android-dependencies.txt)记录 Gradle 选定的模块、版本和许可，包含传递依赖和 BOM。AndroidX、Kotlin、kotlinx 和 OkHttp 等组件的 [Apache 2.0 全文](apps/mobile-controller/app/src/main/assets/licenses/Apache-2.0.txt)随 APK 提供。可在登录页或「我的 → 更多设置 → 开源许可」查看。
- [DataStore Preferences](https://developer.android.com/jetpack/androidx/releases/datastore#1.1.7) 重新打包的 Protocol Buffers 适用 BSD 三条款许可。APK 随附 [Google 的版权及许可原文](apps/mobile-controller/app/src/main/assets/licenses/protobuf-BSD-3-Clause.txt)，来源为 [Protocol Buffers 上游](https://github.com/protocolbuffers/protobuf/blob/v25.5/LICENSE)。
- OkHttp 所带的 [Public Suffix List](https://publicsuffix.org/list/public_suffix_list.dat) 数据适用 [Mozilla Public License 2.0](https://mozilla.org/MPL/2.0/)。原说明位于 APK 的 `okhttp3/internal/publicsuffix/NOTICE`。
- 桌面端构建会引入 [Electron](https://github.com/electron/electron)、Chromium 和 [VSCodium](https://github.com/VSCodium/vscodium) 等。桌面包中的运行时、扩展及对应许可和通知文件应一并保留。Flux 自身的 MIT 文本另存于 `resources/licenses/Flux-MIT.txt`。
- Web、VS Code 扩展和后端各有独立的依赖清单。请以实际构建版本随附的许可、版权和通知文件为准。具体依赖可从 [Web 锁文件](apps/web-dashboard/package-lock.json)、[扩展锁文件](apps/vscode-extension/package-lock.json)和[后端项目清单](backend/pyproject.toml)核对。

Web 及 VS Code 扩展执行 `npm run build` 时，会按锁文件把已安装的运行时依赖声明汇总到 `dist/THIRD_PARTY_NOTICES.txt`。其中 `react-remove-scroll-bar@2.3.8` 的 npm 包声明 MIT，未随包提供全文，因此另附[上游许可](https://github.com/theKashey/react-remove-scroll-bar/blob/7301c160fda44cb8cf2b9fdfde61efad35736196/LICENSE)的[本地副本](apps/web-dashboard/licenses/react-remove-scroll-bar.txt)。

这里列出主要来源和随仓库提供的声明。不同平台、可选 SDK 和安装方式会引入不同依赖，重新打包时仍需核对实际分发的文件。使用外部 Agent、模型和托管服务时，另行适用相应提供方的服务条款。
