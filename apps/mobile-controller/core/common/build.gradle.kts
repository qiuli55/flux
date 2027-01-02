// :core:common — 纯 Kotlin 基础工具（Outcome、调度器、Clock、ID、日志接口）。
// 依赖方向见 docs/ENGINEERING.md 5.1.3：无下游依赖。
plugins {
    id("flux.jvm.library")
}

dependencies {
    testImplementation(libs.junit)
}
