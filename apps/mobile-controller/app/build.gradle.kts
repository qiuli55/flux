import org.gradle.api.artifacts.component.ModuleComponentIdentifier

// app 模块：Flux 手机端（原生 Android，Kotlin + Jetpack Compose）。
//
// 版本说明见根 build.gradle.kts 注释；所有版本号都是固定值，不用动态版本（+）。
plugins {
    alias(libs.plugins.android.application)
    // FE-20 / FE-00-c：官方 keystore 签名门禁（build-logic 约定插件）。
    // release 固定使用官方 jks，绝不回落 debug 签名；只跑 debug/测试时不触发。
    id("flux.android.application")
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

android {
    namespace = "top.qiuli55.flux.mobile"
    compileSdk = 34

    defaultConfig {
        applicationId = "top.qiuli55.flux.mobile"
        minSdk = 26
        targetSdk = 34
        // 手机端已装过实验版 vc9（0.3.0 轻量重写），versionCode 必须跨过 9 才能覆盖安装。
        // 首个将纸间设计系统接入正式启动入口的版本。
        versionCode = 1059
        versionName = "0.9.70"
        testInstrumentationRunner = "androidx.test.ext.junit.AndroidJUnit4"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    // 签名由约定插件 `flux.android.application` 统一处理（FE-20 / FE-00-c）：
    //   * release 固定 signingConfigs.fluxRelease，只用官方 keystore（默认
    //     /home/box/.secrets/flux-dist/flux-a-release.jks，可用 FLUX_KEYSTORE_PATH 覆盖）；
    //   * 口令/别名只从 FLUX_KEYSTORE_PASSWORD / FLUX_KEY_ALIAS / FLUX_KEY_PASSWORD 或
    //     gitignored 的 signing.properties 读取；
    //   * release assemble/bundle/package/sign 任务在 keystore 缺失或口令缺失时构建失败，
    //     绝不回落 debug 签名；debug / 测试 / minifyReleaseWithR8 不触发门禁。
    buildTypes {
        debug {
            isMinifyEnabled = false
            // 沿用约定插件指派的 AGP debug 签名；仅本地/CI 使用，不对外分发。
        }
        release {
            // FE-20：release 开 R8 混淆 + 资源裁剪。
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            // ENGINEERING 5.7：release 只出 arm64-v8a；只影响 release，debug 与测试不受限。
            ndk {
                abiFilters += "arm64-v8a"
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }

    packaging {
        resources.excludes += setOf(
            "/META-INF/{AL2.0,LGPL2.1}",
            "/META-INF/versions/9/previous-compilation-data.bin",
        )
    }

    // Compose UI 测试跑在 JVM（Robolectric）上，需要真实的 Android 资源与 manifest。
    testOptions {
        unitTests {
            isIncludeAndroidResources = true
        }
    }
}

dependencies {
    // 所有版本统一在 gradle/libs.versions.toml 管理。
    implementation(project(":core:designsystem"))
    implementation(project(":core:datastore"))
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.material.icons.extended)
    debugImplementation(libs.androidx.compose.ui.tooling)

    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.androidx.datastore.preferences)

    implementation(libs.okhttp)
    implementation(libs.okhttp.sse)
    implementation(libs.okhttp.logging.interceptor)

    implementation(libs.kotlinx.serialization.json)
    implementation(libs.kotlinx.coroutines.android)

    testImplementation(libs.junit)
    testImplementation(libs.mockwebserver)
    testImplementation(libs.kotlinx.coroutines.test)

    // Compose UI 测试（JVM / Robolectric）：本机没有可用模拟器，且基线工程没有任何
    // androidTest 基础设施，因此把布局断言放在 :app:testDebugUnitTest 里跑。
    // 均为测试期依赖，不进 APK；compose 版本仍由上面的 BOM 统一约束。
    testImplementation(platform(libs.androidx.compose.bom))
    testImplementation(libs.androidx.compose.ui.test.junit4)
    testImplementation(libs.androidx.test.ext.junit)
    testImplementation(libs.robolectric)
    androidTestImplementation(libs.junit)
    androidTestImplementation(libs.androidx.test.ext.junit)
    // createComposeRule 需要一个可装载的 ComponentActivity（仅 debug 变体测试用）。
    debugImplementation(libs.androidx.compose.ui.test.manifest)
}

// 从 Gradle 实际选定的正式版模块核对清单，包含传递依赖和 BOM。
// 许可名称由维护者按上游发布物核对，不能从坐标或供应商名称推断。
val verifyRuntimeLicenses by tasks.registering {
    group = "verification"
    description = "Check Android release dependencies against the packaged license inventory."
    val inventory = layout.projectDirectory.file("src/main/assets/licenses/Android-dependencies.txt")
    val modules = configurations.named("releaseRuntimeClasspath").map { runtime ->
        runtime.incoming.resolutionResult.allComponents.mapNotNull { component ->
            val id = component.id as? ModuleComponentIdentifier ?: return@mapNotNull null
            "${id.group}:${id.module}:${id.version}"
        }.toSortedSet()
    }
    inputs.file(inventory)
    inputs.property("releaseModules", modules)
    doLast {
        val rows = inventory.asFile.readLines().filter { it.isNotBlank() && !it.startsWith("#") }
        val recorded = rows.map { row ->
            val (coordinate, license) = row.split('\t')
            check(license in setOf("Apache-2.0", "BSD-3-Clause")) { "Review license: $row" }
            coordinate
        }.toSet()
        val selected = modules.get()
        check(selected.isNotEmpty() && rows.size == recorded.size && recorded == selected) {
            "Review Android-dependencies.txt. Missing: ${selected - recorded}. Stale: ${recorded - selected}."
        }
        logger.lifecycle("Verified ${selected.size} Android release dependency declarations.")
    }
}

tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    dependsOn(verifyRuntimeLicenses)
}
