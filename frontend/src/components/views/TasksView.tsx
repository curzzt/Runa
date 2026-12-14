import {
  AlertOctagon,
  CheckCircle2,
  GitBranch,
  RefreshCw,
  Sparkles,
  XCircle,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import type {
  AuditLogRecord,
  ReconcileResponse,
  TaskDetail,
  TaskStatus,
  TaskSummary,
  WsEventEnvelope,
} from '../../types/runa'
import { formatCny, formatIsoTime, shortHash } from '../../utils/format'
import { HashChip, StatusBadge } from '../common/StatusBadge'

interface TasksViewProps {
  tasks: TaskSummary[]
  selectedTaskId: string | null
  taskDetail: TaskDetail | null
  liveEvents: WsEventEnvelope[]
  auditLogs: AuditLogRecord[]
  flashKey: string | null
  busyActionId: string | null
  lastReconcileResult: ReconcileResponse | null
  onSelectTask: (taskId: string) => void
  onCrystallizeSkill: (task: TaskDetail) => Promise<void>
  onReconcileTask: (taskId: string) => Promise<void>
  onCancelTask: (taskId: string) => Promise<void>
  onCreateDrillTask: (fault: 'timeout_on_submit' | 'price_drift_on_commit') => Promise<void>
}

const PRIMARY_RAIL_STATES: Array<{ code: TaskStatus; label: string }> = [
  { code: 'CREATED', label: '指令受理' },
  { code: 'PLANNING', label: '约束与DAG规划' },
  { code: 'EXECUTING', label: '分级路由执行' },
  { code: 'WAITING_APPROVAL', label: 'Sentinel审批门禁' },
  { code: 'VERIFYING', label: '独立Verifier核验' },
  { code: 'SUCCEEDED', label: '外部核实完结' },
]

function getRailStepClass(
  nodeCode: TaskStatus,
  currentStatus: TaskStatus | undefined,
): string {
  if (!currentStatus) return ''
  const orderMap: Record<string, number> = {
    CREATED: 0,
    PLANNING: 1,
    EXECUTING: 2,
    WAITING_HUMAN: 2,
    UNKNOWN_OUTCOME: 2,
    RECONCILING: 2,
    WAITING_APPROVAL: 3,
    VERIFYING: 4,
    SUCCEEDED: 5,
    PARTIAL: 4,
    FAILED: 2,
    CANCELLED: 1,
  }
  const currIdx = orderMap[currentStatus] ?? 0
  const nodeIdx = orderMap[nodeCode] ?? 0

  if (currentStatus === nodeCode) {
    if (nodeCode === 'SUCCEEDED') return 'is-current-jade'
    if (nodeCode === 'WAITING_APPROVAL') return 'is-current-amber'
    return 'is-current-cobalt'
  }
  if (nodeIdx < currIdx && currentStatus !== 'CANCELLED' && currentStatus !== 'FAILED') {
    return 'is-passed'
  }
  return ''
}

export function TasksView({
  tasks,
  selectedTaskId,
  taskDetail,
  liveEvents,
  auditLogs,
  flashKey,
  busyActionId,
  lastReconcileResult,
  onSelectTask,
  onCrystallizeSkill,
  onReconcileTask,
  onCancelTask,
  onCreateDrillTask,
}: TasksViewProps) {
  const [eventFilter, setEventFilter] = useState<'all' | 'state' | 'evidence' | 'sentinel'>('all')

  const activeTask: TaskDetail | TaskSummary | null =
    taskDetail ?? tasks.find((t) => t.id === selectedTaskId) ?? tasks[0] ?? null

  const constraints = activeTask?.constraints_json ?? {}
  const canCrystallize = activeTask?.status === 'SUCCEEDED'
  const isTerminal =
    activeTask?.status === 'SUCCEEDED' ||
    activeTask?.status === 'PARTIAL' ||
    activeTask?.status === 'FAILED' ||
    activeTask?.status === 'CANCELLED'

  const mergedStream = useMemo(() => {
    interface StreamEntry {
      id: string
      timestamp: string
      category: 'state' | 'evidence' | 'sentinel'
      badge: string
      title: string
      detail: string
      hash?: string | null
    }

    const items: StreamEntry[] = []

    for (let idx = 0; idx < liveEvents.length; idx += 1) {
      const evt = liveEvents[idx]
      if (activeTask && evt.task_id && evt.task_id !== activeTask.id) {
        continue
      }
      const et = evt.event_type
      const cat: StreamEntry['category'] =
        et.includes('SENTINEL') || et.includes('APPROVAL')
          ? 'sentinel'
          : et.includes('QUOTE') || et.includes('STEP') || et.includes('ORDER')
            ? 'evidence'
            : 'state'
      const msgText =
        typeof evt.payload?.message === 'string'
          ? evt.payload.message
          : typeof evt.payload?.summary === 'string'
            ? evt.payload.summary
            : JSON.stringify(evt.payload ?? {})
      items.push({
        id: evt.event_id ?? `${et}-${evt.timestamp ?? idx}`,
        timestamp: evt.timestamp ?? '',
        category: cat,
        badge: et,
        title: `实时事件 · ${et}`,
        detail: msgText,
        hash: evt.trace_id ?? null,
      })
    }

    const logsSource =
      taskDetail?.recent_audit_logs && taskDetail.recent_audit_logs.length > 0
        ? taskDetail.recent_audit_logs
        : auditLogs.filter((l) => !activeTask || !l.task_id || l.task_id === activeTask.id)

    for (const log of logsSource) {
      const et = log.event_type.toUpperCase()
      const cat: StreamEntry['category'] =
        log.actor === 'SENTINEL' ||
        et.includes('SENTINEL') ||
        et.includes('INJECTION') ||
        et.includes('APPROVAL')
          ? 'sentinel'
          : et.includes('ORDER') || et.includes('QUOTE') || et.includes('VERIFY')
            ? 'evidence'
            : 'state'
      items.push({
        id: log.id,
        timestamp: log.created_at,
        category: cat,
        badge: log.decision || log.event_type,
        title: `${log.actor} · ${log.event_type}`,
        detail: log.target_resource
          ? `${log.target_resource} — ${JSON.stringify(log.redacted_payload_json ?? {})}`
          : JSON.stringify(log.redacted_payload_json ?? {}),
        hash: log.evidence_hash ?? log.trace_id ?? null,
      })
    }

    items.sort((a, b) => b.timestamp.localeCompare(a.timestamp))
    if (eventFilter === 'all') return items.slice(0, 40)
    return items.filter((i) => i.category === eventFilter).slice(0, 40)
  }, [liveEvents, taskDetail, auditLogs, activeTask, eventFilter])

  const steps = taskDetail?.steps ?? []
  const orders = taskDetail?.external_orders ?? []

  return (
    <div id="view-tasks" className="workspace-view-container">
      <div className="view-header-bar">
        <div className="view-header-left">
          <div className="task-selector-row">
            <h2 className="text-view-title">任务编排与证据链</h2>
            <select
              id="task-selector-dropdown"
              className="select-control task-selector-select"
              aria-label="切换当前检视任务"
              value={activeTask?.id ?? ''}
              onChange={(e) => {
                if (e.target.value) onSelectTask(e.target.value)
              }}
            >
              {tasks.length === 0 && (
                <option value="">暂无任务 — 请从左侧微信终端发令或启动演练</option>
              )}
              {tasks.map((t) => (
                <option key={t.id} value={t.id}>
                  [{t.status}] {t.title} ({shortHash(t.id, 10, 4)})
                </option>
              ))}
            </select>
            {activeTask && <StatusBadge status={activeTask.status} />}
          </div>

          {activeTask && (
            <div className="constraints-strip">
              <span className="text-meta">
                原始目标：{activeTask.raw_input}
              </span>
              {constraints.origin && (
                <span className="constraint-tag">
                  出发 <strong>{String(constraints.origin)}</strong>
                </span>
              )}
              {constraints.destination && (
                <span className="constraint-tag">
                  目的 <strong>{String(constraints.destination)}</strong>
                </span>
              )}
              {constraints.passenger_count != null && (
                <span className="constraint-tag mono-tabular">
                  人数 <strong>{String(constraints.passenger_count)}成人</strong>
                </span>
              )}
              {(activeTask.budget_limit_cny ?? constraints.budget_limit_cny) != null && (
                <span className="constraint-tag mono-tabular">
                  预算红线{' '}
                  <strong>
                    {formatCny(activeTask.budget_limit_cny ?? constraints.budget_limit_cny)}
                  </strong>
                </span>
              )}
              {activeTask.total_estimated_cny != null && (
                <span className="constraint-tag mono-tabular">
                  最优核定 <strong>{formatCny(activeTask.total_estimated_cny)}</strong>
                </span>
              )}
              {activeTask.fault_injection && (
                <span className="constraint-tag mono-tabular ink-amber">
                  故障注入 <strong>{activeTask.fault_injection}</strong>
                </span>
              )}
            </div>
          )}
        </div>

        <div className="view-header-actions">
          <button
            id="btn-drill-timeout-reconcile"
            type="button"
            className="btn btn-secondary"
            disabled={busyActionId === 'drill-timeout'}
            onClick={() => void onCreateDrillTask('timeout_on_submit')}
            title="创建携带 fault_injection=timeout_on_submit 的任务以验证 UNKNOWN_OUTCOME 先查后试防重单闭环"
          >
            <AlertOctagon size={14} />
            <span>
              {busyActionId === 'drill-timeout'
                ? '正在启动演练...'
                : '模拟下单超时对账'}
            </span>
          </button>

          {activeTask && !isTerminal && (
            <button
              id="btn-cancel-task"
              type="button"
              className="btn btn-danger-outline"
              disabled={busyActionId === `cancel-${activeTask.id}`}
              onClick={() => void onCancelTask(activeTask.id)}
            >
              <XCircle size={14} />
              <span>安全取消</span>
            </button>
          )}

          <button
            id="btn-crystallize-skill"
            type="button"
            className={`btn ${canCrystallize ? 'btn-primary' : 'btn-subtle'}`}
            disabled={!canCrystallize || !taskDetail || busyActionId === 'crystallize'}
            title={
              canCrystallize
                ? '将当前经独立 Verifier 核验成功的 DAG 沉淀为可复用版本化 Skill'
                : '需经独立 Verifier 核验成功 (SUCCEEDED) 后方可沉淀为 Skill'
            }
            onClick={() => {
              if (taskDetail && canCrystallize) {
                void onCrystallizeSkill(taskDetail)
              }
            }}
          >
            <Sparkles size={14} />
            <span>
              {busyActionId === 'crystallize'
                ? '正在提炼 Skill...'
                : activeTask?.skill_id
                  ? '已沉淀 Skill（点击更新版本）'
                  : '沉淀为可复用 Skill'}
            </span>
          </button>
        </div>
      </div>

      {/* 12 态持久化状态机可视化进度轨 */}
      <section
        id="task-state-rail"
        className={`paper-surface state-rail-container ${
          flashKey === activeTask?.id ? 'sync-flash' : ''
        }`}
        aria-label="12态任务状态机进度轨"
      >
        <div className="state-rail-primary">
          {PRIMARY_RAIL_STATES.map((st, idx) => (
            <div
              key={st.code}
              className={`state-node ${getRailStepClass(st.code, activeTask?.status)}`}
            >
              <span className="state-node-code mono-tabular">
                0{idx + 1} · {st.code}
              </span>
              <span className="state-node-label">{st.label}</span>
            </div>
          ))}
        </div>

        <div className="state-rail-branches">
          <div className="branch-pills">
            <span className="text-meta" style={{ fontWeight: 600 }}>
              异常与人工协同旁路分支：
            </span>
            <span
              className={`branch-pill mono-tabular ${
                activeTask?.status === 'WAITING_HUMAN' ? 'is-active-amber' : ''
              }`}
            >
              WAITING_HUMAN (登录失效/本人确认接管)
            </span>
            <span
              className={`branch-pill mono-tabular ${
                activeTask?.status === 'UNKNOWN_OUTCOME' ||
                activeTask?.status === 'RECONCILING'
                  ? 'is-active-cobalt'
                  : ''
              }`}
            >
              UNKNOWN_OUTCOME → RECONCILING (超时先查后试防重单)
            </span>
            <span
              className={`branch-pill mono-tabular ${
                activeTask?.status === 'FAILED' ||
                activeTask?.status === 'PARTIAL' ||
                activeTask?.status === 'CANCELLED'
                  ? 'is-active-cinnabar'
                  : ''
              }`}
            >
              PARTIAL / FAILED / CANCELLED
            </span>
          </div>

          {activeTask?.version != null && (
            <span className="text-meta mono-tabular">
              乐观锁版本 v{activeTask.version} · 更新于{' '}
              {formatIsoTime(activeTask.updated_at ?? activeTask.created_at)}
            </span>
          )}
        </div>

        {(activeTask?.status === 'UNKNOWN_OUTCOME' ||
          activeTask?.status === 'RECONCILING') && (
          <div className="reconcile-callout">
            <div>
              <div className="text-card-title ink-cobalt">
                检测到外部写操作网络响应未知（UNKNOWN_OUTCOME）—— 严禁盲目直接重试！
              </div>
              <div className="text-meta">
                必须执行「先查后试（Query-Before-Retry）」协议核查远端平台订单账本，确认幂等键关联订单是否已落库，确保零重复扣款与零重单副作用。
              </div>
            </div>
            <button
              id="btn-reconcile-task"
              type="button"
              className="btn btn-cobalt"
              disabled={busyActionId === `reconcile-${activeTask.id}`}
              onClick={() => void onReconcileTask(activeTask.id)}
            >
              <RefreshCw size={14} />
              <span>
                {busyActionId === `reconcile-${activeTask.id}`
                  ? '正在查询远端账本对账...'
                  : '执行幂等先查后试对账'}
              </span>
            </button>
          </div>
        )}

        {lastReconcileResult &&
          activeTask &&
          lastReconcileResult.task_id === activeTask.id && (
            <div className="subtle-block">
              <div className="text-card-title ink-jade" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <CheckCircle2 size={14} />
                <span>
                  幂等对账闭环完成：{lastReconcileResult.previous_status} →{' '}
                  {lastReconcileResult.reconciled_status}（重复副作用次数:{' '}
                  <span className="mono-tabular">
                    {lastReconcileResult.duplicate_side_effects}
                  </span>
                  ）
                </span>
              </div>
              <div className="text-meta" style={{ marginTop: 4 }}>
                {lastReconcileResult.summary}
              </div>
            </div>
          )}

        {orders.length > 0 && (
          <div className="subtle-block">
            <div className="text-meta" style={{ fontWeight: 600, marginBottom: 6 }}>
              外部真实订单账本与幂等键屏障（external_orders）：
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              {orders.map((ord) => (
                <div
                  key={ord.id}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 8,
                    fontSize: 12,
                  }}
                >
                  <StatusBadge status={ord.status} />
                  <span style={{ fontWeight: 600 }}>{ord.item_summary}</span>
                  <span className="mono-tabular ink-jade" style={{ fontWeight: 700 }}>
                    {ord.external_order_no || '待对账回填'}
                  </span>
                  <span className="mono-tabular">{formatCny(ord.amount_cny)}</span>
                  <HashChip value={ord.idempotency_key} head={11} tail={5} />
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* 双栏主体：DAG 步骤级执行与证据哈希链 + 实时事件与审计流 */}
      <div className="tasks-split-grid">
        <section className="paper-surface" aria-label="DAG步骤耗时与证据哈希列表">
          <div className="paper-surface-header">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <GitBranch size={15} />
              <h3 className="text-section-title">DAG 步骤级执行与证据哈希链</h3>
            </div>
            <span className="text-meta mono-tabular">
              共 {steps.length} 个确定性节点
            </span>
          </div>

          <div id="dag-steps-list">
            {steps.length === 0 ? (
              <div className="paper-surface-body text-meta">
                当前未选中任务或任务正在初始化 DAG 步骤。可点击左侧微信「① 杭州→成都周末双人游」芯片观察完整跨站规划与核验轨迹。
              </div>
            ) : (
              steps.map((step) => {
                const ev = step.evidence_json ?? {}
                const out = step.output_payload ?? {}
                const evHash =
                  (typeof ev.evidence_hash === 'string' && ev.evidence_hash) ||
                  (typeof ev.dom_hash === 'string' && ev.dom_hash) ||
                  (typeof ev.evidence_ref === 'string' && ev.evidence_ref) ||
                  step.idempotency_key ||
                  null
                const summaryLine =
                  (typeof out.summary === 'string' && out.summary) ||
                  (typeof out.message === 'string' && out.message) ||
                  (typeof ev.verifier_verdict === 'string' &&
                    `核验裁决: ${ev.verifier_verdict}`) ||
                  step.error_detail ||
                  `调用工具 ${step.tool_name} (${step.risk_level})`

                return (
                  <div key={step.id} className="dag-step-row">
                    <div className="dag-step-top">
                      <div className="dag-step-title-cluster">
                        <span className="dag-step-index">{step.step_index}</span>
                        <span className="text-card-title">{step.name}</span>
                        <span className="tier-tag mono-tabular">{step.stage}</span>
                        <span
                          className={`tier-tag mono-tabular ${
                            step.executor_tier.includes('TIER3') ? 'tier-tag--auth' : ''
                          }`}
                        >
                          {step.executor_tier}
                        </span>
                      </div>

                      <div className="dag-step-meta-cluster">
                        <span className="text-mono-data mono-tabular ink-secondary">
                          {step.duration_ms != null ? `${step.duration_ms}ms` : '—'}
                        </span>
                        <StatusBadge status={step.status} />
                      </div>
                    </div>

                    <div className="dag-step-summary">{summaryLine}</div>

                    <div className="dag-step-evidence-bar">
                      <span className="text-meta mono-tabular">
                        tool: {step.tool_name}
                      </span>
                      <span className="text-meta mono-tabular">
                        risk: {step.risk_level}
                      </span>
                      {step.is_side_effect && (
                        <span className="tier-tag mono-tabular" style={{ backgroundColor: 'var(--amber-100)', color: 'var(--amber-700)' }}>
                          SIDE_EFFECT
                        </span>
                      )}
                      {evHash && <HashChip value={evHash} head={12} tail={6} />}
                    </div>
                  </div>
                )
              })
            )}
          </div>
        </section>

        <section className="paper-surface" aria-label="实时事件与审计流">
          <div className="paper-surface-header">
            <h3 className="text-section-title">实时事件与审计证据流</h3>
            <div className="event-filter-pills">
              {(
                [
                  ['all', '全部'],
                  ['state', '状态跃迁'],
                  ['evidence', '证据采集'],
                  ['sentinel', 'Sentinel 边界'],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={`filter-pill-btn ${eventFilter === key ? 'is-active' : ''}`}
                  onClick={() => setEventFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div id="task-event-stream" className="event-stream-list">
            {mergedStream.length === 0 ? (
              <div className="paper-surface-body text-meta">
                等待 Orchestrator、Kafka 总线与 Independent Verifier 推送实时事件...
              </div>
            ) : (
              mergedStream.map((item) => (
                <div key={item.id} className="event-log-item">
                  <div className="event-log-top">
                    <span className="text-card-title">{item.title}</span>
                    <StatusBadge status={item.badge} />
                  </div>
                  <div className="text-meta" style={{ color: 'var(--ink-secondary)', wordBreak: 'break-word' }}>
                    {item.detail}
                  </div>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                    }}
                  >
                    <span className="text-meta mono-tabular">
                      {formatIsoTime(item.timestamp)}
                    </span>
                    {item.hash && <HashChip value={item.hash} head={10} tail={4} />}
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
