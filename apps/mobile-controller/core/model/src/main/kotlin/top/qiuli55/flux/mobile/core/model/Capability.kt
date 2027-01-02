package top.qiuli55.flux.mobile.core.model

/**
 * 功能入口的能力分级（docs/ENGINEERING.md 5.2.7）。
 *
 * 首版云端不提供 Agent 和模型，所有需要模型的执行都在用户电脑上完成。
 */
enum class Capability {
    /** 不需要电脑、不需要模型：电脑离线（甚至手机离网）也能用。 */
    LOCAL,

    /** 需要模型或电脑上的数据：电脑不在线时照常提交进队列，电脑上线后执行。 */
    NEEDS_COMPUTER,
}
