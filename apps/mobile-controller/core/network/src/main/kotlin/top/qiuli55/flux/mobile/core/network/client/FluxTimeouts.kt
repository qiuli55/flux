package top.qiuli55.flux.mobile.core.network.client

/** OkHttp 超时（04 第 1.2 节，与参考客户端一致）。 */
object FluxTimeouts {
    /** 连接超时。 */
    const val CONNECT_MILLIS: Long = 15_000

    /** 普通请求读取超时。 */
    const val READ_MILLIS: Long = 120_000

    /** 普通请求写入超时。 */
    const val WRITE_MILLIS: Long = 30_000

    /** 上传附件的读写超时。 */
    const val UPLOAD_MILLIS: Long = 180_000

    /** 停止这一轮（cancel）的读取超时（03 第 2.3 节）。 */
    const val CANCEL_READ_MILLIS: Long = 30_000

    /** SSE 不设读取超时，由心跳看门狗判定断开。 */
    const val SSE_READ_MILLIS: Long = 0
}
