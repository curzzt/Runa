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
import {
  purifyDisplayText,
  translateHandlerName,
  translatePermissionList,
  translateSkillContract,
} from '../../utils/i18n'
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
          <h2 className="text-view-title">可复用技能资产库与定时巡检中心</h2>
          <p className="text-meta">
            将经独立核验验证成功的执行链沉淀为版本化确定性技能资产，并由分布式定时调度中心驱动后台持续低价与余票巡检。
          </p>
        </div>
      </div>

      {/* 1. 版本化可复用技能资产库 */}
      <section
        id="skill-registry-panel"
        className="paper-surface"
        aria-label="版本化可复用技能资产库"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Sparkles size={15} />
            <h3 className="text-section-title">
              版本化可复用技能注册表
            </h3>
          </div>
          <span className="text-meta mono-tabular">
            已注册 {skills.length} 项确定性技能资产
          </span>
        </div>

        <div>
          {skills.length === 0 ? (
            <div className="paper-surface-body text-meta">
              当前暂无技能资产 — 完成一次任务并通过独立结果核验后，可在「任务编排」页点击「沉淀为可复用技能」一键提炼入库。
            </div>
          ) : (
            skills.map((skill) => {
              const contractPreview = translateSkillContract(skill.input_schema_json)
              const perms = translatePermissionList(skill.required_permissions_json)
              const isBusy = busyActionId === `skill-${skill.id}`

              return (
                <div
                  key={skill.id}
                  className={`skill-row ${flashKey === skill.id ? 'sync-flash' : ''}`}
                >
                  <div className="skill-main">
                    <div className="skill-title-line">
                      <span className="text-card-title">{purifyDisplayText(skill.name)}</span>
                      <span className="hash-chip mono-tabular">
                        版本 v{String(skill.version).replace(/^v/i, '')}
                      </span>
                      <StatusBadge status={skill.status || 'VERIFIED'} />
                      <span className="tier-tag">{perms}</span>
                    </div>

                    <p className="text-body" style={{ color: 'var(--ink-secondary)' }}>
                      {purifyDisplayText(skill.description)}
                    </p>

                    <div className="skill-contract-line">
                      输入输出契约：{contractPreview}
                    </div>

                    <div className="text-meta mono-tabular">
                      回归验证统计：成功 {skill.success_count ?? 1} 次 / 失败{' '}
                      {skill.failure_count ?? 0} 次
                      {skill.last_executed_at &&
                        ` · 最近执行：${formatIsoTime(skill.last_executed_at)}`}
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

      {/* 2. 定时巡检调度中心 */}
      <section
        id="xxljob-monitors-panel"
        className="paper-surface"
        aria-label="分布式定时巡检调度中心"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Clock size={15} />
            <h3 className="text-section-title">
              分布式定时降价与余票巡检中心（主从双保险调度）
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
                <th scope="col">巡检任务名称与编号</th>
                <th scope="col">巡检执行器类型</th>
                <th scope="col">定时周期表达式</th>
                <th scope="col" className="col-num">
                  预警阈值条件
                </th>
                <th scope="col">上次执行与最近观测最低价</th>
                <th scope="col" className="col-center">
                  巡检状态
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
                    当前暂无活跃巡检任务 — 点击左侧微信「③ 杭州飞成都 &lt; ¥650 定时降价巡检」或右上角「新增降价巡检」即可注册后台定时任务。
                  </td>
                </tr>
              ) : (
                monitors.map((job) => {
                  const criteria = job.target_criteria_json ?? {}
                  const isReminder =
                    job.monitor_type === 'REMINDER' || criteria.item_type === 'reminder'
                  const threshold = criteria.threshold_cny
                  const isPaused = job.status.toUpperCase() === 'PAUSED'
                  const busyTrigger = busyActionId === `trigger-${job.id}`
                  const busyToggle = busyActionId === `toggle-job-${job.id}`

                  return (
                    <tr
                      key={job.id}
                      className={flashKey === job.id ? 'sync-flash' : ''}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>{purifyDisplayText(job.name)}</div>
                        <div className="text-meta mono-tabular">
                          编号 {job.id}
                          {job.xxl_job_id != null && ` · 调度任务 #${job.xxl_job_id}`}
                        </div>
                      </td>

                      <td>
                        <span className="tier-tag">
                          {translateHandlerName(job.xxl_handler)}
                        </span>
                      </td>

                      <td className="mono-tabular" style={{ fontWeight: 600 }}>
                        {job.cron_expr}
                      </td>

                      <td className="col-num mono-tabular">
                        {isReminder
                          ? '定时提醒'
                          : threshold != null
                            ? `低于 ${formatCny(threshold)}`
                            : '—'}
                      </td>

                      <td>
                        <div className="mono-tabular" style={{ fontSize: 12.5 }}>
                          {isReminder ? (
                            <>已提醒 {job.run_count ?? 0} 次</>
                          ) : (
                            <>
                              观测最低价：{' '}
                              <strong className="ink-jade">
                                {formatCny(job.last_observed_price_cny)}
                              </strong>{' '}
                              （累计 {job.run_count ?? 0} 次）
                            </>
                          )}
                        </div>
                        <div className="text-meta mono-tabular">
                          上次触发：{formatIsoTime(job.last_run_at)}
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
