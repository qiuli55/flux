// `flux.android.hilt`：Hilt + KSP（已裁定用 KSP，不用 kapt）。
// 约定见 docs/ENGINEERING.md 5.1.1 第 5 条。
import org.gradle.api.artifacts.VersionCatalogsExtension

plugins {
    id("com.google.devtools.ksp")
    id("com.google.dagger.hilt.android")
}

val libs = extensions.getByType<VersionCatalogsExtension>().named("libs")

dependencies {
    add("implementation", libs.findLibrary("hilt-android").get())
    add("ksp", libs.findLibrary("hilt-compiler").get())
}
