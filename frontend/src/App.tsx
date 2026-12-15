import {
  Activity,
  ChevronDown,
  FolderOpen,
  Lightbulb,
  MessageCircle,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  ShieldCheck,
  Target,
  X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, runaApi, setAuthToken } from './api/client'
import { ArtifactViewerModal } from './components/muse/ArtifactViewerModal'
import { MuseActivityPopover } from './components/muse/MuseActivityPopover'
import { MuseAvatar } from './components/muse/MuseAvatar'
import { MuseChatView } from './components/muse/MuseChatView'
import { MuseLeftRail } from './components/muse/MuseLeftRail'
import { MuseRightRail } from './components/muse/MuseRightRail'
import { MuseRoomsView } from './components/muse/MuseRoomsView'
import { AccountSwitcherModal } from './components/overlays/AccountSwitcherModal'
import { ModelConfigDrawer } from './components/overlays/ModelConfigDrawer'
import { WeChatGatewayModal } from './components/overlays/WeChatGatewayModal'
import type { WeChatQuickScenario } from './components/wechat/WeChatCompanionPane'
import { useWebSocketEvents } from './hooks/useWebSocketEvents'
import type {
  AccountProfile,
  Approval,
  AuditLogRecord,
  ChatMessage,
  DeviceNode,
  GatewayMode,
  InjectionScanResult,
  MemorySnapshot,
  MuseArtifact,
  MuseBriefingResult,
  MuseIdeaItem,
  MuseRoom,
  MuseSoulConfig,
  PlatformKey,
  QuotesBundle,
  ReconcileResponse,
  ScheduledMonitor,
  SideChatThread,
  SkillRecord,
  SystemConfig,
  SystemHealth,
  TaskDetail,
  TaskSummary,
  ToastMessage,
  WeChatChannelSlot,
  WeChatPairingStatus,
  WsEventEnvelope,
} from './types/runa'
import {
  deduplicateQuotes,
  FEED_AUDIT_LOGS_LIMIT,
  FEED_LIVE_EVENTS_LIMIT,
} from './utils/display'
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

const SOUL_STORAGE_KEY = 'runa_muse_soul_v1'
const SIDE_CHATS_STORAGE_KEY = 'runa_muse_side_chats_v1'

const DEFAULT_SOUL: MuseSoulConfig = {
  agentName: 'Runa',
  persona: 'marlo',
  tone: 'warm',
  proactivity: 'balanced',
  bio: '你的个人通用 AI 搭档：帮你真实跨平台比价、联网深度调研、编写沙箱脚本、生成交互成果，并在关键操作前向你确认。',
}

function loadSavedSoul(): MuseSoulConfig {
  try {
    const raw = typeof window !== 'undefined' ? window.localStorage.getItem(SOUL_STORAGE_KEY) : null
    if (!raw) return DEFAULT_SOUL
    const parsed = JSON.parse(raw) as Partial<MuseSoulConfig>
    return { ...DEFAULT_SOUL, ...parsed }
  } catch {
    return DEFAULT_SOUL
  }
}

function loadSavedSideChats(): SideChatThread[] {
  try {
    const raw = typeof window !== 'undefined' ? window.localStorage.getItem(SIDE_CHATS_STORAGE_KEY) : null
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as SideChatThread[]) : []
  } catch {
    return []
  }
}

function readInitialDeepLink(): { taskId: string | null; room: MuseRoom } {
  if (typeof window === 'undefined') return { taskId: null, room: 'chat' }
  const params = new URLSearchParams(window.location.search)
  const rawTab = (params.get('tab') || '').toLowerCase()
  const taskId = params.get('task')?.trim() || null
  if (rawTab === 'tasks' || rawTab === 'goals') return { taskId, room: 'goals' }
  if (rawTab === 'quotes' || rawTab === 'skills' || rawTab === 'library') {
    return { taskId, room: 'library' }
  }
  if (rawTab === 'sentinel' || rawTab === 'nodes') return { taskId, room: 'sentinel' }
  if (rawTab === 'ideas') return { taskId, room: 'ideas' }
  if (rawTab === 'feed') return { taskId, room: 'feed' }
  return { taskId, room: taskId ? 'goals' : 'chat' }
}

const SIDE_CHAT_EMOJIS = ['✈️', '🏝️', '🚄', '🏨', '🧭', '📌', '💡']

export function App() {
  const initialDeepLink = useMemo(() => readInitialDeepLink(), [])

  // Muse 3-column layout & rooms state
  const [activeRoom, setActiveRoom] = useState<MuseRoom>(initialDeepLink.room)
  const [leftCollapsed, setLeftCollapsed] = useState(false)
  const [rightCollapsed, setRightCollapsed] = useState(false)
  const [activityOpen, setActivityOpen] = useState(false)
  const [soul, setSoul] = useState<MuseSoulConfig>(() => loadSavedSoul())
  const [sideChats, setSideChats] = useState<SideChatThread[]>(() => loadSavedSideChats())
  const [activeSideChatId, setActiveSideChatId] = useState<string | null>(null)

  // Modals & gateway state
  const [gatewayMode, setGatewayMode] = useState<GatewayMode>('openclaw')
  const [gatewayModalOpen, setGatewayModalOpen] = useState(false)
  const [modelDrawerOpen, setModelDrawerOpen] = useState(false)
  const [accountModalOpen, setAccountModalOpen] = useState(false)

  // Core runtime domain slices
  const [activeAccount, setActiveAccount] = useState<AccountProfile | null>(null)
  const [boundSlots, setBoundSlots] = useState<WeChatChannelSlot[]>([])
  const [memory, setMemory] = useState<MemorySnapshot | null>(null)
  const [memoryBusy, setMemoryBusy] = useState(false)
  const [artifacts, setArtifacts] = useState<MuseArtifact[]>([])
  const [viewingArtifact, setViewingArtifact] = useState<MuseArtifact | null>(null)
  const [artifactLoading, setArtifactLoading] = useState(false)
  const [museIdeas, setMuseIdeas] = useState<MuseIdeaItem[]>([])
  const [latestBriefing, setLatestBriefing] = useState<MuseBriefingResult | null>(null)
  const [briefingBusy, setBriefingBusy] = useState(false)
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
  const [sendingWeChat, setSendingWeChat] = useState(false)
  const [streamingReplyText, setStreamingReplyText] = useState<string | null>(null)
  const [refreshingQuotes, setRefreshingQuotes] = useState(false)
  const [busyActionId, setBusyActionId] = useState<string | null>(null)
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

  const activeSideChat = useMemo(
    () => sideChats.find((s) => s.id === activeSideChatId) ?? null,
    [sideChats, activeSideChatId],
  )

  const pushToast = useCallback(
    (text: string, tone: ToastMessage['tone'] = 'success') => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      setToasts((prev) => [...prev.slice(-3), { id, tone, text }])
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id))
      }, 4200)
    },
    [],
  )

  const handleUpdateSoul = useCallback(
    (next: MuseSoulConfig) => {
      setSoul(next)
      try {
        window.localStorage.setItem(SOUL_STORAGE_KEY, JSON.stringify(next))
      } catch {
        // ignore storage errors
      }
      void runaApi
        .updateAccountSoul(next)
        .then((saved) => {
          setSoul(saved)
          pushToast(`已将 ${saved.agentName} 的 SOUL.md 设定持久同步至云端`)
        })
        .catch(() => {
          pushToast(`已更新 ${next.agentName} 的本地 SOUL.md 设定`)
        })
    },
    [pushToast],
  )

  const handleCreateSideChat = useCallback(() => {
    const title = window.prompt('输入新分支对话的主题名称（例如：元旦舟山行 / 报销整理）：', '专项出行规划')
    if (!title || !title.trim()) return
    const nextItem: SideChatThread = {
      id: `side_${Date.now().toString(36)}`,
      title: title.trim().slice(0, 28),
      conversation_id: activeAccount?.default_conversation_id || 'conv_wechat_primary',
      emoji: SIDE_CHAT_EMOJIS[sideChats.length % SIDE_CHAT_EMOJIS.length],
      createdAt: new Date().toISOString(),
    }
    const nextList = [nextItem, ...sideChats].slice(0, 12)
    setSideChats(nextList)
    setActiveSideChatId(nextItem.id)
    setActiveRoom('chat')
    try {
      window.localStorage.setItem(SIDE_CHATS_STORAGE_KEY, JSON.stringify(nextList))
    } catch {
      // ignore
    }
  }, [activeAccount, sideChats])

  const handleDeleteSideChat = useCallback(
    (chatId: string) => {
      const nextList = sideChats.filter((s) => s.id !== chatId)
      setSideChats(nextList)
      if (activeSideChatId === chatId) setActiveSideChatId(null)
      try {
        window.localStorage.setItem(SIDE_CHATS_STORAGE_KEY, JSON.stringify(nextList))
      } catch {
        // ignore
      }
    },
    [activeSideChatId, sideChats],
  )

  const fetchTaskAndQuotes = useCallback(async (taskId: string | null) => {
    if (taskId) {
      const [detailRes, taskQuotesRes] = await Promise.allSettled([
        runaApi.getTaskDetail(taskId),
        runaApi.getQuotes(taskId),
      ])
      if (detailRes.status === 'fulfilled') {
        setSelectedTaskDetail(detailRes.value)
      }
      if (taskQuotesRes.status === 'fulfilled' && taskQuotesRes.value.quotes.length > 0) {
        setQuotesBundle(taskQuotesRes.value)
        return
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
        if (meRes.account?.soul) {
          setSoul({ ...DEFAULT_SOUL, ...meRes.account.soul })
        }
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setAuthToken(null)
          try {
            const fallbackMe = await runaApi.getMyAccount()
            setActiveAccount(fallbackMe.account)
            if (fallbackMe.account?.soul) {
              setSoul({ ...DEFAULT_SOUL, ...fallbackMe.account.soul })
            }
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
        runaApi.getWeChatMemory(),
        runaApi.listWeChatSlots(true).catch(() => runaApi.listWeChatSlots(false)),
        runaApi.listArtifacts(),
        runaApi.listMuseIdeas(),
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
      if (results[10].status === 'fulfilled') setMemory(results[10].value)
      if (results[11].status === 'fulfilled') setBoundSlots(results[11].value)
      if (results[12].status === 'fulfilled') setArtifacts(results[12].value)
      if (results[13].status === 'fulfilled') setMuseIdeas(results[13].value)

      await fetchTaskAndQuotes(activeId ?? null)
    },
    [fetchTaskAndQuotes],
  )

  const handleOpenArtifact = useCallback(
    async (artifactId: string) => {
      setArtifactLoading(true)
      const stub = artifacts.find((a) => a.id === artifactId) || null
      if (stub) setViewingArtifact(stub)
      try {
        const full = await runaApi.getArtifact(artifactId)
        setViewingArtifact(full)
      } catch (err) {
        pushToast(err instanceof Error ? err.message : '加载成果失败', 'error')
      } finally {
        setArtifactLoading(false)
      }
    },
    [artifacts, pushToast],
  )

  const handleDeleteArtifact = useCallback(
    async (artifactId: string) => {
      try {
        await runaApi.deleteArtifact(artifactId)
        setArtifacts((prev) => prev.filter((a) => a.id !== artifactId))
        setViewingArtifact((cur) => (cur?.id === artifactId ? null : cur))
        pushToast('已从成果库移除该成果')
      } catch (err) {
        pushToast(err instanceof Error ? err.message : '删除成果失败', 'error')
      }
    },
    [pushToast],
  )

  const handleGenerateBriefing = useCallback(async () => {
    setBriefingBusy(true)
    try {
      const res = await runaApi.generateFeedBriefing()
      setLatestBriefing(res)
      const list = await runaApi.listArtifacts().catch(() => null)
      if (list) setArtifacts(list)
      pushToast('已为你生成今日个人简报并归档至成果库')
    } catch (err) {
      pushToast(err instanceof Error ? err.message : '生成简报失败', 'error')
    } finally {
      setBriefingBusy(false)
    }
  }, [pushToast])

  const handleAccountChanged = useCallback(
    async (nextAccount: AccountProfile) => {
      setActiveAccount(nextAccount)
      setSelectedTaskId(null)
      setSelectedTaskDetail(null)
      setMessages([])
      setTasks([])
      setMemory(null)
      setActiveSideChatId(null)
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
      if (wsRefreshTimerRef.current !== null) {
        window.clearTimeout(wsRefreshTimerRef.current)
      }
      wsRefreshTimerRef.current = window.setTimeout(() => {
        void refreshCoreData(
          evt.event_type === 'TASK_CREATED' && evt.task_id ? evt.task_id : undefined,
        )
      }, 150)
    },
    [refreshCoreData],
  )

  useWebSocketEvents(handleWsEvent)

  const pendingApprovals = useMemo(
    () => approvals.filter((a) => a.status === 'PENDING'),
    [approvals],
  )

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
    }, 2500)
    return () => window.clearInterval(id)
  }, [hasRunningTask, refreshCoreData])

  const formatError = (err: unknown): string => {
    if (err instanceof ApiError) return purifyDisplayText(err.message)
    if (err instanceof Error) return purifyDisplayText(err.message)
    return '操作请求异常'
  }

  // Memory CRUD handlers for Right Rail MEMORY.md
  const handleSaveMemory = async (content: string) => {
    setMemoryBusy(true)
    try {
      await runaApi.saveWeChatMemory({ content })
      const snap = await runaApi.getWeChatMemory()
      setMemory(snap)
      pushToast('已写入 MEMORY.md 长期记忆')
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setMemoryBusy(false)
    }
  }

  const handleResetShortMemory = async () => {
    setMemoryBusy(true)
    try {
      await runaApi.clearWeChatMemory({ includePreferences: false })
      const snap = await runaApi.getWeChatMemory()
      setMemory(snap)
      pushToast('已开启新对话上下文（保留长期偏好）')
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setMemoryBusy(false)
    }
  }

  const handleClearAllMemory = async () => {
    setMemoryBusy(true)
    try {
      await runaApi.clearWeChatMemory({ includePreferences: true })
      const snap = await runaApi.getWeChatMemory()
      setMemory(snap)
      pushToast('已清空短期上下文与长期偏好记忆', 'warn')
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setMemoryBusy(false)
    }
  }

  // Chat send & SSE streaming
  const handleSendWeChatMessage = async (
    content: string,
    faultInjection: string | null = null,
  ): Promise<string | null> => {
    setActiveRoom('chat')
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
    setActiveRoom('chat')
    if (scenario === 'travel') {
      const taskId = await handleSendWeChatMessage(
        '帮我规划一个周五晚上从杭州出发、周日晚上返回的成都双人旅行，预算4000元。比较不同平台的机票、高铁、酒店价格，结合交通便利程度和游玩体验直接给出最优方案。',
        null,
      )
      pushToast(taskId ? `已完成杭州→成都比价方案 (${taskId})` : '已生成成都双人游方案')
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
        if (scanRes.status === 'fulfilled') setInjectionScanResult(scanRes.value)
        await refreshCoreData()
        pushToast('Sentinel 已剥离网页隐藏越权指令并输出纯净结论', 'warn')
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
          await runaApi.createMonitor({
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
        }
        await refreshCoreData()
        pushToast('已开启杭州→成都 < ¥650 后台自动低价盯盘')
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
      pushToast(taskId ? `已完成跨年自驾舟山方案 (${taskId})` : '已生成跨年自驾与分段住宿方案')
    }
  }

  // Sentinel approval decision
  const handleDecideApproval = async (
    approval: Approval,
    decision: 'APPROVE' | 'REJECT',
  ) => {
    setBusyActionId(approval.id)
    try {
      await runaApi.decideApproval(approval, decision, 'WEB_CONSOLE', false)
      await refreshCoreData(approval.task_id)
      pushToast(
        decision === 'APPROVE'
          ? '已批准并推进幂等执行与独立结果核验'
          : '已拒绝该操作，零外部写副作用',
        decision === 'APPROVE' ? 'success' : 'warn',
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
      await refreshCoreData(approval.task_id)
    } finally {
      setBusyActionId(null)
    }
  }

  const handleCreateDrillTask = async () => {
    setBusyActionId('drill-task')
    try {
      const created = await runaApi.createTask({
        raw_input:
          '预订周五晚杭州到成都双人高铁与春熙路四星酒店，总预算4000元内，选最优方案提交锁单',
        source_channel: 'WEB_CONSOLE',
        budget_limit_cny: 4000,
        fault_injection: 'timeout_on_submit',
      })
      await refreshCoreData(created.id)
      pushToast('已创建比价与超时对账演练目标', 'warn')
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
      await refreshCoreData(taskId)
      pushToast(`幂等对账完成：${res.previous_status} → ${res.reconciled_status}`)
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleCancelTask = async (taskId: string) => {
    setBusyActionId(`cancel-${taskId}`)
    try {
      await runaApi.cancelTask(taskId, '用户在工作台取消目标')
      await refreshCoreData(taskId)
      pushToast('目标已安全取消', 'warn')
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
        name: `${task.title}（可复用技能）`,
        version: `1.${skills.length}.0`,
        description:
          '从核验通过的真实任务轨迹提炼：自动完成跨平台同规格比价、退改对齐与安全审批。',
      })
      await refreshCoreData(task.id)
      pushToast(`已沉淀技能：${created.name}`)
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleRefreshQuotes = async () => {
    setRefreshingQuotes(true)
    try {
      await fetchTaskAndQuotes(selectedTaskId)
      pushToast('已同步最新全网同规格报价')
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setRefreshingQuotes(false)
    }
  }

  const handleRunInjectionScan = async () => {
    setBusyActionId('injection-scan')
    try {
      const res = await runaApi.scanInjection({
        source_url: injectionSourceUrl,
        task_id: selectedTaskId,
        content: injectionPayload,
      })
      setInjectionScanResult(res)
      const logs = await runaApi.listAuditLogs().catch(() => null)
      if (logs) setAuditLogs(logs)
      pushToast(
        res.is_malicious
          ? `Sentinel 已拦截恶意注入（风险分 ${Number(res.risk_score).toFixed(2)}）`
          : '安全扫描通过：未发现恶意指令',
        res.is_malicious ? 'warn' : 'success',
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleTogglePlatformSession = async (
    platform: PlatformKey,
    action: 'EXPIRE_SESSION' | 'AUTHORIZE',
  ) => {
    const busyKey = action === 'EXPIRE_SESSION' ? `expire-${platform}` : `reauth-${platform}`
    setBusyActionId(busyKey)
    try {
      const targetNode =
        nodes.find((n) =>
          (n.platform_scopes || []).map((s) => s.toLowerCase()).includes(platform),
        ) ?? nodes[0]
      if (targetNode) {
        await runaApi.toggleNodeSession(
          targetNode.id,
          action,
          [platform],
          action === 'EXPIRE_SESSION'
            ? `断开 ${platform} 隔离浏览器会话`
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
          ? `已断开 ${platformDisplayName(platform)} 隔离会话`
          : `已恢复 ${platformDisplayName(platform)} 会话授权`,
        action === 'EXPIRE_SESSION' ? 'warn' : 'success',
      )
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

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
      if (newTaskId) setActiveRoom('goals')
      pushToast(`已启动技能重放：${skill.name}`)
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
      await refreshCoreData()
      pushToast(
        `巡检完成：最新价 ${formatCny(res.observed_lowest_price_cny)}${
          res.alert_triggered ? '（已达标推送微信）' : ''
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
    const nextStatus = monitor.status.toUpperCase() === 'PAUSED' ? 'ACTIVE' : 'PAUSED'
    try {
      const updated = await runaApi.toggleMonitorStatus(monitor.id, nextStatus)
      if (updated) {
        await refreshCoreData()
      } else {
        setMonitors((prev) =>
          prev.map((m) => (m.id === monitor.id ? { ...m, status: nextStatus } : m)),
        )
      }
      pushToast(nextStatus === 'ACTIVE' ? `已恢复巡检 ${monitor.name}` : `已暂停巡检 ${monitor.name}`)
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleCreateDefaultMonitor = async () => {
    setBusyActionId('create-monitor')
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
      await refreshCoreData()
      pushToast(`已创建低价盯盘：${created.name}`)
    } catch (err) {
      pushToast(formatError(err), 'error')
    } finally {
      setBusyActionId(null)
    }
  }

  const handlePairingAction = async (
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
  ) => {
    try {
      const updated = await runaApi.updateWeChatPairing(action)
      setPairing(updated)
      pushToast(
        action === 'DISCONNECT'
          ? '已解绑个人微信通道'
          : action === 'GENERATE_QR'
            ? '已生成新的微信扫码会话'
            : '微信通道已连接同步',
        action === 'DISCONNECT' ? 'warn' : 'success',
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
      pushToast(`已应用模型配置：${updated.llm_model_display_name || updated.llm_model}`)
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

  const uniqueQuotes = useMemo(
    () => deduplicateQuotes(quotesBundle.quotes),
    [quotesBundle.quotes],
  )
  const visibleFeedCount =
    Math.min(liveEvents.length, FEED_LIVE_EVENTS_LIMIT) +
    Math.min(auditLogs.length, FEED_AUDIT_LOGS_LIMIT)

  const isWorking = sendingWeChat || tasks.some((t) => ACTIVE_TRANSITIONAL_STATES.has(t.status))
  const wechatConnected = pairing?.pairing_status === 'CONNECTED'
  const statusSubtitle = sendingWeChat
    ? '正在思考并核验方案...'
    : tasks.some((t) => ACTIVE_TRANSITIONAL_STATES.has(t.status))
      ? '正在后台推进目标...'
      : pendingApprovals.length > 0
        ? `有 ${pendingApprovals.length} 项待你确认`
        : '在线 · 随时可交代任务'

  return (
    <div
      className={`muse-shell ${leftCollapsed ? 'is-left-collapsed' : ''} ${
        rightCollapsed ? 'is-right-collapsed' : ''
      }`}
    >
      {/* Left Rail: 5 Muse Rooms + Side Chats + Account/Gateway Dock */}
      <MuseLeftRail
        activeRoom={activeRoom}
        activeSideChatId={activeSideChatId}
        sideChats={sideChats}
        boundSlots={boundSlots}
        activeAccount={activeAccount}
        goalsCount={tasks.length}
        libraryCount={artifacts.length + uniqueQuotes.length + skills.length + monitors.length}
        pendingApprovalsCount={pendingApprovals.length}
        feedCount={visibleFeedCount}
        wechatConnected={wechatConnected}
        onSelectRoom={setActiveRoom}
        onSelectSideChat={setActiveSideChatId}
        onCreateSideChat={handleCreateSideChat}
        onDeleteSideChat={handleDeleteSideChat}
        onCollapse={() => setLeftCollapsed(true)}
        onOpenWeChatGateway={() => setGatewayModalOpen(true)}
        onOpenModelConfig={() => setModelDrawerOpen(true)}
        onOpenAccountModal={() => setAccountModalOpen(true)}
      />

      {/* Center Stage: Floating Muse Avatar Header + Active Room */}
      <main className="muse-center-stage">
        <header className="muse-center-header">
          <div className="muse-center-header-left">
            {leftCollapsed && (
              <button
                type="button"
                className="muse-icon-btn"
                onClick={() => setLeftCollapsed(false)}
                title="展开左侧导航"
                aria-label="展开左侧导航"
              >
                <PanelLeftOpen size={17} />
              </button>
            )}
          </div>

          {/* Muse Signature Centered Avatar + Progressive Disclosure Status Pill */}
          <button
            type="button"
            className="muse-presence-trigger"
            onClick={() => setActivityOpen((o) => !o)}
            title="点击查看今日进度、步骤日志与已批准权限"
          >
            <MuseAvatar persona={soul.persona} size={32} working={isWorking} />
            <div className="muse-presence-meta">
              <span className="muse-presence-name">
                <span>{soul.agentName}</span>
                <ChevronDown size={13} style={{ color: 'var(--muse-ink-3)' }} />
              </span>
              <span className="muse-presence-status">
                <span className={`muse-status-dot ${isWorking ? 'is-working' : ''}`} />
                <span>{statusSubtitle}</span>
              </span>
            </div>
          </button>

          <div className="muse-center-header-right">
            <button
              type="button"
              className={`muse-wechat-sync-pill ${wechatConnected ? 'is-online' : ''}`}
              onClick={() => setGatewayModalOpen(true)}
              title="配置个人微信多槽位与企业微信双向同步"
            >
              <span
                className="muse-status-dot"
                style={{ background: wechatConnected ? '#16A34A' : '#D97706' }}
              />
              <span>{wechatConnected ? '微信已同步' : '连接微信'}</span>
            </button>
            <button
              type="button"
              className="muse-icon-btn"
              onClick={() => setActivityOpen((o) => !o)}
              title="查看实时活动日志"
              aria-label="查看实时活动日志"
            >
              <Activity size={16} />
            </button>
            <button
              type="button"
              className="muse-icon-btn"
              onClick={() => setRightCollapsed((c) => !c)}
              title={rightCollapsed ? '展开右侧 SOUL & MEMORY 面板' : '收起右侧面板'}
              aria-label="切换右侧面板"
            >
              {rightCollapsed ? <PanelRightOpen size={16} /> : <PanelRightClose size={16} />}
            </button>
          </div>
        </header>

        {/* Progressive-Disclosure Activity Popover */}
        <MuseActivityPopover
          open={activityOpen}
          soul={soul}
          isWorking={isWorking}
          tasks={tasks}
          selectedTaskDetail={selectedTaskDetail}
          onSelectTaskInGoals={(tid) => {
            handleSelectTask(tid)
            setActiveRoom('goals')
          }}
          onOpenSentinel={() => setActiveRoom('sentinel')}
          onClose={() => setActivityOpen(false)}
        />

        {activeRoom === 'chat' ? (
          <MuseChatView
            soul={soul}
            sideChatTitle={activeSideChat ? `${activeSideChat.emoji} ${activeSideChat.title}` : null}
            messages={messages}
            tasks={tasks}
            selectedTaskDetail={selectedTaskDetail}
            quotes={uniqueQuotes}
            pendingApprovals={pendingApprovals}
            sending={sendingWeChat}
            streamingReplyText={streamingReplyText}
            busyActionId={busyActionId}
            onSendMessage={async (txt) => {
              await handleSendWeChatMessage(txt, null)
            }}
            onTriggerScenario={handleTriggerScenario}
            onDecideApproval={handleDecideApproval}
            onInspectTaskInGoals={(tid) => {
              handleSelectTask(tid)
              setActiveRoom('goals')
            }}
            onOpenLibrary={() => setActiveRoom('library')}
            onOpenArtifact={handleOpenArtifact}
          />
        ) : (
          <MuseRoomsView
            room={activeRoom}
            tasks={tasks}
            selectedTaskId={selectedTaskId}
            taskDetail={selectedTaskDetail}
            quotesBundle={quotesBundle}
            artifacts={artifacts}
            museIdeas={museIdeas}
            latestBriefing={latestBriefing}
            briefingBusy={briefingBusy}
            approvals={approvals}
            nodes={nodes}
            platformOverrides={platformSessionOverrides}
            skills={skills}
            monitors={monitors}
            auditLogs={auditLogs}
            liveEvents={liveEvents}
            memory={memory}
            busyActionId={busyActionId}
            refreshingQuotes={refreshingQuotes}
            lastReconcileResult={lastReconcileResult}
            injectionPayload={injectionPayload}
            injectionSourceUrl={injectionSourceUrl}
            injectionScanResult={injectionScanResult}
            onSelectTask={handleSelectTask}
            onCrystallizeSkill={handleCrystallizeSkill}
            onReconcileTask={handleReconcileTask}
            onCancelTask={handleCancelTask}
            onCreateDrillTask={handleCreateDrillTask}
            onRefreshQuotes={handleRefreshQuotes}
            onOpenArtifact={handleOpenArtifact}
            onDeleteArtifact={handleDeleteArtifact}
            onGenerateBriefing={handleGenerateBriefing}
            onReplaySkill={handleReplaySkill}
            onTriggerMonitor={handleTriggerMonitor}
            onToggleMonitorStatus={handleToggleMonitorStatus}
            onCreateDefaultMonitor={handleCreateDefaultMonitor}
            onDecideApproval={handleDecideApproval}
            onChangeInjectionPayload={(payload, url) => {
              setInjectionPayload(payload)
              if (url !== undefined) setInjectionSourceUrl(url)
            }}
            onRunInjectionScan={handleRunInjectionScan}
            onTogglePlatformSession={handleTogglePlatformSession}
            onSendIdeaToChat={async (txt) => {
              await handleSendWeChatMessage(txt, null)
            }}
            onTriggerScenario={handleTriggerScenario}
          />
        )}
      </main>

      {/* Right Rail: Muse Persona + SOUL.md + Live MEMORY.md + Connectors */}
      <MuseRightRail
        soul={soul}
        onUpdateSoul={handleUpdateSoul}
        memory={memory}
        memoryBusy={memoryBusy}
        onSaveMemory={handleSaveMemory}
        onResetShortMemory={handleResetShortMemory}
        onClearAllMemory={handleClearAllMemory}
        config={config}
        pairing={pairing}
        nodes={nodes}
        platformOverrides={platformSessionOverrides}
        pendingApprovalsCount={pendingApprovals.length}
        isWorking={isWorking}
        onOpenActivity={() => setActivityOpen(true)}
        onOpenSentinel={() => setActiveRoom('sentinel')}
        onOpenWeChatGateway={() => setGatewayModalOpen(true)}
      />

      {/* Mobile Bottom 5-Tab Bar */}
      <nav className="muse-mobile-bar" aria-label="移动端导航">
        {(
          [
            ['chat', '主对话', MessageCircle],
            ['goals', '目标', Target],
            ['library', '成果', FolderOpen],
            ['ideas', '灵感', Lightbulb],
            ['sentinel', '安全', ShieldCheck],
          ] as const
        ).map(([roomKey, label, Icon]) => (
          <button
            key={roomKey}
            type="button"
            className={`muse-mobile-nav-btn ${activeRoom === roomKey ? 'is-active' : ''}`}
            onClick={() => setActiveRoom(roomKey)}
          >
            <Icon size={18} />
            <span>{label}</span>
          </button>
        ))}
      </nav>

      {/* Preserved Modals & Drawers */}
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
            // ignore transient hiccup
          }
        }}
        onClose={() => {
          setGatewayModalOpen(false)
          void refreshCoreData()
        }}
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

      <ArtifactViewerModal
        artifact={viewingArtifact}
        loading={artifactLoading}
        onDelete={handleDeleteArtifact}
        onClose={() => setViewingArtifact(null)}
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
                onClick={() => setToasts((prev) => prev.filter((item) => item.id !== t.id))}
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
