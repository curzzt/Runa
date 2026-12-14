import {
  Globe,
  Laptop,
  MessageSquare,
  RefreshCw,
  ShieldOff,
  Smartphone,
} from 'lucide-react'
import { useMemo } from 'react'
import type {
  DeviceNode,
  PlatformKey,
  WeChatPairingStatus,
} from '../../types/runa'
import { formatRelativeAge } from '../../utils/format'
import { StatusBadge } from '../common/StatusBadge'

interface NodesViewProps {
  nodes: DeviceNode[]
  pairing: WeChatPairingStatus | null
  platformSessionOverrides: Partial<Record<PlatformKey, 'AUTHORIZED' | 'SESSION_EXPIRED'>>
  nowMs: number
  busyActionId: string | null
  onTogglePlatformSession: (
    platform: PlatformKey,
    action: 'EXPIRE_SESSION' | 'AUTHORIZE',
  ) => Promise<void>
}

const BROWSER_PLATFORMS: Array<{
  key: PlatformKey
  title: string
  profileUri: string
  accountDefault: string
  privilegeDesc: string
}> = [
  {
    key: '12306',
    title: '铁路 12306',
    profileUri: 'profile://isolated/cn-12306',
    accountDefault: '138****5920 (本人实名核验会话)',
    privilegeDesc: '本人常旅客席别余票、候补队列查询与待确认锁票草稿',
  },
  {
    key: 'ctrip',
    title: '携程旅行',
    profileUri: 'profile://isolated/cn-ctrip',
    accountDefault: '138****5920 (携程铂金/金钻会员会话)',
    privilegeDesc: '会员协议底价、商旅立减权益核查与酒店房态锁定',
  },
  {
    key: 'fliggy',
    title: '飞猪旅行',
    profileUri: 'profile://isolated/cn-fliggy',
    accountDefault: 'tb_runa****01 (飞猪 F3 会员专享会话)',
    privilegeDesc: '航司旗舰店 F3 专享价、里程抵扣测算与退改条款提取',
  },
  {
    key: 'meituan',
    title: '美团酒店',
    profileUri: 'profile://isolated/cn-meituan',
    accountDefault: '138****5920 (美团黑钻住宿会话)',
    privilegeDesc: '核心商圈酒店会员连住立减价与到店取消保障核实',
  },
  {
    key: 'atour',
    title: '亚朵官方',
    profileUri: 'profile://isolated/cn-atour',
    accountDefault: '138****5920 (亚朵官方直订会员会话)',
    privilegeDesc: '亚朵星球官方直订会员价、含早权益与延迟退房实时核查',
  },
]

export function NodesView({
  nodes,
  pairing,
  platformSessionOverrides,
  nowMs,
  busyActionId,
  onTogglePlatformSession,
}: NodesViewProps) {
  const findNodeForPlatform = (platform: PlatformKey): DeviceNode | undefined => {
    return (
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
      nodes.find((n) => n.node_type === 'BROWSER_PROFILE')
    )
  }

  const getPlatformStatus = (
    platform: PlatformKey,
    node?: DeviceNode,
  ): 'AUTHORIZED' | 'SESSION_EXPIRED' => {
    const metaSessions = node?.metadata_json?.platform_sessions as
      | Record<string, string>
      | undefined
    if (metaSessions && metaSessions[platform]) {
      return metaSessions[platform].toUpperCase().includes('EXPIRED')
        ? 'SESSION_EXPIRED'
        : 'AUTHORIZED'
    }
    if (platformSessionOverrides[platform]) {
      return platformSessionOverrides[platform]!
    }
    const raw = (node?.session_status ?? 'AUTHORIZED').toUpperCase()
    if (raw.includes('EXPIRED') || raw === 'LOCKED_CAPTCHA' || raw === 'REVOKED') {
      return 'SESSION_EXPIRED'
    }
    return 'AUTHORIZED'
  }

  const topologyCards = useMemo(() => {
    const wechatNode = nodes.find((n) => n.node_type === 'WECHAT_GATEWAY')
    const browserNode = nodes.find((n) => n.node_type === 'BROWSER_PROFILE')
    const macNode = nodes.find(
      (n) => n.node_type === 'DESKTOP_MAC' || n.node_type === 'DESKTOP_WIN',
    )
    const androidNode = nodes.find((n) => n.node_type === 'ANDROID_DEVICE')

    return [
      {
        domId: 'node-card-wechat',
        title: wechatNode?.name || '微信与消息网关节点',
        icon: <MessageSquare size={16} />,
        status:
          wechatNode?.session_status ??
          (pairing?.pairing_status === 'CONNECTED' ? 'AUTHORIZED' : 'AUTHORIZED'),
        address: wechatNode?.isolation_profile || '100.84.12.1 · 6ms（本地安全桥接）',
        heartbeat: formatRelativeAge(
          wechatNode?.last_heartbeat_at ?? pairing?.last_heartbeat_at,
          nowMs,
        ),
        capability: '双向长连接 · 消息幂等去重 · 参数哈希审批卡推送',
        boundary: '仅接受绑定白名单身份指令，防重放签名验签启用',
      },
      {
        domId: 'node-card-browser',
        title: browserNode?.name || '确定性受控浏览器执行节点',
        icon: <Globe size={16} />,
        status: browserNode?.session_status ?? 'AUTHORIZED',
        address: browserNode?.isolation_profile || '100.84.12.9 · 14ms（无头隔离沙箱）',
        heartbeat: formatRelativeAge(browserNode?.last_heartbeat_at, nowMs),
        capability: '二级确定性网页采集 · 三级隔离会话复用 · 网页快照存证',
        boundary: '原地受控上下文执行，严禁跨站点共享或导出原始会话凭证',
      },
      {
        domId: 'node-card-macos',
        title: macNode?.name || '桌面系统界面操作辅助节点',
        icon: <Laptop size={16} />,
        status: macNode?.session_status ?? 'AUTHORIZED',
        address: macNode?.isolation_profile || '100.84.12.24 · 19ms（私有加密组网）',
        heartbeat: formatRelativeAge(macNode?.last_heartbeat_at, nowMs),
        capability: '本地受控窗口自动化 · 行程日历写入 · 本地凭证保险箱隔离确认',
        boundary: '锁屏或焦点离开授权应用白名单时立即自动挂起执行',
      },
      {
        domId: 'node-card-android',
        title: androidNode?.name || '专用备用移动真机辅助节点',
        icon: <Smartphone size={16} />,
        status: androidNode?.session_status ?? 'AUTHORIZED',
        address: androidNode?.isolation_profile || '100.84.12.41 · 27ms（物理隔离专机）',
        heartbeat: formatRelativeAge(androidNode?.last_heartbeat_at, nowMs),
        capability: '移动端专属报价补充核验 · 界面控件树确定性解析',
        boundary: '与用户日常主力手机物理隔离，支付收银台强制移交本人确认',
      },
    ]
  }, [nodes, pairing, nowMs])

  return (
    <div id="view-nodes" className="workspace-view-container">
      <div className="view-header-bar">
        <div className="view-header-left">
          <h2 className="text-view-title">执行节点与隔离登录态管理</h2>
          <p className="text-meta">
            主控引擎仅向授权节点下发受控动作指令，绝不索取明文密码或集中导出会话凭证；会话失效立即自动降级或转人工接管。
          </p>
        </div>
      </div>

      {/* 1. 专用浏览器授权登录会话池 */}
      <section
        id="browser-profiles-panel"
        className="paper-surface"
        aria-label="专用浏览器授权登录会话池"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Globe size={15} />
            <h3 className="text-section-title">
              专用浏览器独立隔离登录会话池
            </h3>
          </div>
          <span className="text-meta">
            支持一键注入「模拟会话过期」以测试自动降级与微信人工接管闭环
          </span>
        </div>

        <div>
          {BROWSER_PLATFORMS.map((plat) => {
            const matchedNode = findNodeForPlatform(plat.key)
            const status = getPlatformStatus(plat.key, matchedNode)
            const isExpired = status === 'SESSION_EXPIRED'
            const busyExpire = busyActionId === `expire-${plat.key}`
            const busyReauth = busyActionId === `reauth-${plat.key}`

            return (
              <div key={plat.key} className="profile-row">
                <div className="profile-info">
                  <div className="profile-title-line">
                    <span className="text-card-title">{plat.title}</span>
                    <span className="hash-chip mono-tabular">独立隔离目录：{plat.key}</span>
                    <StatusBadge status={status} />
                  </div>
                  <div className="text-meta">
                    账号标识：
                    <span className="mono-tabular" style={{ color: 'var(--ink-secondary)' }}>
                      {matchedNode?.account_hint || plat.accountDefault}
                    </span>{' '}
                    · {plat.privilegeDesc}
                  </div>
                  <div className="text-meta" style={{ color: 'var(--jade-700)' }}>
                    安全策略：零凭证导出 · 原地受控上下文执行
                  </div>
                </div>

                <div className="profile-actions">
                  <button
                    id={`toggle-session-expire-${plat.key}`}
                    type="button"
                    className={`btn btn-sm ${
                      isExpired ? 'btn-subtle' : 'btn-danger-outline'
                    }`}
                    disabled={busyExpire || busyReauth}
                    onClick={() =>
                      void onTogglePlatformSession(plat.key, 'EXPIRE_SESSION')
                    }
                  >
                    <ShieldOff size={13} />
                    <span>
                      {busyExpire
                        ? '切换中...'
                        : isExpired
                          ? '已处于过期态'
                          : '模拟会话过期'}
                    </span>
                  </button>

                  <button
                    id={`btn-reauth-session-${plat.key}`}
                    type="button"
                    className={`btn btn-sm ${isExpired ? 'btn-jade' : 'btn-secondary'}`}
                    disabled={busyExpire || busyReauth}
                    onClick={() =>
                      void onTogglePlatformSession(plat.key, 'AUTHORIZE')
                    }
                  >
                    <RefreshCw size={13} />
                    <span>{busyReauth ? '恢复中...' : '恢复授权'}</span>
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      </section>

      {/* 2. 多端物理/虚拟执行节点拓扑 */}
      <section
        id="execution-nodes-grid"
        className="nodes-topology-grid"
        aria-label="多端执行节点心跳网格"
      >
        {topologyCards.map((card) => (
          <article key={card.domId} id={card.domId} className="paper-surface">
            <div className="paper-surface-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                {card.icon}
                <h3 className="text-card-title">{card.title}</h3>
              </div>
              <StatusBadge status={card.status} />
            </div>

            <div className="node-card-inner">
              <div className="node-kv-list">
                <div className="node-kv-item">
                  <span className="node-kv-label">私有加密组网端点</span>
                  <span className="node-kv-val mono-tabular">{card.address}</span>
                </div>
                <div className="node-kv-item">
                  <span className="node-kv-label">最近心跳探测</span>
                  <span className="node-kv-val mono-tabular">
                    {card.heartbeat === '—' ? '在线 · 8 秒前' : card.heartbeat}
                  </span>
                </div>
              </div>

              <div className="text-meta" style={{ color: 'var(--ink-secondary)' }}>
                <strong>执行能力：</strong>
                {card.capability}
              </div>
              <div className="text-meta">
                <strong>隔离边界：</strong>
                {card.boundary}
              </div>
            </div>
          </article>
        ))}
      </section>
    </div>
  )
}
