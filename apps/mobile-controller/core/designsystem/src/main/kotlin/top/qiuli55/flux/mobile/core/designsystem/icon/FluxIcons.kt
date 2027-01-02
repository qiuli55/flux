package top.qiuli55.flux.mobile.core.designsystem.icon

import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.token.LightFluxColors

/**
 * 原创线性图标（01 第 4.3 节）。
 *
 * 24 × 24 视口、描边 1.7、圆头圆角、无填充；颜色由使用处的 [Icon] tint 决定，
 * 这里的描边色只是占位。共 44 个规格图标 + [eyeOff]。
 */
object FluxIcons {

    val back: ImageVector by lazy { icon("back", "M15 5 L8 12 L15 19") }
    val next: ImageVector by lazy { icon("next", "M9 5 L16 12 L9 19") }
    val down: ImageVector by lazy { icon("down", "M6 9 L12 15 L18 9") }
    val plus: ImageVector by lazy { icon("plus", "M12 5 V19 M5 12 H19") }
    val close: ImageVector by lazy { icon("close", "M6 6 L18 18 M18 6 L6 18") }
    val check: ImageVector by lazy { icon("check", "M5 12 L10 17 L19 7") }
    val arrow: ImageVector by lazy { icon("arrow", "M5 12 H19 M13 6 L19 12 L13 18") }
    val send: ImageVector by lazy { icon("send", "M12 19 V5 M6 11 L12 5 L18 11") }
    val chat: ImageVector by lazy {
        icon(
            "chat",
            "M5 4 H19 Q21 4 21 6 V15 Q21 17 19 17 H9 L4 21 V6 Q4 4 5 4 Z M8 9 H16 M8 13 H13",
        )
    }
    val create: ImageVector by lazy {
        icon(
            "create",
            "M5 3 H15 L20 8 V20 Q20 21 18 21 H5 Q4 21 4 19 V5 Q4 3 5 3 Z " +
                "M14 3 V9 H20 M8 13 H15 M8 17 H12",
        )
    }
    val person: ImageVector by lazy {
        icon(
            "person",
            "M16 7 A4 4 0 1 1 8 7 A4 4 0 1 1 16 7 " +
                "M4 21 V19 Q4 14 12 14 Q20 14 20 19 V21",
        )
    }
    val search: ImageVector by lazy {
        icon("search", "M17 10 A7 7 0 1 1 3 10 A7 7 0 1 1 17 10 M15 15 L21 21")
    }
    val mic: ImageVector by lazy {
        icon(
            "mic",
            "M9 5 A3 3 0 0 1 15 5 V12 A3 3 0 0 1 9 12 Z " +
                "M5 10 V12 A7 7 0 0 0 19 12 V10 M12 19 V22 M8 22 H16",
        )
    }
    val image: ImageVector by lazy {
        icon(
            "image",
            "M3 4 H21 V20 H3 Z M4 16 L9 11 L14 16 L17 13 L21 17 M17 8 H17.01",
        )
    }
    val file: ImageVector by lazy {
        icon("file", "M5 3 H14 L20 9 V21 H5 Z M14 3 V9 H20 M9 13 H16 M9 17 H14")
    }
    val camera: ImageVector by lazy {
        icon(
            "camera",
            "M3 7 H7 L9 4 H15 L17 7 H21 V20 H3 Z " +
                "M16 13 A4 4 0 1 1 8 13 A4 4 0 1 1 16 13",
        )
    }
    val history: ImageVector by lazy {
        icon("history", "M5 6 A9 9 0 1 1 3 14 M5 2 V7 H10 M12 7 V12 L15 14")
    }
    val copy: ImageVector by lazy { icon("copy", "M8 8 H21 V21 H8 Z M16 4 H3 V17") }
    val stop: ImageVector by lazy { icon("stop", "M6 6 H18 V18 H6 Z") }
    val play: ImageVector by lazy { icon("play", "M8 4 L20 12 L8 20 Z") }
    val edit: ImageVector by lazy {
        icon("edit", "M4 17 L16 5 L20 9 L8 21 H4 Z M14 7 L18 11")
    }
    val doc: ImageVector by lazy {
        icon("doc", "M5 3 H19 V21 H5 Z M8 8 H16 M8 12 H16 M8 16 H13")
    }
    val design: ImageVector by lazy {
        icon("design", "M4 5 H20 V19 H4 Z M4 9 H20 M9 9 V19 M14 13 H17 M14 16 H17")
    }
    val page: ImageVector by lazy {
        icon(
            "page",
            "M3 4 H21 V20 H3 Z M3 9 H21 M6 6.5 H6.1 M9 6.5 H9.1 " +
                "M8 13 L5 15 L8 17 M16 13 L19 15 L16 17",
        )
    }
    val globe: ImageVector by lazy {
        icon(
            "globe",
            "M21 12 A9 9 0 1 1 3 12 A9 9 0 1 1 21 12 M3 12 H21 " +
                "M12 3 Q4 12 12 21 Q20 12 12 3",
        )
    }
    val lock: ImageVector by lazy {
        icon("lock", "M6 10 H18 V21 H6 Z M8 10 V6 A4 4 0 0 1 16 6 V10 M12 14 V17")
    }
    val link: ImageVector by lazy {
        icon(
            "link",
            "M10 7 L13 4 A5 5 0 0 1 20 11 L17 14 " +
                "M14 17 L11 20 A5 5 0 0 1 4 13 L7 10 M8 16 L16 8",
        )
    }
    val key: ImageVector by lazy {
        icon(
            "key",
            "M12 8 A5 5 0 1 1 2 8 A5 5 0 1 1 12 8 M11 11 L21 21 " +
                "M16 16 L19 13 M19 19 L22 16",
        )
    }
    val bell: ImageVector by lazy {
        icon("bell", "M5 17 H19 L17 13 V8 A5 5 0 0 0 7 8 V13 Z M10 21 H14")
    }
    val moon: ImageVector by lazy { icon("moon", "M20 15 A9 9 0 0 1 9 3 A9 9 0 1 0 20 15 Z") }
    val sun: ImageVector by lazy {
        icon(
            "sun",
            "M16 12 A4 4 0 1 1 8 12 A4 4 0 1 1 16 12 M12 2 V4 M12 20 V22 " +
                "M2 12 H4 M20 12 H22 M5 5 L6 6 M18 18 L19 19 M5 19 L6 18 M18 6 L19 5",
        )
    }
    val shield: ImageVector by lazy {
        icon("shield", "M12 2 L21 6 V12 Q21 18 12 22 Q3 18 3 12 V6 Z M8 12 L11 15 L16 9")
    }
    val logout: ImageVector by lazy {
        icon("logout", "M10 4 H4 V20 H10 M9 12 H22 M17 7 L22 12 L17 17")
    }
    val refresh: ImageVector by lazy {
        icon(
            "refresh",
            "M20 9 A8 8 0 0 0 5 6 L2 9 M2 4 V9 H7 M4 15 A8 8 0 0 0 15 20 " +
                "L22 15 M22 20 V15 H17",
        )
    }
    val external: ImageVector by lazy {
        icon("external", "M14 3 H21 V10 M21 3 L10 14 M10 4 H3 V21 H20 V14")
    }
    val info: ImageVector by lazy {
        icon("info", "M21 12 A9 9 0 1 1 3 12 A9 9 0 1 1 21 12 M12 11 V17 M12 7 V7.1")
    }
    val alert: ImageVector by lazy {
        icon("alert", "M12 3 L22 21 H2 Z M12 9 V14 M12 18 V18.1")
    }
    val clock: ImageVector by lazy {
        icon("clock", "M21 12 A9 9 0 1 1 3 12 A9 9 0 1 1 21 12 M12 6 V12 L16 14")
    }
    val mail: ImageVector by lazy { icon("mail", "M3 5 H21 V19 H3 Z M3 6 L12 13 L21 6") }
    val eye: ImageVector by lazy {
        icon(
            "eye",
            "M2 12 Q12 0 22 12 Q12 24 2 12 Z M15 12 A3 3 0 1 1 9 12 A3 3 0 1 1 15 12",
        )
    }
    val eyeOff: ImageVector by lazy {
        icon(
            "eyeOff",
            "M2 12 Q12 0 22 12 Q12 24 2 12 Z M15 12 A3 3 0 1 1 9 12 A3 3 0 1 1 15 12 " +
                "M4 4 L20 20",
        )
    }
    val download: ImageVector by lazy {
        icon("download", "M12 3 V16 M7 11 L12 16 L17 11 M4 18 V22 H20 V18")
    }
    val more: ImageVector by lazy { icon("more", "M5 12 H5.1 M12 12 H12.1 M19 12 H19.1") }
    val folder: ImageVector by lazy { icon("folder", "M3 6 H10 L12 9 H21 V21 H3 Z") }
    val settings: ImageVector by lazy {
        icon("settings", "M5 7 H19 M5 17 H19 M9 4 V10 M15 14 V20")
    }

    /** 规格表全部图标（44 个 + eyeOff），顺序与 01 第 4.3 节一致。 */
    val all: List<ImageVector> by lazy {
        listOf(
            back, next, down, plus, close, check, arrow, send, chat, create, person,
            search, mic, image, file, camera, history, copy, stop, play, edit, doc,
            design, page, globe, lock, link, key, bell, moon, sun, shield, logout,
            refresh, external, info, alert, clock, mail, eye, eyeOff, download, more,
            folder, settings,
        )
    }

    private fun icon(name: String, pathData: String): ImageVector {
        val nodes = PathParser().parsePathString(pathData).toNodes()
        return ImageVector.Builder(
            name = "FluxIcons.$name",
            defaultWidth = 24.dp,
            defaultHeight = 24.dp,
            viewportWidth = 24f,
            viewportHeight = 24f,
        ).addPath(
            pathData = nodes,
            fill = null,
            stroke = SolidColor(LightFluxColors.ink),
            strokeLineWidth = 1.7f,
            strokeLineCap = StrokeCap.Round,
            strokeLineJoin = StrokeJoin.Round,
        ).build()
    }
}

/**
 * 图标使用入口：默认 24 dp、取所在组件的 `LocalContentColor`。
 * 装饰性图标必须传 `contentDescription = null`（02 第 11.2 节规则 1）。
 */
@Composable
fun FluxIcon(
    icon: ImageVector,
    contentDescription: String?,
    modifier: Modifier = Modifier,
    tint: Color = FluxTheme.colors.ink,
) {
    Icon(
        imageVector = icon,
        contentDescription = contentDescription,
        modifier = modifier,
        tint = tint,
    )
}
