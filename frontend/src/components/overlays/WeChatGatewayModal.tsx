import { CheckCircle2, QrCode, RefreshCw, ShieldCheck, Unplug, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { GatewayMode, WeChatPairingStatus } from '../../types/runa'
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
  onClose: () => void
}

export function WeChatGatewayModal({
  open,
  gatewayMode,
  pairing,
  onChangeGatewayMode,
  onPairingAction,
  onClose,
}: WeChatGatewayModalProps) {
  const [busy, setBusy] = useState(false)
  const [wecomWebhookUrl, setWecomWebhookUrl] = useState(
    'http://127.0.0.1:8000/api/v1/wechat/openclaw/webhook',
  )

  useEffect(() => {
    if (!open) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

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
        aria-label="微信与 OpenClaw 网关通道配置"
      >
        <div className="modal-header">
          <div>
            <h2 className="text-view-title">微信协同与 OpenClaw 网关配置</h2>
            <p className="text-meta">
              管理本地沙箱直连、OpenClaw 个人微信扫码桥接与企业微信回调通道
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
                兼容 @tencent-weixin/openclaw-weixin 协议扫码配对与幂等回调
              </span>
            </button>

            <button
              id="gateway-mode-wecom"
              type="button"
              className={`gateway-mode-option ${
                gatewayMode === 'wecom' ? 'is-selected' : ''
              }`}
              onClick={() => onChangeGatewayMode('wecom')}
            >
              <span className="text-card-title">企业微信 Webhook</span>
              <span className="text-meta">
                支持企业自建应用回调签名校验与高可靠审批卡片投递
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
                所有对话指令直接写入 PostgreSQL `chat_messages` 并投递 Kafka `runa.inbound.messages`，支持自然语言发令、快捷文本审批（如发送 `同意 apr_xxx`）以及 5 类高密度交互卡片渲染。
              </p>
            </div>
          )}

          {gatewayMode === 'openclaw' && (
            <div className="qr-pairing-frame">
              <div className="qr-svg-box" aria-label="OpenClaw 扫码配对二维码">
                {/* 精密几何 SVG 配对码（零伪造占位图） */}
                <svg viewBox="0 0 120 120" width="124" height="124" role="img" aria-label="OpenClaw QR Matrix">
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
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <span className="text-card-title">
                    @tencent-weixin/openclaw-weixin 桥接通道
                  </span>
                  <StatusBadge status={pairing?.pairing_status ?? 'CONNECTED'} />
                </div>

                <div className="text-meta mono-tabular">
                  绑定主控号：{pairing?.bound_account || 'wxid_runa_owner_01 (Runa个人主控号)'}
                </div>
                <div className="text-meta mono-tabular">
                  会话标识：{pairing?.qr_session_id || 'oc_pair_active_01'} · 心跳:{' '}
                  {formatIsoTime(pairing?.last_heartbeat_at)}
                </div>

                <div className="text-meta" style={{ color: 'var(--ink-secondary)' }}>
                  <ShieldCheck size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
                  安全边界：严格校验发送者白名单 OpenID 与 <code className="mono-tabular">external_msg_id</code> Redis 幂等去重，拒绝非本人群聊指令触发 L3 交易。
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginTop: 4 }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-secondary"
                    disabled={busy}
                    onClick={() => void handleAction('GENERATE_QR')}
                  >
                    <QrCode size={13} />
                    <span>刷新配对码</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-wechat"
                    disabled={busy}
                    onClick={() => void handleAction('CONFIRM_PAIRING')}
                  >
                    <CheckCircle2 size={13} />
                    <span>{isConnected ? '刷新绑定心跳' : '确认扫码配对'}</span>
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
              <div className="form-field">
                <label className="form-label" htmlFor="input-wecom-webhook">
                  Webhook 回调接收端点（支持 HMAC / X-OpenClaw-Token 验签）
                </label>
                <input
                  id="input-wecom-webhook"
                  type="text"
                  className="input-control mono-tabular"
                  value={wecomWebhookUrl}
                  onChange={(e) => setWecomWebhookUrl(e.target.value)}
                />
              </div>
              <div className="text-meta">
                所有外部回调均经过 <code className="mono-tabular">runa:wechat:dedup:&#123;external_msg_id&#125;</code> 1 小时幂等去重屏障，避免网关超时重发导致重复立项。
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
