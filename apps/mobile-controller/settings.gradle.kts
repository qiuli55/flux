// Flux 手机端（原生 Android）的 Gradle 设置。
// 依赖仓库：Google Maven（AGP / AndroidX）+ Maven Central（OkHttp / kotlinx）。
pluginManagement {
    // FE-00：约定插件（build-logic included build）。
    includeBuild("build-logic")
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "flux-mobile"

// 旧 :app 保持不变；新增 :core:* 骨架与 :benchmark。
// feature 模块按 docs/ENGINEERING.md 5.1.2 在后续 FE 中创建，本次不建。
include(
    ":app",
    ":benchmark",
    ":core:common",
    ":core:model",
    ":core:platform",
    ":core:designsystem",
    ":core:navigation",
    ":core:network",
    ":core:database",
    ":core:datastore",
    ":core:security",
    ":core:config",
    ":core:data",
    ":core:testing",
)
