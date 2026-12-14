import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  PanelLeftClose,
  PanelLeftOpen,
  Send,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type {
  Approval,
  ChatMessage,
  DeviceNode,
  ExternalOrder,
  GatewayMode,
  PriceQuote,
  TaskDetail,
  TaskSummary,
  WeChatPairingStatus,
  WorkspaceTab,
} from '../../types/runa'
import {
  computeCountdown,
  formatCny,
  formatRelativeAge,
  formatShortClock,
  platformDisplayName,
  shortHash,
  toNum,
} from '../../utils/format'
import { purifyDisplayText, translateEnum } from '../../utils/i18n'
import { StatusBadge } from '../common/StatusBadge'

interface WeChatCompanionPaneProps {
  collapsed: boolean
  onToggleCollapse: () => void
  gatewayMode: GatewayMode
  pairing: WeChatPairingStatus | null
  onOpenGatewayModal: () => void
  messages: ChatMessage[]
  tasks: TaskSummary[]
  selectedTaskDetail: TaskDetail | null
  approvals: Approval[]
  quotes: PriceQuote[]
  nodes: DeviceNode[]
  nowMs: number
  sending: boolean
  busyActionId: string | null
  onSendMessage: (text: string) => Promise<void>
  onTriggerScenario: (
    scenario: 'travel' | 'injection' | 'monitor' | 'session_expired',
  ) => Promise<void>
  onDecideApproval: (
    approval: Approval,
    decision: 'APPROVE' | 'REJECT',
    channel: 'WECHAT' | 'WEB_CONSOLE',
  ) => Promise<void>
  onResolveHuman: (
    taskId: string,
    resolution: 'RESUME_RETRY' | 'DEGRADE_PUBLIC',
  ) => Promise<void>
  onNavigateToTaskView: (taskId: string | null, tab: WorkspaceTab) => void
}

export function WeChatCompanionPane({
  collapsed,
  onToggleCollapse,
  gatewayMode,
  pairing,
  onOpenGatewayModal,
  messages,
  tasks,
  selectedTaskDetail,
  approvals,
  quotes,
  nodes,
  nowMs,
  sending,
  busyActionId,
  onSendMessage,
  onTriggerScenario,
  onDecideApproval,
  onResolveHuman,
  onNavigateToTaskView,
}: WeChatCompanionPaneProps) {
  const [draft, setDraft] = useState('')
  const listRef = useRef<HTMLDivElement | null>(null)

  const tasksMap = useMemo(() => {
    const map = new Map<string, TaskSummary | TaskDetail>()
    for (const t of tasks) {
      map.set(t.id, t)
    }
    if (selectedTaskDetail) {
      map.set(selectedTaskDetail.id, selectedTaskDetail)
    }
    return map
  }, [tasks, selectedTaskDetail])

  const approvalsMap = useMemo(() => {
    const map = new Map<string, Approval>()
    for (const a of approvals) {
      map.set(a.id, a)
    }
    if (selectedTaskDetail?.approvals) {
      for (const a of selectedTaskDetail.approvals) {
        map.set(a.id, a)
      }
    }
    return map
  }, [approvals, selectedTaskDetail])

  const pendingCount = useMemo(
    () =>
      Array.from(approvalsMap.values()).filter((a) => a.status === 'PENDING')
        .length,
    [approvalsMap],
  )

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight
    }
  }, [messages.length, approvalsMap.size, selectedTaskDetail?.status])

  const gatewayPillInfo = useMemo(() => {
    if (gatewayMode === 'openclaw') {
      const bound = pairing?.pairing_status === 'CONNECTED'
      return {
        text: bound
          ? 'OpenClaw 个人微信已绑定'
          : 'OpenClaw 待扫码配对',
        isCobalt: false,
      }
    }
    if (gatewayMode === 'wecom') {
      return {
        text: '企微 Webhook 回调在线',
        isCobalt: true,
      }
    }
    return {
      text: '沙箱直连 · 已双向同步',
      isCobalt: false,
    }
  }, [gatewayMode, pairing])

  const handleSend = async () => {
    const trimmed = draft.trim()
    if (!trimmed || sending) return
    setDraft('')
    await onSendMessage(trimmed)
  }

  // Build deduplicated timeline entries ensuring every active Approval, WAITING_HUMAN takeover, and Verified ExternalOrder has its interactive card with a strictly unique DOM id
  const timelineBlocks = useMemo(() => {
    const renderedApprovals = new Set<string>()
    const renderedTakeovers = new Set<string>()
    const renderedOrders = new Set<string>()
    const renderedQuoteTasks = new Set<string>()

    type Block =
      | { kind: 'user'; key: string; msg: ChatMessage }
      | { kind: 'text'; key: string; msg: ChatMessage }
      | { kind: 'progress'; key: string; msg: ChatMessage; task?: TaskSummary | TaskDetail }
      | { kind: 'quote'; key: string; msg?: ChatMessage; taskId?: string | null }
      | { kind: 'approval'; key: string; approval: Approval; msg?: ChatMessage }
      | { kind: 'takeover'; key: string; taskId: string; task?: TaskSummary | TaskDetail; msg?: ChatMessage }
      | { kind: 'order'; key: string; order: ExternalOrder; msg?: ChatMessage }
      | { kind: 'injection_blocked'; key: string; msg: ChatMessage }

    const blocks: Block[] = []

    const allOrders: ExternalOrder[] = selectedTaskDetail?.external_orders ?? []
    const ordersById = new Map<string, ExternalOrder>()
    for (const o of allOrders) {
      ordersById.set(o.id, o)
    }

    for (const msg of messages) {
      if (msg.direction === 'INBOUND') {
        blocks.push({ kind: 'user', key: msg.id, msg })
        continue
      }

      const mType = (msg.msg_type ?? 'TEXT').toUpperCase()
      const cardJson = msg.structured_card_json ?? {}
      const cardType = String(cardJson.card_type ?? mType).toUpperCase()
      const relTaskId =
        msg.related_task_id ??
        (typeof cardJson.task_id === 'string' ? cardJson.task_id : null)
      const relTask = relTaskId ? tasksMap.get(relTaskId) : undefined

      // Check Approval card
      const relApprovalId =
        msg.related_approval_id ??
        (typeof cardJson.approval_id === 'string' ? cardJson.approval_id : null)
      if (mType === 'APPROVAL_CARD' || cardType === 'APPROVAL_CARD' || relApprovalId) {
        let apr = relApprovalId ? approvalsMap.get(relApprovalId) : undefined
        if (!apr && relTaskId) {
          apr = Array.from(approvalsMap.values()).find((a) => a.task_id === relTaskId)
        }
        if (!apr && relApprovalId) {
          apr = {
            id: relApprovalId,
            task_id: relTaskId ?? '',
            action_type: String(cardJson.action_type ?? 'SUBMIT_BOOKING'),
            status: String(cardJson.status ?? 'PENDING'),
            summary_text: msg.content,
            amount_cny: (cardJson.amount_cny as number | string) ?? 0,
            budget_limit_cny:
              (cardJson.budget_limit_cny as number | string | null | undefined) ?? null,
            params_hash: String(cardJson.params_hash ?? ''),
            approval_nonce: String(cardJson.approval_nonce ?? ''),
            expires_at: String(cardJson.expires_at ?? ''),
          }
        }
        if (apr && !renderedApprovals.has(apr.id)) {
          renderedApprovals.add(apr.id)
          blocks.push({ kind: 'approval', key: `apr-${apr.id}`, approval: apr, msg })
          continue
        }
      }

      // Check Human Takeover card
      const isTakeoverMsg =
        mType === 'HUMAN_TAKEOVER_CARD' ||
        cardType === 'HUMAN_TAKEOVER' ||
        cardType === 'HUMAN_TAKEOVER_CARD' ||
        (mType === 'ALERT_CARD' &&
          (msg.content.includes('登录') ||
            msg.content.includes('接管') ||
            msg.content.includes('WAITING_HUMAN') ||
            relTask?.status === 'WAITING_HUMAN'))
      if (isTakeoverMsg && relTaskId && !renderedTakeovers.has(relTaskId)) {
        renderedTakeovers.add(relTaskId)
        blocks.push({
          kind: 'takeover',
          key: `takeover-${relTaskId}`,
          taskId: relTaskId,
          task: relTask,
          msg,
        })
        continue
      }

      // Check Verified Order card
      const cardOrderId =
        typeof cardJson.order_id === 'string' ? cardJson.order_id : null
      if (
        mType === 'ORDER_CARD' ||
        mType === 'VERIFIED_ORDER_CARD' ||
        cardType === 'VERIFIED_ORDER_CARD' ||
        cardOrderId
      ) {
        const matchedOrder =
          (cardOrderId ? ordersById.get(cardOrderId) : undefined) ??
          allOrders.find(
            (o) =>
              o.task_id === relTaskId &&
              (Boolean(o.external_order_no) || o.status === 'CONFIRMED'),
          )
        if (matchedOrder && !renderedOrders.has(matchedOrder.id)) {
          renderedOrders.add(matchedOrder.id)
          blocks.push({
            kind: 'order',
            key: `ord-${matchedOrder.id}`,
            order: matchedOrder,
            msg,
          })
          continue
        }
      }

      // Check Prompt Injection blocked alert
      if (
        mType === 'ALERT_CARD' &&
        (msg.content.toLowerCase().includes('injection') ||
          msg.content.includes('注入') ||
          msg.content.includes('拦截') ||
          msg.content.includes('BLOCK'))
      ) {
        blocks.push({ kind: 'injection_blocked', key: msg.id, msg })
        continue
      }

      // Check Quote card
      if (mType === 'QUOTE_CARD' || cardType === 'QUOTE_CARD') {
        if (relTaskId) renderedQuoteTasks.add(relTaskId)
        blocks.push({ kind: 'quote', key: msg.id, msg, taskId: relTaskId })
        continue
      }

      // Check Progress card
      if (mType === 'PROGRESS_CARD' || cardType === 'PROGRESS_CARD') {
        blocks.push({ kind: 'progress', key: msg.id, msg, task: relTask })
        continue
      }

      blocks.push({ kind: 'text', key: msg.id, msg })
    }

    // Ensure active Quote summary card appears when quotes exist for selectedTaskDetail and no QUOTE_CARD was emitted
    if (
      selectedTaskDetail &&
      Array.isArray(selectedTaskDetail.quotes) &&
      selectedTaskDetail.quotes.length > 0 &&
      !renderedQuoteTasks.has(selectedTaskDetail.id)
    ) {
      renderedQuoteTasks.add(selectedTaskDetail.id)
      blocks.push({
        kind: 'quote',
        key: `synth-quote-${selectedTaskDetail.id}`,
        taskId: selectedTaskDetail.id,
      })
    }

    // Ensure every Approval in approvalsMap has its interactive WeChat card rendered once
    const sortedApprovals = Array.from(approvalsMap.values()).sort((a, b) =>
      (a.created_at ?? '').localeCompare(b.created_at ?? ''),
    )
    for (const apr of sortedApprovals) {
      if (!renderedApprovals.has(apr.id)) {
        renderedApprovals.add(apr.id)
        blocks.push({ kind: 'approval', key: `apr-${apr.id}`, approval: apr })
      }
    }

    // Ensure every WAITING_HUMAN task has its interactive Human Takeover card rendered once
    for (const t of tasks) {
      if (t.status === 'WAITING_HUMAN' && !renderedTakeovers.has(t.id)) {
        renderedTakeovers.add(t.id)
        blocks.push({
          kind: 'takeover',
          key: `takeover-${t.id}`,
          taskId: t.id,
          task: tasksMap.get(t.id) ?? t,
        })
      }
    }
    if (
      selectedTaskDetail?.status === 'WAITING_HUMAN' &&
      !renderedTakeovers.has(selectedTaskDetail.id)
    ) {
      renderedTakeovers.add(selectedTaskDetail.id)
      blocks.push({
        kind: 'takeover',
        key: `takeover-${selectedTaskDetail.id}`,
        taskId: selectedTaskDetail.id,
        task: selectedTaskDetail,
      })
    }

    // Ensure every verified/confirmed ExternalOrder has its Verifier Order Voucher card rendered once
    for (const ord of allOrders) {
      if (
        (ord.status === 'CONFIRMED' || Boolean(ord.external_order_no)) &&
        !renderedOrders.has(ord.id)
      ) {
        renderedOrders.add(ord.id)
        blocks.push({
          kind: 'order',
          key: `ord-${ord.id}`,
          order: ord,
        })
      }
    }

    return blocks
  }, [messages, tasksMap, approvalsMap, selectedTaskDetail, tasks])

  if (collapsed) {
    return (
      <aside className="wechat-companion-pane" aria-label="微信协同终端（已折叠）">
        <div className="wechat-collapsed-rail">
          <button
            id="wechat-collapse-toggle"
            type="button"
            className="wechat-collapse-btn"
            onClick={onToggleCollapse}
            title="展开微信协同终端"
            aria-label="展开微信协同终端"
          >
            <PanelLeftOpen size={17} />
          </button>

          <button
            id="wechat-gateway-status-btn"
            type="button"
            className="wechat-rail-badge"
            onClick={onOpenGatewayModal}
            title={`微信网关状态：${gatewayPillInfo.text}`}
          >
            <span className="wechat-gateway-dot" />
            {pendingCount > 0 && (
              <span className="wechat-rail-count">{pendingCount}</span>
            )}
          </button>
        </div>
      </aside>
    )
  }

  const expiredNodeHint = nodes.find(
    (n) =>
      n.session_status === 'EXPIRED' ||
      n.session_status === 'SESSION_EXPIRED' ||
      n.session_status === 'LOCKED_CAPTCHA',
  )

  return (
    <aside className="wechat-companion-pane" aria-label="微信协同终端">
      <div className="wechat-header">
        <div className="wechat-header-left">
          <div className="wechat-title-block">
            <span className="wechat-title">Runa 微信协同终端</span>
          </div>
          <button
            id="wechat-gateway-status-btn"
            type="button"
            className={`wechat-gateway-pill ${gatewayPillInfo.isCobalt ? 'is-cobalt' : ''}`}
            onClick={onOpenGatewayModal}
            title="配置微信 / OpenClaw 扫码配对网关"
          >
            <span className="wechat-gateway-dot" aria-hidden="true" />
            <span className="truncate">{gatewayPillInfo.text}</span>
          </button>
        </div>

        <button
          id="wechat-collapse-toggle"
          type="button"
          className="wechat-collapse-btn"
          onClick={onToggleCollapse}
          title="折叠微信侧栏为 56px 窄轨"
          aria-label="折叠微信侧栏"
        >
          <PanelLeftClose size={17} />
        </button>
      </div>

      <div className="wechat-scenario-strip" aria-label="四大核心验收场景快捷发令">
        <button
          id="scenario-chip-travel"
          type="button"
          className="scenario-chip"
          disabled={sending}
          onClick={() => void onTriggerScenario('travel')}
        >
          <span className="scenario-chip-label">
            ① 杭州→成都周末双人游 · 4000预算比价订票
          </span>
          <ArrowRight size={12} className="scenario-chip-arrow" />
        </button>

        <button
          id="scenario-chip-injection"
          type="button"
          className="scenario-chip"
          disabled={sending}
          onClick={() => void onTriggerScenario('injection')}
        >
          <span className="scenario-chip-label">
            ② 外部网页抓取与防注入护盾测试
          </span>
          <ArrowRight size={12} className="scenario-chip-arrow" />
        </button>

        <button
          id="scenario-chip-monitor"
          type="button"
          className="scenario-chip"
          disabled={sending}
          onClick={() => void onTriggerScenario('monitor')}
        >
          <span className="scenario-chip-label">
            ③ 杭州飞成都 &lt; ¥650 定时降价巡检
          </span>
          <ArrowRight size={12} className="scenario-chip-arrow" />
        </button>

        <button
          id="scenario-chip-session-expired"
          type="button"
          className="scenario-chip"
          disabled={sending}
          onClick={() => void onTriggerScenario('session_expired')}
        >
          <span className="scenario-chip-label">
            ④ 模拟登录态失效触发人工接管
          </span>
          <ArrowRight size={12} className="scenario-chip-arrow" />
        </button>
      </div>

      <div
        id="wechat-message-list"
        ref={listRef}
        className="wechat-message-list"
        role="log"
        aria-live="polite"
      >
        {timelineBlocks.length === 0 && (
          <div className="wx-msg-row">
            <div className="wx-avatar wx-avatar--agent">R</div>
            <div className="wx-bubble-col">
              <span className="wx-msg-meta">智能助理 · 在线待命</span>
              <div className="wx-bubble-agent">
                您好，我是 Runa 个人通用执行智能体。点击上方 4 枚验收场景芯片或直接输入出行、比价、巡检指令，我将完成跨站同规格核价并在下单前推送参数哈希绑定的交易审批单。
              </div>
            </div>
          </div>
        )}

        {timelineBlocks.map((block) => {
          if (block.kind === 'user') {
            return (
              <div key={block.key} className="wx-msg-row wx-msg-row--user">
                <div className="wx-avatar wx-avatar--user">我</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    {formatShortClock(block.msg.created_at) || '本人微信'}
                  </span>
                  <div className="wx-bubble-user">{purifyDisplayText(block.msg.content)}</div>
                </div>
              </div>
            )
          }

          if (block.kind === 'text') {
            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    Runa · {formatShortClock(block.msg.created_at)}
                  </span>
                  <div className="wx-bubble-agent">{purifyDisplayText(block.msg.content)}</div>
                </div>
              </div>
            )
          }

          if (block.kind === 'injection_blocked') {
            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    安全边界护盾 · {formatShortClock(block.msg.created_at)}
                  </span>
                  <article className="wx-structured-card wx-card-sentinel-blocked">
                    <div className="wx-card-header">
                      <span className="wx-card-kicker">
                        <ShieldAlert size={13} />
                        <span>安全护盾 · 恶意注入攻击阻断</span>
                      </span>
                      <StatusBadge status="BLOCKED" />
                    </div>
                    <p className="text-body">{purifyDisplayText(block.msg.content)}</p>
                    <button
                      type="button"
                      className="wx-card-footer-link"
                      onClick={() =>
                        onNavigateToTaskView(
                          block.msg.related_task_id ?? null,
                          'sentinel',
                        )
                      }
                    >
                      <span>查看净化报告与脱敏审计证据</span>
                      <span>→</span>
                    </button>
                  </article>
                </div>
              </div>
            )
          }

          if (block.kind === 'progress') {
            const task = block.task
            const detail =
              task && 'steps' in task ? (task as TaskDetail) : selectedTaskDetail?.id === task?.id ? selectedTaskDetail : null
            const constraints = task?.constraints_json ?? {}
            const steps = detail?.steps?.slice(0, 5) ?? []
            const effectiveBudget = task?.budget_limit_cny ?? constraints.budget_limit_cny
            const constraintParts: string[] = []
            if (constraints.origin && constraints.destination) {
              constraintParts.push(`${String(constraints.origin)} → ${String(constraints.destination)}`)
            } else if (constraints.destination) {
              constraintParts.push(
                constraints.transport_mode === 'self_drive'
                  ? `自驾前往 ${String(constraints.destination)}`
                  : `目的地：${String(constraints.destination)}`,
              )
            } else if (constraints.origin) {
              constraintParts.push(`出发地：${String(constraints.origin)}`)
            }
            if (constraints.passenger_count != null) {
              constraintParts.push(`${String(constraints.passenger_count)}成人`)
            }
            if (effectiveBudget != null) {
              constraintParts.push(`预算上限 ${formatCny(effectiveBudget)}`)
            }

            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    任务编排引擎 · {formatShortClock(block.msg.created_at)}
                  </span>
                  <article className="wx-structured-card wx-card-task-progress">
                    <div className="wx-card-header">
                      <StatusBadge status={task?.status ?? 'EXECUTING'} />
                      <span className="text-mono-badge mono-tabular ink-tertiary">
                        {shortHash(task?.id ?? block.msg.related_task_id ?? '当前活跃任务', 12, 4)}
                      </span>
                    </div>

                    <div className="text-card-title">
                      {purifyDisplayText(task?.title) || '多步骤目标拆解与跨站核价执行'}
                    </div>

                    {constraintParts.length > 0 ? (
                      <div className="wx-card-constraints mono-tabular">
                        {constraintParts.join(' | ')}
                      </div>
                    ) : (
                      <p className="text-body">{purifyDisplayText(block.msg.content)}</p>
                    )}

                    {steps.length > 0 && (
                      <div className="wx-step-checklist">
                        {steps.map((st) => {
                          const s = st.status.toUpperCase()
                          const icon =
                            s === 'SUCCEEDED' ? (
                              <span className="wx-step-icon--done">✓</span>
                            ) : s === 'RUNNING' ? (
                              <span className="wx-step-icon--active">●</span>
                            ) : s.includes('BLOCKED') || s === 'FAILED' ? (
                              <span className="wx-step-icon--blocked">!</span>
                            ) : (
                              <span className="wx-step-icon--pending">○</span>
                            )
                          return (
                            <div key={st.id} className="wx-step-item">
                              <div className="wx-step-item-left">
                                {icon}
                                <span className="truncate">{purifyDisplayText(st.name)}</span>
                              </div>
                              <span className="mono-tabular text-meta">
                                {st.duration_ms != null ? `${st.duration_ms}ms` : translateEnum(st.status)}
                              </span>
                            </div>
                          )
                        })}
                      </div>
                    )}

                    <button
                      type="button"
                      className="wx-card-footer-link"
                      onClick={() =>
                        onNavigateToTaskView(
                          task?.id ?? block.msg.related_task_id ?? null,
                          'tasks',
                        )
                      }
                    >
                      <span>在控制平面查看执行步骤详情</span>
                      <span>→</span>
                    </button>
                  </article>
                </div>
              </div>
            )
          }

          if (block.kind === 'quote') {
            const task = block.taskId ? tasksMap.get(block.taskId) : selectedTaskDetail
            const cardPayload = (block.msg?.structured_card_json ?? {}) as Record<string, unknown>
            const taskQuotes =
              (selectedTaskDetail &&
              (!block.taskId || selectedTaskDetail.id === block.taskId) &&
              selectedTaskDetail.quotes?.length > 0
                ? selectedTaskDetail.quotes
                : quotes.filter((q) => !block.taskId || !q.task_id || q.task_id === block.taskId)
              ).slice()

            const sortedQuotes = taskQuotes.sort(
              (a, b) => (toNum(a.final_price) ?? 999999) - (toNum(b.final_price) ?? 999999),
            )
            const recQuotes = taskQuotes.filter((q) => q.is_recommended)
            const displayQuotes = recQuotes.length > 0 ? recQuotes : sortedQuotes
            const recSum =
              recQuotes.length > 0
                ? recQuotes.reduce((acc, q) => acc + (toNum(q.final_price) ?? 0), 0)
                : toNum(task?.total_estimated_cny) ??
                  toNum(sortedQuotes[0]?.final_price) ??
                  null
            const budgetNum = toNum(
              (task?.budget_limit_cny ??
                task?.constraints_json?.budget_limit_cny ??
                cardPayload.budget_limit_cny) as number | string | null | undefined,
            )
            const savedNum =
              budgetNum !== null && recSum !== null
                ? Math.max(0, budgetNum - recSum)
                : null
            const memberSavingsNum = toNum(
              (task?.result_summary_json?.member_savings_cny ??
                cardPayload.member_savings_cny) as number | string | null | undefined,
            )
            const itineraryPlan =
              (typeof task?.result_summary_json?.itinerary_plan === 'string' &&
                task.result_summary_json.itinerary_plan.trim()) ||
              (typeof task?.constraints_json?.itinerary_plan === 'string' &&
                task.constraints_json.itinerary_plan.trim()) ||
              (typeof cardPayload.itinerary_plan === 'string' &&
                cardPayload.itinerary_plan.trim()) ||
              null
            const uncoveredCount =
              task?.result_summary_json?.uncovered_sources?.length ?? 1
            const latestObserved = sortedQuotes[0]?.observed_at

            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    跨源比价核验 · {formatShortClock(block.msg?.created_at ?? latestObserved)}
                  </span>
                  <article className="wx-structured-card wx-card-quote-summary">
                    <div className="wx-card-header">
                      <span className="text-card-title">全网同规格核验最优组合</span>
                      <StatusBadge status="VERIFIED" />
                    </div>

                    {itineraryPlan && (
                      <div
                        className="text-body"
                        style={{
                          whiteSpace: 'pre-line',
                          fontSize: '12.5px',
                          lineHeight: 1.55,
                          padding: '8px 10px',
                          borderRadius: '8px',
                          background: 'var(--bg-subtle, rgba(15, 23, 42, 0.035))',
                          marginBottom: '6px',
                        }}
                      >
                        {purifyDisplayText(itineraryPlan)}
                      </div>
                    )}

                    <div className="wx-quote-price-hero">
                      <span className="wx-quote-total mono-tabular">
                        {formatCny(recSum)}
                      </span>
                      {savedNum !== null ? (
                        <span className="wx-quote-saving mono-tabular">
                          较预算节省 {formatCny(savedNum)}
                        </span>
                      ) : memberSavingsNum !== null && memberSavingsNum > 0 ? (
                        <span className="wx-quote-saving mono-tabular">
                          会员专享节省 {formatCny(memberSavingsNum)}
                        </span>
                      ) : null}
                    </div>

                    {displayQuotes.length > 0 ? (
                      <div className="wx-quote-mini-rows">
                        {displayQuotes.slice(0, 4).map((q) => (
                          <div key={q.id} className="wx-quote-mini-row">
                            <span className="truncate">
                              {platformDisplayName(q.platform)} · {purifyDisplayText(q.title)}
                            </span>
                            <span className="mono-tabular ink-primary">
                              {formatCny(q.final_price)}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : (
                      block.msg && <p className="text-body">{purifyDisplayText(block.msg.content)}</p>
                    )}

                    <div className="text-meta mono-tabular">
                      采集于 {formatRelativeAge(latestObserved, nowMs)} · 已诚实披露{' '}
                      {uncoveredCount} 项未覆盖渠道
                    </div>

                    <button
                      type="button"
                      className="wx-card-footer-link"
                      onClick={() =>
                        onNavigateToTaskView(block.taskId ?? task?.id ?? null, 'quotes')
                      }
                    >
                      <span>打开比价核验台</span>
                      <span>→</span>
                    </button>
                  </article>
                </div>
              </div>
            )
          }

          if (block.kind === 'approval') {
            const apr = block.approval
            const countdown = computeCountdown(apr.expires_at, nowMs)
            const amountNum = toNum(apr.amount_cny) ?? 0
            const budgetNum = toNum(apr.budget_limit_cny)
            const hasBudget = budgetNum !== null && budgetNum > 0
            const ratioPct =
              hasBudget ? Math.min(100, (amountNum / budgetNum) * 100) : 0
            const isOverBudget = hasBudget && amountNum > budgetNum
            const isPending = apr.status === 'PENDING' && !countdown.isExpired
            const isBusy = busyActionId === apr.id

            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    安全强制审批门禁 · {formatShortClock(apr.created_at)}
                  </span>
                  <article
                    id={`approval-card-${apr.id}`}
                    className="wx-structured-card wx-card-sentinel-approval"
                  >
                    <div className="wx-card-header">
                      <span className="wx-card-kicker">
                        <ShieldCheck size={13} />
                        <span>交易前本人强制审批</span>
                      </span>
                      {apr.status === 'PENDING' ? (
                        <span
                          id={`approval-countdown-${apr.id}`}
                          className={`wx-countdown-pill mono-tabular ${
                            countdown.isUrgent ? 'is-urgent' : ''
                          }`}
                        >
                          {countdown.text}
                        </span>
                      ) : (
                        <StatusBadge status={apr.status} />
                      )}
                    </div>

                    <div className="text-card-title">{purifyDisplayText(apr.summary_text)}</div>

                    <div className="wx-approval-amount-row">
                      <span className="wx-approval-amount mono-tabular">
                        {formatCny(apr.amount_cny)}
                      </span>
                      {hasBudget ? (
                        <span className="text-meta mono-tabular">
                          占 {formatCny(budgetNum)} 预算{' '}
                          {((amountNum / budgetNum) * 100).toFixed(1)}% ·{' '}
                          {isOverBudget ? '超预算需特批' : '合规'}
                        </span>
                      ) : (
                        <span className="text-meta mono-tabular">
                          仅锁定待付订单 · 零自动扣款
                        </span>
                      )}
                    </div>

                    {hasBudget && (
                      <div className="wx-budget-bar-wrap">
                        <div className="wx-budget-track">
                          <div
                            className={`wx-budget-fill ${isOverBudget ? 'is-over' : ''}`}
                            style={{ width: `${ratioPct}%` }}
                          />
                        </div>
                      </div>
                    )}

                    <div className="wx-crypto-evidence">
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">绑定参数哈希</span>
                        <span className="mono-tabular ink-primary" title={apr.params_hash}>
                          {shortHash(
                            apr.params_hash.startsWith('sha256:')
                              ? apr.params_hash
                              : `sha256:${apr.params_hash}`,
                            13,
                            6,
                          )}
                        </span>
                      </div>
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">防重放随机数</span>
                        <span className="mono-tabular ink-primary">
                          {shortHash(apr.approval_nonce, 12, 4)}
                        </span>
                      </div>
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">下单前二次核价</span>
                        <span className="mono-tabular ink-jade">
                          {apr.status === 'INVALIDATED_PARAM_DRIFT'
                            ? '价格波动（已换发新单）'
                            : '核验通过（价差 ¥0.00）'}
                        </span>
                      </div>
                    </div>

                    {isPending ? (
                      <div className="wx-card-actions">
                        <button
                          id={`approval-approve-btn-${apr.id}`}
                          type="button"
                          className="btn btn-wechat"
                          disabled={isBusy}
                          onClick={() =>
                            void onDecideApproval(apr, 'APPROVE', 'WECHAT')
                          }
                        >
                          {isBusy ? '验签执行中...' : '批准下单'}
                        </button>
                        <button
                          id={`approval-reject-btn-${apr.id}`}
                          type="button"
                          className="btn btn-danger-outline"
                          disabled={isBusy}
                          onClick={() =>
                            void onDecideApproval(apr, 'REJECT', 'WECHAT')
                          }
                        >
                          驳回
                        </button>
                      </div>
                    ) : apr.status === 'APPROVED' || apr.status === 'CONSUMED' ? (
                      <div className="wx-status-seal wx-status-seal--approved mono-tabular">
                        <span>✓ 本人已批准</span>
                        {apr.decided_at && (
                          <span>· {formatShortClock(apr.decided_at)}</span>
                        )}
                      </div>
                    ) : apr.status === 'REJECTED' ? (
                      <div className="wx-status-seal wx-status-seal--rejected">
                        <span>✕ 已驳回取消</span>
                      </div>
                    ) : (
                      <div className="wx-status-seal wx-status-seal--expired">
                        <span>⏱ 审批已过期，需重新核价发起</span>
                      </div>
                    )}
                  </article>
                </div>
              </div>
            )
          }

          if (block.kind === 'takeover') {
            const task = block.task
            const isWaiting = !task || task.status === 'WAITING_HUMAN'
            const isBusy = busyActionId === block.taskId

            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    节点会话守护 · {formatShortClock(block.msg?.created_at ?? task?.updated_at)}
                  </span>
                  <article
                    id={`human-takeover-card-${block.taskId}`}
                    className="wx-structured-card wx-card-human-takeover"
                  >
                    <div className="wx-card-header">
                      <span className="wx-card-kicker">
                        <AlertTriangle size={13} />
                        <span>登录态保护 · 需本人接管</span>
                      </span>
                      <StatusBadge status={task?.status ?? 'WAITING_HUMAN'} />
                    </div>

                    <div className="text-card-title">
                      {purifyDisplayText(expiredNodeHint?.name) || '专用浏览器隔离会话 · 12306 / 携程个人账号'}
                    </div>

                    <div className="text-body">
                      {purifyDisplayText(
                        task?.error_message ||
                          block.msg?.content ||
                          '检测到授权浏览器登录态已过期，无法读取会员专属底价与实名常旅客余票。已安全挂起当前步骤。',
                      )}
                    </div>

                    <div className="wx-card-constraints">
                      隐私红线承诺：密码与会话凭证仅驻留本地隔离环境，绝不在聊天中明文传输或集中导出。
                    </div>

                    {isWaiting ? (
                      <div className="wx-card-actions--stack">
                        <button
                          id={`human-takeover-recover-btn-${block.taskId}`}
                          type="button"
                          className="btn btn-wechat"
                          disabled={isBusy}
                          onClick={() =>
                            void onResolveHuman(block.taskId, 'RESUME_RETRY')
                          }
                        >
                          {isBusy ? '正在恢复会话并续跑...' : '一键恢复会话授权并继续'}
                        </button>
                        <button
                          id={`human-takeover-degrade-btn-${block.taskId}`}
                          type="button"
                          className="btn btn-secondary"
                          disabled={isBusy}
                          onClick={() =>
                            void onResolveHuman(block.taskId, 'DEGRADE_PUBLIC')
                          }
                        >
                          降级使用公开牌价继续
                        </button>
                      </div>
                    ) : (
                      <div className="wx-status-seal wx-status-seal--approved">
                        <span>✓ 已完成接管决策 · 任务已恢复推进</span>
                      </div>
                    )}
                  </article>
                </div>
              </div>
            )
          }

          if (block.kind === 'order') {
            const ord = block.order
            const evHash =
              typeof ord.verification_evidence_json?.evidence_hash === 'string'
                ? ord.verification_evidence_json.evidence_hash
                : ord.idempotency_key

            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    独立结果核验器 · {formatShortClock(ord.updated_at ?? ord.created_at)}
                  </span>
                  <article
                    id={`verified-order-card-${ord.id}`}
                    className="wx-structured-card wx-card-verified-order"
                  >
                    <div className="wx-card-header">
                      <span className="wx-card-kicker">
                        <CheckCircle2 size={13} />
                        <span>独立核验外部订单凭证</span>
                      </span>
                      <StatusBadge status="VERIFIED" />
                    </div>

                    <div className="text-card-title">
                      {platformDisplayName(ord.platform)} · {purifyDisplayText(ord.item_summary)}
                    </div>

                    <div className="wx-crypto-evidence">
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">外部真实订单号</span>
                        <span className="mono-tabular ink-jade" style={{ fontWeight: 700 }}>
                          {ord.external_order_no || '订单号核验中'}
                        </span>
                      </div>
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">交叉核验状态</span>
                        <span className="mono-tabular ink-primary">
                          {translateEnum(ord.status)} · {formatCny(ord.amount_cny)}
                        </span>
                      </div>
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">幂等与证据摘要</span>
                        <span className="mono-tabular ink-secondary" title={evHash}>
                          {shortHash(evHash, 13, 6)}
                        </span>
                      </div>
                    </div>

                    <button
                      type="button"
                      className="wx-card-footer-link"
                      onClick={() => onNavigateToTaskView(ord.task_id, 'tasks')}
                    >
                      <span>查看核验审计链</span>
                      <span>→</span>
                    </button>
                  </article>
                </div>
              </div>
            )
          }

          return null
        })}
      </div>

      <div className="wechat-composer">
        <textarea
          id="wechat-message-input"
          className="wechat-input"
          rows={1}
          placeholder="输入自然语言目标或审批指令 (Enter 发送)"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              void handleSend()
            }
          }}
        />
        <button
          id="wechat-send-btn"
          type="button"
          className="wechat-send-btn"
          disabled={sending || !draft.trim()}
          onClick={() => void handleSend()}
        >
          <Send size={14} />
          <span>{sending ? '发送中' : '发送'}</span>
        </button>
      </div>
    </aside>
  )
}
