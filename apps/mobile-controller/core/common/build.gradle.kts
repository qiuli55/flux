// :core:common — 纯 Kotlin 基础工具（Outcome、调度器、Clock、ID、日志接口）。
// 依赖方向见 docs/ENGINEERING.md 5.1.3：无下游依赖。
plugins {
    id("flux.jvm.library")
}

dependencies {
    // DispatcherProvider 需要 CoroutineDispatcher（:core:common 仍是纯 JVM 模块）。
    implementation(libs.kotlinx.coroutines.core)
    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
}
