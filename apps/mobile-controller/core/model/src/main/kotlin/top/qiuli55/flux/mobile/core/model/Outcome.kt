package top.qiuli55.flux.mobile.core.model

// FE-04 基线：仓库接口签名（docs/ENGINEERING.md 5.2.7）需要 Outcome。
// 5.1.2 把 Outcome/错误基类归 :core:common；本段按任务范围不改 :core:common，
// 先放在 :core:model，待 :core:common 提供后迁移（调用方签名不变）。

/** 仓库层结果：成功值或可展示的失败原因。 */
sealed interface Outcome<out T> {
    data class Success<T>(val value: T) : Outcome<T>

    data class Failure(
        val message: String,
        val cause: Throwable? = null,
    ) : Outcome<Nothing>

    companion object {
        fun <T> success(value: T): Outcome<T> = Success(value)

        fun <T> failure(message: String, cause: Throwable? = null): Outcome<T> = Failure(message, cause)
    }
}

fun <T> Outcome<T>.getOrNull(): T? = (this as? Outcome.Success)?.value

inline fun <T, R> Outcome<T>.map(transform: (T) -> R): Outcome<R> = when (this) {
    is Outcome.Success -> Outcome.Success(transform(value))
    is Outcome.Failure -> this
}

inline fun <T, R> Outcome<T>.fold(
    onSuccess: (T) -> R,
    onFailure: (Outcome.Failure) -> R,
): R = when (this) {
    is Outcome.Success -> onSuccess(value)
    is Outcome.Failure -> onFailure(this)
}
