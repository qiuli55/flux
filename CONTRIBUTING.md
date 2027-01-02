# 参与 Flux 开发

欢迎提交问题、改进文档和贡献代码。请从最新的 `main` 创建分支，让一个 PR 聚焦一个可以单独验证的改动。

## 提交问题

说明所用平台、Flux 版本、复现步骤、预期和实际结果。涉及客户端与后端联动时，分别写明两端版本。公开截图或日志前，请移除账号、令牌、密钥、工作区路径和对话内容。

## 本地验证

在仓库根目录按改动范围选择检查。桌面环境准备见[桌面端指南](apps/desktop/README.md)。请使用隔离的测试目录和测试数据。

| 改动 | 检查命令 |
| --- | --- |
| 许可、模块声明 | `python3 scripts/check_licenses.py` |
| 后端与 OpenAPI | `make setup` 后运行 `make verify` |
| Web 工作台 | `npm --prefix apps/web-dashboard ci`，再执行 `npm --prefix apps/web-dashboard test` 和 `npm --prefix apps/web-dashboard run build` |
| Electron 桌面端 | `npm --prefix apps/desktop ci`，再执行 `npm --prefix apps/desktop test` |
| Android | 在 `apps/mobile-controller` 下运行 `./gradlew testDebugUnitTest assembleDebug`。Windows 使用 `gradlew.bat` |

升级 Android 依赖时，请用 `./gradlew :app:dependencies --configuration releaseRuntimeClasspath` 查看直接与传递依赖，按实际发布物及其上游许可更新[正式版依赖清单](apps/mobile-controller/app/src/main/assets/licenses/Android-dependencies.txt)。在 `apps/mobile-controller` 下运行 `./gradlew :app:verifyRuntimeLicenses` 可检查模块和版本是否与清单一致。引入其他许可时，请一并添加原文、阅读入口和相应的打包检查。

若接口变化，请用 `make openapi` 同步生成的契约，确认 `make openapi-check` 通过。在 PR 中说明用户能观察到的变化、实际运行的检查和未验证的部分。界面改动可附脱敏截图。

## 许可与第三方资源

除另有明确约定的第三方内容外，提交到本仓库的贡献沿用项目的 [MIT 许可证](LICENSE)。提交前请确认你有权贡献这些内容。引入外部代码、字体或图标时，请记录来源、许可和改动，保留所需的版权与许可文件，并更新[第三方声明](THIRD_PARTY_NOTICES.md)。

仓库根目录的 `LICENSE` 是 Flux 自有代码的许可原文。需要同步分发副本时，运行 `python3 scripts/check_licenses.py --sync`，再运行一次不带参数的检查。该命令不会重写任何第三方许可。构建 Android 后，可在仓库根目录执行以下命令核对安装包。

```sh
python3 scripts/check_licenses.py --apk apps/mobile-controller/app/build/outputs/apk/debug/app-debug.apk
```
