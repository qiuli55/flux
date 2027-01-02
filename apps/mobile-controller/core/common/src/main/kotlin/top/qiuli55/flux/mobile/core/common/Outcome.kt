package top.qiuli55.flux.mobile.core.common

/**
 * 一次操作的结果：成功时携带值，失败时携带结构化错误。
 *
 * 网络层、仓库层统一用 [Outcome] 表达可预期失败，不用异常穿过模块边界；
 * 只有编程错误（参数非法等）才抛异常。
 */
sealed interface Outcome<out T> {

    /** 成功。 */
    data class Success<T>(val value: T) : Outcome<T>

    /** 失败；错误类型见 [FluxError]。 */
    data class Failure(val error: FluxError) : Outcome<Nothing>

    val isSuccess: Boolean get() = this is Success

    val isFailure: Boolean get() = this is Failure

    /** 成功时返回值，失败时返回 null。 */
    fun getOrNull(): T? = (this as? Success)?.value

    /** 失败时返回错误，成功时返回 null。 */
    fun errorOrNull(): FluxError? = (this as? Failure)?.error
}

/** 映射成功值；失败原样传递。 */
inline fun <T, R> Outcome<T>.map(transform: (T) -> R): Outcome<R> = when (this) {
    is Outcome.Success -> Outcome.Success(transform(value))
    is Outcome.Failure -> this
}

/** 映射错误；成功原样传递。 */
inline fun <T> Outcome<T>.mapError(transform: (FluxError) -> FluxError): Outcome<T> = when (this) {
    is Outcome.Success -> this
    is Outcome.Failure -> Outcome.Failure(transform(error))
}

/** 成功时返回值，失败时用 [fallback] 计算兜底值。 */
inline fun <T> Outcome<T>.getOrElse(fallback: (FluxError) -> T): T = when (this) {
    is Outcome.Success -> value
    is Outcome.Failure -> fallback(error)
}

/** 成功时返回值，失败时返回 [default]。 */
fun <T> Outcome<T>.getOrDefault(default: T): T = getOrNull() ?: default

/** 成功时执行 [action]，返回自身，便于链式调用。 */
inline fun <T> Outcome<T>.onSuccess(action: (T) -> Unit): Outcome<T> {
    if (this is Outcome.Success) action(value)
    return this
}

/** 失败时执行 [action]，返回自身，便于链式调用。 */
inline fun <T> Outcome<T>.onFailure(action: (FluxError) -> Unit): Outcome<T> {
    if (this is Outcome.Failure) action(error)
    return this
}

/** 成功时返回值，失败时抛出 [FluxException]（供确实需要异常的边界使用）。 */
fun <T> Outcome<T>.getOrThrow(): T = when (this) {
    is Outcome.Success -> value
    is Outcome.Failure -> throw FluxException(error)
}

/** 把 [FluxError] 包成异常；只在无法返回 [Outcome] 的边界使用。 */
class FluxException(val error: FluxError) : Exception(error.message)

/** 构造成功结果。 */
fun <T> successOf(value: T): Outcome<T> = Outcome.Success(value)

/** 构造失败结果。 */
fun <T> failureOf(error: FluxError): Outcome<T> = Outcome.Failure(error)
