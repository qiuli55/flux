package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareIntakeRouterTest {

    private val router = FakeShareIntakeRouter()

    @Test
    fun keepsAtMostFiveContentUris() {
        val uris = (1..7).map { "content://media/item/$it" } + "file:///sdcard/secret.txt"
        val result = router.route(
            ShareIntentSnapshot(
                action = ShareAction.SEND_MULTIPLE,
                mimeTypes = listOf("image/*"),
                uris = uris,
            ),
        )
        assertTrue(result is ShareIntakeRoute.OrganizeReceive)
        result as ShareIntakeRoute.OrganizeReceive
        assertEquals(FluxRoutes.Organize.Receive, result.target)
        assertEquals(5, result.payload.uris.size)
        assertEquals(2, result.payload.droppedUriCount)
        assertTrue(result.payload.uris.all { it.startsWith("content://") })
    }

    @Test
    fun largeMultilineTextIsMarkedAsFile() {
        val text = "第一行\n" + "x".repeat(10_000)
        val result = router.route(ShareIntentSnapshot(text = text)) as ShareIntakeRoute.OrganizeReceive
        assertTrue(result.payload.textAsFile)
        assertNull(result.payload.browserUrl)
        assertEquals(text, result.payload.text)
    }

    @Test
    fun singleHttpLinkGetsBrowserOption() {
        val result = router.route(
            ShareIntentSnapshot(text = "https://example.com/article?id=1"),
        ) as ShareIntakeRoute.OrganizeReceive
        assertEquals("https://example.com/article?id=1", result.payload.browserUrl)
        assertFalse(result.payload.textAsFile)
    }

    @Test
    fun nonHttpTextHasNoBrowserOption() {
        val result = router.route(
            ShareIntentSnapshot(text = "javascript:alert(1)"),
        ) as ShareIntakeRoute.OrganizeReceive
        assertNull(result.payload.browserUrl)
    }

    @Test
    fun emptyShareIsIgnored() {
        assertEquals(ShareIntakeRoute.Ignore, router.route(ShareIntentSnapshot()))
        assertEquals(
            ShareIntakeRoute.Ignore,
            router.route(ShareIntentSnapshot(uris = listOf("https://example.com"))),
        )
    }
}
