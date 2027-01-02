// :core:platform — Android 系统调用工具（FLAG_SECURE、StrictMode、权限封装）。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    testImplementation(libs.junit)
}
