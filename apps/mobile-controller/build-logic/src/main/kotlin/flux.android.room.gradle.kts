// `flux.android.room`：只给 :core:database。
// Room + KSP + SQLCipher；schema 导出到模块内的 schemas/ 目录（入库，供迁移审阅）。
// 约定见 docs/ENGINEERING.md 5.1.1、5.5.3、5.7 第 5 条。
import com.android.build.api.dsl.LibraryExtension
import com.google.devtools.ksp.gradle.KspExtension
import org.gradle.api.artifacts.VersionCatalogsExtension

plugins {
    id("com.google.devtools.ksp")
}

val libs = extensions.getByType<VersionCatalogsExtension>().named("libs")
val schemaDir = layout.projectDirectory.dir("schemas")

extensions.configure<KspExtension> {
    arg("room.schemaLocation", schemaDir.asFile.absolutePath)
}

extensions.configure<LibraryExtension> {
    // 迁移测试需要读取 schema JSON。
    sourceSets.getByName("androidTest").assets.srcDir(schemaDir)
}

dependencies {
    add("implementation", libs.findLibrary("androidx-room-runtime").get())
    add("implementation", libs.findLibrary("androidx-room-ktx").get())
    add("implementation", libs.findLibrary("androidx-sqlite").get())
    add("implementation", libs.findLibrary("sqlcipher-android").get())
    add("ksp", libs.findLibrary("androidx-room-compiler").get())
}
