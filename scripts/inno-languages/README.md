# Inno Setup 简体中文语言文件

`ChineseSimplified.isl` 是 Inno Setup 官方仓库自带的简体中文语言文件，
用于 `scripts/flux-desktop-win-x64.iss` 生成中文安装向导界面。

官方 Inno Setup 发行版只安装少数语言到 `compiler:Languages\`，通常不含
`ChineseSimplified.isl`，所以这里把该文件作为构建资源随仓库携带，避免打包时
再去依赖构建机 Inno Setup 安装目录的内容。

- 来源：https://github.com/jrsoftware/issrc/blob/main/Files/Languages/ChineseSimplified.isl
- 上游提交：`dfb8c9d5c9926413190ab68923bcd9eecbe448b4`（main）
- 文件 Git blob：`d0d44258f51aa3127fc0d1167a7c8be328a9bdcf`（与上游逐字节一致）
- 获取日期：2026-11-30
- 许可证：Inno Setup License，见 https://github.com/jrsoftware/issrc/blob/main/license.txt

该文件对不同版本的 Inno Setup 6.x 是向前兼容的：编译器会忽略它不认识的新
消息名（仅警告），缺少的消息会回退到 `Default.isl` 的英文文案。更新时保持文件
原样替换即可，并同步更新上面的提交与 blob 记录。
