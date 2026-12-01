// 约定插件工程：使用 Gradle 自带的 kotlin-dsl。
//
// 预编译脚本插件里的 `plugins { id("...") }` 需要对应插件在 build-logic 的
// 运行时类路径上，因此用 implementation 而不是 compileOnly。
plugins {
    `kotlin-dsl`
}

group = "top.qiuli55.flux.buildlogic"

dependencies {
    implementation(libs.android.gradlePlugin)
    implementation(libs.kotlin.gradlePlugin)
    implementation(libs.compose.compiler.gradlePlugin)
    implementation(libs.ksp.gradlePlugin)
    implementation(libs.hilt.gradlePlugin)

    // FE-20：签名门禁纯函数的 JVM 单测（./gradlew -p build-logic test）。
    testImplementation(libs.junit)
}
