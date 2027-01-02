// :core:model — 领域模型（纯 Kotlin）。
// 只允许依赖 :core:common（docs/ENGINEERING.md 5.1.3）。
plugins {
    id("flux.jvm.library")
}

dependencies {
    implementation(project(":core:common"))
    testImplementation(libs.junit)
}
