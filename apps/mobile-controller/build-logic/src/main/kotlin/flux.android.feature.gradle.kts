// `flux.android.feature`：feature 模块约定 = library + compose + Hilt，
// 自动加上 5.1.4 白名单内的默认依赖，并注册 `checkModuleGraph` 检查依赖方向。
import org.gradle.api.artifacts.ProjectDependency
import top.qiuli55.flux.buildlogic.CheckModuleGraphTask

plugins {
    id("flux.android.library")
    id("flux.android.compose")
    id("flux.android.hilt")
}

dependencies {
    // 默认依赖（docs/ENGINEERING.md 5.1.4）。
    add("implementation", project(":core:common"))
    add("implementation", project(":core:model"))
    add("implementation", project(":core:designsystem"))
    add("implementation", project(":core:navigation"))
    add("implementation", project(":core:data"))
    add("implementation", project(":core:config"))
    add("implementation", project(":core:platform"))
}

val checkModuleGraph = tasks.register<CheckModuleGraphTask>("checkModuleGraph") {
    group = "verification"
    description = "检查 feature 模块的依赖白名单（docs/ENGINEERING.md 5.1.4）"
    modulePath.set(project.path)
}

// 依赖声明在本脚本之后的模块 build.gradle.kts 里，等配置阶段结束再收集。
afterEvaluate {
    val projectDependencies = project.configurations
        .flatMap { configuration -> configuration.dependencies }
        .filterIsInstance<ProjectDependency>()
        .map { dependency -> dependency.dependencyProject.path }
        .toSet()
    checkModuleGraph.configure { this.projectDependencies.set(projectDependencies) }
    tasks.named("check") { dependsOn(checkModuleGraph) }
}
