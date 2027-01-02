// :core:database — Room + SQLCipher：FluxDatabase、实体与 DAO、迁移与 schema。
plugins {
    id("flux.android.library")
    id("flux.android.room")
}

android {
    defaultConfig {
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    testOptions {
        unitTests {
            // Room / Robolectric DAO 测试需要 Android 资源与 manifest。
            isIncludeAndroidResources = true
        }
    }
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:security"))

    testImplementation(libs.junit)
    testImplementation(libs.robolectric)
    testImplementation(libs.kotlinx.coroutines.test)

    // 迁移测试骨架（src/androidTest，本段不运行）：MigrationTestHelper 在 room-testing。
    androidTestImplementation(libs.androidx.room.testing)
    androidTestImplementation(libs.androidx.test.ext.junit)
    androidTestImplementation(libs.androidx.test.runner)
}
