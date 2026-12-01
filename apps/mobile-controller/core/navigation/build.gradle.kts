// :core:navigation — 路由表、FeatureEntry、导航宿主 API（Compose）。
plugins {
    id("flux.android.library")
    id("flux.android.compose")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:model"))
    implementation(project(":core:designsystem"))
    testImplementation(libs.junit)
}
