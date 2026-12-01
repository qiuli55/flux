package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.json.Json

/**
 * 全包统一的 JSON 配置（04 第 18.1 节）：
 *
 * * `ignoreUnknownKeys = true`：服务端新增字段不崩溃；
 * * `explicitNulls = false`：序列化时省略 null 字段；
 * * `isLenient = true`：容忍个别非严格 JSON。
 */
@OptIn(ExperimentalSerializationApi::class)
object FluxJson {

    val default: Json = Json {
        ignoreUnknownKeys = true
        explicitNulls = false
        isLenient = true
        encodeDefaults = true
    }
}
