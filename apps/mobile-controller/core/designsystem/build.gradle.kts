// :core:designsystem — 设计令牌与基础组件（Compose）。
// 不依赖 :core:model，组件只收原始类型/自身数据类（docs/ENGINEERING.md 5.1.3）。
import org.jetbrains.kotlin.gradle.tasks.KotlinCompile
import top.qiuli55.flux.buildlogic.GenerateFluxTokensTask

plugins {
    id("flux.android.library")
    id("flux.android.compose")
}

// 令牌生成（docs/ENGINEERING.md 5.6.1）：JSON 是唯一来源，生成 FluxColorTokens.kt。
val generateFluxTokens = tasks.register<GenerateFluxTokensTask>("generateFluxTokens") {
    group = "build"
    description = "从 tokens/design-tokens.json 生成 FluxColorTokens.kt"
    tokenFile.set(layout.projectDirectory.file("tokens/design-tokens.json"))
    outputDir.set(layout.buildDirectory.dir("generated/fluxTokens/kotlin"))
}

android {
    sourceSets.getByName("main").kotlin.srcDir(
        layout.buildDirectory.dir("generated/fluxTokens/kotlin")
    )

    // Compose UI 测试与字体资源测试跑在 JVM（Robolectric）上，需要真实资源。
    testOptions {
        unitTests {
            isIncludeAndroidResources = true
        }
    }
}

// 主源码（含生成目录）编译前先生成令牌。
tasks.withType<KotlinCompile>().configureEach {
    dependsOn(generateFluxTokens)
}

dependencies {
    implementation(project(":core:common"))

    // Compose 基础能力显式声明，避免依赖 material3 的传递范围。
    implementation(libs.androidx.compose.ui.text)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.foundation)
    implementation(libs.androidx.compose.animation.core)
    implementation(libs.androidx.core.ktx)
    implementation(libs.kotlinx.coroutines.android)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.serialization.json)

    // Robolectric + Compose UI 测试：本机无模拟器，UI 语义断言放 JVM。
    testImplementation(platform(libs.androidx.compose.bom))
    testImplementation(libs.androidx.compose.ui.test.junit4)
    testImplementation(libs.androidx.test.ext.junit)
    testImplementation(libs.robolectric)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
    debugImplementation(libs.androidx.compose.ui.tooling)
}
