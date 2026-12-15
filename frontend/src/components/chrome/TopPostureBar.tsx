import {
  Activity,
  BarChart3,
  MessageSquare,
  Server,
  Settings2,
  ShieldCheck,
  Sparkles,
  Users,
} from 'lucide-react'
import type {
  SystemConfig,
  SystemHealth,
  WorkspaceTab,
} from '../../types/runa'

interface TopPostureBarProps {
  health: SystemHealth | null
  config: SystemConfig | null
  wsConnected: boolean
  activeTab: WorkspaceTab
  onSelectTab: (tab: WorkspaceTab) => void
  pendingApprovalsCount: number
  expiredNodesCount: number
  tasksCount: number
  quotesCount: number
  skillsAndMonitorsCount: number
  activeAccountName?: string
  onOpenAccountModal?: () => void
  onOpenModelConfig: () => void
  onOpenWeChatGateway: () => void
}

function isUpStatus(status?: string): boolean {
  if (!status) return false
  const s = status.toLowerCase()
  return (
    s === 'up' ||
    s === 'healthy' ||
    s === 'ok' ||
    s === 'online' ||
    s === 'ready' ||
    s === 'fallback' ||
    s === 'degraded_memory'
  )
}

export function TopPostureBar({
  health,
  config,
  wsConnected,
  activeTab,
  onSelectTab,
  pendingApprovalsCount,
  expiredNodesCount,
  tasksCount,
  quotesCount,
  skillsAndMonitorsCount,
  activeAccountName,
  onOpenAccountModal,
  onOpenModelConfig,
  onOpenWeChatGateway,
}: TopPostureBarProps) {
  const comps = health?.components ?? {}
  const dbComp = comps.database ?? comps.postgres
  const redisComp = comps.redis
  const kafkaComp = comps.kafka
  const xxlComp = comps.scheduler ?? comps.xxljob ?? comps.xxl_job
  const llmComp = comps.planner ?? comps.llm

  const backendOnline = Boolean(health && (health.status === 'healthy' || health.status === 'ok' || health.components))

  const pgOk = dbComp ? isUpStatus(dbComp.status) || Boolean(dbComp.engine) : backendOnline
  const pgDetail =
    dbComp?.latency_ms != null
      ? `${Number(dbComp.latency_ms).toFixed(0)}ms`
      : backendOnline
        ? '就绪'
        : '连接中'

  const redisOk = redisComp ? isUpStatus(redisComp.status) || Boolean(redisComp.mode) : backendOnline
  const redisDetail =
    redisComp?.latency_ms != null
      ? `${Number(redisComp.latency_ms).toFixed(0)}ms`
      : backendOnline
        ? '就绪'
        : '连接中'

  const kafkaOk = kafkaComp ? isUpStatus(kafkaComp.status) || Boolean(kafkaComp.mode) : backendOnline
  const kafkaDetail =
    kafkaComp?.mode === 'memory_fallback'
      ? '内存'
      : wsConnected || backendOnline || kafkaComp?.mode === 'kafka_kraft'
        ? '在线'
        : '连接中'

  const xxlOk = xxlComp ? isUpStatus(xxlComp.status) || Boolean(xxlComp.primary) : backendOnline
  const xxlDetail =
    xxlComp?.xxl_registered || xxlComp?.primary === 'xxl_job_admin' || backendOnline
      ? '在线'
      : '连接中'

  const effectiveMode =
    config?.effective_planner ??
    llmComp?.active_mode ??
    config?.planner_mode ??
    'deterministic'
  const isOpenAiActive =
    effectiveMode.toLowerCase().includes('openai') ||
    (Boolean(config?.llm_api_key_configured) &&
      !['fallback', 'builtin', 'deterministic'].includes(
        (config?.planner_mode ?? '').toLowerCase(),
      ))
  const rawModel = config?.llm_model || llmComp?.model || ''
  const llmDetail = isOpenAiActive
    ? rawModel === 'deepseek-flash'
      ? 'V4.1-Flash-1214'
      : rawModel === 'deepseek-v4-pro'
        ? 'V4-Pro-0813'
        : rawModel || '云端模型'
    : '内置引擎'

  return (
    <>
      <header className="os-posture-topbar">
        <div className="os-brand-cluster">
          <h1 className="os-brand-wordmark">
            <img
              className="os-brand-seal"
              src={`${import.meta.env.BASE_URL}icons/icon-squircle-192.png`}
              alt=""
              width={24}
              height={24}
              aria-hidden="true"
            />
            <span>Runa 智行中枢</span>
          </h1>
          <span className="os-brand-subtitle">
            个人通用执行智能体系统
          </span>
        </div>

        <div className="infra-telemetry-strip" aria-label="基础设施连通态势">
          <div id="status-pill-postgres" className="telemetry-pill" title="关系与结构化业务数据库">
            <span
              className={`badge-dot ${pgOk ? 'badge-dot--jade' : 'badge-dot--amber'}`}
              aria-hidden="true"
            />
            <span className="telemetry-pill-name">数据库</span>
            <span className="telemetry-pill-detail mono-tabular">{pgDetail}</span>
          </div>

          <div id="status-pill-redis" className="telemetry-pill" title="分布式幂等锁与防重放缓存">
            <span
              className={`badge-dot ${redisOk ? 'badge-dot--jade' : 'badge-dot--amber'}`}
              aria-hidden="true"
            />
            <span className="telemetry-pill-name">缓存锁</span>
            <span className="telemetry-pill-detail mono-tabular">{redisDetail}</span>
          </div>

          <div id="status-pill-kafka" className="telemetry-pill" title="异步事件流消息总线">
            <span
              className={`badge-dot ${kafkaOk ? 'badge-dot--jade' : 'badge-dot--amber'}`}
              aria-hidden="true"
            />
            <span className="telemetry-pill-name">事件流</span>
            <span className="telemetry-pill-detail mono-tabular">{kafkaDetail}</span>
          </div>

          <div id="status-pill-xxljob" className="telemetry-pill" title="分布式定时巡检调度中心">
            <span
              className={`badge-dot ${xxlOk ? 'badge-dot--jade' : 'badge-dot--amber'}`}
              aria-hidden="true"
            />
            <span className="telemetry-pill-name">定时调度</span>
            <span className="telemetry-pill-detail mono-tabular">{xxlDetail}</span>
          </div>

          <button
            id="status-pill-llm"
            type="button"
            className="telemetry-pill"
            onClick={onOpenModelConfig}
            title="点击配置规划大模型或切换内置确定性引擎"
          >
            <span
              className={`badge-dot ${backendOnline ? 'badge-dot--jade' : 'badge-dot--stone'}`}
              aria-hidden="true"
            />
            <span className="telemetry-pill-name">规划脑</span>
            <span className="telemetry-pill-detail mono-tabular">{llmDetail}</span>
          </button>
        </div>

        <div className="os-topbar-actions">
          {onOpenAccountModal && (
            <button
              id="btn-open-account-switcher"
              type="button"
              className="btn btn-sm btn-subtle"
              onClick={onOpenAccountModal}
              title="切换账号、注册成员或查看平台隔离登录态"
            >
              <Users size={13} />
              <span>{activeAccountName || '主控账号'}</span>
            </button>
          )}
          <button
            id="btn-open-wechat-gateway"
            type="button"
            className="btn btn-sm btn-subtle"
            onClick={onOpenWeChatGateway}
          >
            <MessageSquare size={13} />
            <span>微信网关</span>
          </button>
          <button
            id="btn-open-model-config"
            type="button"
            className="btn btn-sm btn-secondary"
            onClick={onOpenModelConfig}
          >
            <Settings2 size={13} />
            <span>模型配置</span>
          </button>
        </div>
      </header>

      <nav
        className="os-workspace-tabbar"
        role="tablist"
        aria-label="控制平面工作视图"
      >
        <button
          id="nav-tab-tasks"
          type="button"
          role="tab"
          aria-selected={activeTab === 'tasks'}
          className={`os-nav-tab ${activeTab === 'tasks' ? 'is-active' : ''}`}
          onClick={() => onSelectTab('tasks')}
        >
          <Activity size={14} />
          <span>任务编排与证据链</span>
          {tasksCount > 0 && (
            <span className="os-tab-counter mono-tabular">{tasksCount}</span>
          )}
        </button>

        <button
          id="nav-tab-quotes"
          type="button"
          role="tab"
          aria-selected={activeTab === 'quotes'}
          className={`os-nav-tab ${activeTab === 'quotes' ? 'is-active' : ''}`}
          onClick={() => onSelectTab('quotes')}
        >
          <BarChart3 size={14} />
          <span>全网同规格比价核验台</span>
          {quotesCount > 0 && (
            <span className="os-tab-counter mono-tabular">{quotesCount}</span>
          )}
        </button>

        <button
          id="nav-tab-sentinel"
          type="button"
          role="tab"
          aria-selected={activeTab === 'sentinel'}
          className={`os-nav-tab ${activeTab === 'sentinel' ? 'is-active' : ''}`}
          onClick={() => onSelectTab('sentinel')}
        >
          <ShieldCheck size={14} />
          <span>安全护盾与交易审批</span>
          {pendingApprovalsCount > 0 && (
            <span className="os-tab-counter is-amber mono-tabular">
              {pendingApprovalsCount}
            </span>
          )}
        </button>

        <button
          id="nav-tab-nodes"
          type="button"
          role="tab"
          aria-selected={activeTab === 'nodes'}
          className={`os-nav-tab ${activeTab === 'nodes' ? 'is-active' : ''}`}
          onClick={() => onSelectTab('nodes')}
        >
          <Server size={14} />
          <span>执行节点与登录态</span>
          {expiredNodesCount > 0 && (
            <span className="os-tab-counter is-amber mono-tabular">
              !{expiredNodesCount}
            </span>
          )}
        </button>

        <button
          id="nav-tab-skills"
          type="button"
          role="tab"
          aria-selected={activeTab === 'skills'}
          className={`os-nav-tab ${activeTab === 'skills' ? 'is-active' : ''}`}
          onClick={() => onSelectTab('skills')}
        >
          <Sparkles size={14} />
          <span>技能资产库与定时巡检</span>
          {skillsAndMonitorsCount > 0 && (
            <span className="os-tab-counter mono-tabular">
              {skillsAndMonitorsCount}
            </span>
          )}
        </button>
      </nav>
    </>
  )
}
