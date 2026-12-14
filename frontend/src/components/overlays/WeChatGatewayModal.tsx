import { CheckCircle2, QrCode, RefreshCw, Send, ShieldCheck, Unplug, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { runaApi } from '../../api/client'
import type { GatewayMode, WeChatPairingStatus, WeComStatus } from '../../types/runa'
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

  const wecomCallbackUrl = `${
    typeof window !== 'undefined' ? window.location.origin : 'https://your-domain.com'
  }/api/v1/wechat/wecom/callback`

  useEffect(() => {
    if (!open) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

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

  const handleAction = async (
    action: 'GENERATE_QR' | 'CONFIRM_PAIRING' | 'DISCONNECT',
  ) => {
    setBusy(true)
    try {
      await onPairingAction(action)
    } finally {
      setBusy(false)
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
                  <label className="form-label" htmlFor="input-wecom-allow">允许的用户 ID 白名单（逗号分隔）</label>
                  <input
                    id="input-wecom-allow"
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="ZhangSan"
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

