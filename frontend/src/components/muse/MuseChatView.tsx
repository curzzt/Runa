import {
  ArrowUp,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FolderOpen,
  RotateCcw,
  ShieldAlert,
  Sparkles,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type {
  Approval,
  ChatMessage,
  MuseSoulConfig,
  PriceQuote,
  TaskDetail,
  TaskSummary,
} from '../../types/runa'
import {
  formatCny,
  formatShortClock,
  platformDisplayName,
  toNum,
} from '../../utils/format'
import { purifyDisplayText } from '../../utils/i18n'
import type { WeChatQuickScenario } from '../wechat/WeChatCompanionPane'
import { MarkdownProse } from './MarkdownProse'
import { MuseAvatar } from './MuseAvatar'

interface MuseChatViewProps {
  soul: MuseSoulConfig
  sideChatTitle: string | null
  messages: ChatMessage[]
  tasks: TaskSummary[]
  selectedTaskDetail: TaskDetail | null
  quotes: PriceQuote[]
  pendingApprovals: Approval[]
  sending: boolean
  streamingReplyText: string | null
  busyActionId: string | null
  onSendMessage: (text: string) => Promise<void>
  onTriggerScenario: (scenario: WeChatQuickScenario) => Promise<void>
  onDecideApproval: (
    approval: Approval,
    decision: 'APPROVE' | 'REJECT',
  ) => Promise<void>
  onInspectTaskInGoals: (taskId: string) => void
  onOpenLibrary: () => void
}

const REACTIONS = ['👍', '❤️', '✨', '🙏']

const WELCOME_STARTERS: Array<{
  title: string
  desc: string
  scenario?: WeChatQuickScenario
  prompt?: string
  emoji: string
}> = [
  {
    emoji: '🚄',
    title: '杭州 → 成都周末双人游比价',
    desc: '自动核验 12306、携程、飞猪与亚朵真实价差，给出省流优选方案',
    scenario: 'travel',
  },
  {
    emoji: '🏝️',
    title: '跨年舟山 + 东极岛自驾与海景民宿',
    desc: '按日期自动规划上岛船票、亚朵住宿与避坑清单，零编造直接可用',
    scenario: 'self_drive',
  },
  {
    emoji: '📉',
    title: '杭州飞成都 < ¥650 自动低价盯盘',
    desc: '开启后台定时巡检，价格触发阈值后主动推送微信提醒',
    scenario: 'monitor',
  },
  {
    emoji: '🛡️',
    title: '外部攻略网页净读与恶意指令拦截',
    desc: '安全净读网页内容，Sentinel 自动剥离隐藏 Prompt Injection',
    scenario: 'injection',
  },
]

export function MuseChatView({
  soul,
  sideChatTitle,
  messages,
  tasks,
  selectedTaskDetail,
  quotes,
  pendingApprovals,
  sending,
  streamingReplyText,
  busyActionId,
  onSendMessage,
  onTriggerScenario,
  onDecideApproval,
  onInspectTaskInGoals,
  onOpenLibrary,
}: MuseChatViewProps) {
  const [draft, setDraft] = useState('')
  const [expandedTaskSteps, setExpandedTaskSteps] = useState<Record<string, boolean>>({})
  const [pickedReactions, setPickedReactions] = useState<Record<string, string>>({})
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)

  const tasksMap = useMemo(() => {
    const map = new Map<string, TaskSummary | TaskDetail>()
    for (const t of tasks) map.set(t.id, t)
    if (selectedTaskDetail) map.set(selectedTaskDetail.id, selectedTaskDetail)
    return map
  }, [tasks, selectedTaskDetail])

  // Keep only visible conversation bubbles (hide noisy process/waiting cards, matching Muse calm timeline)
  const visibleMessages = useMemo(() => {
    return messages.filter((m) => {
      if (m.direction === 'INBOUND') return true
      if (
        m.msg_type === 'PROGRESS_CARD' ||
        m.msg_type === 'APPROVAL_CARD' ||
        m.msg_type === 'HUMAN_TAKEOVER_CARD'
      ) {
        return false
      }
      return Boolean((m.content || '').trim())
    })
  }, [messages])

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [visibleMessages.length, sending, streamingReplyText, pendingApprovals.length])

  const handleSend = async () => {
    const trimmed = draft.trim()
    if (!trimmed || sending) return
    setDraft('')
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }
    await onSendMessage(trimmed)
  }

  const handleQuickPrompt = (text: string) => {
    setDraft(text)
    textareaRef.current?.focus()
  }

  return (
    <>
      <div ref={scrollRef} className="muse-chat-scroll">
        <div className="muse-chat-container">
          {sideChatTitle && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '9px 14px',
                borderRadius: 12,
                background: 'var(--muse-rail-bg)',
                border: '1px solid var(--muse-border)',
                fontSize: 12.5,
                color: 'var(--muse-ink-2)',
              }}
            >
              <span>
                当前位于分支对话 <strong>{sideChatTitle}</strong> · {soul.agentName} 仍与主对话共享长期记忆
              </span>
            </div>
          )}

          {visibleMessages.length === 0 && !sending && (
            <div className="muse-chat-welcome">
              <MuseAvatar persona={soul.persona} size={68} working={false} />
              <h1 className="muse-welcome-title">
                你好，我是 {soul.agentName}
              </h1>
              <p className="muse-welcome-sub">
                像给朋友发消息一样把事情交代给我——我可以查真实比价、规划行程、后台盯盘并在关键操作前向你确认。你可以随时打断或连续交代多项任务。
              </p>

              <div className="muse-starter-grid">
                {WELCOME_STARTERS.map((item) => (
                  <button
                    key={item.title}
                    type="button"
                    className="muse-starter-card"
                    onClick={() => {
                      if (item.scenario) {
                        void onTriggerScenario(item.scenario)
                      } else if (item.prompt) {
                        void onSendMessage(item.prompt)
                      }
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
                      <span style={{ fontSize: 18 }}>{item.emoji}</span>
                      <ArrowUpRight size={14} style={{ color: 'var(--muse-ink-3)' }} />
                    </div>
                    <strong style={{ fontSize: 13.5, color: 'var(--muse-ink)' }}>
                      {item.title}
                    </strong>
                    <span style={{ fontSize: 12, color: 'var(--muse-ink-2)', lineHeight: 1.5 }}>
                      {item.desc}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {visibleMessages.map((msg) => {
            const isUser = msg.direction === 'INBOUND'
            const cleanText = purifyDisplayText(msg.content || '')
            const relatedTask = msg.related_task_id
              ? tasksMap.get(msg.related_task_id) ?? null
              : null
            const taskQuotes = msg.related_task_id
              ? quotes.filter((q) => q.task_id === msg.related_task_id).slice(0, 3)
              : []
            const isStepsOpen = Boolean(
              msg.related_task_id && expandedTaskSteps[msg.related_task_id],
            )
            const picked = pickedReactions[msg.id]

            return (
              <div
                key={msg.id}
                className={`muse-msg-row ${isUser ? 'is-user' : 'is-agent'}`}
              >
                {!isUser && (
                  <div className="muse-msg-agent-meta">
                    <MuseAvatar persona={soul.persona} size={24} />
                    <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--muse-ink-2)' }}>
                      {soul.agentName}
                    </span>
                    {relatedTask && (
                      <button
                        type="button"
                        className="muse-step-chip"
                        onClick={() =>
                          setExpandedTaskSteps((prev) => ({
                            ...prev,
                            [relatedTask.id]: !prev[relatedTask.id],
                          }))
                        }
                      >
                        <CheckCircle2 size={12} style={{ color: 'var(--muse-sage)' }} />
                        <span>
                          {relatedTask.status === 'SUCCEEDED'
                            ? '已核实完成'
                            : String(relatedTask.status) === 'BLOCKED'
                              ? '安全护盾拦截'
                              : '查看执行轨迹'}
                        </span>
                        {isStepsOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                      </button>
                    )}
                  </div>
                )}

                {!isUser && relatedTask && isStepsOpen && (
                  <div
                    style={{
                      maxWidth: 'min(680px, 92%)',
                      width: '100%',
                      border: '1px solid var(--muse-border)',
                      borderRadius: 14,
                      background: 'var(--muse-card-subtle)',
                      padding: '10px 13px',
                      fontSize: 12.5,
                      color: 'var(--muse-ink-2)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 6,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <strong style={{ color: 'var(--muse-ink)' }}>
                        {purifyDisplayText(relatedTask.title)}
                      </strong>
                      <button
                        type="button"
                        className="muse-edit-link"
                        onClick={() => onInspectTaskInGoals(relatedTask.id)}
                      >
                        在「目标」中审计详情 →
                      </button>
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--muse-ink-3)' }}>
                      任务编号：{relatedTask.id} · 状态：{relatedTask.status}
                    </div>
                  </div>
                )}

                <div className={`muse-bubble ${isUser ? 'is-user' : 'is-agent'}`}>
                  {isUser ? (
                    <div style={{ whiteSpace: 'pre-wrap' }}>{cleanText}</div>
                  ) : (
                    <>
                      <MarkdownProse text={cleanText} />

                      {/* Inline Muse Artifact Preview Card when quotes exist */}
                      {taskQuotes.length > 0 && msg.msg_type === 'QUOTE_CARD' && (
                        <div className="muse-inline-artifact">
                          <div className="muse-inline-artifact-header">
                            <span style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--muse-ink)', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                              <FolderOpen size={14} style={{ color: 'var(--muse-sage)' }} />
                              <span>全网同规格比价成果卡</span>
                            </span>
                            <button
                              type="button"
                              className="muse-edit-link"
                              onClick={onOpenLibrary}
                            >
                              在成果库查看全部 →
                            </button>
                          </div>
                          <div className="muse-quote-pill-grid">
                            {taskQuotes.map((q) => {
                              const total = toNum(q.final_price ?? q.listed_price)
                              return (
                                <div
                                  key={q.id}
                                  className={`muse-quote-mini ${q.is_recommended ? 'is-best' : ''}`}
                                >
                                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                                    <span style={{ fontSize: 12, fontWeight: 600 }}>
                                      {platformDisplayName(q.platform)}
                                    </span>
                                    {q.is_recommended && (
                                      <span className="muse-nav-badge is-sage">优选</span>
                                    )}
                                  </div>
                                  <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--muse-ink)' }} className="mono-tabular">
                                    {formatCny(total)}
                                  </div>
                                  <div style={{ fontSize: 11.5, color: 'var(--muse-ink-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                    {purifyDisplayText(q.title)}
                                  </div>
                                </div>
                              )
                            })}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>

                <div className="muse-msg-footer">
                  <span className="muse-msg-time">
                    {formatShortClock(msg.created_at)}
                    {msg.channel === 'WECOM' ? ' · 企业微信' : msg.channel === 'OPENCLAW_WEIXIN' ? ' · 微信同步' : ''}
                  </span>
                  <div className={`muse-reaction-bar ${picked ? 'has-active' : ''}`}>
                    {REACTIONS.map((emoji) => (
                      <button
                        key={emoji}
                        type="button"
                        className={`muse-reaction-btn ${picked === emoji ? 'is-picked' : ''}`}
                        onClick={() =>
                          setPickedReactions((prev) => ({
                            ...prev,
                            [msg.id]: prev[msg.id] === emoji ? '' : emoji,
                          }))
                        }
                        title="回应这条消息"
                      >
                        {emoji}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )
          })}

          {/* Deterministic Muse Approval Cards directly inline in Chat */}
          {pendingApprovals.map((apr) => {
            const isBusy = busyActionId === apr.id
            return (
              <div key={apr.id} className="muse-msg-row is-agent">
                <div className="muse-approval-card">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 7, color: 'var(--muse-amber)', fontWeight: 700, fontSize: 13.5 }}>
                      <ShieldAlert size={16} />
                      <span>需要你本人确认（Sentinel 确定性门禁）</span>
                    </div>
                    {apr.amount_cny != null && (
                      <strong className="mono-tabular" style={{ fontSize: 16, color: 'var(--muse-ink)' }}>
                        {formatCny(toNum(apr.amount_cny))}
                      </strong>
                    )}
                  </div>
                  <div style={{ fontSize: 13.5, color: 'var(--muse-ink)', lineHeight: 1.55 }}>
                    {purifyDisplayText(apr.summary_text || '待确认高风险操作')}
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--muse-ink-3)' }}>
                    在获得你的明确批准前，{soul.agentName} 不会执行任何下单、支付或不可逆外发操作。
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 2 }}>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={isBusy}
                      onClick={() => void onDecideApproval(apr, 'APPROVE')}
                    >
                      {isBusy ? '执行中...' : '允许本次执行'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-danger-outline"
                      disabled={isBusy}
                      onClick={() => void onDecideApproval(apr, 'REJECT')}
                    >
                      拒绝
                    </button>
                  </div>
                </div>
              </div>
            )
          })}

          {/* Live Streaming / Working Bubble */}
          {sending && (
            <div className="muse-msg-row is-agent">
              <div className="muse-msg-agent-meta">
                <MuseAvatar persona={soul.persona} size={24} working />
                <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--muse-ink-2)' }}>
                  {soul.agentName}
                </span>
                <span className="muse-step-chip">
                  <Sparkles size={12} style={{ color: 'var(--muse-accent)' }} />
                  <span>正在深度思考与核验...</span>
                </span>
              </div>
              <div className="muse-bubble is-agent">
                {streamingReplyText ? (
                  <MarkdownProse text={purifyDisplayText(streamingReplyText)} />
                ) : (
                  <div style={{ color: 'var(--muse-ink-3)', fontSize: 13.5 }}>
                    收到，正在为你核查与整理方案，马上回来...
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Floating Muse Capsule Composer */}
      <div className="muse-composer-dock">
        <div className="muse-composer-shell">
          <textarea
            ref={textareaRef}
            className="muse-composer-textarea"
            rows={1}
            value={draft}
            placeholder={`告诉 ${soul.agentName} 你想办什么事，随时可以打断或连续交代多项任务...`}
            onChange={(e) => {
              setDraft(e.target.value)
              e.target.style.height = 'auto'
              e.target.style.height = `${Math.min(e.target.scrollHeight, 140)}px`
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                void handleSend()
              }
            }}
          />
          <div className="muse-composer-bar">
            <div className="muse-composer-hints">
              <button
                type="button"
                className="muse-mini-chip"
                onClick={() => handleQuickPrompt('记住 ')}
              >
                <Sparkles size={11} />
                <span>记住偏好</span>
              </button>
              <button
                type="button"
                className="muse-mini-chip"
                onClick={() => void onSendMessage('查看记忆')}
              >
                <span>查看记忆</span>
              </button>
              <button
                type="button"
                className="muse-mini-chip"
                onClick={() => void onSendMessage('新对话')}
              >
                <RotateCcw size={11} />
                <span>新对话</span>
              </button>
            </div>

            <button
              type="button"
              className="muse-send-circle"
              disabled={sending || !draft.trim()}
              onClick={() => void handleSend()}
              aria-label="发送消息"
              title="发送 (Enter)"
            >
              <ArrowUp size={16} />
            </button>
          </div>
        </div>
      </div>
    </>
  )
}
