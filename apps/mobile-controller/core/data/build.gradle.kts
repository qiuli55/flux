// :core:data — 仓库接口与实现（FE-04 框架）。
//
// 按 docs/ENGINEERING.md 5.1.3，:core:data 是唯一允许同时依赖
// network / database / datastore 的业务层。
plugins {
    id("flux.android.library")
}

dependencies {
    implementation(project(":core:common"))
    implementation(project(":core:model"))
    implementation(project(":core:network"))
    implementation(project(":core:database"))
    implementation(project(":core:datastore"))
    implementation(project(":core:security"))
    implementation(project(":core:config"))

    // 公共签名暴露 Flow，下游模块需要协程类型，因此用 api 而不是 implementation。
    api(libs.kotlinx.coroutines.core)

    testImplementation(libs.junit)
}
