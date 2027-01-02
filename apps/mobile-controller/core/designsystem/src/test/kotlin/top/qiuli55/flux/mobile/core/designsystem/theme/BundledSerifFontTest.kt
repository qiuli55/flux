package top.qiuli55.flux.mobile.core.designsystem.theme

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.core.designsystem.R

/** FE-01：打包的 Noto Serif SC 子集可被资源系统加载，且体积受控。 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33])
class BundledSerifFontTest {

    private val context: Context get() = ApplicationProvider.getApplicationContext()

    @Test
    fun `常规与粗体字体文件可加载`() {
        val regular = context.resources.openRawResource(R.font.noto_serif_sc_regular)
            .use { it.readBytes() }
        val bold = context.resources.openRawResource(R.font.noto_serif_sc_bold)
            .use { it.readBytes() }

        assertTrue("regular 应为 OTF/TTF 且非空", regular.size > 100_000)
        assertTrue("bold 应为 OTF/TTF 且非空", bold.size > 100_000)
        assertTrue("regular 不得超过 3 MiB", regular.size <= 3 * 1024 * 1024)
        assertTrue("bold 不得超过 3 MiB", bold.size <= 3 * 1024 * 1024)

        assertNotNull(context.resources.getFont(R.font.noto_serif_sc_regular))
        assertNotNull(context.resources.getFont(R.font.noto_serif_sc_bold))
    }
}
