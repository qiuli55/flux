// :core:config — 远程配置、功能开关、调试设置。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:datastore"))
    testImplementation(libs.junit)
}
