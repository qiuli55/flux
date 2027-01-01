package top.qiuli55.flux.mobile.ui.v2

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.BuiltinModel
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinOffer

class BuiltinPickerTest {
    private fun offer(name: String, label: String = name) = BuiltinOffer(name, "na_$name", "r1", label)

    private fun choices(items: List<BuiltinOffer>, cached: Boolean = false): List<V2ModelOption> =
        builtinModelChoices(
            status = if (cached) null else BuiltinModelStatus(
                state = "ready", models = items.map { BuiltinModel(it.model, it.model) },
            ),
            offers = if (cached) emptyList() else items,
            confirmed = if (cached) items else emptyList(),
            directoryError = cached,
            loading = cached,
        )

    @Test
    fun gatewaySnapshotMatchesPricingAndKeepsAuthorizedIdsInOrder() {
        val lines = checkNotNull(javaClass.getResourceAsStream("/builtin-picker-20261230.csv"))
            .bufferedReader().use { it.readLines() }.drop(1).map { it.split(',') }
        val items = lines.map { offer(it[0]) }
        val free = lines.filter { it[1] == "true" }.map { it[0] }
        val expected = lines.filter { it[2] == "true" }.map { it[0] }
        assertEquals(71, items.size)
        assertEquals(8, free.size)
        assertEquals(19, expected.size)
        for (cached in listOf(true, false)) {
            val original = choices(items, cached)
            val actual = availableModelChoices(original)
            assertEquals(expected, actual.map { it.model })
            assertFalse(actual.any { it.model in free })
            actual.forEach { option -> assertSame(items.first { it.model == option.model }, option.builtin) }
            // Cached and fresh candidates must reject external models before selection, too.
            assertFalse(original.any { it.model.startsWith("gpt") || it.model.startsWith("claude") })
        }
    }

    @Test
    fun filterOnlyAppliesToGatewayOffersAndPreservesDifferentTiers() {
        val hidden = "GLM-5-Free"
        val native = V2ModelOption(hidden)
        val vault = V2ModelOption(hidden, keyId = "vault1")
        val items = listOf(offer(hidden), offer("test:FREE"), offer("legacy-version"), offer("x", "中文免费版"),
            offer("freeform"), offer("gpt-6-3-astra"), offer("GLM-5.3-FlashX"), offer("GLM-5.4"))
        val actual = availableModelChoices(choices(items) + native + vault)
        assertEquals(listOf("GLM-5.3-FlashX", "GLM-5.4", hidden, hidden),
            actual.map { it.model })
        assertEquals(listOf(native, vault), actual.takeLast(2))
    }

    @Test
    fun noUnauthorizedReplacementsAndNoFallbackToAnotherSource() {
        val items = listOf(offer("Kimi-K3"), offer("Kimi-K3.1-Pro", "免费"))
        assertEquals("Kimi-K3", availableModelChoices(choices(items)).single().model)
        val empty = availableModelChoices(choices(listOf(offer("m/free"), offer("claude-opus-4-6"))))
        assertTrue(empty.single().keyId == "flux:builtin" && empty.single().builtin == null)
        assertTrue(empty.single().sourceKind.contains("刷新"))
        assertTrue(availableModelChoices(emptyList()).isEmpty())
    }
}
