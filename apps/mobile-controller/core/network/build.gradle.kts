// :core:network — OkHttp 客户端、DTO/API、SSE、脱敏日志。
// 只允许依赖 :core:common 与 :core:security 的 AuthTokenProvider（5.1.3）。
plugins {
    id("flux.android.library")
    // DTO 与 SSE 事件使用 kotlinx.serialization。
    id("org.jetbrains.kotlin.plugin.serialization")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:security"))
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.okhttp)
    implementation(libs.okhttp.sse)

    testImplementation(libs.junit)
    testImplementation(libs.mockwebserver)
    testImplementation(libs.kotlinx.coroutines.test)
    // 解码测试共享 fixtures/api 下的规格样例。
    testImplementation(project(":core:testing"))
}
