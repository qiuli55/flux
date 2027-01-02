package top.qiuli55.flux.buildlogic

import org.gradle.api.DefaultTask
import org.gradle.api.GradleException
import org.gradle.api.provider.Property
import org.gradle.api.provider.SetProperty
import org.gradle.api.tasks.Input
import org.gradle.api.tasks.TaskAction

/**
 * FE-00：feature 模块依赖方向检查（docs/ENGINEERING.md 5.1.3 / 5.1.4）。
 *
 * 禁止：
 *   * 依赖非 `-api` 的 `:feature:*`（功能模块之间不能互相依赖）；
 *   * 直接依赖 `:core:network`、`:core:database`、`:core:datastore`
 *     （只能经 `:core:data` 的仓库接口拿领域类型）。
 */
abstract class CheckModuleGraphTask : DefaultTask() {

    @get:Input
    abstract val modulePath: Property<String>

    @get:Input
    abstract val projectDependencies: SetProperty<String>

    @TaskAction
    fun check() {
        val forbidden = projectDependencies.get().filter { dependency ->
            dependency in FORBIDDEN_CORE ||
                (dependency.startsWith(":feature:") && !dependency.endsWith("-api"))
        }
        if (forbidden.isNotEmpty()) {
            throw GradleException(
                "${modulePath.get()} 依赖了白名单外的模块：${forbidden.sorted().joinToString()}。" +
                    " feature 模块只能依赖 :feature:*-api 与 :core:* 白名单，详见 docs/ENGINEERING.md 5.1.4。"
            )
        }
    }

    private companion object {
        val FORBIDDEN_CORE = setOf(":core:network", ":core:database", ":core:datastore")
    }
}
