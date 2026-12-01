// `flux.android.application`：Android 应用模块的统一约定（FE-20 / FE-00-c）。
//
// 只做一件事：官方 keystore 签名门禁。
//   * release 变体固定使用 signingConfigs.fluxRelease，绝不回落 AGP 默认 debug 签名；
//   * 请求 release 的 assemble / bundle / package / sign 类任务时，keystore 不存在或
//     口令/别名缺失 -> GradleException；
//   * 只跑 debug / 测试 / minifyReleaseWithR8 时不触发门禁。
//
// 口令与别名只从环境变量或 gitignored 的 signing.properties 读取，日志只输出路径与存在性。
import com.android.build.api.dsl.ApplicationExtension
import java.util.Properties
import top.qiuli55.flux.buildlogic.ReleaseSigningGate

plugins {
    id("com.android.application")
}

// signing.properties 永不入库；路径可用 FLUX_SIGNING_PROPERTIES 覆盖。
val signingPropertiesFile = project.rootProject.file(
    System.getenv("FLUX_SIGNING_PROPERTIES")?.takeIf { it.isNotBlank() } ?: "signing.properties"
)
val signingProperties: Map<String, String> =
    if (signingPropertiesFile.isFile) {
        Properties().apply {
            signingPropertiesFile.inputStream().use { load(it) }
        }.entries.associate { entry -> entry.key.toString() to entry.value.toString() }
    } else {
        emptyMap()
    }

val signingInputs = ReleaseSigningGate.resolve(
    environment = System.getenv(),
    signingProperties = signingProperties,
    keystoreExists = { path -> project.rootProject.file(path).isFile },
)

logger.lifecycle(
    "[FluxUx] release 签名门禁：keystore ${if (signingInputs.keystoreExists) "已找到" else "未找到"}" +
        "（${signingInputs.keystorePath}）"
)

extensions.configure<ApplicationExtension> {
    signingConfigs {
        create("fluxRelease") {
            // 路径即使暂时不存在也固定指向官方 jks；绝不改成 debug keystore。
            storeFile = project.rootProject.file(signingInputs.keystorePath)
            storePassword = signingInputs.storePassword
            keyAlias = signingInputs.keyAlias
            keyPassword = signingInputs.keyPassword
        }
    }
    val debugSigning = signingConfigs.getByName("debug")
    val releaseSigning = signingConfigs.getByName("fluxRelease")
    buildTypes {
        getByName("debug") {
            // debug 仅用于本地/CI 调试，允许 AGP 的 debug 签名。
            signingConfig = debugSigning
        }
        getByName("release") {
            // release 的唯一签名源；找不到官方 keystore 时由下面的门禁让构建失败。
            signingConfig = releaseSigning
        }
    }
}

gradle.taskGraph.whenReady {
    val releaseDistributionTasks = allTasks
        .map { task -> task.path }
        .filter { path -> ReleaseSigningGate.isReleaseDistributionTask(path) }
    if (releaseDistributionTasks.isNotEmpty()) {
        logger.lifecycle(
            "[FluxUx] release 签名门禁触发：${releaseDistributionTasks.sorted().joinToString()}"
        )
        ReleaseSigningGate.requireReady(signingInputs)
    }
}
