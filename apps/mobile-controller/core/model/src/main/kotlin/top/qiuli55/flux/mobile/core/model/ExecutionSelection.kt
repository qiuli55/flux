package top.qiuli55.flux.mobile.core.model

/**
 * 一次请求使用的执行设置（05 第 2.3 节）。
 *
 * 四项一起构成选择，不能只记模型显示名：Agent、来源（账号/密钥栏）、模型、思考档位。
 * 完整目录模型（[ExecutionAgent]、[ExecutionSource] 等）留到 FE-08 段，本段只保留
 * Conversation / Message 引用所需的最小选择。
 */
data class ExecutionSelection(
    val agent: ExecutionAgentKey,
    /** null 表示尚未选择（03 第 7.3 节「未配置」）。 */
    val sourceId: String?,
    val modelId: String?,
    /** Toggle：「on」/「off」；Levels：档位 id；None：null。 */
    val thinking: String?,
)

/** 执行 Agent 的稳定键。 */
enum class ExecutionAgentKey {
    CLAUDE,
    CODEX,
    OPENCODE,
    CURSOR,
    ANTIGRAVITY,
}
