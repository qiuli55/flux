import { api } from './client'

export interface PairedBotTarget {
  id: string
  alias: string
  verified: boolean
}

export interface BotLink {
  link_ref: string
  bot_target: PairedBotTarget
  fields: string[]
  expires_at: string
  invite?: string
}

export interface FluxResolvedTask {
  task_id: string
  title: string
  status: string
  source_revision: number
  checks?: { passed: number; total: number }
  summary?: string
}

// Proposed flux_follow_v1 paths. A 404 is reported as an unavailable capability.
export const botLinksApi = {
  targets: () => api.listBotLinkTargets(),
  create: (body: {
    task_id: string
    target_id: string
    fields: string[]
    expires_in: number
    client_request_id: string
  }) => api.createBotLink(body),
  revoke: (linkRef: string) => api.deleteBotLink(linkRef),
  resolve: (openRef: string) => api.resolveBotLink(openRef),
}

export function shareError(error: unknown): string {
  if (error instanceof Error) return error.message
  return '暂时无法读取 Bot 连接，请稍后重试'
}

