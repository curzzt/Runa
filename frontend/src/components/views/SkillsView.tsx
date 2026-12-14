import {
  Clock,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Sparkles,
  Zap,
} from 'lucide-react'
import { useState } from 'react'
import type { ScheduledMonitor, SkillRecord } from '../../types/runa'
import { formatCny, formatIsoTime } from '../../utils/format'
import { StatusBadge } from '../common/StatusBadge'

interface SkillsViewProps {
  skills: SkillRecord[]
  monitors: ScheduledMonitor[]
  flashKey: string | null
  busyActionId: string | null
  onReplaySkill: (skill: SkillRecord) => Promise<void>
  onTriggerMonitor: (monitor: ScheduledMonitor) => Promise<void>
  onToggleMonitorStatus: (monitor: ScheduledMonitor) => Promise<void>
  onCreateDefaultMonitor: () => Promise<void>
}

export function SkillsView({
  skills,
  monitors,
  flashKey,
  busyActionId,
  onReplaySkill,
  onTriggerMonitor,
  onToggleMonitorStatus,
  onCreateDefaultMonitor,
}: SkillsViewProps) {
  const [creatingMonitor, setCreatingMonitor] = useState(false)

  const handleQuickCreate = async () => {
    if (creatingMonitor) return
    setCreatingMonitor(true)
    try {
      await onCreateDefaultMonitor()
    } finally {
      setCreatingMonitor(false)
    }
  }

  return (
    <div id="view-skills" className="workspace-view-container">
      <div className="view-header-bar">
        <div className="view-header-left">
          <h2 className="text-view-title">Skill 资产库与 XXL-Job 巡检调度</h2>
          <p className="text-meta">
            将经独立 Verifier 验证成功的执行链沉淀为版本化确定性 Skill，并由 XXL-Job (+ APScheduler 双保险) 驱动后台持续巡检。
          </p>
        </div>
      </div>

      {/* 1. 版本化可复用 Skill 资产库 */}
      <section
        id="skill-registry-panel"
        className="paper-surface"
        aria-label="版本化可复用Skill资产库"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Sparkles size={15} />
            <h3 className="text-section-title">
              版本化可复用 Skill 注册表（Verified Workflow Crystallization）
            </h3>
          </div>
          <span className="text-meta mono-tabular">
            已注册 {skills.length} 项确定性资产
          </span>
        </div>

        <div>
          {skills.length === 0 ? (
            <div className="paper-surface-body text-meta">
              当前暂无 Skill 资产 — 完成一次任务并通过独立 Verifier 核验（SUCCEEDED）后，可在「任务编排」页点击「沉淀为可复用 Skill」一键提炼入库。
            </div>
          ) : (
            skills.map((skill) => {
              const schemaProps =
                skill.input_schema_json &&
                typeof skill.input_schema_json === 'object' &&
                'properties' in skill.input_schema_json &&
                skill.input_schema_json.properties &&
                typeof skill.input_schema_json.properties === 'object'
                  ? Object.keys(
                      skill.input_schema_json.properties as Record<string, unknown>,
                    )
                  : Object.keys(skill.input_schema_json ?? {})

              const contractPreview =
                schemaProps.length > 0
                  ? `(${schemaProps.join(', ')}) -> VerifiedExecutionResult`
                  : '(origin, destination, depart_date, budget_limit_cny) -> VerifiedQuoteBundle'

              const perms = Array.isArray(skill.required_permissions_json)
                ? skill.required_permissions_json.join(', ')
                : 'L0_READ_PUBLIC, L3_REQUIRES_APPROVAL'

              const isBusy = busyActionId === `skill-${skill.id}`

              return (
                <div
                  key={skill.id}
                  className={`skill-row ${flashKey === skill.id ? 'sync-flash' : ''}`}
                >
                  <div className="skill-main">
                    <div className="skill-title-line">
                      <span className="text-card-title">{skill.name}</span>
                      <span className="hash-chip mono-tabular">
                        {skill.slug}@v{String(skill.version).replace(/^v/i, '')}
                      </span>
                      <StatusBadge status={skill.status || 'VERIFIED'} />
                      <span className="tier-tag mono-tabular">{perms}</span>
                    </div>

                    <p className="text-body" style={{ color: 'var(--ink-secondary)' }}>
                      {skill.description}
                    </p>

                    <div className="skill-contract-line mono-tabular">
                      契约签名: {contractPreview}
                    </div>

                    <div className="text-meta mono-tabular">
                      回归执行统计: PASS {skill.success_count ?? 1} / FAIL{' '}
                      {skill.failure_count ?? 0}
                      {skill.last_executed_at &&
                        ` · 最近执行: ${formatIsoTime(skill.last_executed_at)}`}
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <button
                      id={`btn-replay-skill-${skill.id}`}
                      type="button"
                      className="btn btn-primary"
                      disabled={isBusy}
                      onClick={() => void onReplaySkill(skill)}
                    >
                      <RotateCcw size={13} />
                      <span>{isBusy ? '派发回放中...' : '一键回放测试'}</span>
                    </button>
                  </div>
                </div>
              )
            })
          )}
        </div>
      </section>

      {/* 2. XXL-Job 定时巡检调度中心 */}
      <section
        id="xxljob-monitors-panel"
        className="paper-surface"
        aria-label="XXL-Job定时巡检调度中心"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Clock size={15} />
            <h3 className="text-section-title">
              XXL-Job 定时降价与余票巡检中心（/xxl-job-executor/* + APScheduler 双保险）
            </h3>
          </div>

          <button
            id="btn-create-quick-monitor"
            type="button"
            className="btn btn-sm btn-secondary"
            disabled={creatingMonitor}
            onClick={() => void handleQuickCreate()}
          >
            <Plus size={13} />
            <span>
              {creatingMonitor
                ? '创建中...'
                : '新增杭州→成都 < ¥650 降价巡检'}
            </span>
          </button>
        </div>

        <div className="data-table-scroll">
          <table className="runa-table" style={{ minWidth: 860 }}>
            <thead>
              <tr>
                <th scope="col">任务 ID 与巡检名称</th>
                <th scope="col">XXL-Job Handler</th>
                <th scope="col">Cron 表达式</th>
                <th scope="col" className="col-num">
                  触发阈值条件
                </th>
                <th scope="col">上次执行与最近观测最低价</th>
                <th scope="col" className="col-center">
                  调度状态
                </th>
                <th scope="col" className="col-num">
                  控制操作
                </th>
              </tr>
            </thead>
            <tbody>
              {monitors.length === 0 ? (
                <tr>
                  <td colSpan={7} className="text-meta">
                    当前暂无活跃巡检任务 — 点击左侧微信「③ 杭州飞成都 &lt; ¥650 定时降价巡检」或右上角「新增降价巡检」自动注册 XXL-Job 调度器。
                  </td>
                </tr>
              ) : (
                monitors.map((job) => {
                  const criteria = job.target_criteria_json ?? {}
                  const threshold = criteria.threshold_cny ?? 650
                  const isPaused = job.status.toUpperCase() === 'PAUSED'
                  const busyTrigger = busyActionId === `trigger-${job.id}`
                  const busyToggle = busyActionId === `toggle-job-${job.id}`

                  return (
                    <tr
                      key={job.id}
                      className={flashKey === job.id ? 'sync-flash' : ''}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>{job.name}</div>
                        <div className="text-meta mono-tabular">
                          {job.id}
                          {job.xxl_job_id != null && ` · XXL_ID=#${job.xxl_job_id}`}
                        </div>
                      </td>

                      <td className="mono-tabular">
                        <span className="hash-chip mono-tabular">
                          {job.xxl_handler || 'low_price_ticket_monitor'}
                        </span>
                      </td>

                      <td className="mono-tabular" style={{ fontWeight: 600 }}>
                        {job.cron_expr}
                      </td>

                      <td className="col-num mono-tabular">
                        &lt; {formatCny(threshold)}
                      </td>

                      <td>
                        <div className="mono-tabular" style={{ fontSize: 12.5 }}>
                          观测最低价:{' '}
                          <strong className="ink-jade">
                            {formatCny(job.last_observed_price_cny)}
                          </strong>{' '}
                          (累计 {job.run_count ?? 0} 次)
                        </div>
                        <div className="text-meta mono-tabular">
                          上次触发: {formatIsoTime(job.last_run_at)}
                        </div>
                      </td>

                      <td className="col-center">
                        <StatusBadge status={job.status} />
                      </td>

                      <td className="col-num">
                        <div
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 6,
                          }}
                        >
                          <button
                            id={`toggle-job-status-${job.id}`}
                            type="button"
                            className="btn btn-sm btn-subtle"
                            disabled={busyToggle || busyTrigger}
                            onClick={() => void onToggleMonitorStatus(job)}
                          >
                            {isPaused ? <Play size={12} /> : <Pause size={12} />}
                            <span>{isPaused ? '启用' : '暂停'}</span>
                          </button>

                          <button
                            id={`btn-trigger-job-${job.id}`}
                            type="button"
                            className="btn btn-sm btn-jade"
                            disabled={busyTrigger}
                            onClick={() => void onTriggerMonitor(job)}
                          >
                            <Zap size={12} />
                            <span>
                              {busyTrigger ? '探测中...' : '立即触发巡检'}
                            </span>
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
