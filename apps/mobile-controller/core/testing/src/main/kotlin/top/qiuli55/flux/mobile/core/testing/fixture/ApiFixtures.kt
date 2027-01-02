package top.qiuli55.flux.mobile.core.testing.fixture

/**
 * 规格 04 样例夹具读取器。
 *
 * 夹具位于 `:core:testing` 的 `src/main/resources/fixtures/api/`，
 * 供各模块的解码测试通过 `testImplementation(project(":core:testing"))` 共享。
 */
object ApiFixtures {

    /** Flux 后端样例目录。 */
    const val FLUX_BACKEND: String = "fixtures/api/flux-backend"

    /** 账号服务样例目录。 */
    const val ACCOUNT_SERVICE: String = "fixtures/api/account-service"

    /** 读取 Flux 后端样例，例如 `send-message-response.json`。 */
    fun fluxBackend(name: String): String = read("$FLUX_BACKEND/$name")

    /** 读取账号服务样例，例如 `login-token.json`。 */
    fun accountService(name: String): String = read("$ACCOUNT_SERVICE/$name")

    /** 按 classpath 路径读取 UTF-8 文本。 */
    fun read(path: String): String {
        val stream = ApiFixtures::class.java.classLoader?.getResourceAsStream(path)
            ?: error("找不到样例夹具：$path")
        return stream.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }
}
