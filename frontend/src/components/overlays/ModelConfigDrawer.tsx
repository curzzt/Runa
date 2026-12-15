import { CheckCircle2, Cpu, KeyRound, Save, Wifi, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { SystemConfig } from '../../types/runa'

interface ModelConfigDrawerProps {
  open: boolean
  config: SystemConfig | null
  onSaveConfig: (payload: {
    engineType: 'builtin' | 'openai'
    llm_base_url: string
    llm_model: string
    llm_api_key?: string
    llm_thinking_enabled?: boolean
    llm_reasoning_effort?: 'low' | 'high' | 'max'
  }) => Promise<void>
  onProbeHealth: () => Promise<boolean>
  onClose: () => void
}

function deriveInitialEngine(config: SystemConfig | null): 'builtin' | 'openai' {
  if (!config) return 'builtin'
  const eff = (config.effective_planner ?? config.planner_mode ?? '').toLowerCase()
  const isOpenAi =
    eff.includes('openai') ||
    (config.llm_api_key_configured &&
      !['fallback', 'builtin', 'deterministic'].includes(
        (config.planner_mode ?? '').toLowerCase(),
      ))
  return isOpenAi ? 'openai' : 'builtin'
}

export function ModelConfigDrawer(props: ModelConfigDrawerProps) {
  if (!props.open) return null
  return <ModelConfigDrawerPanel {...props} />
}

function ModelConfigDrawerPanel({
  config,
  onSaveConfig,
  onProbeHealth,
  onClose,
}: ModelConfigDrawerProps) {
  const [engineType, setEngineType] = useState<'builtin' | 'openai'>(() =>
    deriveInitialEngine(config),
  )
  const [baseUrl, setBaseUrl] = useState(
    () => config?.llm_base_url || 'https://api.deepseek.com/v1',
  )
  const [modelName, setModelName] = useState(
    () => config?.llm_model || 'deepseek-flash',
  )
  const [thinkingEnabled, setThinkingEnabled] = useState<boolean>(
    () => config?.llm_thinking_enabled ?? true,
  )
  const [reasoningEffort, setReasoningEffort] = useState<'low' | 'high' | 'max'>(() => {
    const raw = (config?.llm_reasoning_effort || 'high').toLowerCase()
    return raw === 'low' || raw === 'max' ? raw : 'high'
  })
  const [apiKey, setApiKey] = useState('')
  const [saving, setSaving] = useState(false)
  const [probing, setProbing] = useState(false)
  const [probeMessage, setProbeMessage] = useState<string | null>(null)

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  const handleTest = async () => {
    setProbing(true)
    setProbeMessage(null)
    try {
      const ok = await onProbeHealth()
      setProbeMessage(
        ok
          ? '连通性探测通过：Runa Runtime、状态机编排器与规划引擎响应正常。'
          : '后端探测未就绪，请检查 :8000 服务状态。',
      )
    } finally {
      setProbing(false)
    }
  }

  const handleSave = async () => {
    setSaving(true)
    setProbeMessage(null)
    try {
      await onSaveConfig({
        engineType,
        llm_base_url: baseUrl,
        llm_model: modelName,
        llm_api_key: apiKey,
        llm_thinking_enabled: thinkingEnabled,
        llm_reasoning_effort: reasoningEffort,
      })
      onClose()
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      className="drawer-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <aside
        id="drawer-model-config"
        className="config-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="模型引擎在线配置抽屉"
      >
        <div className="modal-header">
          <div>
            <h2 className="text-view-title">可替换模型引擎与运行时配置</h2>
            <p className="text-meta">
              默认接入最新 DeepSeek-V4.1-Flash-1214（deepseek-flash），支持思考强度热切换
            </p>
          </div>
          <button
            type="button"
            className="wechat-collapse-btn"
            onClick={onClose}
            aria-label="关闭模型配置抽屉"
          >
            <X size={18} />
          </button>
        </div>

        <div className="drawer-body">
          <div className="text-meta" style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
            选择决策层规划路由模式
          </div>

          <div className="engine-mode-stack">
            <button
              id="mode-engine-builtin"
              type="button"
              className={`engine-mode-card ${
                engineType === 'builtin' ? 'is-selected' : ''
              }`}
              onClick={() => setEngineType('builtin')}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span className="text-card-title">
                  <Cpu size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                  内置确定性智能规划引擎
                </span>
                {engineType === 'builtin' && <CheckCircle2 size={15} className="ink-jade" />}
              </div>
              <span className="text-meta">
                开箱即用，无需外部接口密钥即可基于意图槽位提取与领域规划模板 100% 跑通跨站比价、审批下单、防注入拦截与定时巡检闭环。
              </span>
            </button>

            <button
              id="mode-engine-openai"
              type="button"
              className={`engine-mode-card ${
                engineType === 'openai' ? 'is-selected' : ''
              }`}
              onClick={() => setEngineType('openai')}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span className="text-card-title">
                  <KeyRound size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                  DeepSeek 最新模型 / 通用兼容云端大模型接口
                </span>
                {engineType === 'openai' && <CheckCircle2 size={15} className="ink-jade" />}
              </div>
              <span className="text-meta">
                默认接入 2026-12-14 最新 DeepSeek-V4.1-Flash-1214（deepseek-flash，1M 上下文 · 原生思考模式），可一键切换 deepseek-v4-pro。
              </span>
            </button>
          </div>

          <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-sm btn-secondary"
                onClick={() => {
                  setEngineType('openai')
                  setBaseUrl('https://api.deepseek.com/v1')
                  setModelName('deepseek-flash')
                  setThinkingEnabled(true)
                  setReasoningEffort('high')
                }}
              >
                DeepSeek-V4.1-Flash-1214（最新）
              </button>
              <button
                type="button"
                className="btn btn-sm btn-secondary"
                onClick={() => {
                  setEngineType('openai')
                  setBaseUrl('https://api.deepseek.com/v1')
                  setModelName('deepseek-v4-pro')
                  setThinkingEnabled(true)
                  setReasoningEffort('max')
                }}
              >
                DeepSeek-V4-Pro-0813（深度推理）
              </button>
            </div>

            <div className="form-field">
              <label className="form-label" htmlFor="input-llm-base-url">
                大模型服务接口地址
              </label>
              <input
                id="input-llm-base-url"
                type="url"
                className="input-control mono-tabular"
                placeholder="https://api.deepseek.com/v1"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label className="form-label" htmlFor="input-llm-api-key">
                接口访问密钥（安全红线：后端仅返回脱敏状态，绝不明文回显至聊天或审计流）
              </label>
              <input
                id="input-llm-api-key"
                type="password"
                className="input-control mono-tabular"
                placeholder={
                  config?.llm_api_key_configured
                    ? `已配置（密钥已脱敏隐藏）— 留空保持不变`
                    : '请输入 DeepSeek API Key (sk-...)...'
                }
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label className="form-label" htmlFor="input-llm-model-name">
                模型名称（API Model ID）
              </label>
              <input
                id="input-llm-model-name"
                type="text"
                className="input-control mono-tabular"
                placeholder="deepseek-flash / deepseek-v4-pro / qwen-max"
                value={modelName}
                onChange={(e) => setModelName(e.target.value)}
              />
            </div>

            <div className="form-field">
              <label className="form-label">
                DeepSeek 思考模式与推理强度（规划槽位提取自动使用极速 JSON 模式）
              </label>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                <button
                  type="button"
                  className={`btn btn-sm ${thinkingEnabled ? 'btn-primary' : 'btn-secondary'}`}
                  onClick={() => setThinkingEnabled((prev) => !prev)}
                >
                  {thinkingEnabled ? '思考模式：已开启' : '思考模式：已关闭'}
                </button>
                {thinkingEnabled &&
                  (['low', 'high', 'max'] as const).map((level) => (
                    <button
                      key={level}
                      type="button"
                      className={`btn btn-sm ${reasoningEffort === level ? 'btn-primary' : 'btn-secondary'}`}
                      onClick={() => setReasoningEffort(level)}
                    >
                      {level === 'low' ? '轻度 low' : level === 'high' ? '标准 high' : '深度 max'}
                    </button>
                  ))}
              </div>
            </div>
          </div>

          {probeMessage && (
            <div className="subtle-block text-meta" style={{ color: 'var(--jade-700)', fontWeight: 600 }}>
              {probeMessage}
            </div>
          )}
        </div>

        <div className="modal-footer">
          <button
            id="btn-test-llm-connection"
            type="button"
            className="btn btn-secondary"
            disabled={probing || saving}
            onClick={() => void handleTest()}
          >
            <Wifi size={14} />
            <span>{probing ? '探测中...' : '连通性探测'}</span>
          </button>

          <button
            id="btn-save-model-config"
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={() => void handleSave()}
          >
            <Save size={14} />
            <span>{saving ? '保存中...' : '保存并应用配置'}</span>
          </button>
        </div>
      </aside>
    </div>
  )
}
