package top.qiuli55.flux.mobile.core.datastore

/**
 * 主题模式。
 *
 * 放在 `:core:datastore` 且只用字符串/枚举名，不依赖 `:core:designsystem`
 * （docs/ENGINEERING.md 5.1.3：datastore 不能依赖 designsystem）。界面层自行做
 * 枚举到设计令牌的映射。
 */
enum class ThemeMode(val wireValue: String) {
    SYSTEM("system"),
    LIGHT("light"),
    DARK("dark"),
    ;

    companion object {
        /** 未知值回落到 [SYSTEM]，不因历史脏数据崩溃。 */
        fun fromWire(value: String?): ThemeMode =
            entries.firstOrNull { it.wireValue == value } ?: SYSTEM
    }
}
