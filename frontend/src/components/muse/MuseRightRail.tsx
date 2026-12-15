import {
  Activity,
  Brain,
  Check,
  Plus,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { useState } from 'react'
import type {
  DeviceNode,
  MemorySnapshot,
  MuseSoulConfig,
  PlatformKey,
  SystemConfig,
  WeChatPairingStatus,
} from '../../types/runa'
import { platformDisplayName } from '../../utils/format'
import { MUSE_PERSONAS, MuseAvatar } from './MuseAvatar'

interface MuseRightRailProps {
  soul: MuseSoulConfig
  onUpdateSoul: (next: MuseSoulConfig) => void
  memory: MemorySnapshot | null
  memoryBusy: boolean
  onSaveMemory: (content: string) => Promise<void>
  onResetShortMemory: () => Promise<void>
  onClearAllMemory: () => Promise<void>
  config: SystemConfig | null
  pairing: WeChatPairingStatus | null
  nodes: DeviceNode[]
  platformOverrides: Partial<Record<PlatformKey, 'AUTHORIZED' | 'SESSION_EXPIRED'>>
  pendingApprovalsCount: number
  isWorking: boolean
  onOpenActivity: () => void
  onOpenSentinel: () => void
  onOpenWeChatGateway: () => void
}

const PLATFORMS: PlatformKey[] = ['ctrip', '12306', 'fliggy', 'meituan', 'atour']

export function MuseRightRail({
  soul,
  onUpdateSoul,
  memory,
  memoryBusy,
  onSaveMemory,
  onResetShortMemory,
  onClearAllMemory,
  config,
  pairing,
  nodes,
  platformOverrides,
  pendingApprovalsCount,
  isWorking,
  onOpenActivity,
  onOpenSentinel,
  onOpenWeChatGateway,
}: MuseRightRailProps) {
  const [editingSoul, setEditingSoul] = useState(false)
  const [editingMemory, setEditingMemory] = useState(false)
  const [draftName, setDraftName] = useState(soul.agentName)
  const [draftBio, setDraftBio] = useState(soul.bio)
  const [draftTone, setDraftTone] = useState(soul.tone)
  const [draftProactivity, setDraftProactivity] = useState(soul.proactivity)
  const [newMemoryText, setNewMemoryText] = useState('')

  const modelShort = (config?.llm_model_display_name || config?.llm_model || 'DeepSeek V4.1-Flash')
    .replace(/\s*\([^)]*\)\s*/g, '')
    .trim()

  const isPlatformAuth = (p: PlatformKey): boolean => {
    const ov = platformOverrides[p]
    if (ov) return ov === 'AUTHORIZED'
    const matched = nodes.find((n) =>
      (n.platform_scopes || []).map((s) => s.toLowerCase()).includes(p),
    )
    if (!matched) return false
    return matched.session_status === 'AUTHORIZED'
  }

  const handleSaveSoul = () => {
    onUpdateSoul({
      ...soul,
      agentName: draftName.trim() || 'Runa',
      bio: draftBio.trim() || '帮我高效处理差旅比价、行程规划与日常事务。',
      tone: draftTone,
      proactivity: draftProactivity,
    })
    setEditingSoul(false)
  }

  const handleAddMemory = async () => {
    const text = newMemoryText.trim()
    if (!text) return
    await onSaveMemory(text)
    setNewMemoryText('')
  }

  return (
    <aside className="muse-right-rail" aria-label="智能体形象、性格与记忆面板">
      {/* 1. Agent Identity & Live Connection Card */}
      <section className="muse-rail-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <MuseAvatar persona={soul.persona} size={48} working={isWorking} />
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ fontSize: 15, fontWeight: 700, color: 'var(--muse-ink)' }}>
              {soul.agentName}
            </div>
            <div
              style={{
                fontSize: 12,
                color: 'var(--muse-ink-2)',
                display: 'flex',
                alignItems: 'center',
                gap: 5,
                marginTop: 2,
              }}
            >
              <span className={`muse-status-dot ${isWorking ? 'is-working' : ''}`} />
              <span>{isWorking ? '后台处理任务中' : '在线 · 随时可交代任务'}</span>
            </div>
          </div>
        </div>

        <div className="muse-persona-row" role="radiogroup" aria-label="选择智能体形象">
          {MUSE_PERSONAS.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`muse-persona-opt ${soul.persona === p.id ? 'is-selected' : ''}`}
              onClick={() => onUpdateSoul({ ...soul, persona: p.id })}
              title={p.tagline}
            >
              <MuseAvatar persona={p.id} size={26} />
              <span>{p.label}</span>
            </button>
          ))}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, flexWrap: 'wrap' }}>
          <span className="muse-connector-pill" style={{ fontSize: 11 }}>
            <Sparkles size={11} />
            <span>{modelShort}</span>
          </span>
          <button
            type="button"
            className="muse-edit-link"
            style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}
            onClick={onOpenActivity}
          >
            <Activity size={12} />
            <span>活动日志</span>
          </button>
        </div>
      </section>

      {/* 2. SOUL.md Card (Muse "Access with Care" Signature) */}
      <section className="muse-rail-card">
        <div className="muse-rail-card-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
            <strong style={{ fontSize: 13.5, letterSpacing: '-0.01em' }}>SOUL.md</strong>
            <span className="muse-care-badge">谨慎编辑</span>
          </div>
          <button
            type="button"
            className="muse-edit-link"
            onClick={() => {
              if (!editingSoul) {
                setDraftName(soul.agentName)
                setDraftBio(soul.bio)
                setDraftTone(soul.tone)
                setDraftProactivity(soul.proactivity)
              }
              setEditingSoul((v) => !v)
            }}
          >
            {editingSoul ? '取消' : '编辑'}
          </button>
        </div>

        {!editingSoul ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 12.5, color: 'var(--muse-ink-2)', lineHeight: 1.55 }}>
            <div>{soul.bio}</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 2 }}>
              <span className="muse-connector-pill">
                风格：{soul.tone === 'warm' ? '温暖陪伴' : soul.tone === 'concise' ? '精炼直接' : '商旅顾问'}
              </span>
              <span className="muse-connector-pill">
                主动性：{soul.proactivity === 'high' ? '积极提醒' : soul.proactivity === 'balanced' ? '恰到好处' : '仅应答'}
              </span>
            </div>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <input
              type="text"
              className="input-control"
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
              placeholder="智能体称呼（如 Runa / 小绿）"
            />
            <textarea
              className="input-control"
              rows={2}
              value={draftBio}
              onChange={(e) => setDraftBio(e.target.value)}
              placeholder="性格与核心目标"
            />
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
              <select
                className="input-control"
                value={draftTone}
                onChange={(e) => setDraftTone(e.target.value as MuseSoulConfig['tone'])}
              >
                <option value="warm">温暖陪伴</option>
                <option value="concise">精炼直接</option>
                <option value="executive">商旅顾问</option>
              </select>
              <select
                className="input-control"
                value={draftProactivity}
                onChange={(e) => setDraftProactivity(e.target.value as MuseSoulConfig['proactivity'])}
              >
                <option value="balanced">主动性：适中</option>
                <option value="high">主动性：积极</option>
                <option value="quiet">主动性：安静</option>
              </select>
            </div>
            <button type="button" className="btn btn-sm btn-primary" onClick={handleSaveSoul}>
              <Check size={13} />
              <span>保存 SOUL 设置</span>
            </button>
          </div>
        )}
      </section>

      {/* 3. MEMORY.md Card (Wired to Live /api/v1/wechat/memory) */}
      <section className="muse-rail-card">
        <div className="muse-rail-card-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
            <Brain size={14} style={{ color: 'var(--muse-ink-2)' }} />
            <strong style={{ fontSize: 13.5, letterSpacing: '-0.01em' }}>MEMORY.md</strong>
            <span className="muse-care-badge">谨慎编辑</span>
          </div>
          <button
            type="button"
            className="muse-edit-link"
            onClick={() => setEditingMemory((v) => !v)}
          >
            {editingMemory ? '完成' : '管理'}
          </button>
        </div>

        <div style={{ fontSize: 12, color: 'var(--muse-ink-3)', display: 'flex', justifyContent: 'space-between' }}>
          <span>当前短期上下文：{memory?.short_term_turn_count ?? 0} 轮</span>
          <span>长期偏好：{memory?.preferences.length ?? 0} 条</span>
        </div>

        <div className="muse-memory-list">
          {!memory || memory.preferences.length === 0 ? (
            <div className="muse-memory-item" style={{ color: 'var(--muse-ink-3)' }}>
              暂无长期偏好。可在对话中说「记住 我常住杭州，优先亚朵酒店」，或点击右上角「管理」直接录入。
            </div>
          ) : (
            memory.preferences.map((item) => (
              <div key={item.id} className="muse-memory-item">
                {item.content}
              </div>
            ))
          )}
        </div>

        {editingMemory && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 7, paddingTop: 4, borderTop: '1px dashed var(--muse-border)' }}>
            <div style={{ display: 'flex', gap: 6 }}>
              <input
                type="text"
                className="input-control"
                style={{ flex: 1 }}
                placeholder="新增偏好，如：高铁优先二等座靠窗"
                value={newMemoryText}
                onChange={(e) => setNewMemoryText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') void handleAddMemory()
                }}
              />
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={memoryBusy || !newMemoryText.trim()}
                onClick={() => void handleAddMemory()}
              >
                <Plus size={13} />
              </button>
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              <button
                type="button"
                className="btn btn-sm btn-secondary"
                style={{ flex: 1 }}
                disabled={memoryBusy}
                onClick={() => void onResetShortMemory()}
              >
                <RotateCcw size={12} />
                <span>新对话(清短期)</span>
              </button>
              <button
                type="button"
                className="btn btn-sm btn-danger-outline"
                disabled={memoryBusy}
                onClick={() => void onClearAllMemory()}
                title="清空全部短期上下文与长期偏好"
              >
                <Trash2 size={12} />
              </button>
            </div>
          </div>
        )}
      </section>

      {/* 4. Connectors & Sentinel Glance Card */}
      <section className="muse-rail-card">
        <div className="muse-rail-card-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <ShieldCheck size={14} style={{ color: 'var(--muse-sage)' }} />
            <strong style={{ fontSize: 13 }}>连接器与安全门禁</strong>
          </div>
          <button type="button" className="muse-edit-link" onClick={onOpenSentinel}>
            管理
          </button>
        </div>

        {pendingApprovalsCount > 0 && (
          <button
            type="button"
            onClick={onOpenSentinel}
            style={{
              border: '1px solid rgba(180, 83, 9, 0.25)',
              background: 'var(--muse-amber-soft)',
              color: 'var(--muse-amber)',
              borderRadius: 10,
              padding: '8px 10px',
              fontSize: 12,
              fontWeight: 600,
              cursor: 'pointer',
              textAlign: 'left',
            }}
          >
            ⚠️ 有 {pendingApprovalsCount} 项高风险操作待你本人批准 →
          </button>
        )}

        <div className="muse-connector-grid">
          <button
            type="button"
            className="muse-connector-pill"
            style={{ cursor: 'pointer' }}
            onClick={onOpenWeChatGateway}
          >
            <span
              className="muse-status-dot"
              style={{
                background: pairing?.pairing_status === 'CONNECTED' ? '#16A34A' : '#D97706',
              }}
            />
            <span>微信通道</span>
          </button>
          {PLATFORMS.map((p) => {
            const ok = isPlatformAuth(p)
            return (
              <button
                key={p}
                type="button"
                className="muse-connector-pill"
                style={{ cursor: 'pointer' }}
                onClick={onOpenSentinel}
              >
                <span
                  className="muse-status-dot"
                  style={{ background: ok ? '#16A34A' : '#A8A29E' }}
                />
                <span>{platformDisplayName(p)}</span>
              </button>
            )
          })}
        </div>
      </section>
    </aside>
  )
}
