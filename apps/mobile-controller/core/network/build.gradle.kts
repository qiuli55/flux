// :core:network — OkHttp 客户端、DTO/API、SSE、脱敏日志。
// 只允许依赖 :core:common 与 :core:security 的 AuthTokenProvider（5.1.3）。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:security"))
    testImplementation(libs.junit)
}
