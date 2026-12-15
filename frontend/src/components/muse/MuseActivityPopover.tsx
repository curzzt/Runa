import { CheckCircle2, ChevronDown, ChevronRight, Clock, ShieldCheck, X } from 'lucide-react'
import { useState } from 'react'
import type { MuseSoulConfig, TaskDetail, TaskSummary } from '../../types/runa'
import { formatShortClock, shortHash } from '../../utils/format'
import { purifyDisplayText, translateEnum } from '../../utils/i18n'
import { StatusBadge } from '../common/StatusBadge'
import { MuseAvatar } from './MuseAvatar'

interface MuseActivityPopoverProps {
  open: boolean
  soul: MuseSoulConfig
  isWorking: boolean
  tasks: TaskSummary[]
  selectedTaskDetail: TaskDetail | null
  onSelectTaskInGoals: (taskId: string) => void
  onOpenSentinel: () => void
  onClose: () => void
}

export function MuseActivityPopover({
  open,
  soul,
  isWorking,
  tasks,
  selectedTaskDetail,
  onSelectTaskInGoals,
  onOpenSentinel,
  onClose,
}: MuseActivityPopoverProps) {
  const [expandedStepId, setExpandedStepId] = useState<string | null>(null)

  if (!open) return null

  const recentTasks = tasks.slice(0, 6)
  const steps = selectedTaskDetail?.steps || []

  return (
    <div
      className="muse-activity-popover"
      role="dialog"
      aria-label="今日活动与执行透明度日志"
    >
      <div className="muse-activity-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <MuseAvatar persona={soul.persona} size={32} working={isWorking} />
          <div>
            <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--muse-ink)' }}>
              {soul.agentName} 的今日进度与活动日志
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
              {isWorking ? '正在后台推进你的请求...' : '所有近期操作均可逐项审计'}
            </div>
          </div>
        </div>
        <button
          type="button"
          className="muse-icon-btn"
          onClick={onClose}
          aria-label="关闭活动日志"
        >
          <X size={16} />
        </button>
      </div>

      <div className="muse-activity-body">
        {steps.length > 0 && selectedTaskDetail && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--muse-ink-3)' }}>
              最近一次目标执行步骤（点击展开底层日志）
            </div>
            {steps.map((st) => {
              const isOpen = expandedStepId === st.id
              return (
                <div key={st.id} className="muse-step-row">
                  <button
                    type="button"
                    onClick={() => setExpandedStepId(isOpen ? null : st.id)}
                    style={{
                      border: 'none',
                      background: 'transparent',
                      padding: 0,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                      cursor: 'pointer',
                      textAlign: 'left',
                      width: '100%',
                    }}
                  >
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600, color: 'var(--muse-ink)' }}>
                      <CheckCircle2 size={14} style={{ color: 'var(--muse-sage)', flexShrink: 0 }} />
                      <span>{purifyDisplayText(st.name)}</span>
                    </span>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11.5, color: 'var(--muse-ink-3)' }}>
                      {st.duration_ms != null && <span className="mono-tabular">{st.duration_ms}ms</span>}
                      {isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                    </span>
                  </button>
                  {isOpen && (
                    <div
                      className="mono-tabular"
                      style={{
                        fontSize: 11.5,
                        color: 'var(--muse-ink-2)',
                        background: 'var(--muse-card-subtle)',
                        borderRadius: 8,
                        padding: '7px 9px',
                        lineHeight: 1.5,
                      }}
                    >
                      层级：{translateEnum(st.executor_tier || st.stage)} · 状态：{st.status}
                      <br />
                      节点标识：{shortHash(st.id)}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--muse-ink-3)' }}>
            近期目标清单（Today）
          </div>
          {recentTasks.length === 0 ? (
            <div style={{ fontSize: 12.5, color: 'var(--muse-ink-3)', padding: '6px 0' }}>
              暂无近期任务记录。
            </div>
          ) : (
            recentTasks.map((t) => (
              <button
                key={t.id}
                type="button"
                className="muse-step-row"
                style={{ cursor: 'pointer', textAlign: 'left' }}
                onClick={() => {
                  onSelectTaskInGoals(t.id)
                  onClose()
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, width: '100%' }}>
                  <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--muse-ink)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {purifyDisplayText(t.title)}
                  </span>
                  <StatusBadge status={t.status} />
                </div>
                <span style={{ fontSize: 11.5, color: 'var(--muse-ink-3)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <Clock size={11} />
                  <span>{formatShortClock(t.created_at)}</span>
                </span>
              </button>
            ))
          )}
        </div>

        <button
          type="button"
          className="btn btn-sm btn-secondary"
          onClick={() => {
            onOpenSentinel()
            onClose()
          }}
        >
          <ShieldCheck size={13} />
          <span>查看已批准权限与连接器状态</span>
        </button>
      </div>
    </div>
  )
}
