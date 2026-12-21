package top.qiuli55.flux.mobile.core.datastore

import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey

/**
 * 偏好键登记（docs/ENGINEERING.md 5.5.4）。
 *
 * 键名格式 `领域.名称`，小写下划线；新增键必须先登记到 `PREFS.md`。
 * 本段先登记四个基线键，其余键在对应 FE 段追加。
 */
object PrefKeys {

    /** 设备级偏好：文件 `flux_app`。 */
    object App {
        /** 主题：`system` / `light` / `dark`。 */
        val THEME_MODE = stringPreferencesKey("theme.mode")

        val HAPTICS = booleanPreferencesKey("interaction.haptics")
        val REDUCE_MOTION = booleanPreferencesKey("interaction.reduce_motion")
        val SOFT_QUEUE_INTERRUPT = booleanPreferencesKey("interaction.soft_queue_interrupt")

        /** 粘贴长文本时是否始终转成文件（02 第 4.5 节的用户覆盖项）。 */
        val PASTE_ALWAYS_INLINE = booleanPreferencesKey("paste.always_inline")

        /** 0.9.x 旧数据迁移版本；只迁移一次（05 第 13 节）。 */
        val MIGRATION_VERSION = intPreferencesKey("migration_version")
    }

    /** 会话级偏好：文件 `flux_session`。令牌密文由 `:core:security` 加密后写入。 */
    object Session {
        /** access / refresh / 到期时间的加密串（`v1:`），不存明文。 */
        val AUTH_TOKENS = stringPreferencesKey("auth.tokens")
    }

    /** 账号级偏好：文件 `flux_account_{hash}`，退出登录时删除。 */
    object Account {
        /** 「助理」入口卡进入上次停留的助理（05 第 10.2 节）。 */
        val LAST_ASSISTANT_ID = stringPreferencesKey("assistant.last_assistant_id")
    }
}
