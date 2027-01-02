// 顶层构建脚本：只声明插件版本，不在这里配置任何模块。
//
// 版本组合（快照日期 2026-10-05，联网核实官方兼容表 developer.android.com/build/releases/gradle-plugin）：
//   * AGP 8.7.2 要求 Gradle ≥ 8.9 → 用 8.9（本机已有该发行版缓存）
//   * Kotlin 2.0.21 自带 Compose 编译器插件（org.jetbrains.kotlin.plugin.compose），
//     不需要再手工指定 composeOptions.kotlinCompilerExtensionVersion
//   * Compose BOM 2024.02.01：把 compose-ui / material3 等版本交给 BOM 统一管理
//   * 所有版本统一在 gradle/libs.versions.toml 管理（FE-00）
plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.android.test) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.compose) apply false
    alias(libs.plugins.kotlin.serialization) apply false
    // FE-00 新增：约定插件 / Hilt / Room 需要的插件在根声明，included build 共享该插件类路径。
    alias(libs.plugins.ksp) apply false
    alias(libs.plugins.hilt) apply false
}

// 聚合任务：`./gradlew checkModuleGraph` 在没有 feature 模块时也能成功执行。
// 每个 feature 模块由 `flux.android.feature` 注册同名检查任务并挂到自己的 check。
tasks.register("checkModuleGraph") {
    group = "verification"
    description = "聚合所有 feature 模块的依赖方向检查（docs/ENGINEERING.md 5.1.4）"
    dependsOn(
        subprojects
            .filter { it.path.startsWith(":feature:") }
            .map { "${it.path}:checkModuleGraph" }
    )
}


// Robolectric resolves its instrumented SDK separately from Gradle dependencies.
val robolectricRepository = providers.environmentVariable("ROBOLECTRIC_REPOSITORY")
subprojects {
    tasks.withType<Test>().configureEach {
        robolectricRepository.orNull?.let { systemProperty("robolectric.dependency.repo.url", it) }
    }
}
