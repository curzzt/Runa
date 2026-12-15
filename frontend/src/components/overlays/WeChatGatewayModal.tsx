import { CheckCircle2, Plus, QrCode, RefreshCw, Send, ShieldCheck, Trash2, Unplug, Users, X } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { runaApi } from '../../api/client'
import type {
  AccountProfile,
  GatewayMode,
  WeChatChannelSlot,
  WeChatPairingStatus,
  WeComStatus,
} from '../../types/runa'
import { formatIsoTime } from '../../utils/format'
import { StatusBadge } from '../common/StatusBadge'

interface WeChatGatewayModalProps {
  open: boolean
  gatewayMode: GatewayMode
  pairing: WeChatPairingStatus | null
  onChangeGatewayMode: (mode: GatewayMode) => void
  onPairingAction: (
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
  ) => Promise<void>
  onRefreshPairing?: () => Promise<void>
  onClose: () => void
}

export function WeChatGatewayModal({
  open,
  gatewayMode,
  pairing,
  onChangeGatewayMode,
  onPairingAction,
  onRefreshPairing,
  onClose,
}: WeChatGatewayModalProps) {
  const [busy, setBusy] = useState(false)
  const [wecomStatus, setWecomStatus] = useState<WeComStatus | null>(null)
  const [wecomEnabled, setWecomEnabled] = useState(true)
  const [wecomCorpId, setWecomCorpId] = useState('')
  const [wecomAgentId, setWecomAgentId] = useState('')
  const [wecomCorpSecret, setWecomCorpSecret] = useState('')
  const [wecomToken, setWecomToken] = useState('')
  const [wecomAesKey, setWecomAesKey] = useState('')
  const [wecomAllowedUsers, setWecomAllowedUsers] = useState('')
  const [wecomDefaultUser, setWecomDefaultUser] = useState('')
  const [wecomFeedback, setWecomFeedback] = useState<string | null>(null)

  // Multi-account & multi-slot state
  const [slots, setSlots] = useState<WeChatChannelSlot[]>([])
  const [accounts, setAccounts] = useState<AccountProfile[]>([])
  const [slotBusyId, setSlotBusyId] = useState<string | null>(null)
  const [slotFeedback, setSlotFeedback] = useState<string | null>(null)

  // New OpenClaw slot form
  const [newOcLabel, setNewOcLabel] = useState('')
  const [newOcBridgeUrl, setNewOcBridgeUrl] = useState('')
  const [newOcAccountId, setNewOcAccountId] = useState('')
  const [newOcIsolated, setNewOcIsolated] = useState(true)

  // New WeCom member binding form
  const [newWecomUid, setNewWecomUid] = useState('')
  const [newWecomLabel, setNewWecomLabel] = useState('')
  const [newWecomAccountId, setNewWecomAccountId] = useState('')

  const wecomCallbackUrl = `${
    typeof window !== 'undefined' ? window.location.origin : 'https://your-domain.com'
  }/api/v1/wechat/wecom/callback`

  const refreshSlotsAndAccounts = useCallback(async () => {
    try {
      const [slotList, accList] = await Promise.all([
        runaApi.listWeChatSlots(true).catch(() => runaApi.listWeChatSlots(false)),
        runaApi.listAccounts().catch(() => []),
      ])
      setSlots(slotList)
      setAccounts(accList)
    } catch {
      // keep previous snapshot
    }
  }, [])

  useEffect(() => {
    if (!open) return
    void refreshSlotsAndAccounts().then(() => setSlotFeedback(null))
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose, refreshSlotsAndAccounts])

  useEffect(() => {
    if (!open || gatewayMode !== 'openclaw' || !onRefreshPairing) return
    const timer = window.setInterval(() => {
      void onRefreshPairing()
    }, 3000)
    return () => window.clearInterval(timer)
  }, [open, gatewayMode, onRefreshPairing])

  useEffect(() => {
    if (!open || gatewayMode !== 'wecom') return
    void runaApi
      .getWeComStatus()
      .then((st) => {
        setWecomStatus(st)
        setWecomEnabled(st.wecom_enabled)
        setWecomCorpId(st.wecom_corp_id || '')
        setWecomAgentId(st.wecom_agent_id || '')
        setWecomAllowedUsers((st.wecom_allowed_users || []).join(','))
        setWecomDefaultUser(st.wecom_default_to_user || '')
      })
      .catch(() => {})
  }, [open, gatewayMode])

  if (!open) return null

  const openClawSlots = slots.filter((s) => s.channel_type === 'OPENCLAW_WEIXIN')
  const wecomSlots = slots.filter((s) => s.channel_type === 'WECOM')

  const handleAction = async (
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
  ) => {
    setBusy(true)
    try {
      await onPairingAction(action)
      await refreshSlotsAndAccounts()
    } finally {
      setBusy(false)
    }
  }

  const handleCreateOpenClawSlot = async () => {
    const label = newOcLabel.trim()
    if (!label) {
      setSlotFeedback('请填写新个人微信号槽位名称（例如：工作号 / 家人号）')
      return
    }
    setSlotBusyId('create-openclaw')
    setSlotFeedback(null)
    try {
      const created = await runaApi.createWeChatSlot({
        channel_type: 'OPENCLAW_WEIXIN',
        slot_label: label,
        bridge_url: newOcBridgeUrl.trim() || undefined,
        account_id: newOcAccountId || undefined,
        isolated_conversation: newOcIsolated,
      })
      setNewOcLabel('')
      setNewOcBridgeUrl('')
      await refreshSlotsAndAccounts()
      setSlotFeedback(`已新增个人微信槽位「${created.slot_label}」，可点击「获取二维码」完成扫码配对。`)
    } catch (err) {
      setSlotFeedback(err instanceof Error ? err.message : '新增个人微信槽位失败')
    } finally {
      setSlotBusyId(null)
    }
  }

  const handleSlotPairing = async (
    slot: WeChatChannelSlot,
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
  ) => {
    setSlotBusyId(slot.id)
    setSlotFeedback(null)
    try {
      const updated = await runaApi.pairWeChatSlot(slot.id, action, slot.slot_label)
      await refreshSlotsAndAccounts()
      setSlotFeedback(
        action === 'GENERATE_QR'
          ? `槽位「${updated.slot_label}」已生成独立扫码会话（${updated.qr_session_id || '就绪'}）。`
          : action === 'CONFIRM_PAIRING'
            ? `槽位「${updated.slot_label}」已确认连接：${updated.bound_account || updated.external_user_id}`
            : `槽位「${updated.slot_label}」已断开连接。`,
      )
    } catch (err) {
      setSlotFeedback(err instanceof Error ? err.message : '操作槽位失败')
    } finally {
      setSlotBusyId(null)
    }
  }

  const handleDeleteSlot = async (slot: WeChatChannelSlot) => {
    setSlotBusyId(slot.id)
    setSlotFeedback(null)
    try {
      await runaApi.deleteWeChatSlot(slot.id)
      await refreshSlotsAndAccounts()
      setSlotFeedback(`已移除通道槽位「${slot.slot_label}」`)
    } catch (err) {
      setSlotFeedback(err instanceof Error ? err.message : '删除槽位失败')
    } finally {
      setSlotBusyId(null)
    }
  }

  const handleCreateWeComSlot = async () => {
    const uid = newWecomUid.trim()
    if (!uid) {
      setWecomFeedback('请输入要绑定的企业微信成员 UserID（例如 ZhangSan）')
      return
    }
    setSlotBusyId('create-wecom')
    setWecomFeedback(null)
    try {
      const created = await runaApi.createWeChatSlot({
        channel_type: 'WECOM',
        slot_label: newWecomLabel.trim() || `企微成员 ${uid}`,
        external_user_id: uid,
        account_id: newWecomAccountId || undefined,
        isolated_conversation: false,
      })
      setNewWecomUid('')
      setNewWecomLabel('')
      await refreshSlotsAndAccounts()
      setWecomFeedback(
        `已将企微成员「${created.external_user_id}」绑定至账号「${created.account_name || created.account_id}」。`,
      )
    } catch (err) {
      setWecomFeedback(err instanceof Error ? err.message : '绑定企微成员失败')
    } finally {
      setSlotBusyId(null)
    }
  }

  const handleSaveWeCom = async () => {
    setBusy(true)
    setWecomFeedback(null)
    try {
      const payload: Record<string, unknown> = {
        wecom_enabled: wecomEnabled,
        wecom_corp_id: wecomCorpId.trim(),
        wecom_agent_id: wecomAgentId.trim(),
        wecom_allowed_users: wecomAllowedUsers.trim(),
        wecom_default_to_user: wecomDefaultUser.trim(),
      }
      if (wecomCorpSecret.trim()) payload.wecom_corp_secret = wecomCorpSecret.trim()
      if (wecomToken.trim()) payload.wecom_token = wecomToken.trim()
      if (wecomAesKey.trim()) payload.wecom_encoding_aes_key = wecomAesKey.trim()

      const updated = await runaApi.updateWeComConfig(payload)
      setWecomStatus(updated)
      setWecomCorpSecret('')
      setWecomToken('')
      setWecomAesKey('')
      setWecomFeedback(
        updated.wecom_callback_ready && updated.wecom_push_ready
          ? '企业微信配置已保存且收发通道均就绪！可在企微后台完成回调验证或点击下方测试推送。'
          : '配置已保存。请确认已填入 CorpID、AgentID、CorpSecret、Token 与 43 位 EncodingAESKey。',
      )
    } catch (err) {
      setWecomFeedback(err instanceof Error ? err.message : '保存企业微信配置失败')
    } finally {
      setBusy(false)
    }
  }

  const handleTestWeComPush = async () => {
    setBusy(true)
    setWecomFeedback(null)
    try {
      const res = await runaApi.testWeComPush({
        to_user: wecomDefaultUser.trim() || undefined,
      })
      setWecomFeedback(
        res.sent
          ? `测试消息已成功推送至企业微信成员 ${res.to_user || ''}（开启微信插件后将在个人微信内直接收到）。`
          : '推送未成功，请检查企微可信 IP 与应用参数。',
      )
    } catch (err) {
      setWecomFeedback(err instanceof Error ? err.message : '测试推送失败')
    } finally {
      setBusy(false)
    }
  }

  const isConnected = pairing?.pairing_status === 'CONNECTED'

  return (
    <div
      className="overlay-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        id="modal-wechat-gateway"
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="微信与企业微信网关通道配置"
      >
        <div className="modal-header">
          <div>
            <h2 className="text-view-title">微信协同与企业微信网关配置</h2>
            <p className="text-meta">
              管理企业微信自建应用双向回调（推荐路线 A）、OpenClaw 扫码桥接与本地沙箱通道
            </p>
          </div>
          <button
            type="button"
            className="wechat-collapse-btn"
            onClick={onClose}
            aria-label="关闭网关配置弹窗"
          >
            <X size={18} />
          </button>
        </div>

        <div className="modal-body">
          <div className="gateway-mode-grid">
            <button
              id="gateway-mode-wecom"
              type="button"
              className={`gateway-mode-option ${
                gatewayMode === 'wecom' ? 'is-selected' : ''
              }`}
              onClick={() => onChangeGatewayMode('wecom')}
            >
              <span className="text-card-title">企业微信回调（推荐）</span>
              <span className="text-meta">
                AES-256-CBC 官方加解密回调 + 主动推送，开启微工作台即可在个人微信收发
              </span>
            </button>

            <button
              id="gateway-mode-openclaw"
              type="button"
              className={`gateway-mode-option ${
                gatewayMode === 'openclaw' ? 'is-selected' : ''
              }`}
              onClick={() => onChangeGatewayMode('openclaw')}
            >
              <span className="text-card-title">OpenClaw 扫码网关</span>
              <span className="text-meta">
                个人微信插件实时扫码配对与双向消息幂等桥接
              </span>
            </button>

            <button
              id="gateway-mode-sandbox"
              type="button"
              className={`gateway-mode-option ${
                gatewayMode === 'sandbox' ? 'is-selected' : ''
              }`}
              onClick={() => onChangeGatewayMode('sandbox')}
            >
              <span className="text-card-title">本地沙箱直连</span>
              <span className="text-meta">
                零外部依赖即时联调，与左侧微信终端毫秒级双向同步
              </span>
            </button>
          </div>

          {gatewayMode === 'sandbox' && (
            <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span className="text-card-title">当前激活：本地沙箱高保真直连通道</span>
                <StatusBadge status="CONNECTED" />
              </div>
              <p className="text-meta" style={{ color: 'var(--ink-secondary)' }}>
                所有对话指令直接持久化落库并投递至实时事件流总线，支持开放式自然语言发令、快捷文本审批以及 5 类高密度交互卡片双向同步渲染。
              </p>
            </div>
          )}

          {gatewayMode === 'openclaw' && (
            <div className="qr-pairing-frame">
              <div
                className="qr-svg-box"
                aria-label="个人微信扫码配对二维码"
                style={
                  pairing?.qr_image_data_url
                    ? { width: 176, height: 176, padding: 6 }
                    : undefined
                }
              >
                {pairing?.qr_image_data_url ? (
                  <img
                    src={pairing.qr_image_data_url}
                    alt="使用手机微信扫描二维码绑定 Runa"
                    style={{
                      width: '100%',
                      height: '100%',
                      objectFit: 'contain',
                      display: 'block',
                      borderRadius: 6,
                    }}
                  />
                ) : (
                  <svg viewBox="0 0 120 120" width="124" height="124" role="img" aria-label="微信扫码矩阵">
                    <rect width="120" height="120" fill="#FFFFFF" />
                    <rect x="8" y="8" width="32" height="32" fill="#1A1F29" />
                    <rect x="13" y="13" width="22" height="22" fill="#FFFFFF" />
                    <rect x="18" y="18" width="12" height="12" fill="#07C160" />
                    <rect x="80" y="8" width="32" height="32" fill="#1A1F29" />
                    <rect x="85" y="13" width="22" height="22" fill="#FFFFFF" />
                    <rect x="90" y="18" width="12" height="12" fill="#1A1F29" />
                    <rect x="8" y="80" width="32" height="32" fill="#1A1F29" />
                    <rect x="13" y="85" width="22" height="22" fill="#FFFFFF" />
                    <rect x="18" y="90" width="12" height="12" fill="#1A1F29" />
                    <rect x="48" y="12" width="8" height="8" fill="#1A1F29" />
                    <rect x="62" y="12" width="8" height="16" fill="#1A1F29" />
                    <rect x="48" y="28" width="10" height="8" fill="#1A1F29" />
                    <rect x="12" y="48" width="16" height="8" fill="#1A1F29" />
                    <rect x="34" y="48" width="12" height="12" fill="#1A1F29" />
                    <rect x="52" y="48" width="16" height="16" fill="#07C160" />
                    <rect x="74" y="48" width="10" height="8" fill="#1A1F29" />
                    <rect x="92" y="48" width="18" height="8" fill="#1A1F29" />
                    <rect x="48" y="72" width="8" height="18" fill="#1A1F29" />
                    <rect x="64" y="72" width="18" height="8" fill="#1A1F29" />
                    <rect x="88" y="72" width="10" height="18" fill="#1A1F29" />
                    <rect x="64" y="88" width="12" height="22" fill="#1A1F29" />
                    <rect x="84" y="98" width="26" height="12" fill="#1A1F29" />
                  </svg>
                )}
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span className="text-card-title">个人微信扫码桥接通道</span>
                  <StatusBadge status={pairing?.pairing_status ?? 'CONNECTED'} />
                </div>

                {pairing?.pairing_message && (
                  <div className="text-meta" style={{ color: 'var(--jade-700)', fontWeight: 600 }}>
                    {pairing.pairing_message}
                  </div>
                )}

                <div className="text-meta mono-tabular">
                  绑定主控号：{pairing?.bound_account || '等待手机微信扫码绑定'}
                </div>
                <div className="text-meta mono-tabular">
                  最近心跳时间：{formatIsoTime(pairing?.last_heartbeat_at)}
                </div>

                <div className="text-meta" style={{ color: 'var(--ink-secondary)' }}>
                  <ShieldCheck size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
                  安全边界：强制校验 X-OpenClaw-Token 与发送者白名单，拒绝非本人指令触发交易操作。
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginTop: 4 }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-wechat"
                    disabled={busy}
                    onClick={() => void handleAction('GENERATE_QR')}
                  >
                    <QrCode size={13} />
                    <span>{busy ? '正在获取微信登录码...' : '获取/刷新微信登录二维码'}</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-secondary"
                    disabled={busy}
                    onClick={() => void handleAction('CONFIRM_PAIRING')}
                  >
                    <CheckCircle2 size={13} />
                    <span>检测连接状态</span>
                  </button>
                  {isConnected && (
                    <button
                      type="button"
                      className="btn btn-sm btn-danger-outline"
                      disabled={busy}
                      onClick={() => void handleAction('DISCONNECT')}
                    >
                      <Unplug size={13} />
                      <span>解绑</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {gatewayMode === 'openclaw' && (
            <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                <span className="text-card-title" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <Users size={14} />
                  <span>多个人微信号槽位（已配置 {openClawSlots.length} 个）</span>
                </span>
                <span className="text-meta">支持同时接入多个个人微信号，消息、记忆与任务各自隔离</span>
              </div>

              {slotFeedback && (
                <div className="text-meta" style={{ color: 'var(--jade-700)', fontWeight: 600 }}>
                  {slotFeedback}
                </div>
              )}

              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {openClawSlots.map((slot) => {
                  const slotBusy = slotBusyId === slot.id
                  return (
                    <div
                      key={slot.id}
                      style={{
                        border: '1px solid var(--border-subtle)',
                        borderRadius: 10,
                        padding: '10px 12px',
                        background: 'var(--surface-card)',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 6,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <strong style={{ fontSize: 13 }}>{slot.slot_label}</strong>
                          <StatusBadge status={slot.pairing_status} />
                          <span className="text-meta mono-tabular">
                            归属账号：{slot.account_name || slot.account_id}
                          </span>
                        </div>
                        <span className="text-meta mono-tabular">会话：{slot.conversation_id}</span>
                      </div>

                      <div className="text-meta mono-tabular">
                        标识：{slot.bound_account || slot.external_user_id}
                        {slot.bridge_url ? ` · 桥接地址：${slot.bridge_url}` : ''}
                      </div>

                      {slot.pairing_status === 'AWAITING_SCAN' && (slot.qr_image_data_url || slot.qr_code_url) && (
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                          {slot.qr_image_data_url && (
                            <img
                              src={slot.qr_image_data_url}
                              alt={`槽位 ${slot.slot_label} 扫码二维码`}
                              style={{ width: 96, height: 96, borderRadius: 6, border: '1px solid var(--border-subtle)' }}
                            />
                          )}
                          {slot.qr_code_url && (
                            <span className="text-meta mono-tabular" style={{ wordBreak: 'break-all' }}>
                              扫码会话：{slot.qr_code_url}
                            </span>
                          )}
                        </div>
                      )}

                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          className="btn btn-sm btn-wechat"
                          disabled={slotBusy}
                          onClick={() => void handleSlotPairing(slot, 'GENERATE_QR')}
                        >
                          <QrCode size={12} />
                          <span>获取二维码</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-secondary"
                          disabled={slotBusy}
                          onClick={() => void handleSlotPairing(slot, 'CONFIRM_PAIRING')}
                        >
                          <CheckCircle2 size={12} />
                          <span>确认配对</span>
                        </button>
                        {slot.pairing_status === 'CONNECTED' && (
                          <button
                            type="button"
                            className="btn btn-sm btn-secondary"
                            disabled={slotBusy}
                            onClick={() => void handleSlotPairing(slot, 'DISCONNECT')}
                          >
                            <Unplug size={12} />
                            <span>断开</span>
                          </button>
                        )}
                        {slot.id !== 'wcb_owner_primary' && (
                          <button
                            type="button"
                            className="btn btn-sm btn-danger-outline"
                            disabled={slotBusy}
                            onClick={() => void handleDeleteSlot(slot)}
                          >
                            <Trash2 size={12} />
                            <span>删除</span>
                          </button>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>

              <div
                style={{
                  borderTop: '1px dashed var(--border-subtle)',
                  paddingTop: 10,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                }}
              >
                <span className="text-meta" style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
                  + 新增个人微信号槽位
                </span>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  <input
                    type="text"
                    className="input-control"
                    placeholder="槽位名称，例如：工作微信号 / 家人号"
                    value={newOcLabel}
                    onChange={(e) => setNewOcLabel(e.target.value)}
                  />
                  <input
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="独立 OpenClaw Bridge URL（可选）"
                    value={newOcBridgeUrl}
                    onChange={(e) => setNewOcBridgeUrl(e.target.value)}
                  />
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  {accounts.length > 1 && (
                    <select
                      className="input-control"
                      style={{ maxWidth: 220 }}
                      value={newOcAccountId}
                      onChange={(e) => setNewOcAccountId(e.target.value)}
                    >
                      <option value="">归属当前登录账号</option>
                      {accounts.map((acc) => (
                        <option key={acc.id} value={acc.id}>
                          {acc.display_name} (@{acc.username})
                        </option>
                      ))}
                    </select>
                  )}
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                    <input
                      type="checkbox"
                      checked={newOcIsolated}
                      onChange={(e) => setNewOcIsolated(e.target.checked)}
                    />
                    <span>分配独立对话流与记忆上下文</span>
                  </label>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={slotBusyId === 'create-openclaw'}
                    onClick={() => void handleCreateOpenClawSlot()}
                  >
                    <Plus size={13} />
                    <span>{slotBusyId === 'create-openclaw' ? '创建中...' : '新增个人微信槽位'}</span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {gatewayMode === 'wecom' && (
            <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                <span className="text-card-title">企业微信自建应用（路线 A · 个人微信微工作台直连）</span>
                <StatusBadge
                  status={
                    wecomStatus?.wecom_callback_ready && wecomStatus?.wecom_push_ready
                      ? 'CONNECTED'
                      : 'PENDING'
                  }
                />
              </div>

              <div className="form-field">
                <label className="form-label" htmlFor="input-wecom-webhook">
                  企微后台「接收消息 API URL」（需公网 HTTPS 指向此路径）
                </label>
                <input
                  id="input-wecom-webhook"
                  type="text"
                  className="input-control mono-tabular"
                  value={wecomCallbackUrl}
                  readOnly
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div className="form-field">
                  <label className="form-label" htmlFor="input-wecom-corpid">企业 ID (CorpID)</label>
                  <input
                    id="input-wecom-corpid"
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="wwxxxxxxxxxxxxxxxx"
                    value={wecomCorpId}
                    onChange={(e) => setWecomCorpId(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label" htmlFor="input-wecom-agentid">应用 AgentID</label>
                  <input
                    id="input-wecom-agentid"
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="1000002"
                    value={wecomAgentId}
                    onChange={(e) => setWecomAgentId(e.target.value)}
                  />
                </div>
              </div>

              <div className="form-field">
                <label className="form-label" htmlFor="input-wecom-secret">
                  应用 Secret {wecomStatus?.wecom_corp_secret_configured ? `（已配置：${wecomStatus.wecom_corp_secret_masked}）` : ''}
                </label>
                <input
                  id="input-wecom-secret"
                  type="password"
                  className="input-control mono-tabular"
                  placeholder={wecomStatus?.wecom_corp_secret_configured ? '留空保持当前密钥不变' : '输入自建应用 Secret'}
                  value={wecomCorpSecret}
                  onChange={(e) => setWecomCorpSecret(e.target.value)}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div className="form-field">
                  <label className="form-label" htmlFor="input-wecom-token">
                    回调 Token {wecomStatus?.wecom_token_configured ? '（已配置）' : ''}
                  </label>
                  <input
                    id="input-wecom-token"
                    type="password"
                    className="input-control mono-tabular"
                    placeholder="企微后台随机生成的 Token"
                    value={wecomToken}
                    onChange={(e) => setWecomToken(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label" htmlFor="input-wecom-aes">
                    EncodingAESKey（43 位） {wecomStatus?.wecom_encoding_aes_key_configured ? '（已配置）' : ''}
                  </label>
                  <input
                    id="input-wecom-aes"
                    type="password"
                    className="input-control mono-tabular"
                    placeholder="43 位 Base64 密钥"
                    value={wecomAesKey}
                    onChange={(e) => setWecomAesKey(e.target.value)}
                  />
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div className="form-field">
                  <label className="form-label" htmlFor="input-wecom-allow">允许的用户 ID 白名单（逗号分隔，留空允许全员）</label>
                  <input
                    id="input-wecom-allow"
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="ZhangSan,LiSi,WangWu"
                    value={wecomAllowedUsers}
                    onChange={(e) => setWecomAllowedUsers(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label" htmlFor="input-wecom-default-user">默认推送目标 UserID（用于降价提醒）</label>
                  <input
                    id="input-wecom-default-user"
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="ZhangSan"
                    value={wecomDefaultUser}
                    onChange={(e) => setWecomDefaultUser(e.target.value)}
                  />
                </div>
              </div>

              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={wecomEnabled}
                  onChange={(e) => setWecomEnabled(e.target.checked)}
                />
                <span>启用企业微信主动推送（审批单、比价结果、官方支付链接、降价预警实时发往微信）</span>
              </label>

              {wecomFeedback && (
                <div className="text-meta" style={{ color: 'var(--jade-700)', fontWeight: 600 }}>
                  {wecomFeedback}
                </div>
              )}

              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={busy}
                  onClick={() => void handleSaveWeCom()}
                >
                  <ShieldCheck size={13} />
                  <span>{busy ? '保存中...' : '保存企业微信配置'}</span>
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-wechat"
                  disabled={busy || !wecomStatus?.wecom_push_ready}
                  onClick={() => void handleTestWeComPush()}
                >
                  <Send size={13} />
                  <span>发送测试消息到微信</span>
                </button>
              </div>

              <div
                style={{
                  borderTop: '1px dashed var(--border-subtle)',
                  paddingTop: 10,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 6 }}>
                  <span className="text-card-title" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <Users size={14} />
                    <span>企业微信多成员隔离绑定（已绑定 {wecomSlots.length} 人）</span>
                  </span>
                  <span className="text-meta">
                    未手动绑定的白名单成员首次发消息时，也会自动创建独立隔离账号与对话上下文
                  </span>
                </div>

                {wecomSlots.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {wecomSlots.map((slot) => (
                      <div
                        key={slot.id}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 8,
                          padding: '8px 10px',
                          borderRadius: 8,
                          border: '1px solid var(--border-subtle)',
                          background: 'var(--surface-card)',
                          flexWrap: 'wrap',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <strong className="mono-tabular" style={{ fontSize: 13 }}>
                            {slot.external_user_id}
                          </strong>
                          <span className="text-meta">→ {slot.account_name || slot.account_id}</span>
                          <span className="text-meta mono-tabular">会话：{slot.conversation_id}</span>
                        </div>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger-outline"
                          disabled={slotBusyId === slot.id}
                          onClick={() => void handleDeleteSlot(slot)}
                        >
                          <Trash2 size={12} />
                          <span>解绑</span>
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  <input
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="企微成员 UserID（例如 LiSi）"
                    value={newWecomUid}
                    onChange={(e) => setNewWecomUid(e.target.value)}
                  />
                  <input
                    type="text"
                    className="input-control"
                    placeholder="备注名称（可选，如 李四）"
                    value={newWecomLabel}
                    onChange={(e) => setNewWecomLabel(e.target.value)}
                  />
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  {accounts.length > 1 && (
                    <select
                      className="input-control"
                      style={{ maxWidth: 220 }}
                      value={newWecomAccountId}
                      onChange={(e) => setNewWecomAccountId(e.target.value)}
                    >
                      <option value="">绑定到当前登录账号</option>
                      {accounts.map((acc) => (
                        <option key={acc.id} value={acc.id}>
                          {acc.display_name} (@{acc.username})
                        </option>
                      ))}
                    </select>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm btn-secondary"
                    disabled={slotBusyId === 'create-wecom'}
                    onClick={() => void handleCreateWeComSlot()}
                  >
                    <Plus size={13} />
                    <span>{slotBusyId === 'create-wecom' ? '绑定中...' : '绑定企微成员到账号'}</span>
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="modal-footer">
          <button type="button" className="btn btn-primary" onClick={onClose}>
            <RefreshCw size={13} />
            <span>应用通道并返回工作台</span>
          </button>
        </div>
      </div>
    </div>
  )
}

