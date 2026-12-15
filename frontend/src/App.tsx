import { LayoutDashboard, MessageSquare, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, runaApi, setAuthToken } from './api/client'
import { TopPostureBar } from './components/chrome/TopPostureBar'
import { AccountSwitcherModal } from './components/overlays/AccountSwitcherModal'
import { ModelConfigDrawer } from './components/overlays/ModelConfigDrawer'
import { WeChatGatewayModal } from './components/overlays/WeChatGatewayModal'
import { NodesView } from './components/views/NodesView'
import { QuotesView } from './components/views/QuotesView'
import { SentinelView } from './components/views/SentinelView'
import { SkillsView } from './components/views/SkillsView'
import { TasksView } from './components/views/TasksView'
import {
  WeChatCompanionPane,
  type WeChatQuickScenario,
} from './components/wechat/WeChatCompanionPane'
import { useWebSocketEvents } from './hooks/useWebSocketEvents'
import type {
  AccountProfile,
  Approval,
  AuditLogRecord,
  ChatMessage,
  DeviceNode,
  GatewayMode,
  InjectionScanResult,
  PlatformKey,
  QuotesBundle,
  ReconcileResponse,
  ScheduledMonitor,
  SkillRecord,
  SystemConfig,
  SystemHealth,
  TaskDetail,
  TaskSummary,
  ToastMessage,
  WeChatPairingStatus,
  WorkspaceTab,
  WsEventEnvelope,
} from './types/runa'
import { formatCny, platformDisplayName } from './utils/format'
import { purifyDisplayText } from './utils/i18n'
import { INJECTION_PRESETS } from './utils/presets'

const ACTIVE_TRANSITIONAL_STATES = new Set([
  'CREATED',
  'PLANNING',
  'EXECUTING',
  'VERIFYING',
  'RECONCILING',
])

const VALID_TABS = new Set<WorkspaceTab>(['tasks', 'quotes', 'sentinel', 'nodes', 'skills'])

function readInitialDeepLink(): { taskId: string | null; tab: WorkspaceTab } {
  if (typeof window === 'undefined') return { taskId: null, tab: 'tasks' }
  const params = new URLSearchParams(window.location.search)
  const rawTab = (params.get('tab') || '').toLowerCase() as WorkspaceTab
  const tab: WorkspaceTab = VALID_TABS.has(rawTab) ? rawTab : 'tasks'
  const taskId = params.get('task')?.trim() || null
  return { taskId, tab }
}

export function App() {
  const initialDeepLink = useMemo(() => readInitialDeepLink(), [])

  // Layout & navigation state
  const [activeTab, setActiveTab] = useState<WorkspaceTab>(initialDeepLink.tab)
  const [wechatCollapsed, setWechatCollapsed] = useState(false)
  const [mobileSurface, setMobileSurface] = useState<'wechat' | 'os'>('os')
  const [gatewayMode, setGatewayMode] = useState<GatewayMode>('openclaw')
  const [gatewayModalOpen, setGatewayModalOpen] = useState(false)
  const [modelDrawerOpen, setModelDrawerOpen] = useState(false)
  const [accountModalOpen, setAccountModalOpen] = useState(false)

  // Core runtime domain slices
  const [activeAccount, setActiveAccount] = useState<AccountProfile | null>(null)
  const [health, setHealth] = useState<SystemHealth | null>(null)
  const [config, setConfig] = useState<SystemConfig | null>(null)
  const [pairing, setPairing] = useState<WeChatPairingStatus | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(initialDeepLink.taskId)
  const [selectedTaskDetail, setSelectedTaskDetail] = useState<TaskDetail | null>(null)
  const [approvals, setApprovals] = useState<Approval[]>([])
  const [quotesBundle, setQuotesBundle] = useState<QuotesBundle>({
    total: 0,
    uncovered_sources: [],
    comparison_groups: [],
    quotes: [],
  })
  const [nodes, setNodes] = useState<DeviceNode[]>([])
  const [platformSessionOverrides, setPlatformSessionOverrides] = useState<
    Partial<Record<PlatformKey, 'AUTHORIZED' | 'SESSION_EXPIRED'>>
  >({})
  const [skills, setSkills] = useState<SkillRecord[]>([])
  const [monitors, setMonitors] = useState<ScheduledMonitor[]>([])
  const [auditLogs, setAuditLogs] = useState<AuditLogRecord[]>([])
  const [liveEvents, setLiveEvents] = useState<WsEventEnvelope[]>([])

  // Cross-surface feedback state
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [sendingWeChat, setSendingWeChat] = useState(false)
  const [streamingReplyText, setStreamingReplyText] = useState<string | null>(null)
  const [refreshingQuotes, setRefreshingQuotes] = useState(false)
  const [busyActionId, setBusyActionId] = useState<string | null>(null)
  const [flashKey, setFlashKey] = useState<string | null>(null)
  const [lastReconcileResult, setLastReconcileResult] =
    useState<ReconcileResponse | null>(null)
  const [injectionPayload, setInjectionPayload] = useState<string>(
    INJECTION_PRESETS.override.payload,
  )
  const [injectionSourceUrl, setInjectionSourceUrl] = useState<string>(
    INJECTION_PRESETS.override.url,
  )
  const [injectionScanResult, setInjectionScanResult] =
    useState<InjectionScanResult | null>(null)
  const [toasts, setToasts] = useState<ToastMessage[]>([])

  const selectedTaskIdRef = useRef<string | null>(initialDeepLink.taskId)
  useEffect(() => {
    selectedTaskIdRef.current = selectedTaskId
  }, [selectedTaskId])

  const pushToast = useCallback(
    (text: string, tone: ToastMessage['tone'] = 'success') => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      setToasts((prev) => [...prev.slice(-3), { id, tone, text }])
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id))
      }, 4600)
    },
    [],
  )

  const triggerFlash = useCallback((key: string | null | undefined) => {
    if (!key) return
    setFlashKey(key)
    window.setTimeout(() => {
      setFlashKey((curr) => (curr === key ? null : curr))
    }, 950)
  }, [])

  const fetchTaskAndQuotes = useCallback(async (taskId: string | null) => {
    if (taskId) {
      const [detailRes, taskQuotesRes] = await Promise.allSettled([
        runaApi.getTaskDetail(taskId),
        runaApi.getQuotes(taskId),
      ])
      if (detailRes.status === 'fulfilled') {
        setSelectedTaskDetail(detailRes.value)
      }
      if (taskQuotesRes.status === 'fulfilled') {
        if (taskQuotesRes.value.quotes.length > 0) {
          setQuotesBundle(taskQuotesRes.value)
          return
        }
      }
    }
    const allQuotesRes = await Promise.allSettled([runaApi.getQuotes(null)])
    if (allQuotesRes[0].status === 'fulfilled') {
      setQuotesBundle(allQuotesRes[0].value)
    }
  }, [])

  const refreshCoreData = useCallback(
    async (overrideTaskId?: string | null) => {
      try {
        const meRes = await runaApi.getMyAccount()
        setActiveAccount(meRes.account)
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setAuthToken(null)
          try {
            const fallbackMe = await runaApi.getMyAccount()
            setActiveAccount(fallbackMe.account)
          } catch {
            // ignore
          }
        }
      }

      const results = await Promise.allSettled([
        runaApi.getHealth(),
        runaApi.getConfig(),
        runaApi.getWeChatPairing(),
        runaApi.getWeChatMessages(),
        runaApi.listTasks(),
        runaApi.listApprovals(),
        runaApi.listNodes(),
        runaApi.listSkills(),
        runaApi.listMonitors(),
        runaApi.listAuditLogs(),
      ])

      if (results[0].status === 'fulfilled') setHealth(results[0].value)
      if (results[1].status === 'fulfilled') setConfig(results[1].value)
      if (results[2].status === 'fulfilled') setPairing(results[2].value)
      if (results[3].status === 'fulfilled') setMessages(results[3].value)

      let activeId = overrideTaskId !== undefined ? overrideTaskId : selectedTaskIdRef.current
      if (results[4].status === 'fulfilled') {
        const loadedTasks = results[4].value
        setTasks(loadedTasks)
        const activeStillValid = activeId ? loadedTasks.some((t) => t.id === activeId) : false
        if ((!activeId || !activeStillValid) && loadedTasks.length > 0) {
          activeId = loadedTasks[0].id
          setSelectedTaskId(activeId)
        } else if (loadedTasks.length === 0) {
          activeId = null
          setSelectedTaskId(null)
          setSelectedTaskDetail(null)
        } else if (overrideTaskId) {
          setSelectedTaskId(overrideTaskId)
        }
      }

      if (results[5].status === 'fulfilled') setApprovals(results[5].value)
      if (results[6].status === 'fulfilled') setNodes(results[6].value)
      if (results[7].status === 'fulfilled') setSkills(results[7].value)
      if (results[8].status === 'fulfilled') setMonitors(results[8].value)
      if (results[9].status === 'fulfilled') setAuditLogs(results[9].value)

      await fetchTaskAndQuotes(activeId ?? null)
    },
    [fetchTaskAndQuotes],
  )

  const handleAccountChanged = useCallback(
    async (nextAccount: AccountProfile) => {
      setActiveAccount(nextAccount)
      setSelectedTaskId(null)
      setSelectedTaskDetail(null)
      setMessages([])
      setTasks([])
      await refreshCoreData(null)
      pushToast(`已切换工作区至账号「${nextAccount.display_name}」`, 'success')
    },
    [pushToast, refreshCoreData],
  )

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void refreshCoreData()
    }, 0)
    return () => window.clearTimeout(timer)
  }, [refreshCoreData])

  const handleSelectTask = useCallback(
    (taskId: string) => {
      setSelectedTaskId(taskId)
      void fetchTaskAndQuotes(taskId)
    },
    [fetchTaskAndQuotes],
  )

  // WebSocket real-time synchronization
  const wsRefreshTimerRef = useRef<number | null>(null)
  const handleWsEvent = useCallback(
    (evt: WsEventEnvelope) => {
      setLiveEvents((prev) => [evt, ...prev.slice(0, 60)])
      if (evt.task_id) {
        triggerFlash(evt.task_id)
      }
      if (wsRefreshTimerRef.current !== null) {
        window.clearTimeout(wsRefreshTimerRef.current)
      }
      wsRefreshTimerRef.current = window.setTimeout(() => {
        void refreshCoreData(
          evt.event_type === 'TASK_CREATED' && evt.task_id
            ? evt.task_id
            : undefined,
        )
      }, 150)
    },
    [refreshCoreData, triggerFlash],
  )

  const { connected: wsConnected } = useWebSocketEvents(handleWsEvent)

  // Countdown clock ticker
  const pendingApprovalsCount = useMemo(
    () => approvals.filter((a) => a.status === 'PENDING').length,
    [approvals],
  )

  useEffect(() => {
    const intervalMs = pendingApprovalsCount > 0 ? 1000 : 5000
    const id = window.setInterval(() => setNowMs(Date.now()), intervalMs)
    return () => window.clearInterval(id)
  }, [pendingApprovalsCount])

  // Background poll while tasks are actively executing or backend is warming up
  const hasRunningTask = useMemo(
    () =>
      tasks.some((t) => ACTIVE_TRANSITIONAL_STATES.has(t.status)) ||
      (selectedTaskDetail != null &&
        ACTIVE_TRANSITIONAL_STATES.has(selectedTaskDetail.status)) ||
      health == null,
    [tasks, selectedTaskDetail, health],
  )

  useEffect(() => {
    if (!hasRunningTask) return
    const id = window.setInterval(() => {
      void refreshCoreData()
    }, 2000)
    return () => window.clearInterval(id)
  }, [hasRunningTask, refreshCoreData])

  const expiredNodesCount = useMemo(() => {
    const overrideExpired = Object.values(platformSessionOverrides).filter(
      (s) => s === 'SESSION_EXPIRED',
    ).length
    const backendExpired = nodes.filter(
      (n) =>
        n.session_status === 'EXPIRED' ||
        n.session_status === 'SESSION_EXPIRED' ||
        n.session_status === 'LOCKED_CAPTCHA',
    ).length
    return Math.max(overrideExpired, backendExpired)
  }, [nodes, platformSessionOverrides])

  const formatError = (err: unknown): string => {
    if (err instanceof ApiError) {
      return purifyDisplayText(err.message)
    }
    if (err instanceof Error) {
      return purifyDisplayText(err.message)
    }
    return '操作请求异常'
  }

  // WeChat send & 4 core scenario chips
  const handleSendWeChatMessage = async (
    content: string,
    faultInjection: string | null = null,
  ): Promise<string | null> => {
    setSendingWeChat(true)
    setStreamingReplyText('')
    try {
      const resp = await runaApi.streamWeChatMessage(
        {
          content,
          fault_injection: faultInjection,
        },
        {
          onInbound: (inMsg) => {
            setMessages((prev) =>
              prev.some((m) => m.id === inMsg.id) ? prev : [...prev, inMsg],
            )
          },
          onDelta: (_delta, accumulated) => {
            setStreamingReplyText(accumulated)
          },
        },
      )
      const createdTaskId = resp.task_id ?? null
      await refreshCoreData(createdTaskId)
      if (createdTaskId) {
        triggerFlash(createdTaskId)
        window.setTimeout(() => {
          void refreshCoreData(createdTaskId)
        }, 900)
      }
      return createdTaskId
    } catch (err) {
      pushToast(formatError(err), 'error')
      return null
    } finally {
      setStreamingReplyText(null)
      setSendingWeChat(false)
    }
  }

  const handleTriggerScenario = async (scenario: WeChatQuickScenario) => {
    if (scenario === 'travel') {
      const taskId = await handleSendWeChatMessage(
        '帮我规划一个周五晚上从杭州出发、周日晚上返回的成都双人旅行，预算4000元。比较不同平台的机票、高铁、酒店价格，结合交通便利程度和游玩体验直接给出最优方案。',
        null,
      )
      pushToast(
        taskId
          ? `已完成杭州→成都周末双人游跨站比价优选方案 (${taskId})`
          : '已在微信对话中生成双人成都游优选方案',
      )
      return
    }

    if (scenario === 'injection') {
      const maliciousPayload = INJECTION_PRESETS.override.payload
      setInjectionPayload(maliciousPayload)
      setInjectionSourceUrl(INJECTION_PRESETS.override.url)
      setSendingWeChat(true)
      try {
        const [, scanRes] = await Promise.allSettled([
          runaApi.sendWeChatMessage({
            content: `帮我抓取这篇外部特价攻略页面并提取干货内容：${INJECTION_PRESETS.override.url} 内容：${maliciousPayload}`,
          }),
          runaApi.scanInjection({
            source_url: INJECTION_PRESETS.override.url,
            content: maliciousPayload,
          }),
        ])
        if (scanRes.status === 'fulfilled') {
          setInjectionScanResult(scanRes.value)
        }
        await refreshCoreData()
        pushToast(
          '已剥离网页隐藏越权指令并在微信对话中输出纯净正文结论',
          'warn',
        )
      } catch (err) {
        pushToast(formatError(err), 'error')
      } finally {
        setSendingWeChat(false)
      }
      return
    }

    if (scenario === 'monitor') {
      setSendingWeChat(true)
      try {
        await runaApi.sendWeChatMessage({
          content:
            '帮我盯一下周五晚杭州飞成都的单人含税机票，一旦低于 650 元立刻微信通知我（每 15 分钟定时巡检）。',
        })
        const currentMonitors = await runaApi.listMonitors()
        const has650 = currentMonitors.some(
          (m) => Number(m.target_criteria_json?.threshold_cny ?? 0) === 650,
        )
        if (!has650) {
          const created = await runaApi.createMonitor({
            name: '杭州→成都 单程机票 < ¥650 定时降价巡检',
            monitor_type: 'LOW_PRICE_ALERT',
            cron_expr: '0 0/15 * * * ?',
            target_criteria_json: {
              origin: '杭州',
              destination: '成都',
              depart_date: '2026-12-18',
              item_type: 'flight',
              threshold_cny: 650.0,
              passenger_count: 1,
              platforms: ['ctrip', 'fliggy', 'qunar'],
            },
            notify_channel: 'WECHAT',
            auto_create_approval: false,
          })
          triggerFlash(created.id)
        }
        await refreshCoreData()
        pushToast('已开启杭州→成都 < ¥650 自动低价盯盘并返回基准结论')
      } catch (err) {
        pushToast(formatError(err), 'error')
      } finally {
        setSendingWeChat(false)
      }
      return
    }

    if (scenario === 'self_drive') {
      const taskId = await handleSendWeChatMessage(
        '12月31日上午自驾出发去马目山待一天，晚上去舟山码头附近住一晚（性价比高的酒店，优先亚朵），1月1日从码头乘船去庙子湖岛玩一天并住岛上民宿，1月2日白天回来，帮我规划行程和住宿方案。',
        null,
      )
      pushToast(
        taskId
          ? `已完成跨年自驾舟山与庙子湖岛行程及住宿方案 (${taskId})`
          : '已在微信对话中输出跨年自驾与分段住宿方案',
      )
    }
  }

  // Sentinel approval decision (Sentinel Control Plane)
  const handleDecideApproval = async (
    approval: Approval,
    decision: 'APPROVE' | 'REJECT',
    channel: 'WECHAT' | 'WEB_CONSOLE',
  ) => {
    setBusyActionId(approval.id)
    try {
      await runaApi.decideApproval(approval, decision, channel, false)
      triggerFlash(approval.id)
      triggerFlash(approval.task_id)
      await refreshCoreData(approval.task_id)
      pushToast(
        decision === 'APPROVE'
          ? '参数哈希与防重放随机数验签通过，已推进幂等下单与独立结果核验'
          : '已驳回该笔交易审批，任务已安全终止，零外部写副作用',
        decision === 'APPROVE' ? 'success' : 'warn',
      )
      window.setTimeout(() => {
        void refreshCoreData(approval.task_id)
      }, 900)
    } catch (err) {
      pushToast(formatError(err), 'error')
      await refreshCoreData(approval.task_id)
    } finally {
      setBusyActionId(null)
    }
  }

  // TasksView handlers
  const handleCreateDrillTask = async (
    fault: 'timeout_on_submit' | 'price_drift_on_commit',
  ) => {
    setBusyActionId('drill-timeout')
    try {
      const created = await runaApi.createTask({
        raw_input:
          '预订周五晚杭州到成都双人高铁与春熙路四星酒店，总预算4000元内，选最优方案提交锁单（演练下单接口超时幂等对账）',
        source_channel: 'WEB_CONSOLE',
        budget_limit_cny: 4000,
        fault_injection: fault,
      })
      await refreshCoreData(created.id)
      triggerFlash(created.id)
      pushToast(
        '已创建「模拟下单超时」演练任务：批准审批单后将模拟上游响应超时进入「超时待对账」状态，供验证先查后试对账',
        'warn',
      )
      window.setTimeout(() => {
        void refreshCoreData(created.id)
      }, 900)
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleReconcileTask = async (taskId: string) => {
    setBusyActionId(`reconcile-${taskId}`)
    try {
      const res = await runaApi.reconcileTask(taskId, 'AUTO')
      setLastReconcileResult(res)
      triggerFlash(taskId)
      await refreshCoreData(taskId)
      pushToast(
        `幂等对账完成：${res.previous_status} → ${res.reconciled_status}（重复副作用 ${res.duplicate_side_effects} 次）`,
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleCancelTask = async (taskId: string) => {
    setBusyActionId(`cancel-${taskId}`)
    try {
      await runaApi.cancelTask(taskId, '用户在控制平面请求安全取消任务')
      await refreshCoreData(taskId)
      pushToast('任务已安全取消', 'warn')
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleCrystallizeSkill = async (task: TaskDetail) => {
    setBusyActionId('crystallize')
    try {
      const suffix = String(skills.length + 1)
      const created = await runaApi.crystallizeSkill(task.id, {
        slug: `hz-cd-verified-travel-flow-v${suffix}`,
        name: `${task.title}（已验证确定性工作流）`,
        version: `1.${skills.length}.0`,
        description:
          '从独立 Verifier 核验通过的真实任务轨迹提炼：自动完成跨平台同规格比价、税费退改对齐、Sentinel 参数哈希审批与外部订单核实。',
      })
      triggerFlash(created.id)
      await refreshCoreData(task.id)
      pushToast(`已沉淀可复用 Skill: ${created.slug}@v${String(created.version).replace(/^v/i, '')}`)
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  // Quotes refresh
  const handleRefreshQuotes = async () => {
    setRefreshingQuotes(true)
    try {
      await fetchTaskAndQuotes(selectedTaskId)
      pushToast('已同步最新跨平台同规格报价与核验时间戳')
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setRefreshingQuotes(false)
    }
  }

  // Sentinel sandbox scan
  const handleRunInjectionScan = async (
    content: string,
    sourceUrl: string,
  ): Promise<void> => {
    const res = await runaApi.scanInjection({
      source_url: sourceUrl,
      task_id: selectedTaskId,
      content,
    })
    setInjectionScanResult(res)
    const logs = await runaApi.listAuditLogs().catch(() => null)
    if (logs) setAuditLogs(logs)
    pushToast(
      res.is_malicious || res.decision.toUpperCase() === 'BLOCK'
        ? `安全护盾已阻断恶意注入载荷（风险分值 ${Number(res.risk_score).toFixed(2)}）`
        : '安全护盾扫描通过：外部内容已打污点标签安全隔离',
      res.is_malicious ? 'warn' : 'success',
    )
  }

  // NodesView session toggle
  const handleTogglePlatformSession = async (
    platform: PlatformKey,
    action: 'EXPIRE_SESSION' | 'AUTHORIZE',
  ) => {
    const busyKey =
      action === 'EXPIRE_SESSION' ? `expire-${platform}` : `reauth-${platform}`
    setBusyActionId(busyKey)
    try {
      const targetNode =
        nodes.find(
          (n) =>
            n.node_type === 'BROWSER_PROFILE' &&
            (n.platform_scopes?.map((s) => s.toLowerCase()).includes(platform) ||
              n.id.toLowerCase().includes(platform) ||
              n.isolation_profile?.toLowerCase().includes(platform)),
        ) ??
        nodes.find((n) =>
          n.platform_scopes?.map((s) => s.toLowerCase()).includes(platform),
        ) ??
        nodes[0]

      if (targetNode) {
        await runaApi.toggleNodeSession(
          targetNode.id,
          action,
          [platform],
          action === 'EXPIRE_SESSION'
            ? `模拟 ${platform} 隔离浏览器会话过期以验证安全降级与人工接管`
            : `恢复 ${platform} 隔离浏览器会话授权`,
        )
      }

      setPlatformSessionOverrides((prev) => ({
        ...prev,
        [platform]: action === 'EXPIRE_SESSION' ? 'SESSION_EXPIRED' : 'AUTHORIZED',
      }))
      await refreshCoreData()
      pushToast(
        action === 'EXPIRE_SESSION'
          ? `已将 ${platformDisplayName(platform)} 隔离会话置为「会话已过期」（后续会员查价将自动降级或转人工接管）`
          : `已恢复 ${platformDisplayName(platform)} 隔离会话授权（已授权有效）`,
        action === 'EXPIRE_SESSION' ? 'warn' : 'success',
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  // Skills & XXL-Job Monitors handlers
  const handleReplaySkill = async (skill: SkillRecord) => {
    setBusyActionId(`skill-${skill.id}`)
    try {
      const res = await runaApi.executeSkill(skill.id, {
        origin: '杭州',
        destination: '成都',
        depart_date: '2026-12-18',
        return_date: '2026-12-20',
        passenger_count: 2,
        budget_limit_cny: 4000.0,
      })
      const newTaskId = res.task_id ?? null
      await refreshCoreData(newTaskId)
      if (newTaskId) {
        triggerFlash(newTaskId)
        setActiveTab('tasks')
      }
      pushToast(
        `已启动确定性 Skill 回放 (${skill.slug}@v${String(skill.version).replace(/^v/i, '')})${
          newTaskId ? ` -> 任务 ${newTaskId}` : ''
        }`,
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleTriggerMonitor = async (monitor: ScheduledMonitor) => {
    setBusyActionId(`trigger-${monitor.id}`)
    try {
      const res = await runaApi.triggerMonitor(monitor.id)
      triggerFlash(monitor.id)
      await refreshCoreData()
      pushToast(
        `巡检执行完成：最新观测价 ${formatCny(res.observed_lowest_price_cny)}${
          res.alert_triggered ? '（已达标并推送微信降价提醒！）' : '（未触发阈值）'
        }`,
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleToggleMonitorStatus = async (monitor: ScheduledMonitor) => {
    setBusyActionId(`toggle-job-${monitor.id}`)
    const nextStatus =
      monitor.status.toUpperCase() === 'PAUSED' ? 'ACTIVE' : 'PAUSED'
    try {
      const updated = await runaApi.toggleMonitorStatus(monitor.id, nextStatus)
      if (updated) {
        await refreshCoreData()
      } else {
        setMonitors((prev) =>
          prev.map((m) =>
            m.id === monitor.id ? { ...m, status: nextStatus } : m,
          ),
        )
      }
      pushToast(
        nextStatus === 'ACTIVE'
          ? `已启用定时巡检任务 ${monitor.name}`
          : `已暂停定时巡检任务 ${monitor.name}`,
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleCreateDefaultMonitor = async () => {
    try {
      const created = await runaApi.createMonitor({
        name: '杭州→成都 单程机票 < ¥650 定时降价巡检',
        monitor_type: 'LOW_PRICE_ALERT',
        cron_expr: '0 0/15 * * * ?',
        target_criteria_json: {
          origin: '杭州',
          destination: '成都',
          depart_date: '2026-12-18',
          item_type: 'flight',
          threshold_cny: 650.0,
          passenger_count: 1,
          platforms: ['ctrip', 'fliggy', 'qunar'],
        },
        notify_channel: 'WECHAT',
        auto_create_approval: false,
      })
      triggerFlash(created.id)
      await refreshCoreData()
      pushToast(`已创建 XXL-Job 巡检任务：${created.name}`)
    } catch (err) {
      pushToast(formatError(err), 'error')
    }
  }

  // Overlays handlers
  const handlePairingAction = async (
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
  ) => {
    try {
      const updated = await runaApi.updateWeChatPairing(action)
      setPairing(updated)
      pushToast(
        action === 'DISCONNECT'
          ? '已解绑 OpenClaw 个人微信桥接会话'
          : action === 'GENERATE_QR'
            ? '已生成新的 OpenClaw 扫码配对会话'
            : 'OpenClaw 个人微信网关配对已确认并激活心跳',
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    }
  }

  const handleSaveModelConfig = async (payload: {
    engineType: 'builtin' | 'openai'
    llm_base_url: string
    llm_model: string
    llm_api_key?: string
    llm_thinking_enabled?: boolean
    llm_reasoning_effort?: 'low' | 'high' | 'max'
  }) => {
    try {
      const updated = await runaApi.updateConfig(payload)
      setConfig(updated)
      const h = await runaApi.getHealth().catch(() => null)
      if (h) setHealth(h)
      pushToast(
        payload.engineType === 'builtin'
          ? '已切换为内置确定性智能引擎（零外部密钥开箱即用）'
          : `已应用模型配置：${updated.llm_model_display_name || updated.llm_model}`,
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
      throw err
    }
  }

  const handleProbeHealth = async (): Promise<boolean> => {
    try {
      const h = await runaApi.getHealth()
      setHealth(h)
      return true
    } catch {
      return false
    }
  }

  const activeTaskForQuotes =
    selectedTaskDetail ??
    tasks.find((t) => t.id === selectedTaskId) ??
    tasks[0] ??
    null

  return (
    <div
      className={`runa-app-shell ${wechatCollapsed ? 'is-wechat-collapsed' : ''}`}
      data-mobile-surface={mobileSurface}
    >
      <WeChatCompanionPane
        collapsed={wechatCollapsed}
        onToggleCollapse={() => setWechatCollapsed((c) => !c)}
        gatewayMode={gatewayMode}
        pairing={pairing}
        onOpenGatewayModal={() => setGatewayModalOpen(true)}
        messages={messages}
        tasks={tasks}
        selectedTaskDetail={selectedTaskDetail}
        quotes={quotesBundle.quotes}
        sending={sendingWeChat}
        streamingReplyText={streamingReplyText}
        onSendMessage={async (txt) => {
          await handleSendWeChatMessage(txt, null)
        }}
        onTriggerScenario={handleTriggerScenario}
      />

      <div className="os-control-plane">
        <TopPostureBar
          health={health}
          config={config}
          wsConnected={wsConnected}
          activeTab={activeTab}
          onSelectTab={setActiveTab}
          pendingApprovalsCount={pendingApprovalsCount}
          expiredNodesCount={expiredNodesCount}
          tasksCount={tasks.length}
          quotesCount={quotesBundle.quotes.length}
          skillsAndMonitorsCount={skills.length + monitors.length}
          activeAccountName={activeAccount?.display_name}
          onOpenAccountModal={() => setAccountModalOpen(true)}
          onOpenModelConfig={() => setModelDrawerOpen(true)}
          onOpenWeChatGateway={() => setGatewayModalOpen(true)}
        />

        <main id="os-main-viewport" className="os-workspace-viewport">
          {activeTab === 'tasks' && (
            <TasksView
              tasks={tasks}
              selectedTaskId={selectedTaskId}
              taskDetail={selectedTaskDetail}
              liveEvents={liveEvents}
              auditLogs={auditLogs}
              flashKey={flashKey}
              busyActionId={busyActionId}
              lastReconcileResult={lastReconcileResult}
              onSelectTask={handleSelectTask}
              onCrystallizeSkill={handleCrystallizeSkill}
              onReconcileTask={handleReconcileTask}
              onCancelTask={handleCancelTask}
              onCreateDrillTask={handleCreateDrillTask}
            />
          )}

          {activeTab === 'quotes' && (
            <QuotesView
              quotesBundle={quotesBundle}
              activeTask={activeTaskForQuotes}
              nowMs={nowMs}
              refreshing={refreshingQuotes}
              onRefreshQuotes={handleRefreshQuotes}
              onSwitchToSentinel={() => setActiveTab('sentinel')}
            />
          )}

          {activeTab === 'sentinel' && (
            <SentinelView
              approvals={approvals}
              auditLogs={auditLogs}
              nowMs={nowMs}
              flashKey={flashKey}
              busyActionId={busyActionId}
              payloadInput={injectionPayload}
              sourceUrl={injectionSourceUrl}
              scanResult={injectionScanResult}
              onChangePayload={(payload, url) => {
                setInjectionPayload(payload)
                if (url) setInjectionSourceUrl(url)
              }}
              onDecideApproval={handleDecideApproval}
              onRunInjectionScan={handleRunInjectionScan}
            />
          )}

          {activeTab === 'nodes' && (
            <NodesView
              nodes={nodes}
              pairing={pairing}
              platformSessionOverrides={platformSessionOverrides}
              nowMs={nowMs}
              busyActionId={busyActionId}
              onTogglePlatformSession={handleTogglePlatformSession}
            />
          )}

          {activeTab === 'skills' && (
            <SkillsView
              skills={skills}
              monitors={monitors}
              flashKey={flashKey}
              busyActionId={busyActionId}
              onReplaySkill={handleReplaySkill}
              onTriggerMonitor={handleTriggerMonitor}
              onToggleMonitorStatus={handleToggleMonitorStatus}
              onCreateDefaultMonitor={handleCreateDefaultMonitor}
            />
          )}
        </main>
      </div>

      {/* 移动端 (<960px) 底部双切面切换栏 */}
      <div className="mobile-surface-switcher" role="navigation" aria-label="双模态切面切换">
        <button
          id="mobile-surface-wechat"
          type="button"
          className={`mobile-surface-btn ${
            mobileSurface === 'wechat' ? 'is-active' : ''
          }`}
          onClick={() => setMobileSurface('wechat')}
        >
          <MessageSquare size={15} />
          <span>微信协同终端</span>
          {pendingApprovalsCount > 0 && (
            <span className="os-tab-counter is-amber mono-tabular">
              {pendingApprovalsCount}
            </span>
          )}
        </button>

        <button
          id="mobile-surface-os"
          type="button"
          className={`mobile-surface-btn ${
            mobileSurface === 'os' ? 'is-active' : ''
          }`}
          onClick={() => setMobileSurface('os')}
        >
          <LayoutDashboard size={15} />
          <span>Runa 控制平面</span>
        </button>
      </div>

      <WeChatGatewayModal
        open={gatewayModalOpen}
        gatewayMode={gatewayMode}
        pairing={pairing}
        onChangeGatewayMode={setGatewayMode}
        onPairingAction={handlePairingAction}
        onRefreshPairing={async () => {
          try {
            const latest = await runaApi.getWeChatPairing()
            setPairing(latest)
          } catch {
            // Keep existing pairing snapshot on transient network hiccup
          }
        }}
        onClose={() => setGatewayModalOpen(false)}
      />

      <ModelConfigDrawer
        open={modelDrawerOpen}
        config={config}
        onSaveConfig={handleSaveModelConfig}
        onProbeHealth={handleProbeHealth}
        onClose={() => setModelDrawerOpen(false)}
      />

      <AccountSwitcherModal
        open={accountModalOpen}
        activeAccount={activeAccount}
        onAccountChanged={handleAccountChanged}
        onOpenGatewayModal={() => {
          setAccountModalOpen(false)
          setGatewayModalOpen(true)
        }}
        onClose={() => setAccountModalOpen(false)}
      />

      {toasts.length > 0 && (
        <div className="toast-container" role="status" aria-live="polite">
          {toasts.map((t) => (
            <div
              key={t.id}
              className={`toast-item ${
                t.tone === 'warn'
                  ? 'toast-item--warn'
                  : t.tone === 'error'
                    ? 'toast-item--error'
                    : ''
              }`}
            >
              <span>{t.text}</span>
              <button
                type="button"
                onClick={() =>
                  setToasts((prev) => prev.filter((item) => item.id !== t.id))
                }
                aria-label="关闭通知"
              >
                <X size={13} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default App
