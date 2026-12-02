package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.drawscope.CanvasDrawScope
import androidx.compose.ui.graphics.drawscope.inset
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import top.qiuli55.flux.mobile.data.DesignPreview

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33])
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class DesignCoverRenderingTest {
    @Test
    fun `tall artwork stays inside the thumbnail viewport`() {
        val outside = Color(0xFF27211D)
        val artwork = Color(0xFFFF58BD)
        val bitmap = ImageBitmap(220, 300)

        CanvasDrawScope().draw(Density(1f), LayoutDirection.Ltr, Canvas(bitmap), Size(220f, 300f)) {
            drawRect(outside)
            inset(left = 50f, top = 102f, right = 50f, bottom = 102f) {
                drawDesignPreview(DesignPreview(w = 390f, h = 844f), emptyList(), artwork, cover = true)
            }
        }

        val pixels = bitmap.toPixelMap()
        assertEquals(outside, pixels[110, 50])
        assertEquals(artwork, pixels[110, 150])
        assertEquals(outside, pixels[110, 250])
    }
}
