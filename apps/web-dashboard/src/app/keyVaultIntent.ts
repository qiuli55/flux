/**
 * 跨页面的密钥库意图：订阅页「保存 Gemini API Key」先切到设置页，
 * 由设置页取走「打开新增表单并预选供应商」的意图。
 *
 * 与 soloIntent / IDE intent 同一模式：不在同一视图时先排队，目标页挂载后消费。
 */
let pendingProvider: string | null = null;

/** 请求打开密钥库并预选供应商。 */
export function queueKeyVaultProvider(provider: string): void {
  pendingProvider = provider;
}

/** 目标页取走意图（一次性）。 */
export function takeKeyVaultProvider(): string | null {
  const provider = pendingProvider;
  pendingProvider = null;
  return provider;
}
