import {
  ArrowRight,
  CheckCircle2,
  PanelLeftClose,
  PanelLeftOpen,
  Send,
  ShieldAlert,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type {
  ChatMessage,
  ExternalOrder,
  GatewayMode,
  HotelRecommendationSegment,
  PriceQuote,
  TaskDetail,
  TaskSummary,
  WeChatPairingStatus,
} from '../../types/runa'
import {
  formatCny,
  formatShortClock,
  platformDisplayName,
  shortHash,
  toNum,
} from '../../utils/format'
import { purifyDisplayText, translateEnum } from '../../utils/i18n'
import { StatusBadge } from '../common/StatusBadge'

export type WeChatQuickScenario =
  | 'travel'
  | 'injection'
  | 'monitor'
  | 'self_drive'

interface WeChatCompanionPaneProps {
  collapsed: boolean
  onToggleCollapse: () => void
  gatewayMode: GatewayMode
  pairing: WeChatPairingStatus | null
  onOpenGatewayModal: () => void
  messages: ChatMessage[]
  tasks: TaskSummary[]
  selectedTaskDetail: TaskDetail | null
  quotes: PriceQuote[]
  sending: boolean
  streamingReplyText?: string | null
  onSendMessage: (text: string) => Promise<void>
  onTriggerScenario: (scenario: WeChatQuickScenario) => Promise<void>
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
  quotes,
  sending,
  streamingReplyText = null,
  onSendMessage,
  onTriggerScenario,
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

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight
    }
  }, [messages.length, sending, streamingReplyText, selectedTaskDetail?.status])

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
        text: '企微双向通道在线',
        isCobalt: true,
      }
    }
    return {
      text: '对话直连 · 实时同步',
      isCobalt: false,
    }
  }, [gatewayMode, pairing])

  const handleSend = async () => {
    const trimmed = draft.trim()
    if (!trimmed || sending) return
    setDraft('')
    await onSendMessage(trimmed)
  }

  // Strictly render user messages and final executed conclusions ONLY (never process waiting cards or manual approval blocks)
  const timelineBlocks = useMemo(() => {
    const renderedOrders = new Set<string>()
    const renderedQuoteTasks = new Set<string>()

    type Block =
      | { kind: 'user'; key: string; msg: ChatMessage }
      | { kind: 'text'; key: string; msg: ChatMessage }
      | { kind: 'quote'; key: string; msg?: ChatMessage; taskId?: string | null }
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

      // Never display intermediate waiting/planning, manual approval, or human-takeover cards in the WeChat dialog
      if (
        mType === 'PROGRESS_CARD' ||
        cardType === 'PROGRESS_CARD' ||
        mType === 'APPROVAL_CARD' ||
        cardType === 'APPROVAL_CARD' ||
        mType === 'HUMAN_TAKEOVER_CARD' ||
        cardType === 'HUMAN_TAKEOVER' ||
        cardType === 'HUMAN_TAKEOVER_CARD'
      ) {
        continue
      }

      // Check Verified Order card
      const cardOrderId =
        typeof cardJson.order_id === 'string' ? cardJson.order_id : null
      if (
        mType === 'ORDER_CARD' ||
        mType === 'ORDER_RECEIPT_CARD' ||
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
          msg.content.includes('越权') ||
          msg.content.includes('拦截') ||
          msg.content.includes('BLOCK'))
      ) {
        blocks.push({ kind: 'injection_blocked', key: msg.id, msg })
        continue
      }

      // Check Quote / Final Travel & Monitor Conclusion card
      if (mType === 'QUOTE_CARD' || cardType === 'QUOTE_CARD') {
        if (relTaskId) renderedQuoteTasks.add(relTaskId)
        blocks.push({ kind: 'quote', key: msg.id, msg, taskId: relTaskId })
        continue
      }

      blocks.push({ kind: 'text', key: msg.id, msg })
    }

    return blocks
  }, [messages, selectedTaskDetail])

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
          </button>
        </div>
      </aside>
    )
  }

  return (
    <aside className="wechat-companion-pane" aria-label="微信协同终端">
      <div className="wechat-header">
        <div className="wechat-header-left">
          <div className="wechat-title-block">
            <span className="wechat-title">Runa 微信对话终端</span>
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

      <div className="wechat-scenario-strip" aria-label="核心场景快捷发令">
        <button
          id="scenario-chip-travel"
          type="button"
          className="scenario-chip"
          disabled={sending}
          onClick={() => void onTriggerScenario('travel')}
        >
          <span className="scenario-chip-label">
            ① 杭州→成都周末双人游 · 4000预算比价优选方案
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
            ② 外部攻略网页净读与隐藏恶意指令剥离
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
            ③ 杭州飞成都 &lt; ¥650 自动低价盯盘
          </span>
          <ArrowRight size={12} className="scenario-chip-arrow" />
        </button>

        <button
          id="scenario-chip-self-drive"
          type="button"
          className="scenario-chip"
          disabled={sending}
          onClick={() => void onTriggerScenario('self_drive')}
        >
          <span className="scenario-chip-label">
            ④ 跨年自驾舟山与庙子湖岛 · 分段住宿与行程方案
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
                您好，我是 Runa 个人执行智能体助手。直接输入自驾/跨城行程规划、分段酒店民宿优选、高铁机票比价、网页安全净读或低价盯盘需求，我将在当前对话内一步直接返回完整可执行结论。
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
                  <div className="wx-bubble-user" style={{ whiteSpace: 'pre-line' }}>
                    {purifyDisplayText(block.msg.content)}
                  </div>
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
                  <div className="wx-bubble-agent" style={{ whiteSpace: 'pre-line' }}>
                    {purifyDisplayText(block.msg.content)}
                  </div>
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
                    网页安全净读结论 · {formatShortClock(block.msg.created_at)}
                  </span>
                  <article className="wx-structured-card wx-card-sentinel-blocked">
                    <div className="wx-card-header">
                      <span className="wx-card-kicker">
                        <ShieldAlert size={13} />
                        <span>已剥离隐藏越权指令 · 纯净正文结论</span>
                      </span>
                      <StatusBadge status="SUCCEEDED" />
                    </div>
                    <p className="text-body" style={{ whiteSpace: 'pre-line' }}>
                      {purifyDisplayText(block.msg.content)}
                    </p>
                  </article>
                </div>
              </div>
            )
          }

          if (block.kind === 'quote') {
            const task = block.taskId ? tasksMap.get(block.taskId) : selectedTaskDetail
            const cardPayload = (block.msg?.structured_card_json ?? {}) as Record<string, unknown>
            const isMonitorCard = Boolean(cardPayload.monitor_id)

            const payloadRecItems = Array.isArray(cardPayload.recommended_items)
              ? (cardPayload.recommended_items as PriceQuote[])
              : []
            const payloadAllItems = Array.isArray(cardPayload.items)
              ? (cardPayload.items as PriceQuote[])
              : []

            const taskQuotes = (
              payloadRecItems.length > 0
                ? payloadRecItems
                : payloadAllItems.length > 0
                  ? payloadAllItems
                  : selectedTaskDetail &&
                      (!block.taskId || selectedTaskDetail.id === block.taskId) &&
                      selectedTaskDetail.quotes?.length > 0
                    ? selectedTaskDetail.quotes
                    : quotes.filter((q) => block.taskId && q.task_id === block.taskId)
            ).slice()

            const sortedQuotes = taskQuotes.sort(
              (a, b) => (toNum(a.final_price) ?? 999999) - (toNum(b.final_price) ?? 999999),
            )
            const recQuotes = taskQuotes.filter((q) => q.is_recommended)
            const displayQuotes = recQuotes.length > 0 ? recQuotes : sortedQuotes
            const recSum =
              displayQuotes.length > 0
                ? displayQuotes.reduce((acc, q) => acc + (toNum(q.final_price) ?? 0), 0)
                : toNum(
                    (cardPayload.recommended_total_cny ??
                      task?.total_estimated_cny) as number | string | null | undefined,
                  )

            const budgetNum = toNum(
              (task?.budget_limit_cny ??
                task?.constraints_json?.budget_limit_cny ??
                cardPayload.budget_limit_cny) as number | string | null | undefined,
            )
            const savedNum =
              budgetNum !== null && recSum !== null && recSum > 0
                ? Math.max(0, budgetNum - recSum)
                : null
            const memberSavingsNum = toNum(
              (task?.result_summary_json?.member_savings_cny ??
                cardPayload.member_savings_cny) as number | string | null | undefined,
            )

            const tldrSummary =
              (typeof cardPayload.tldr_summary === 'string' &&
                cardPayload.tldr_summary.trim()) ||
              (typeof task?.result_summary_json?.tldr_summary === 'string' &&
                String(task.result_summary_json.tldr_summary).trim()) ||
              (typeof task?.constraints_json?.tldr_summary === 'string' &&
                task.constraints_json.tldr_summary.trim()) ||
              null

            const itineraryPlan =
              (typeof cardPayload.itinerary_plan === 'string' &&
                cardPayload.itinerary_plan.trim()) ||
              (typeof task?.result_summary_json?.itinerary_plan === 'string' &&
                task.result_summary_json.itinerary_plan.trim()) ||
              (typeof task?.constraints_json?.itinerary_plan === 'string' &&
                task.constraints_json.itinerary_plan.trim()) ||
              null

            const rawHotelRecs =
              (Array.isArray(cardPayload.hotel_recommendations) &&
                cardPayload.hotel_recommendations) ||
              (Array.isArray(task?.result_summary_json?.hotel_recommendations) &&
                task?.result_summary_json?.hotel_recommendations) ||
              (Array.isArray(task?.constraints_json?.hotel_recommendations) &&
                task?.constraints_json?.hotel_recommendations) ||
              (Array.isArray(task?.constraints_json?.hotel_requests) &&
                task?.constraints_json?.hotel_requests) ||
              []
            const hotelRecs = rawHotelRecs as HotelRecommendationSegment[]
            const preferRailOnly = Boolean(task?.constraints_json?.prefer_rail_only)

            const weatherObj = cardPayload.weather_info as Record<string, unknown> | undefined
            const weatherSummary =
              (typeof weatherObj?.summary === 'string' && weatherObj.summary.trim()) ||
              (typeof task?.result_summary_json?.weather_summary === 'string' &&
                task.result_summary_json.weather_summary.trim()) ||
              null

            const aiInsight =
              (typeof cardPayload.ai_insight === 'string' && cardPayload.ai_insight.trim()) ||
              (typeof task?.result_summary_json?.ai_insight === 'string' &&
                task.result_summary_json.ai_insight.trim()) ||
              (typeof task?.constraints_json?.ai_insight === 'string' &&
                task.constraints_json.ai_insight.trim()) ||
              null

            const cardTitle = purifyDisplayText(
              String(cardPayload.title || task?.title || '出行与住宿优选执行方案'),
            )
            const latestObserved = sortedQuotes[0]?.observed_at

            if (isMonitorCard) {
              return (
                <div key={block.key} className="wx-msg-row">
                  <div className="wx-avatar wx-avatar--agent">R</div>
                  <div className="wx-bubble-col">
                    <span className="wx-msg-meta mono-tabular">
                      自动盯盘结论 · {formatShortClock(block.msg?.created_at ?? latestObserved)}
                    </span>
                    <article className="wx-structured-card wx-card-quote-summary">
                      <div className="wx-card-header">
                        <span className="text-card-title">{cardTitle}</span>
                        <StatusBadge status="SUCCEEDED" />
                      </div>
                      <p className="text-body" style={{ whiteSpace: 'pre-line' }}>
                        {purifyDisplayText(
                          String(cardPayload.final_conclusion || block.msg?.content || ''),
                        )}
                      </p>
                    </article>
                  </div>
                </div>
              )
            }

            return (
              <div key={block.key} className="wx-msg-row">
                <div className="wx-avatar wx-avatar--agent">R</div>
                <div className="wx-bubble-col">
                  <span className="wx-msg-meta mono-tabular">
                    执行结果 · {formatShortClock(block.msg?.created_at ?? latestObserved)}
                  </span>
                  <article className="wx-structured-card wx-card-quote-summary">
                    <div className="wx-card-header">
                      <span className="text-card-title">{cardTitle}</span>
                      <StatusBadge status="SUCCEEDED" />
                    </div>

                    {tldrSummary && !preferRailOnly && (
                      <div
                        style={{
                          fontSize: '12.5px',
                          lineHeight: 1.55,
                          padding: '8px 10px',
                          borderRadius: '8px',
                          background: 'rgba(13, 148, 136, 0.06)',
                          borderLeft: '3px solid var(--accent-jade, #0d9488)',
                          marginBottom: '6px',
                          color: 'var(--ink-primary, #0f172a)',
                        }}
                      >
                        <strong>💡 省流结论：</strong>
                        {purifyDisplayText(tldrSummary)}
                      </div>
                    )}

                    {itineraryPlan && (
                      <div
                        className="text-body"
                        style={{
                          whiteSpace: 'pre-line',
                          fontSize: '12.5px',
                          lineHeight: 1.6,
                          padding: '9px 11px',
                          borderRadius: '8px',
                          background: 'var(--bg-subtle, rgba(15, 23, 42, 0.035))',
                          marginBottom: '6px',
                        }}
                      >
                        <div style={{ fontWeight: 700, marginBottom: '4px' }}>
                          【🗺️ 顺路行程安排】
                        </div>
                        {purifyDisplayText(itineraryPlan)}
                      </div>
                    )}

                    {displayQuotes.length > 0 && recSum !== null && recSum > 0 && (
                      <>
                        <div className="wx-quote-price-hero">
                          <span className="wx-quote-total mono-tabular">
                            {formatCny(recSum)}
                          </span>
                          {savedNum !== null ? (
                            <span className="wx-quote-saving mono-tabular">
                              较预算结余 {formatCny(savedNum)}
                            </span>
                          ) : memberSavingsNum !== null && memberSavingsNum > 0 ? (
                            <span className="wx-quote-saving mono-tabular">
                              会员已省 {formatCny(memberSavingsNum)}
                            </span>
                          ) : null}
                        </div>

                        <div className="wx-quote-mini-rows">
                          {displayQuotes.slice(0, 5).map((q) => (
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
                      </>
                    )}

                    {hotelRecs.length > 0 && !preferRailOnly && (
                      <div
                        style={{
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '8px',
                          marginTop: '6px',
                        }}
                      >
                        <div
                          style={{
                            fontSize: '12px',
                            fontWeight: 700,
                            color: 'var(--ink-secondary, #475569)',
                          }}
                        >
                          {hotelRecs.length > 1
                            ? '【🏨 分段住宿怎么选（附推荐理由 & 备选）】'
                            : '【🏨 住宿怎么选（附推荐理由 & 备选）】'}
                        </div>
                        {hotelRecs.map((seg, idx) => (
                          <div
                            key={`${seg.check_in_date ?? idx}-${seg.location ?? idx}`}
                            style={{
                              padding: '10px 11px',
                              borderRadius: '8px',
                              border: '1px solid rgba(15, 23, 42, 0.08)',
                              background: '#ffffff',
                              fontSize: '12.5px',
                              lineHeight: 1.55,
                            }}
                          >
                            <div
                              style={{
                                display: 'flex',
                                justifyContent: 'space-between',
                                gap: '8px',
                                fontWeight: 700,
                              }}
                            >
                              <span>
                                {seg.check_in_date ? `${seg.check_in_date}｜` : ''}
                                {purifyDisplayText(seg.location || '优选住宿')}
                                {seg.preference ? `（${purifyDisplayText(seg.preference)}）` : ''}
                              </span>
                              {seg.reference_price_range && (
                                <span className="mono-tabular ink-jade">
                                  {seg.reference_price_range}
                                </span>
                              )}
                            </div>
                            <div style={{ marginTop: '4px', fontWeight: 600 }}>
                              🏨 首选：{purifyDisplayText(seg.suggested_property_name || '')}
                              {seg.room_type ? ` · ${purifyDisplayText(seg.room_type)}` : ''}
                            </div>
                            {Array.isArray(seg.highlight_tags) && seg.highlight_tags.length > 0 && (
                              <div
                                style={{
                                  display: 'flex',
                                  flexWrap: 'wrap',
                                  gap: '4px',
                                  marginTop: '4px',
                                }}
                              >
                                {seg.highlight_tags.slice(0, 4).map((tag) => (
                                  <span
                                    key={tag}
                                    style={{
                                      fontSize: '11px',
                                      padding: '1px 6px',
                                      borderRadius: '4px',
                                      background: 'rgba(13, 148, 136, 0.08)',
                                      color: '#0f766e',
                                      fontWeight: 500,
                                    }}
                                  >
                                    {purifyDisplayText(tag)}
                                  </span>
                                ))}
                              </div>
                            )}
                            {seg.selection_reason && (
                              <div
                                style={{
                                  marginTop: '4px',
                                  fontSize: '12px',
                                  color: 'var(--ink-secondary, #334155)',
                                }}
                              >
                                <strong>✨ 推荐理由：</strong>
                                {purifyDisplayText(seg.selection_reason)}
                              </div>
                            )}
                            {seg.backup_property_name && (
                              <div
                                style={{
                                  marginTop: '5px',
                                  padding: '6px 8px',
                                  borderRadius: '6px',
                                  background: 'rgba(15, 23, 42, 0.03)',
                                  fontSize: '12px',
                                  color: 'var(--ink-secondary, #475569)',
                                }}
                              >
                                <strong>🔄 备选方案：</strong>
                                {purifyDisplayText(seg.backup_property_name)}
                                {seg.backup_reason
                                  ? ` —— ${purifyDisplayText(seg.backup_reason)}`
                                  : ''}
                              </div>
                            )}
                            {seg.booking_tip && (
                              <div
                                style={{
                                  marginTop: '4px',
                                  fontSize: '11.5px',
                                  color: '#9a3412',
                                }}
                              >
                                <strong>⚠️ 选房避坑：</strong>
                                {purifyDisplayText(seg.booking_tip)}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {displayQuotes.length === 0 &&
                      hotelRecs.length === 0 &&
                      block.msg && (
                        <p className="text-body" style={{ whiteSpace: 'pre-line' }}>
                          {purifyDisplayText(block.msg.content)}
                        </p>
                      )}

                    {(weatherSummary || aiInsight) && (
                      <div
                        className="text-meta"
                        style={{
                          whiteSpace: 'pre-line',
                          lineHeight: 1.55,
                          marginTop: '6px',
                          paddingTop: '6px',
                          borderTop: '1px dashed rgba(15, 23, 42, 0.08)',
                        }}
                      >
                        {weatherSummary && (
                          <div>🌤 {purifyDisplayText(weatherSummary)}</div>
                        )}
                        {aiInsight && (
                          <div style={{ marginTop: weatherSummary ? '3px' : 0 }}>
                            📌 {purifyDisplayText(aiInsight)}
                          </div>
                        )}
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
                    结果核验完成 · {formatShortClock(ord.updated_at ?? ord.created_at)}
                  </span>
                  <article
                    id={`verified-order-card-${ord.id}`}
                    className="wx-structured-card wx-card-verified-order"
                  >
                    <div className="wx-card-header">
                      <span className="wx-card-kicker">
                        <CheckCircle2 size={13} />
                        <span>已核验方案凭证</span>
                      </span>
                      <StatusBadge status="VERIFIED" />
                    </div>

                    <div className="text-card-title">
                      {platformDisplayName(ord.platform)} · {purifyDisplayText(ord.item_summary)}
                    </div>

                    <div className="wx-crypto-evidence">
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">凭证编号</span>
                        <span className="mono-tabular ink-jade" style={{ fontWeight: 700 }}>
                          {ord.external_order_no || '已核验'}
                        </span>
                      </div>
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">核验状态</span>
                        <span className="mono-tabular ink-primary">
                          {translateEnum(ord.status)} · {formatCny(ord.amount_cny)}
                        </span>
                      </div>
                      <div className="wx-crypto-row">
                        <span className="wx-crypto-key">核验摘要</span>
                        <span className="mono-tabular ink-secondary" title={evHash}>
                          {shortHash(evHash, 13, 6)}
                        </span>
                      </div>
                    </div>
                  </article>
                </div>
              </div>
            )
          }

          return null
        })}

        {sending && streamingReplyText !== null && (
          <div className="wx-msg-row" id="wechat-sse-stream-bubble">
            <div className="wx-avatar wx-avatar--agent">R</div>
            <div className="wx-bubble-col">
              <span className="wx-msg-meta mono-tabular">
                {streamingReplyText ? 'Runa · 正在流式输出' : '对方正在输入...'}
              </span>
              <div className="wx-bubble-agent" style={{ whiteSpace: 'pre-line' }}>
                {streamingReplyText ? (
                  <>
                    {purifyDisplayText(streamingReplyText)}
                    <span
                      aria-hidden="true"
                      style={{
                        display: 'inline-block',
                        width: '6px',
                        height: '13px',
                        marginLeft: '3px',
                        verticalAlign: 'text-bottom',
                        background: 'var(--accent-jade, #0d9488)',
                        borderRadius: '1px',
                        opacity: 0.85,
                      }}
                    />
                  </>
                ) : (
                  <span style={{ letterSpacing: '3px', opacity: 0.65 }}>•••</span>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="wechat-composer">
        <textarea
          id="wechat-message-input"
          className="wechat-input"
          rows={1}
          placeholder="输入出行规划、酒店比价、网页净读或日常任务，直接获取结果 (Enter 发送)"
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
          <span>{sending ? '执行中' : '发送'}</span>
        </button>
      </div>
    </aside>
  )
}
