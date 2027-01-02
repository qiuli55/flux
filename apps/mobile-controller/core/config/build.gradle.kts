// :core:config — 远程配置、功能开关、调试设置。
plugins {
    id("flux.android.library")
    // client_config 是 JSON；用 kotlinx.serialization 在纯 JVM 单测中解析。
    alias(libs.plugins.kotlin.serialization)
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:datastore"))
    implementation(libs.kotlinx.serialization.json)
    testImplementation(libs.junit)
}
