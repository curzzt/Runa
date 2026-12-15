import {
  FolderOpen,
  Lightbulb,
  MessageCircle,
  Newspaper,
  PanelLeftClose,
  Plus,
  ShieldCheck,
  SlidersHorizontal,
  Smartphone,
  Target,
  Trash2,
  Users,
} from 'lucide-react'
import type {
  AccountProfile,
  MuseRoom,
  SideChatThread,
  WeChatChannelSlot,
} from '../../types/runa'

interface MuseLeftRailProps {
  activeRoom: MuseRoom
  activeSideChatId: string | null
  sideChats: SideChatThread[]
  boundSlots: WeChatChannelSlot[]
  activeAccount: AccountProfile | null
  goalsCount: number
  libraryCount: number
  pendingApprovalsCount: number
  feedCount: number
  wechatConnected: boolean
  onSelectRoom: (room: MuseRoom) => void
  onSelectSideChat: (chatId: string | null) => void
  onCreateSideChat: () => void
  onDeleteSideChat: (chatId: string) => void
  onCollapse: () => void
  onOpenWeChatGateway: () => void
  onOpenModelConfig: () => void
  onOpenAccountModal: () => void
}

export function MuseLeftRail({
  activeRoom,
  activeSideChatId,
  sideChats,
  boundSlots,
  activeAccount,
  goalsCount,
  libraryCount,
  pendingApprovalsCount,
  feedCount,
  wechatConnected,
  onSelectRoom,
  onSelectSideChat,
  onCreateSideChat,
  onDeleteSideChat,
  onCollapse,
  onOpenWeChatGateway,
  onOpenModelConfig,
  onOpenAccountModal,
}: MuseLeftRailProps) {
  const displayName = activeAccount?.display_name || '主控账号'
  const initials = displayName.slice(0, 1).toUpperCase()

  return (
    <aside className="muse-left-rail" aria-label="Runa 主导航栏">
      <div className="muse-rail-header">
        <div className="muse-brand">
          <span className="muse-brand-dot">R</span>
          <div style={{ minWidth: 0 }}>
            <div className="muse-brand-title">Runa</div>
            <div className="muse-brand-sub">个人通用智能体</div>
          </div>
        </div>
        <button
          type="button"
          className="muse-icon-btn"
          onClick={onCollapse}
          title="收起左侧边栏"
          aria-label="收起左侧边栏"
        >
          <PanelLeftClose size={16} />
        </button>
      </div>

      <div className="muse-rail-scroll">
        {/* Muse's 5 Core Rooms */}
        <nav className="muse-nav-group" aria-label="工作空间">
          <button
            type="button"
            className={`muse-nav-item ${
              activeRoom === 'chat' && !activeSideChatId ? 'is-active' : ''
            }`}
            onClick={() => {
              onSelectSideChat(null)
              onSelectRoom('chat')
            }}
          >
            <span className="muse-nav-item-left">
              <MessageCircle size={16} />
              <span className="muse-nav-item-label">主对话</span>
            </span>
            {wechatConnected && <span className="muse-nav-badge is-sage">微信同步</span>}
          </button>

          <button
            type="button"
            className={`muse-nav-item ${activeRoom === 'goals' ? 'is-active' : ''}`}
            onClick={() => onSelectRoom('goals')}
          >
            <span className="muse-nav-item-left">
              <Target size={16} />
              <span className="muse-nav-item-label">目标与进度</span>
            </span>
            {goalsCount > 0 && <span className="muse-nav-badge">{goalsCount}</span>}
          </button>

          <button
            type="button"
            className={`muse-nav-item ${activeRoom === 'library' ? 'is-active' : ''}`}
            onClick={() => onSelectRoom('library')}
          >
            <span className="muse-nav-item-left">
              <FolderOpen size={16} />
              <span className="muse-nav-item-label">成果库</span>
            </span>
            {libraryCount > 0 && <span className="muse-nav-badge">{libraryCount}</span>}
          </button>

          <button
            type="button"
            className={`muse-nav-item ${activeRoom === 'ideas' ? 'is-active' : ''}`}
            onClick={() => onSelectRoom('ideas')}
          >
            <span className="muse-nav-item-left">
              <Lightbulb size={16} />
              <span className="muse-nav-item-label">灵感建议</span>
            </span>
          </button>

          <button
            type="button"
            className={`muse-nav-item ${activeRoom === 'feed' ? 'is-active' : ''}`}
            onClick={() => onSelectRoom('feed')}
          >
            <span className="muse-nav-item-left">
              <Newspaper size={16} />
              <span className="muse-nav-item-label">动态简报</span>
            </span>
            {feedCount > 0 && <span className="muse-nav-badge">{feedCount}</span>}
          </button>
        </nav>

        {/* Muse Side Chats (分支对话) */}
        <div className="muse-nav-group">
          <div className="muse-nav-section-row">
            <span className="muse-nav-section-label">分支对话 · SIDE CHATS</span>
            <button
              type="button"
              className="muse-sidechat-add"
              onClick={onCreateSideChat}
              title="开启一个独立话题分支"
            >
              <Plus size={12} />
              <span>新建</span>
            </button>
          </div>

          {sideChats.length === 0 ? (
            <div style={{ padding: '6px 10px', fontSize: 12, color: 'var(--muse-ink-3)', lineHeight: 1.5 }}>
              默认在主对话里持续沟通；有独立专项时可建分支，记忆仍全局互通。
            </div>
          ) : (
            sideChats.map((sc) => (
              <div
                key={sc.id}
                className={`muse-sidechat-item ${
                  activeRoom === 'chat' && activeSideChatId === sc.id ? 'is-active' : ''
                }`}
                role="button"
                tabIndex={0}
                onClick={() => {
                  onSelectSideChat(sc.id)
                  onSelectRoom('chat')
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    onSelectSideChat(sc.id)
                    onSelectRoom('chat')
                  }
                }}
              >
                <span className="muse-nav-item-left" style={{ gap: 7 }}>
                  <span>{sc.emoji}</span>
                  <span className="muse-nav-item-label">{sc.title}</span>
                </span>
                <button
                  type="button"
                  className="muse-icon-btn"
                  style={{ width: 22, height: 22 }}
                  title="删除分支"
                  onClick={(e) => {
                    e.stopPropagation()
                    onDeleteSideChat(sc.id)
                  }}
                >
                  <Trash2 size={12} />
                </button>
              </div>
            ))
          )}

          {boundSlots.length > 1 && (
            <div style={{ marginTop: 6 }}>
              <div className="muse-nav-section-row">
                <span className="muse-nav-section-label">已连微信号 ({boundSlots.length})</span>
              </div>
              {boundSlots.slice(0, 4).map((slot) => (
                <button
                  key={slot.id}
                  type="button"
                  className="muse-sidechat-item"
                  onClick={onOpenWeChatGateway}
                >
                  <span className="muse-nav-item-left" style={{ gap: 7 }}>
                    <span
                      className="muse-status-dot"
                      style={{
                        background:
                          slot.pairing_status === 'CONNECTED' ? '#16A34A' : '#D97706',
                      }}
                    />
                    <span className="muse-nav-item-label">{slot.slot_label}</span>
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Bottom Rail Dock */}
      <div className="muse-rail-footer">
        <button
          type="button"
          className={`muse-nav-item ${activeRoom === 'sentinel' ? 'is-active' : ''}`}
          style={{ padding: '8px 10px' }}
          onClick={() => onSelectRoom('sentinel')}
        >
          <span className="muse-nav-item-left" style={{ gap: 8 }}>
            <ShieldCheck size={15} />
            <span className="muse-nav-item-label">安全与连接器</span>
          </span>
          {pendingApprovalsCount > 0 && (
            <span className="muse-nav-badge is-amber">{pendingApprovalsCount} 待批</span>
          )}
        </button>

        <div className="muse-footer-actions">
          <button
            type="button"
            className="muse-footer-pill"
            onClick={onOpenWeChatGateway}
          >
            <Smartphone size={13} />
            <span>微信网关</span>
          </button>
          <button
            type="button"
            className="muse-footer-pill"
            onClick={onOpenModelConfig}
          >
            <SlidersHorizontal size={13} />
            <span>模型引擎</span>
          </button>
        </div>

        <button
          type="button"
          className="muse-account-chip"
          onClick={onOpenAccountModal}
          title="切换账号或管理隔离工作区"
        >
          <span className="muse-account-avatar">{initials}</span>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div
              style={{
                fontSize: 13,
                fontWeight: 600,
                color: 'var(--muse-ink)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {displayName}
            </div>
            <div style={{ fontSize: 11, color: 'var(--muse-ink-3)' }}>
              {activeAccount?.role === 'OWNER' ? '主控工作区' : '成员隔离工作区'}
            </div>
          </div>
          <Users size={14} style={{ color: 'var(--muse-ink-3)', flexShrink: 0 }} />
        </button>
      </div>
    </aside>
  )
}
