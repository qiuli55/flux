// :core:testing — 测试夹具（假仓库、MockWebServer 样例、测试 DI 模块）。
// 其他模块以 testImplementation 消费；本次只搭骨架。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:model"))
    // 假 DispatcherProvider 需要 CoroutineDispatcher。
    implementation(libs.kotlinx.coroutines.core)
    testImplementation(libs.junit)
}
