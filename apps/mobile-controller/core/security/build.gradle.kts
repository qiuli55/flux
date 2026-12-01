// :core:security — Keystore、TokenStore、PKCE。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    testImplementation(libs.junit)
    // TokenStore 的 suspend API 用 runBlocking 驱动；软件 CipherBox 不需要 Android 运行时。
    testImplementation(libs.kotlinx.coroutines.test)
}
