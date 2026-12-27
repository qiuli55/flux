package top.qiuli55.flux.mobile.ui.v2

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinOffer

class V2BuiltinModelChoicesTest {
    @Test
    fun `ready account exposes matching catalog models`() {
        val options = builtinModelChoices(
            BuiltinModelStatus(
                state = "ready",
                models = listOf(top.qiuli55.flux.mobile.data.BuiltinModel("deepseek-v4-flash", "DeepSeek V4 Flash")),
            ),
            listOf(BuiltinOffer(model = "deepseek-v4-flash", label = "DeepSeek V4 Flash", offer = "na_test_fixture", version = "2026-12-27")),
            directoryError = false,
        )
        assertEquals(1, options.size)
        assertEquals("deepseek-v4-flash", options[0].model)
        assertTrue(options[0].builtin != null)
    }

    @Test
    fun `directory failure keeps a truthful retry entry without a paid grant`() {
        val options = builtinModelChoices(
            BuiltinModelStatus(state = "ready"),
            emptyList(),
            directoryError = true,
        )
        assertEquals(1, options.size)
        assertEquals("flux:builtin", options[0].keyId)
        assertEquals("模型目录读取失败，点击重试", options[0].sourceKind)
        assertNull(options[0].builtin)
    }

    @Test
    fun `zero balance never presents a paid model as available`() {
        val options = builtinModelChoices(
            BuiltinModelStatus(state = "zero_balance", balanceMinor = 0, currency = "CNY"),
            emptyList(),
            directoryError = false,
        )
        assertEquals("余额不足，请先充值", options[0].sourceKind)
        assertNull(options[0].builtin)
    }
}
