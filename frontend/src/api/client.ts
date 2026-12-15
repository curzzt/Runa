import type {
  AccountMeResponse,
  AccountProfile,
  Approval,
  AuditLogRecord,
  AuthTokenResponse,
  ChatMessage,
  DeviceNode,
  InjectionScanResult,
  MemorySnapshot,
  MonitorTriggerResult,
  MuseArtifact,
  MuseBriefingResult,
  MuseIdeaItem,
  MuseSoulConfig,
  PriceQuote,
  QuoteComparisonGroup,
  QuotesBundle,
  ReconcileResponse,
  ScheduledMonitor,
  SkillRecord,
  SystemConfig,
  SystemHealth,
  TaskDetail,
  TaskSummary,
  WeChatChannelSlot,
  WeChatPairingStatus,
  WeComStatus,
} from '../types/runa'

const AUTH_TOKEN_STORAGE_KEY = 'runa_auth_token'

export function getAuthToken(): string | null {
  try {
    return typeof window !== 'undefined'
      ? window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY)
      : null
  } catch {
    return null
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (typeof window === 'undefined') return
    if (token && token.trim()) {
      window.localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token.trim())
    } else {
      window.localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY)
    }
  } catch {
    // ignore storage errors in restricted contexts
  }
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

function isRecord(val: unknown): val is Record<string, unknown> {
  return typeof val === 'object' && val !== null && !Array.isArray(val)
}

function unwrapList<T>(raw: unknown, candidateKeys: string[]): T[] {
  if (Array.isArray(raw)) {
    return raw as T[]
  }
  if (isRecord(raw)) {
    for (const k of candidateKeys) {
      if (Array.isArray(raw[k])) {
        return raw[k] as T[]
      }
    }
    if (Array.isArray(raw.items)) {
      return raw.items as T[]
    }
    if (Array.isArray(raw.data)) {
      return raw.data as T[]
    }
  }
  return []
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const headers = new Headers(init?.headers)
  const token = getAuthToken()
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(path, {
    ...init,
    headers,
  })
  const text = await res.text()
  let parsed: unknown = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = text
    }
  }
  if (!res.ok) {
    let code = `HTTP_${res.status}`
    let message = `请求失败 (${res.status})`
    if (isRecord(parsed)) {
      if (isRecord(parsed.error)) {
        code = String(parsed.error.code ?? code)
        message = String(parsed.error.message ?? message)
      } else if (typeof parsed.detail === 'string') {
        message = parsed.detail
      } else if (isRecord(parsed.detail)) {
        code = String(parsed.detail.code ?? code)
        message = String(parsed.detail.message ?? JSON.stringify(parsed.detail))
      } else if (Array.isArray(parsed.detail)) {
        message = parsed.detail
          .map((d) => (isRecord(d) ? `${String(d.loc ?? '')}: ${String(d.msg ?? '')}` : String(d)))
          .join('; ')
      } else if (typeof parsed.message === 'string') {
        message = parsed.message
      }
    }
    throw new ApiError(res.status, code, message)
  }
  return parsed as T
}

export const runaApi = {
  async getHealth(): Promise<SystemHealth> {
    return requestJson<SystemHealth>('/api/v1/system/health')
  },

  async getConfig(): Promise<SystemConfig> {
    return requestJson<SystemConfig>('/api/v1/system/config')
  },

  async updateConfig(payload: {
    engineType: 'builtin' | 'openai'
    llm_base_url: string
    llm_model: string
    llm_api_key?: string
    llm_thinking_enabled?: boolean
    llm_reasoning_effort?: 'low' | 'high' | 'max'
  }): Promise<SystemConfig> {
    const candidateModes =
      payload.engineType === 'builtin'
        ? ['fallback', 'builtin', 'deterministic', 'auto']
        : ['openai', 'openai_compatible', 'auto']

    let lastErr: unknown = null
    for (const mode of candidateModes) {
      try {
        const body: Record<string, unknown> = {
          planner_mode: mode,
          llm_base_url: payload.llm_base_url.trim() || 'https://api.deepseek.com/v1',
          llm_model: payload.llm_model.trim() || 'deepseek-flash',
        }
        if (payload.llm_thinking_enabled !== undefined) {
          body.llm_thinking_enabled = payload.llm_thinking_enabled
        }
        if (payload.llm_reasoning_effort !== undefined) {
          body.llm_reasoning_effort = payload.llm_reasoning_effort
        }
        if (payload.engineType === 'builtin') {
          body.llm_api_key = ''
        } else if (payload.llm_api_key !== undefined && payload.llm_api_key.trim() !== '') {
          body.llm_api_key = payload.llm_api_key.trim()
        }
        return await requestJson<SystemConfig>('/api/v1/system/config', {
          method: 'PUT',
          body: JSON.stringify(body),
        })
      } catch (err) {
        lastErr = err
        if (!(err instanceof ApiError && err.status === 422)) {
          throw err
        }
      }
    }
    throw lastErr
  },

  async getWeChatMessages(limit = 80, conversationId?: string): Promise<ChatMessage[]> {
    const qs = new URLSearchParams({ limit: String(limit) })
    if (conversationId) qs.set('conversation_id', conversationId)
    const raw = await requestJson<unknown>(`/api/v1/wechat/messages?${qs.toString()}`)
    return unwrapList<ChatMessage>(raw, ['messages', 'chat_messages'])
  },

  async sendWeChatMessage(payload: {
    content: string
    sender_id?: string
    conversation_id?: string
    msg_type?: string
    fault_injection?: string | null
  }): Promise<{
    inbound_message?: ChatMessage
    ack_message?: ChatMessage
    task_id?: string | null
    task_status?: string | null
  }> {
    return requestJson('/api/v1/wechat/messages', {
      method: 'POST',
      body: JSON.stringify({
        sender_id: payload.sender_id,
        conversation_id: payload.conversation_id,
        msg_type: payload.msg_type ?? 'TEXT',
        content: payload.content,
        fault_injection: payload.fault_injection ?? null,
      }),
    })
  },

  async streamWeChatMessage(
    payload: {
      content: string
      sender_id?: string
      conversation_id?: string
      msg_type?: string
      fault_injection?: string | null
    },
    handlers?: {
      onInbound?: (msg: ChatMessage) => void
      onDelta?: (delta: string, accumulated: string) => void
    },
  ): Promise<{
    inbound_message?: ChatMessage
    outbound_messages?: ChatMessage[]
    reply_text?: string
    task_id?: string | null
    task_status?: string | null
  }> {
    const streamHeaders: Record<string, string> = {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    }
    const token = getAuthToken()
    if (token) {
      streamHeaders.Authorization = `Bearer ${token}`
    }
    const res = await fetch('/api/v1/wechat/messages/stream', {
      method: 'POST',
      headers: streamHeaders,
      body: JSON.stringify({
        sender_id: payload.sender_id,
        conversation_id: payload.conversation_id,
        msg_type: payload.msg_type ?? 'TEXT',
        content: payload.content,
        fault_injection: payload.fault_injection ?? null,
      }),
    })

    if (!res.ok || !res.body) {
      return this.sendWeChatMessage(payload)
    }

    const reader = res.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''
    let donePayload: {
      inbound_message?: ChatMessage
      outbound_messages?: ChatMessage[]
      reply_text?: string
      task_id?: string | null
      task_status?: string | null
    } = {}

    const processFrame = (rawFrame: string) => {
      const lines = rawFrame.split(/\r?\n/)
      let eventName = 'message'
      const dataLines: string[] = []
      for (const ln of lines) {
        if (ln.startsWith('event:')) {
          eventName = ln.slice(6).trim()
        } else if (ln.startsWith('data:')) {
          dataLines.push(ln.slice(5).trim())
        }
      }
      if (dataLines.length === 0) return
      try {
        const parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
        if (eventName === 'inbound' && isRecord(parsed.inbound_message)) {
          handlers?.onInbound?.(parsed.inbound_message as unknown as ChatMessage)
        } else if (eventName === 'delta') {
          const d = typeof parsed.delta === 'string' ? parsed.delta : ''
          const acc = typeof parsed.accumulated === 'string' ? parsed.accumulated : ''
          handlers?.onDelta?.(d, acc)
        } else if (eventName === 'done') {
          donePayload = {
            inbound_message: isRecord(parsed.inbound_message)
              ? (parsed.inbound_message as unknown as ChatMessage)
              : undefined,
            outbound_messages: Array.isArray(parsed.outbound_messages)
              ? (parsed.outbound_messages as ChatMessage[])
              : undefined,
            reply_text:
              typeof parsed.reply_text === 'string' ? parsed.reply_text : undefined,
            task_id:
              typeof parsed.task_id === 'string' ? parsed.task_id : null,
            task_status:
              typeof parsed.task_status === 'string' ? parsed.task_status : null,
          }
        }
      } catch {
        // Ignore malformed SSE comment/heartbeat frames
      }
    }

    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let sepIdx = buffer.indexOf('\n\n')
      while (sepIdx !== -1) {
        const frame = buffer.slice(0, sepIdx).trim()
        buffer = buffer.slice(sepIdx + 2)
        if (frame) processFrame(frame)
        sepIdx = buffer.indexOf('\n\n')
      }
    }
    buffer += decoder.decode()
    if (buffer.trim()) {
      processFrame(buffer.trim())
    }

    return donePayload
  },

  async getWeChatPairing(): Promise<WeChatPairingStatus> {
    return requestJson<WeChatPairingStatus>('/api/v1/wechat/pairing')
  },

  async updateWeChatPairing(
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
    account_alias = 'wxid_runa_owner_01',
  ): Promise<WeChatPairingStatus> {
    return requestJson<WeChatPairingStatus>('/api/v1/wechat/pairing', {
      method: 'POST',
      body: JSON.stringify({ action, account_alias }),
    })
  },

  async getWeComStatus(): Promise<WeComStatus> {
    return requestJson<WeComStatus>('/api/v1/wechat/wecom/status')
  },

  async updateWeComConfig(payload: {
    wecom_enabled?: boolean
    wecom_corp_id?: string
    wecom_agent_id?: string
    wecom_corp_secret?: string
    wecom_token?: string
    wecom_encoding_aes_key?: string
    wecom_allowed_users?: string
    wecom_default_to_user?: string
  }): Promise<WeComStatus> {
    return requestJson<WeComStatus>('/api/v1/wechat/wecom/config', {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  async testWeComPush(payload?: {
    to_user?: string
    message?: string
  }): Promise<{ sent: boolean; to_user?: string; chunks?: number }> {
    return requestJson('/api/v1/wechat/wecom/test-push', {
      method: 'POST',
      body: JSON.stringify(payload ?? {}),
    })
  },

  async listTasks(limit = 30): Promise<TaskSummary[]> {
    const raw = await requestJson<unknown>(`/api/v1/tasks?limit=${limit}&offset=0`)
    return unwrapList<TaskSummary>(raw, ['tasks'])
  },

  async createTask(payload: {
    raw_input: string
    source_channel?: string
    sender_id?: string
    budget_limit_cny?: number | null
    fault_injection?: string | null
  }): Promise<TaskSummary> {
    return requestJson<TaskSummary>('/api/v1/tasks', {
      method: 'POST',
      body: JSON.stringify({
        raw_input: payload.raw_input,
        source_channel: payload.source_channel ?? 'WEB_CONSOLE',
        sender_id: payload.sender_id ?? 'console_owner',
        ...(payload.budget_limit_cny != null
          ? { budget_limit_cny: payload.budget_limit_cny }
          : {}),
        fault_injection: payload.fault_injection ?? null,
      }),
    })
  },

  async getTaskDetail(taskId: string): Promise<TaskDetail> {
    const raw = await requestJson<Record<string, unknown>>(
      `/api/v1/tasks/${encodeURIComponent(taskId)}`,
    )
    const base = (isRecord(raw.task) ? raw.task : raw) as unknown as TaskDetail
    return {
      ...base,
      steps: Array.isArray(raw.steps)
        ? (raw.steps as TaskDetail['steps'])
        : Array.isArray(base.steps)
          ? base.steps
          : [],
      quotes: Array.isArray(raw.quotes)
        ? (raw.quotes as TaskDetail['quotes'])
        : Array.isArray(base.quotes)
          ? base.quotes
          : [],
      approvals: Array.isArray(raw.approvals)
        ? (raw.approvals as TaskDetail['approvals'])
        : Array.isArray(base.approvals)
          ? base.approvals
          : [],
      external_orders: Array.isArray(raw.external_orders)
        ? (raw.external_orders as TaskDetail['external_orders'])
        : Array.isArray(base.external_orders)
          ? base.external_orders
          : [],
      recent_audit_logs: Array.isArray(raw.recent_audit_logs)
        ? (raw.recent_audit_logs as TaskDetail['recent_audit_logs'])
        : Array.isArray(base.recent_audit_logs)
          ? base.recent_audit_logs
          : [],
    }
  },

  async cancelTask(taskId: string, reason = '用户主动取消任务'): Promise<unknown> {
    return requestJson(`/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    })
  },

  async reconcileTask(
    taskId: string,
    simulate_upstream_outcome: 'AUTO' | 'FOUND_CONFIRMED' | 'NOT_CREATED' = 'AUTO',
  ): Promise<ReconcileResponse> {
    return requestJson<ReconcileResponse>(
      `/api/v1/tasks/${encodeURIComponent(taskId)}/reconcile`,
      {
        method: 'POST',
        body: JSON.stringify({ simulate_upstream_outcome }),
      },
    )
  },

  async resolveHumanTakeover(
    taskId: string,
    resolution: 'RESUME_RETRY' | 'DEGRADE_PUBLIC' | 'PAYMENT_CONFIRMED' | 'ABORT_TASK',
    options?: { updated_node_id?: string | null; note?: string },
  ): Promise<unknown> {
    try {
      return await requestJson(
        `/api/v1/tasks/${encodeURIComponent(taskId)}/human-resolve`,
        {
          method: 'POST',
          body: JSON.stringify({
            resolution,
            updated_node_id: options?.updated_node_id ?? null,
            payment_reference: null,
            note:
              options?.note ??
              (resolution === 'DEGRADE_PUBLIC'
                ? '降级使用公开牌价继续完成同规格比价'
                : '已在隔离浏览器 Profile 恢复会话授权并继续执行'),
          }),
        },
      )
    } catch (err) {
      if (resolution === 'DEGRADE_PUBLIC' && err instanceof ApiError && err.status === 422) {
        return requestJson(
          `/api/v1/tasks/${encodeURIComponent(taskId)}/human-resolve`,
          {
            method: 'POST',
            body: JSON.stringify({
              resolution: 'RESUME_RETRY',
              updated_node_id: options?.updated_node_id ?? null,
              payment_reference: null,
              note: 'DEGRADE_PUBLIC: 降级使用公开牌价继续完成比价',
            }),
          },
        )
      }
      throw err
    }
  },

  async crystallizeSkill(
    taskId: string,
    payload: {
      slug: string
      name: string
      version: string
      description: string
    },
  ): Promise<SkillRecord> {
    return requestJson<SkillRecord>(
      `/api/v1/tasks/${encodeURIComponent(taskId)}/crystallize-skill`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    )
  },

  async listApprovals(taskId?: string): Promise<Approval[]> {
    const qs = taskId ? `?task_id=${encodeURIComponent(taskId)}` : ''
    const raw = await requestJson<unknown>(`/api/v1/approvals${qs}`)
    return unwrapList<Approval>(raw, ['approvals'])
  },

  async decideApproval(
    approval: Approval,
    decision: 'APPROVE' | 'REJECT',
    channel: 'WECHAT' | 'WEB_CONSOLE',
    allow_budget_override = false,
  ): Promise<unknown> {
    return requestJson(
      `/api/v1/approvals/${encodeURIComponent(approval.id)}/decide`,
      {
        method: 'POST',
        body: JSON.stringify({
          decision,
          expected_params_hash: approval.params_hash,
          approval_nonce: approval.approval_nonce,
          decision_channel: channel,
          decision_by:
            channel === 'WECHAT' ? 'wxid_runa_owner_01' : 'console_owner',
          allow_budget_override,
          decision_note:
            decision === 'APPROVE'
              ? '本人核验绑定参数哈希与预算无误，批准执行锁单'
              : '本人驳回本次交易审批',
        }),
      },
    )
  },

  async getQuotes(taskId?: string | null): Promise<QuotesBundle> {
    const qs = taskId ? `?task_id=${encodeURIComponent(taskId)}` : ''
    const raw = await requestJson<unknown>(`/api/v1/quotes${qs}`)
    if (Array.isArray(raw)) {
      return {
        total: raw.length,
        uncovered_sources: [],
        comparison_groups: [],
        quotes: raw as PriceQuote[],
      }
    }
    if (isRecord(raw)) {
      const groups = Array.isArray(raw.comparison_groups)
        ? (raw.comparison_groups as QuoteComparisonGroup[])
        : []
      const directQuotes = Array.isArray(raw.quotes)
        ? (raw.quotes as PriceQuote[])
        : Array.isArray(raw.items)
          ? (raw.items as PriceQuote[])
          : []
      const map = new Map<string, PriceQuote>()
      for (const q of directQuotes) {
        if (q?.id) map.set(q.id, q)
      }
      for (const g of groups) {
        if (Array.isArray(g?.quotes)) {
          for (const q of g.quotes) {
            if (q?.id && !map.has(q.id)) {
              map.set(q.id, q)
            }
          }
        }
      }
      const merged = Array.from(map.values())
      return {
        total: typeof raw.total === 'number' ? raw.total : merged.length,
        uncovered_sources: Array.isArray(raw.uncovered_sources)
          ? (raw.uncovered_sources as string[])
          : [],
        comparison_groups: groups,
        quotes: merged,
      }
    }
    return {
      total: 0,
      uncovered_sources: [],
      comparison_groups: [],
      quotes: [],
    }
  },

  async listNodes(): Promise<DeviceNode[]> {
    const raw = await requestJson<unknown>('/api/v1/nodes')
    return unwrapList<DeviceNode>(raw, ['nodes', 'device_nodes'])
  },

  async toggleNodeSession(
    nodeId: string,
    action: 'AUTHORIZE' | 'EXPIRE_SESSION' | 'TRIGGER_CAPTCHA_LOCK' | 'REVOKE',
    platform_scopes: string[],
    reason: string,
  ): Promise<DeviceNode> {
    return requestJson<DeviceNode>(
      `/api/v1/nodes/${encodeURIComponent(nodeId)}/toggle-session`,
      {
        method: 'POST',
        body: JSON.stringify({
          action,
          platform_scopes,
          reason,
        }),
      },
    )
  },

  async listSkills(): Promise<SkillRecord[]> {
    const raw = await requestJson<unknown>('/api/v1/skills')
    return unwrapList<SkillRecord>(raw, ['skills'])
  },

  async executeSkill(
    skillId: string,
    inputs: Record<string, unknown>,
  ): Promise<{ skill_id?: string; task_id?: string; status?: string }> {
    return requestJson(`/api/v1/skills/${encodeURIComponent(skillId)}/execute`, {
      method: 'POST',
      body: JSON.stringify({
        inputs,
        source_channel: 'WEB_CONSOLE',
      }),
    })
  },

  async listMonitors(): Promise<ScheduledMonitor[]> {
    const raw = await requestJson<unknown>('/api/v1/monitors')
    return unwrapList<ScheduledMonitor>(raw, ['monitors', 'scheduled_monitors'])
  },

  async createMonitor(payload: {
    name: string
    monitor_type?: string
    cron_expr?: string
    target_criteria_json: Record<string, unknown>
    notify_channel?: string
    auto_create_approval?: boolean
  }): Promise<ScheduledMonitor> {
    return requestJson<ScheduledMonitor>('/api/v1/monitors', {
      method: 'POST',
      body: JSON.stringify({
        name: payload.name,
        monitor_type: payload.monitor_type ?? 'LOW_PRICE_ALERT',
        cron_expr: payload.cron_expr ?? '0 0/15 * * * ?',
        target_criteria_json: payload.target_criteria_json,
        notify_channel: payload.notify_channel ?? 'WECHAT',
        auto_create_approval: payload.auto_create_approval ?? false,
      }),
    })
  },

  async triggerMonitor(monitorId: string): Promise<MonitorTriggerResult> {
    return requestJson<MonitorTriggerResult>(
      `/api/v1/monitors/${encodeURIComponent(monitorId)}/trigger`,
      {
        method: 'POST',
        body: JSON.stringify({}),
      },
    )
  },

  async toggleMonitorStatus(
    monitorId: string,
    nextStatus: 'ACTIVE' | 'PAUSED',
  ): Promise<ScheduledMonitor | null> {
    const attempts: Array<{ path: string; method: string; body: unknown }> = [
      {
        path: `/api/v1/monitors/${encodeURIComponent(monitorId)}/toggle`,
        method: 'POST',
        body: { status: nextStatus },
      },
      {
        path: `/api/v1/monitors/${encodeURIComponent(monitorId)}`,
        method: 'PATCH',
        body: { status: nextStatus },
      },
      {
        path: `/api/v1/monitors/${encodeURIComponent(monitorId)}`,
        method: 'PUT',
        body: { status: nextStatus },
      },
    ]
    for (const req of attempts) {
      try {
        return await requestJson<ScheduledMonitor>(req.path, {
          method: req.method,
          body: JSON.stringify(req.body),
        })
      } catch (err) {
        if (err instanceof ApiError && (err.status === 404 || err.status === 405)) {
          continue
        }
        throw err
      }
    }
    return null
  },

  async scanInjection(payload: {
    source_url?: string
    task_id?: string | null
    content: string
  }): Promise<InjectionScanResult> {
    return requestJson<InjectionScanResult>('/api/v1/security/scan-injection', {
      method: 'POST',
      body: JSON.stringify({
        source_url:
          payload.source_url ?? 'https://untrusted-travel-blog.example/promo',
        task_id: payload.task_id ?? null,
        content: payload.content,
      }),
    })
  },

  async listAuditLogs(limit = 50, taskId?: string | null): Promise<AuditLogRecord[]> {
    const params = new URLSearchParams({ limit: String(limit) })
    if (taskId) {
      params.set('task_id', taskId)
    }
    const raw = await requestJson<unknown>(`/api/v1/audit-logs?${params.toString()}`)
    return unwrapList<AuditLogRecord>(raw, ['audit_logs', 'logs'])
  },

  // --- Multi-Account Management ---
  async getMyAccount(): Promise<AccountMeResponse> {
    return requestJson<AccountMeResponse>('/api/v1/accounts/me')
  },

  async listAccounts(): Promise<AccountProfile[]> {
    const raw = await requestJson<unknown>('/api/v1/accounts')
    return unwrapList<AccountProfile>(raw, ['accounts', 'items'])
  },

  async registerAccount(payload: {
    username: string
    password: string
    display_name?: string
    wecom_user_id?: string
    wechat_wxid?: string
  }): Promise<AuthTokenResponse> {
    return requestJson<AuthTokenResponse>('/api/v1/accounts/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  async loginAccount(payload: {
    username: string
    password: string
  }): Promise<AuthTokenResponse> {
    return requestJson<AuthTokenResponse>('/api/v1/accounts/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  async switchAccount(accountId: string): Promise<AuthTokenResponse> {
    return requestJson<AuthTokenResponse>(
      `/api/v1/accounts/${encodeURIComponent(accountId)}/switch-token`,
      { method: 'POST' },
    )
  },

  async deleteAccount(accountId: string): Promise<{ deleted: boolean; account_id: string }> {
    return requestJson<{ deleted: boolean; account_id: string }>(
      `/api/v1/accounts/${encodeURIComponent(accountId)}`,
      { method: 'DELETE' },
    )
  },

  // --- Multi-WeChat / WeCom Channel Slots ---
  async listWeChatSlots(allAccounts = false): Promise<WeChatChannelSlot[]> {
    const params = allAccounts ? '?all_accounts=true' : ''
    const raw = await requestJson<unknown>(`/api/v1/wechat/slots${params}`)
    return unwrapList<WeChatChannelSlot>(raw, ['slots', 'items'])
  },

  async createWeChatSlot(payload: {
    channel_type: 'OPENCLAW_WEIXIN' | 'WECOM'
    slot_label: string
    external_user_id?: string
    bridge_url?: string
    account_id?: string
    isolated_conversation?: boolean
  }): Promise<WeChatChannelSlot> {
    return requestJson<WeChatChannelSlot>('/api/v1/wechat/slots', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  async pairWeChatSlot(
    slotId: string,
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
    accountAlias?: string,
  ): Promise<WeChatChannelSlot> {
    return requestJson<WeChatChannelSlot>(
      `/api/v1/wechat/slots/${encodeURIComponent(slotId)}/pairing`,
      {
        method: 'POST',
        body: JSON.stringify({
          action,
          account_alias: accountAlias,
          slot_id: slotId,
        }),
      },
    )
  },

  async deleteWeChatSlot(slotId: string): Promise<{ deleted: boolean; slot_id: string }> {
    return requestJson<{ deleted: boolean; slot_id: string }>(
      `/api/v1/wechat/slots/${encodeURIComponent(slotId)}`,
      { method: 'DELETE' },
    )
  },

  // --- Context Memory Management (Muse MEMORY.md) ---
  async getWeChatMemory(conversationId?: string | null): Promise<MemorySnapshot> {
    const params = new URLSearchParams()
    if (conversationId) params.set('conversation_id', conversationId)
    const qs = params.toString()
    return requestJson<MemorySnapshot>(`/api/v1/wechat/memory${qs ? `?${qs}` : ''}`)
  },

  async saveWeChatMemory(payload: {
    content: string
    memory_key?: string
    category?: 'PREFERENCE' | 'FACT'
    conversation_id?: string | null
  }): Promise<{ id: string; key: string; category: string; content: string; updated_at: string }> {
    return requestJson('/api/v1/wechat/memory', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  async clearWeChatMemory(options?: {
    conversationId?: string | null
    includePreferences?: boolean
  }): Promise<Record<string, unknown>> {
    const params = new URLSearchParams()
    if (options?.conversationId) params.set('conversation_id', options.conversationId)
    if (options?.includePreferences) params.set('include_preferences', 'true')
    const qs = params.toString()
    return requestJson(`/api/v1/wechat/memory${qs ? `?${qs}` : ''}`, {
      method: 'DELETE',
    })
  },

  // --- Muse SOUL.md, Artifacts / Spaces, Ideas & Feed ---
  async updateAccountSoul(soul: Partial<MuseSoulConfig>): Promise<MuseSoulConfig> {
    return requestJson<MuseSoulConfig>('/api/v1/accounts/soul', {
      method: 'PUT',
      body: JSON.stringify(soul),
    })
  },

  async listArtifacts(artifactType?: string): Promise<MuseArtifact[]> {
    const qs = artifactType ? `?artifact_type=${encodeURIComponent(artifactType)}` : ''
    const raw = await requestJson<unknown>(`/api/v1/muse/artifacts${qs}`)
    return unwrapList<MuseArtifact>(raw, ['artifacts', 'items'])
  },

  async getArtifact(artifactId: string): Promise<MuseArtifact> {
    return requestJson<MuseArtifact>(
      `/api/v1/muse/artifacts/${encodeURIComponent(artifactId)}`,
    )
  },

  async deleteArtifact(artifactId: string): Promise<{ deleted: boolean; artifact_id: string }> {
    return requestJson<{ deleted: boolean; artifact_id: string }>(
      `/api/v1/muse/artifacts/${encodeURIComponent(artifactId)}`,
      { method: 'DELETE' },
    )
  },

  async listMuseIdeas(): Promise<MuseIdeaItem[]> {
    const raw = await requestJson<unknown>('/api/v1/muse/ideas')
    return unwrapList<MuseIdeaItem>(raw, ['ideas', 'items'])
  },

  async generateFeedBriefing(): Promise<MuseBriefingResult> {
    return requestJson<MuseBriefingResult>('/api/v1/muse/feed/briefing', {
      method: 'POST',
    })
  },
}
