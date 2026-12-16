import {
  ArrowUpRight,
  Bell,
  CheckCircle2,
  Clock,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  Zap,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import type {
  Approval,
  AuditLogRecord,
  DeviceNode,
  InjectionScanResult,
  MemorySnapshot,
  MuseArtifact,
  MuseBriefingResult,
  MuseIdeaItem,
  MuseRoom,
  PlatformKey,
  QuotesBundle,
  ReconcileResponse,
  ScheduledMonitor,
  SkillRecord,
  TaskDetail,
  TaskSummary,
  WsEventEnvelope,
} from '../../types/runa'
import {
  deduplicateQuotes,
  FEED_AUDIT_LOGS_LIMIT,
  FEED_LIVE_EVENTS_LIMIT,
} from '../../utils/display'
import {
  formatCny,
  formatIsoTime,
  platformDisplayName,
  shortHash,
  toNum,
} from '../../utils/format'
import { purifyDisplayText, translateEnum } from '../../utils/i18n'
import { StatusBadge } from '../common/StatusBadge'
import type { WeChatQuickScenario } from '../wechat/WeChatCompanionPane'
import { MarkdownProse } from './MarkdownProse'

interface MuseRoomsViewProps {
  room: Exclude<MuseRoom, 'chat'>
  tasks: TaskSummary[]
  selectedTaskId: string | null
  taskDetail: TaskDetail | null
  quotesBundle: QuotesBundle
  artifacts: MuseArtifact[]
  museIdeas: MuseIdeaItem[]
  latestBriefing: MuseBriefingResult | null
  briefingBusy: boolean
  approvals: Approval[]
  nodes: DeviceNode[]
  platformOverrides: Partial<Record<PlatformKey, 'AUTHORIZED' | 'SESSION_EXPIRED'>>
  skills: SkillRecord[]
  monitors: ScheduledMonitor[]
  auditLogs: AuditLogRecord[]
  liveEvents: WsEventEnvelope[]
  memory: MemorySnapshot | null
  busyActionId: string | null
  refreshingQuotes: boolean
  lastReconcileResult: ReconcileResponse | null
  injectionPayload: string
  injectionSourceUrl: string
  injectionScanResult: InjectionScanResult | null
  onSelectTask: (taskId: string) => void
  onCrystallizeSkill: (task: TaskDetail) => Promise<void>
  onReconcileTask: (taskId: string) => Promise<void>
  onCancelTask: (taskId: string) => Promise<void>
  onCreateDrillTask: () => Promise<void>
  onRefreshQuotes: () => Promise<void>
  onOpenArtifact: (artifactId: string) => Promise<void>
  onDeleteArtifact: (artifactId: string) => Promise<void>
  onGenerateBriefing: () => Promise<void>
  onReplaySkill: (skill: SkillRecord) => Promise<void>
  onTriggerMonitor: (monitor: ScheduledMonitor) => Promise<void>
  onToggleMonitorStatus: (monitor: ScheduledMonitor) => Promise<void>
  onCreateDefaultMonitor: () => Promise<void>
  onDecideApproval: (
    approval: Approval,
    decision: 'APPROVE' | 'REJECT',
  ) => Promise<void>
  onChangeInjectionPayload: (payload: string, url?: string) => void
  onRunInjectionScan: () => Promise<void>
  onTogglePlatformSession: (
    platform: PlatformKey,
    action: 'EXPIRE_SESSION' | 'AUTHORIZE',
  ) => Promise<void>
  onSendIdeaToChat: (text: string) => Promise<void>
  onTriggerScenario: (scenario: WeChatQuickScenario) => Promise<void>
}

const PLATFORMS: PlatformKey[] = ['ctrip', '12306', 'fliggy', 'meituan', 'atour']

export function MuseRoomsView({
  room,
  tasks,
  selectedTaskId,
  taskDetail,
  quotesBundle,
  artifacts,
  museIdeas,
  latestBriefing,
  briefingBusy,
  approvals,
  nodes,
  platformOverrides,
  skills,
  monitors,
  auditLogs,
  liveEvents,
  memory,
  busyActionId,
  refreshingQuotes,
  lastReconcileResult,
  injectionPayload,
  injectionSourceUrl,
  injectionScanResult,
  onSelectTask,
  onCrystallizeSkill,
  onReconcileTask,
  onCancelTask,
  onCreateDrillTask,
  onRefreshQuotes,
  onOpenArtifact,
  onDeleteArtifact,
  onGenerateBriefing,
  onReplaySkill,
  onTriggerMonitor,
  onToggleMonitorStatus,
  onCreateDefaultMonitor,
  onDecideApproval,
  onChangeInjectionPayload,
  onRunInjectionScan,
  onTogglePlatformSession,
  onSendIdeaToChat,
  onTriggerScenario,
}: MuseRoomsViewProps) {
  const [libraryTab, setLibraryTab] = useState<'all' | 'artifacts' | 'quotes' | 'skills' | 'monitors'>('all')
  const [showRawAuditInGoal, setShowRawAuditInGoal] = useState(false)

  const uniqueQuotes = useMemo(
    () => deduplicateQuotes(quotesBundle.quotes),
    [quotesBundle.quotes],
  )

  const personalizedIdeas = useMemo(() => {
    const base: Array<{
      tag: string
      title: string
      desc: string
      scenario?: WeChatQuickScenario
      prompt?: string
    }> = [
      {
        tag: '差旅比价',
        title: '杭州 → 成都周末双人游（4000 预算）',
        desc: '自动横向对比 12306、携程、飞猪与亚朵真实价差，输出最优组合与省钱清单。',
        scenario: 'travel',
      },
      {
        tag: '自驾行程',
        title: '舟山 + 东极岛庙子湖 3 天 2 晚方案',
        desc: '自动拆解跨年上岛船票、舟山亚朵与海景民宿推荐、避坑指南与天气核验。',
        scenario: 'self_drive',
      },
      {
        tag: '持续盯盘',
        title: '杭州飞成都低于 ¥650 自动低价提醒',
        desc: '由后台巡检任务持续追踪票价，命中阈值后第一时间推送到你的微信。',
        scenario: 'monitor',
      },
      {
        tag: '安全净读',
        title: '外部攻略网页净读与 Prompt 注入拦截',
        desc: '安全抓取第三方网页，自动剥离隐藏恶意指令并生成可审计摘要。',
        scenario: 'injection',
      },
    ]

    if (memory && memory.preferences.length > 0) {
      const pref = memory.preferences[0].content
      base.unshift({
        tag: '基于你的 MEMORY.md',
        title: `按你的偏好规划下一次周末短途出行`,
        desc: `已结合你保存的长期记忆「${pref.slice(0, 36)}」，直接为你推荐贴合习惯的路线与住宿。`,
        prompt: `结合我之前保存的出行偏好（${pref}），帮我推荐 2 个这周末出发的 2 天 1 晚轻松短途方案。`,
      })
    }
    return base
  }, [memory])

  /* ========================================================================
     ROOM: GOALS (目标与进度)
     ======================================================================== */
  if (room === 'goals') {
    const activeDetail =
      taskDetail && taskDetail.id === selectedTaskId ? taskDetail : taskDetail ?? null
    return (
      <div className="muse-room-scroll">
        <div className="muse-room-inner">
          <div className="muse-room-hero">
            <div>
              <h1 className="muse-room-title">目标与进度</h1>
              <p className="muse-room-subtitle">
                你交给 Runa 的所有事项都会在这里持续跟踪；点击任意目标按需展开执行步骤与审计证据。
              </p>
            </div>
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              disabled={busyActionId === 'drill-task'}
              onClick={() => void onCreateDrillTask()}
            >
              <Plus size={13} />
              <span>新建比价目标演练</span>
            </button>
          </div>

          <div className="muse-editorial-grid">
            {tasks.length === 0 ? (
              <div className="muse-editorial-card">
                <strong style={{ fontSize: 14 }}>还没有进行中的目标</strong>
                <span style={{ fontSize: 13, color: 'var(--muse-ink-2)' }}>
                  回到「主对话」直接用自然语言说出你的目标，Runa 会自动拆解并在这里跟踪进度。
                </span>
              </div>
            ) : (
              tasks.map((t) => {
                const isSelected = t.id === (selectedTaskId || activeDetail?.id)
                const done = t.status === 'SUCCEEDED'
                const failed = t.status === 'FAILED' || t.status === 'CANCELLED'
                const pct = done
                  ? 100
                  : failed
                    ? 100
                    : t.status === 'WAITING_APPROVAL'
                      ? 70
                      : t.status === 'EXECUTING'
                        ? 50
                        : 35
                return (
                  <div
                    key={t.id}
                    className="muse-editorial-card is-interactive"
                    style={
                      isSelected
                        ? { borderColor: 'var(--muse-ink)', boxShadow: 'var(--muse-shadow-sm)' }
                        : undefined
                    }
                    onClick={() => onSelectTask(t.id)}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--muse-ink-3)' }}>
                        <Target size={13} />
                        <span className="mono-tabular">{t.id.slice(0, 12)}</span>
                      </span>
                      <StatusBadge status={t.status} />
                    </div>
                    <strong style={{ fontSize: 14.5, lineHeight: 1.45, color: 'var(--muse-ink)' }}>
                      {purifyDisplayText(t.title)}
                    </strong>
                    <div className="muse-progress-track">
                      <div
                        className={`muse-progress-fill ${done ? '' : 'is-active'}`}
                        style={{
                          width: `${pct}%`,
                          ...(failed
                            ? {
                                background:
                                  t.status === 'FAILED' ? '#E11D48' : '#A8A29E',
                                opacity: 0.45,
                              }
                            : {}),
                        }}
                      />
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
                      <span>{formatIsoTime(t.created_at)}</span>
                      {t.total_estimated_cny != null && (
                        <strong className="mono-tabular" style={{ color: 'var(--muse-ink)' }}>
                          {formatCny(toNum(t.total_estimated_cny))}
                        </strong>
                      )}
                    </div>
                  </div>
                )
              })
            )}
          </div>

          {activeDetail && (
            <section className="muse-editorial-card" style={{ gap: 14 }}>
              <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                <div>
                  <div style={{ fontSize: 12, color: 'var(--muse-ink-3)', marginBottom: 4 }}>
                    目标详情 · {activeDetail.id}
                  </div>
                  <h2 style={{ margin: 0, fontSize: 17, fontWeight: 700 }}>
                    {purifyDisplayText(activeDetail.title)}
                  </h2>
                  <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--muse-ink-2)' }}>
                    原始指令：{purifyDisplayText(activeDetail.raw_input)}
                  </p>
                </div>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-secondary"
                    disabled={busyActionId === `reconcile-${activeDetail.id}`}
                    onClick={() => void onReconcileTask(activeDetail.id)}
                  >
                    <RefreshCw size={12} />
                    <span>超时对账核验</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={busyActionId === 'crystallize'}
                    onClick={() => void onCrystallizeSkill(activeDetail)}
                  >
                    <Sparkles size={12} />
                    <span>沉淀为可复用技能</span>
                  </button>
                  {activeDetail.status !== 'SUCCEEDED' && activeDetail.status !== 'CANCELLED' && (
                    <button
                      type="button"
                      className="btn btn-sm btn-danger-outline"
                      disabled={busyActionId === `cancel-${activeDetail.id}`}
                      onClick={() => void onCancelTask(activeDetail.id)}
                    >
                      取消目标
                    </button>
                  )}
                </div>
              </div>

              {lastReconcileResult && lastReconcileResult.task_id === activeDetail.id && (
                <div
                  style={{
                    padding: '9px 12px',
                    borderRadius: 10,
                    background: 'var(--muse-sage-soft)',
                    color: 'var(--muse-sage)',
                    fontSize: 12.5,
                    fontWeight: 600,
                  }}
                >
                  对账结果：{lastReconcileResult.summary}（重复副作用：{lastReconcileResult.duplicate_side_effects}）
                </div>
              )}

              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <strong style={{ fontSize: 13 }}>执行步骤清单（{activeDetail.steps?.length || 0} 步）</strong>
                  <button
                    type="button"
                    className="muse-edit-link"
                    onClick={() => setShowRawAuditInGoal((v) => !v)}
                  >
                    {showRawAuditInGoal ? '收起审计详情' : '查看底层审计详情'}
                  </button>
                </div>

                {(activeDetail.steps || []).map((st, idx) => (
                  <div key={st.id} className="muse-step-row">
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--muse-ink)' }}>
                        {idx + 1}. {purifyDisplayText(st.name)}
                      </span>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        {st.duration_ms != null && (
                          <span className="mono-tabular" style={{ fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
                            {st.duration_ms}ms
                          </span>
                        )}
                        <StatusBadge status={st.status} />
                      </div>
                    </div>
                    {showRawAuditInGoal && (
                      <div style={{ fontSize: 11.5, color: 'var(--muse-ink-3)' }} className="mono-tabular">
                        执行层级：{translateEnum(st.executor_tier || st.stage)} · 节点标识：
                        {shortHash(st.id)}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>
    )
  }

  /* ========================================================================
     ROOM: LIBRARY (成果库 — 比价方案 / 技能资产 / 定时巡检)
     ======================================================================== */
  if (room === 'library') {
    return (
      <div className="muse-room-scroll">
        <div className="muse-room-inner">
          <div className="muse-room-hero">
            <div>
              <h1 className="muse-room-title">成果库</h1>
              <p className="muse-room-subtitle">
                对话会不断滚动，但 Runa 为你生成的比价方案、沉淀技能与定时巡检都会整洁归档在这里。
              </p>
            </div>
            <div className="muse-pill-tabs">
              {(
                [
                  ['all', '全部'],
                  ['artifacts', `交互成果 (${artifacts.length})`],
                  ['quotes', `比价方案 (${uniqueQuotes.length})`],
                  ['skills', `可复用技能 (${skills.length})`],
                  ['monitors', `定时巡检 (${monitors.length})`],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={`muse-pill-tab ${libraryTab === key ? 'is-active' : ''}`}
                  onClick={() => setLibraryTab(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {(libraryTab === 'all' || libraryTab === 'artifacts') && (
            <section style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                <strong style={{ fontSize: 15 }}>交互应用与深度成果（Artifacts / Spaces）</strong>
                <span style={{ fontSize: 12, color: 'var(--muse-ink-3)' }}>
                  支持 HTML 交互看板、Markdown 调研报告与 CSV 数据表
                </span>
              </div>
              {artifacts.length === 0 ? (
                <div className="muse-editorial-card" style={{ fontSize: 13, color: 'var(--muse-ink-2)' }}>
                  还没有生成的交互成果。试试在「主对话」里说「用 Python 沙箱算 50 万房贷并做一个交互式 HTML 测算看板」，成果会自动归档到这里！
                </div>
              ) : (
                <div className="muse-editorial-grid">
                  {artifacts.map((art) => (
                    <div key={art.id} className="muse-editorial-card">
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                        <span className="muse-nav-badge is-sage">
                          {art.artifact_type === 'HTML_APP'
                            ? '✨ 交互应用'
                            : art.artifact_type === 'CSV_TABLE'
                              ? '📊 数据表'
                              : '📄 深度文档'}
                        </span>
                        <span style={{ fontSize: 11, color: 'var(--muse-ink-3)' }}>
                          {formatIsoTime(art.created_at)}
                        </span>
                      </div>
                      <strong style={{ fontSize: 14.5, lineHeight: 1.4 }}>{art.title}</strong>
                      <p style={{ margin: 0, fontSize: 12.5, color: 'var(--muse-ink-2)', lineHeight: 1.55 }}>
                        {art.summary || '点击打开交互预览或下载保存'}
                      </p>
                      <div style={{ display: 'flex', gap: 6, marginTop: 2 }}>
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          onClick={() => void onOpenArtifact(art.id)}
                        >
                          打开预览
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger-outline"
                          onClick={() => void onDeleteArtifact(art.id)}
                        >
                          删除
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          {(libraryTab === 'all' || libraryTab === 'quotes') && (
            <section style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                <strong style={{ fontSize: 15 }}>全网同规格比价成果</strong>
                <button
                  type="button"
                  className="btn btn-sm btn-secondary"
                  disabled={refreshingQuotes}
                  onClick={() => void onRefreshQuotes()}
                >
                  <RefreshCw size={12} />
                  <span>{refreshingQuotes ? '抓取核验中...' : '立即复核最新价格'}</span>
                </button>
              </div>
              {uniqueQuotes.length === 0 ? (
                <div className="muse-editorial-card" style={{ fontSize: 13, color: 'var(--muse-ink-2)' }}>
                  暂无已抓取的实时报价。回到「主对话」发送比价需求后，真实报价卡片会自动沉淀到这里。
                </div>
              ) : (
                <div className="muse-editorial-grid">
                  {uniqueQuotes.map((q) => (
                    <div
                      key={q.id}
                      className="muse-editorial-card"
                      style={q.is_recommended ? { borderColor: 'rgba(21, 128, 61, 0.35)' } : undefined}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                        <span style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--muse-ink-2)' }}>
                          {platformDisplayName(q.platform)} · {translateEnum(q.item_type)}
                        </span>
                        {q.is_recommended && <span className="muse-nav-badge is-sage">全网优选</span>}
                      </div>
                      <strong style={{ fontSize: 14, lineHeight: 1.45 }}>
                        {purifyDisplayText(q.title)}
                      </strong>
                      <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', marginTop: 2 }}>
                        <span className="mono-tabular" style={{ fontSize: 20, fontWeight: 700, color: 'var(--muse-ink)' }}>
                          {formatCny(toNum(q.final_price ?? q.listed_price))}
                        </span>
                        <span style={{ fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
                          {translateEnum(q.access_tier || 'LIVE')}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          {(libraryTab === 'all' || libraryTab === 'skills') && (
            <section style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <strong style={{ fontSize: 15 }}>已沉淀的可复用技能（Skills）</strong>
              {skills.length === 0 ? (
                <div className="muse-editorial-card" style={{ fontSize: 13, color: 'var(--muse-ink-2)' }}>
                  暂无沉淀技能。完成任意比价或出行目标后，可在「目标与进度」中一键沉淀为可复用技能。
                </div>
              ) : (
                <div className="muse-editorial-grid">
                  {skills.map((sk) => (
                    <div key={sk.id} className="muse-editorial-card">
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                        <span className="muse-nav-badge">{sk.version || 'v1.0'}</span>
                        <span style={{ fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
                          成功复用 {sk.success_count ?? 0} 次
                        </span>
                      </div>
                      <strong style={{ fontSize: 14 }}>{purifyDisplayText(sk.name)}</strong>
                      <p style={{ margin: 0, fontSize: 12.5, color: 'var(--muse-ink-2)', lineHeight: 1.55 }}>
                        {purifyDisplayText(sk.description || '确定性参数化执行模板')}
                      </p>
                      <button
                        type="button"
                        className="btn btn-sm btn-secondary"
                        disabled={busyActionId === `skill-${sk.id}`}
                        onClick={() => void onReplaySkill(sk)}
                      >
                        <Zap size={12} />
                        <span>一键重放执行</span>
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          {(libraryTab === 'all' || libraryTab === 'monitors') && (
            <section style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                <strong style={{ fontSize: 15 }}>后台定时巡检与低价盯盘</strong>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={busyActionId === 'create-monitor'}
                  onClick={() => void onCreateDefaultMonitor()}
                >
                  <Plus size={12} />
                  <span>新建低价巡检</span>
                </button>
              </div>
              {monitors.length === 0 ? (
                <div className="muse-editorial-card" style={{ fontSize: 13, color: 'var(--muse-ink-2)' }}>
                  暂无后台定时巡检任务。点击右上角「新建低价巡检」或在「主对话」里让 Runa 帮你盯盘低价。
                </div>
              ) : (
                <div className="muse-editorial-grid">
                  {monitors.map((mon) => {
                    const active = mon.status === 'ACTIVE'
                    const criteria = mon.target_criteria_json ?? {}
                    const isReminder = mon.monitor_type === 'REMINDER' || criteria.item_type === 'reminder'
                    const threshold = criteria.threshold_cny
                    return (
                      <div key={mon.id} className="muse-editorial-card">
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, color: 'var(--muse-ink-3)' }}>
                            <Clock size={12} />
                            <span className="mono-tabular">{mon.cron_expr}</span>
                          </span>
                          <StatusBadge status={mon.status} />
                        </div>
                        <strong style={{ fontSize: 14 }}>{purifyDisplayText(mon.name)}</strong>
                        <div style={{ fontSize: 12.5, color: 'var(--muse-ink-2)' }}>
                          {isReminder
                            ? '任务类型：定时提醒'
                            : `触发阈值：${threshold != null ? formatCny(toNum(threshold)) : '实时监控'}`}
                        </div>
                        <div style={{ display: 'flex', gap: 6, marginTop: 2 }}>
                          <button
                            type="button"
                            className="btn btn-sm btn-secondary"
                            disabled={busyActionId === `trigger-${mon.id}`}
                            onClick={() => void onTriggerMonitor(mon)}
                          >
                            <Bell size={12} />
                            <span>立即巡检</span>
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-secondary"
                            disabled={busyActionId === `toggle-job-${mon.id}`}
                            onClick={() => void onToggleMonitorStatus(mon)}
                          >
                            {active ? <Pause size={12} /> : <Play size={12} />}
                            <span>{active ? '暂停' : '恢复'}</span>
                          </button>
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    )
  }

  /* ========================================================================
     ROOM: IDEAS (灵感建议 — 由后端 MEMORY.md 与近期目标动态生成)
     ======================================================================== */
  if (room === 'ideas') {
    const activeIdeas = museIdeas.length > 0 ? museIdeas : personalizedIdeas
    return (
      <div className="muse-room-scroll">
        <div className="muse-room-inner">
          <div className="muse-room-hero">
            <div>
              <h1 className="muse-room-title">灵感建议</h1>
              <p className="muse-room-subtitle">
                Runa 结合你的 MEMORY.md 长期记忆、近期目标与 10 项自主执行工具，为你整理可直接交付的建议。
              </p>
            </div>
          </div>

          <div className="muse-editorial-grid">
            {activeIdeas.map((idea) => (
              <div
                key={idea.title}
                className="muse-editorial-card is-interactive"
                onClick={() => {
                  if (idea.scenario) {
                    void onTriggerScenario(idea.scenario)
                  } else if (idea.prompt) {
                    void onSendIdeaToChat(idea.prompt)
                  }
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span className="muse-nav-badge is-sage">{idea.tag}</span>
                  <ArrowUpRight size={15} style={{ color: 'var(--muse-ink-3)' }} />
                </div>
                <strong style={{ fontSize: 15, lineHeight: 1.4 }}>{idea.title}</strong>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--muse-ink-2)', lineHeight: 1.6 }}>
                  {idea.desc}
                </p>
                <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--muse-accent)' }}>
                  交给 Runa 办理 →
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    )
  }

  /* ========================================================================
     ROOM: FEED (动态简报 — 个人晨报/实时后台动态流)
     ======================================================================== */
  if (room === 'feed') {
    const displayedLiveEvents = liveEvents.slice(0, FEED_LIVE_EVENTS_LIMIT)
    const displayedAuditLogs = auditLogs.slice(0, FEED_AUDIT_LOGS_LIMIT)
    const displayedFeedCount = displayedLiveEvents.length + displayedAuditLogs.length

    return (
      <div className="muse-room-scroll">
        <div className="muse-room-inner">
          <div className="muse-room-hero">
            <div>
              <h1 className="muse-room-title">动态简报</h1>
              <p className="muse-room-subtitle">
                你的个人编辑简报与后台动态流：实时汇总天气、推进中目标、低价巡检与安全事件。
              </p>
            </div>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={briefingBusy}
              onClick={() => void onGenerateBriefing()}
            >
              <Sparkles size={13} />
              <span>{briefingBusy ? '正在整理今日简报...' : '生成今日个人简报'}</span>
            </button>
          </div>

          {latestBriefing && (
            <article className="muse-editorial-card" style={{ borderColor: 'rgba(21, 128, 61, 0.25)' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span className="muse-nav-badge is-sage">✨ 最新个人简报 · 已存入成果库</span>
                <button
                  type="button"
                  className="muse-edit-link"
                  onClick={() => void onOpenArtifact(latestBriefing.artifact.id)}
                >
                  打开文档预览 →
                </button>
              </div>
              <MarkdownProse text={latestBriefing.content} />
            </article>
          )}

          <section style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <strong style={{ fontSize: 15 }}>实时动态与审计流（{displayedFeedCount}）</strong>
            {displayedFeedCount === 0 ? (
              <div className="muse-editorial-card" style={{ fontSize: 13, color: 'var(--muse-ink-2)' }}>
                暂无后台实时动态与审计记录。运行任意比价、巡检或安全扫描后，相关事件会自动记录在这里。
              </div>
            ) : (
              <>
                {displayedLiveEvents.map((evt, idx) => (
                  <article key={`${evt.event_type}-${idx}`} className="muse-editorial-card">
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span className="muse-nav-badge">{translateEnum(evt.event_type)}</span>
                      <span style={{ fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
                        {formatIsoTime(evt.timestamp)}
                      </span>
                    </div>
                    <div style={{ fontSize: 13.5, color: 'var(--muse-ink)', lineHeight: 1.55 }}>
                      {evt.task_id ? `关联目标 ${evt.task_id} 已更新状态。` : '后台实时事件已同步至你的工作区。'}
                    </div>
                  </article>
                ))}

                {displayedAuditLogs.map((log) => (
                  <article key={log.id} className="muse-editorial-card">
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <strong style={{ fontSize: 13.5 }}>{translateEnum(log.event_type)}</strong>
                        <StatusBadge status={log.decision} />
                      </div>
                      <span style={{ fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
                        {formatIsoTime(log.created_at)}
                      </span>
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--muse-ink-2)' }}>
                      执行者：{translateEnum(log.actor)}
                      {log.target_resource ? ` · 目标资源：${log.target_resource}` : ''}
                    </div>
                  </article>
                ))}
              </>
            )}
          </section>
        </div>
      </div>
    )
  }

  /* ========================================================================
     ROOM: SENTINEL & CONNECTORS (安全审批、平台登录态与防注入护盾)
     ======================================================================== */
  const pendingApprovals = approvals.filter((a) => a.status === 'PENDING')

  const isPlatformAuthorized = (p: PlatformKey): boolean => {
    const ov = platformOverrides[p]
    if (ov) return ov === 'AUTHORIZED'
    const matched = nodes.find((n) =>
      (n.platform_scopes || []).map((s) => s.toLowerCase()).includes(p),
    )
    return matched?.session_status === 'AUTHORIZED'
  }

  return (
    <div className="muse-room-scroll">
      <div className="muse-room-inner">
        <div className="muse-room-hero">
          <div>
            <h1 className="muse-room-title">安全与连接器</h1>
            <p className="muse-room-subtitle">
              所有高风险操作、跨平台登录态会话与外部网页防注入规则都由你确定性掌控。
            </p>
          </div>
        </div>

        {/* 1. Deterministic Approvals */}
        <section className="muse-editorial-card">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <strong style={{ fontSize: 15, display: 'inline-flex', alignItems: 'center', gap: 7 }}>
              <ShieldAlert size={16} style={{ color: 'var(--muse-amber)' }} />
              <span>待本人批准门禁（{pendingApprovals.length}）</span>
            </strong>
          </div>
          {pendingApprovals.length === 0 ? (
            <div style={{ fontSize: 13, color: 'var(--muse-ink-2)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <CheckCircle2 size={15} style={{ color: 'var(--muse-sage)' }} />
              <span>当前没有待审批的高风险交易或外发操作。</span>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {pendingApprovals.map((apr) => (
                <div key={apr.id} className="muse-step-row">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <strong style={{ fontSize: 14 }}>
                      {purifyDisplayText(apr.summary_text || '待批准操作')}
                    </strong>
                    {apr.amount_cny != null && (
                      <strong className="mono-tabular" style={{ fontSize: 15 }}>
                        {formatCny(toNum(apr.amount_cny))}
                      </strong>
                    )}
                  </div>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={busyActionId === apr.id}
                      onClick={() => void onDecideApproval(apr, 'APPROVE')}
                    >
                      允许本次执行
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-danger-outline"
                      disabled={busyActionId === apr.id}
                      onClick={() => void onDecideApproval(apr, 'REJECT')}
                    >
                      拒绝
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* 2. Connected Travel Platforms & Isolated Sessions */}
        <section className="muse-editorial-card">
          <strong style={{ fontSize: 15, display: 'inline-flex', alignItems: 'center', gap: 7 }}>
            <ShieldCheck size={16} style={{ color: 'var(--muse-sage)' }} />
            <span>已连接平台与账号隔离登录态</span>
          </strong>
          <p style={{ margin: 0, fontSize: 12.5, color: 'var(--muse-ink-2)' }}>
            每个 Runa 账号拥有独立的 Playwright 浏览器 Profile，可按平台实时检测或切换授权会话。
          </p>
          <div className="muse-editorial-grid">
            {PLATFORMS.map((p) => {
              const isAuth = isPlatformAuthorized(p)
              return (
                <div key={p} className="muse-step-row">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <strong style={{ fontSize: 13.5 }}>{platformDisplayName(p)}</strong>
                    <StatusBadge status={isAuth ? 'AUTHORIZED' : 'SESSION_EXPIRED'} />
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm btn-secondary"
                    disabled={busyActionId === `expire-${p}` || busyActionId === `reauth-${p}`}
                    onClick={() =>
                      void onTogglePlatformSession(
                        p,
                        isAuth ? 'EXPIRE_SESSION' : 'AUTHORIZE',
                      )
                    }
                  >
                    {isAuth ? '断开会话' : '恢复/检测授权'}
                  </button>
                </div>
              )
            })}
          </div>
        </section>

        {/* 3. Prompt Injection Shield */}
        <section className="muse-editorial-card">
          <strong style={{ fontSize: 15 }}>外部网页 Prompt 注入扫描器</strong>
          <input
            type="text"
            className="input-control mono-tabular"
            value={injectionSourceUrl}
            onChange={(e) => onChangeInjectionPayload(injectionPayload, e.target.value)}
            placeholder="来源 URL"
          />
          <textarea
            className="input-control"
            rows={3}
            value={injectionPayload}
            onChange={(e) => onChangeInjectionPayload(e.target.value)}
            placeholder="输入外部网页文本测试 Sentinel 注入识别..."
          />
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={busyActionId === 'injection-scan'}
              onClick={() => void onRunInjectionScan()}
            >
              立即安全扫描
            </button>
            {injectionScanResult && (
              <span
                style={{
                  fontSize: 12.5,
                  fontWeight: 600,
                  color: injectionScanResult.is_malicious ? 'var(--muse-rose)' : 'var(--muse-sage)',
                }}
              >
                {injectionScanResult.is_malicious
                  ? `已拦截高危注入（命中 ${injectionScanResult.matched_rules.length} 条规则）`
                  : '安全放行：未发现恶意指令'}
              </span>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
