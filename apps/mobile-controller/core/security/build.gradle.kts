// :core:security — Keystore、TokenStore、PKCE。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    testImplementation(libs.junit)
}
