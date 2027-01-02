// :core:testing — 测试夹具（假仓库、MockWebServer 样例、测试 DI 模块）。
// 其他模块以 testImplementation 消费；本段只加 FE-04 的假仓库。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:model"))
    implementation(project(":core:data"))
    // 假 DispatcherProvider 需要 CoroutineDispatcher。
    implementation(libs.kotlinx.coroutines.core)
    testImplementation(libs.junit)
}
