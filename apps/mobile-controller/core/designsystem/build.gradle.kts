// :core:designsystem — 设计令牌与基础组件（Compose）。
// 不依赖 :core:model，组件只收原始类型/自身数据类（docs/ENGINEERING.md 5.1.3）。
plugins {
    id("flux.android.library")
    id("flux.android.compose")
}

dependencies {
    implementation(project(":core:common"))
    testImplementation(libs.junit)
}
