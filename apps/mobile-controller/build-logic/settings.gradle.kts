// build-logic：FE-00 约定插件（included build）。
// 只放构建逻辑，不放业务代码；插件实现见 src/main/kotlin/flux.*.gradle.kts。
pluginManagement {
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
    // 复用仓库根的唯一版本目录，避免 build-logic 里再写一遍版本。
    versionCatalogs {
        create("libs") {
            from(files("../gradle/libs.versions.toml"))
        }
    }
}

rootProject.name = "build-logic"
