// `flux.android.library`：所有 Android 库模块的统一约定。
// 约定见 docs/ENGINEERING.md 5.1.1：
//   * compileSdk 34、minSdk 26、JDK 17；
//   * namespace = top.qiuli55.flux.mobile + 模块路径（去掉 -，: 换成 .）；
//   * resourcePrefix 由模块名派生（designsystem 用短前缀 ds_）。
import com.android.build.api.dsl.LibraryExtension
import org.jetbrains.kotlin.gradle.dsl.JvmTarget
import org.jetbrains.kotlin.gradle.tasks.KotlinCompile

plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
}

/** 模块路径 → namespace 后缀，例如 :core:design-system → core.designsystem。 */
fun namespaceSuffix(projectPath: String): String =
    projectPath.removePrefix(":")
        .split(":")
        .joinToString(".") { segment -> segment.replace("-", "") }

/** 资源前缀：designsystem 用文档约定的短前缀 ds_，其余取模块名最后一段。 */
fun resourcePrefixFor(projectPath: String): String {
    val lastSegment = projectPath.substringAfterLast(':').replace("-", "")
    return when (lastSegment) {
        "designsystem" -> "ds_"
        else -> "${lastSegment}_"
    }
}

extensions.configure<LibraryExtension> {
    namespace = "top.qiuli55.flux.mobile.${namespaceSuffix(project.path)}"
    compileSdk = 34

    defaultConfig {
        minSdk = 26
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    resourcePrefix = resourcePrefixFor(project.path)
}

tasks.withType<KotlinCompile>().configureEach {
    compilerOptions.jvmTarget.set(JvmTarget.JVM_17)
}
