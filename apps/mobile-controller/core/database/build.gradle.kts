// :core:database — Room + SQLCipher；本次只配置插件与 schema 目录，实体由 FE-04 迁移。
plugins {
    id("flux.android.library")
    id("flux.android.room")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:security"))
    testImplementation(libs.junit)
}
