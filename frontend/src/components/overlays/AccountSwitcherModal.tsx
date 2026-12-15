import { CheckCircle2, KeyRound, LogIn, Plus, ShieldCheck, Trash2, UserPlus, Users, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { getAuthToken, runaApi, setAuthToken } from '../../api/client'
import type { AccountMeResponse, AccountProfile } from '../../types/runa'
import { StatusBadge } from '../common/StatusBadge'

interface AccountSwitcherModalProps {
  open: boolean
  activeAccount: AccountProfile | null
  onAccountChanged: (account: AccountProfile) => Promise<void>
  onOpenGatewayModal: () => void
  onClose: () => void
}

export function AccountSwitcherModal({
  open,
  activeAccount,
  onAccountChanged,
  onOpenGatewayModal,
  onClose,
}: AccountSwitcherModalProps) {
  const [tab, setTab] = useState<'switch' | 'register' | 'isolation'>('switch')
  const [accounts, setAccounts] = useState<AccountProfile[]>([])
  const [meInfo, setMeInfo] = useState<AccountMeResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Login form
  const [loginUser, setLoginUser] = useState('')
  const [loginPass, setLoginPass] = useState('')

  // Register form
  const [regUser, setRegUser] = useState('')
  const [regDisplay, setRegDisplay] = useState('')
  const [regPass, setRegPass] = useState('')
  const [regWecomUid, setRegWecomUid] = useState('')
  const [regWxid, setRegWxid] = useState('')

  const refreshData = async () => {
    try {
      const [me, list] = await Promise.all([
        runaApi.getMyAccount(),
        runaApi.listAccounts().catch(() => []),
      ])
      setMeInfo(me)
      setAccounts(list)
    } catch {
      // ignore transient error
    }
  }

  useEffect(() => {
    if (!open) return
    void refreshData().then(() => {
      setFeedback(null)
      setErrorMsg(null)
    })
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

  if (!open) return null

  const current = meInfo?.account ?? activeAccount
  const isOwner = current?.role === 'OWNER'
  const hasStoredToken = Boolean(getAuthToken())

  const handleLogin = async () => {
    if (!loginUser.trim() || !loginPass) {
      setErrorMsg('请输入用户名和密码')
      return
    }
    setBusy(true)
    setErrorMsg(null)
    setFeedback(null)
    try {
      const res = await runaApi.loginAccount({
        username: loginUser.trim(),
        password: loginPass,
      })
      setAuthToken(res.access_token)
      setLoginPass('')
      await onAccountChanged(res.account)
      await refreshData()
      setFeedback(`已登录并切换至账号「${res.account.display_name}」`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '登录失败')
    } finally {
      setBusy(false)
    }
  }

  const handleRegister = async () => {
    if (!regUser.trim() || !regPass.trim()) {
      setErrorMsg('请填写用户名和至少 4 位密码')
      return
    }
    setBusy(true)
    setErrorMsg(null)
    setFeedback(null)
    try {
      const res = await runaApi.registerAccount({
        username: regUser.trim(),
        password: regPass,
        display_name: regDisplay.trim() || regUser.trim(),
        wecom_user_id: regWecomUid.trim() || undefined,
        wechat_wxid: regWxid.trim() || undefined,
      })
      setAuthToken(res.access_token)
      setRegUser('')
      setRegDisplay('')
      setRegPass('')
      setRegWecomUid('')
      setRegWxid('')
      await onAccountChanged(res.account)
      await refreshData()
      setTab('switch')
      setFeedback(`已创建并切换至新账号「${res.account.display_name}」（对话、记忆与任务已独立隔离）`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '注册失败')
    } finally {
      setBusy(false)
    }
  }

  const handleSwitchAccount = async (acc: AccountProfile) => {
    setBusy(true)
    setErrorMsg(null)
    setFeedback(null)
    try {
      const res = await runaApi.switchAccount(acc.id)
      setAuthToken(res.access_token)
      await onAccountChanged(res.account)
      await refreshData()
      setFeedback(`已切换至「${res.account.display_name}」`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '切换失败，请使用目标账号密码登录')
    } finally {
      setBusy(false)
    }
  }

  const handleResetToOwner = async () => {
    setBusy(true)
    setErrorMsg(null)
    try {
      setAuthToken(null)
      const me = await runaApi.getMyAccount()
      await onAccountChanged(me.account)
      await refreshData()
      setFeedback('已退出当前成员会话，返回默认主控账号')
    } finally {
      setBusy(false)
    }
  }

  const handleDeleteAccount = async (acc: AccountProfile) => {
    setBusy(true)
    setErrorMsg(null)
    try {
      await runaApi.deleteAccount(acc.id)
      await refreshData()
      setFeedback(`已删除账号「${acc.display_name}」`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '删除失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className="overlay-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        id="modal-account-switcher"
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Runa 多账号管理与切换"
      >
        <div className="modal-header">
          <div>
            <h2 className="text-view-title">Runa 多账号体系与隔离工作区</h2>
            <p className="text-meta">
              每个账号拥有独立的对话流、多轮记忆、长期偏好、任务账本与 12306/携程/亚朵隔离登录态
            </p>
          </div>
          <button
            type="button"
            className="wechat-collapse-btn"
            onClick={onClose}
            aria-label="关闭账号管理弹窗"
          >
            <X size={18} />
          </button>
        </div>

        <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {current && (
            <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span className="text-card-title">
                  <Users size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                  当前账号：{current.display_name}（@{current.username}）
                </span>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <StatusBadge status={current.role === 'OWNER' ? 'AUTHORIZED' : 'CONNECTED'} />
                  {hasStoredToken && current.id !== 'acc_owner_default' && (
                    <button
                      type="button"
                      className="btn btn-sm btn-subtle"
                      disabled={busy}
                      onClick={() => void handleResetToOwner()}
                    >
                      切回主控号
                    </button>
                  )}
                </div>
              </div>
              <div className="text-meta mono-tabular">
                会话空间：{current.default_conversation_id} · 绑定微信通道：{current.bindings_count} 个 · 短期记忆：
                {meInfo?.memory?.short_term_turn_count ?? 0} 轮 · 长期偏好：
                {meInfo?.memory?.preferences?.length ?? 0} 条
              </div>
            </div>
          )}

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className={`btn btn-sm ${tab === 'switch' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setTab('switch')}
            >
              <LogIn size={13} />
              <span>账号切换 / 登录</span>
            </button>
            <button
              type="button"
              className={`btn btn-sm ${tab === 'register' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setTab('register')}
            >
              <UserPlus size={13} />
              <span>注册新账号</span>
            </button>
            <button
              type="button"
              className={`btn btn-sm ${tab === 'isolation' ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setTab('isolation')}
            >
              <ShieldCheck size={13} />
              <span>平台登录态隔离</span>
            </button>
          </div>

          {tab === 'switch' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {accounts.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div className="text-meta" style={{ fontWeight: 600 }}>
                    已有账号列表（{accounts.length} 个）
                  </div>
                  {accounts.map((acc) => {
                    const isCurrent = acc.id === current?.id
                    return (
                      <div
                        key={acc.id}
                        className="subtle-block"
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 10,
                          borderColor: isCurrent ? 'var(--jade-500)' : undefined,
                        }}
                      >
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                          <span className="text-card-title">
                            {acc.display_name}
                            <span className="text-meta mono-tabular" style={{ marginLeft: 6 }}>
                              @{acc.username} · {acc.role === 'OWNER' ? '主控' : '成员'}
                            </span>
                          </span>
                          <span className="text-meta mono-tabular">
                            会话：{acc.default_conversation_id} · 已绑微信号：{acc.bindings_count}
                          </span>
                        </div>
                        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                          {isCurrent ? (
                            <span className="text-meta ink-jade" style={{ fontWeight: 600 }}>
                              <CheckCircle2 size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />
                              当前使用
                            </span>
                          ) : (
                            <button
                              type="button"
                              className="btn btn-sm btn-secondary"
                              disabled={busy}
                              onClick={() => void handleSwitchAccount(acc)}
                            >
                              切换进入
                            </button>
                          )}
                          {isOwner && acc.id !== 'acc_owner_default' && !isCurrent && (
                            <button
                              type="button"
                              className="btn btn-sm btn-subtle"
                              disabled={busy}
                              onClick={() => void handleDeleteAccount(acc)}
                              aria-label={`删除账号 ${acc.display_name}`}
                            >
                              <Trash2 size={13} />
                            </button>
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}

              <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div className="text-meta" style={{ fontWeight: 600 }}>
                  <KeyRound size={13} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                  使用账号密码登录（默认主控号：owner / runa123456）
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  <input
                    type="text"
                    className="input-control"
                    placeholder="用户名（如 owner / alice）"
                    value={loginUser}
                    onChange={(e) => setLoginUser(e.target.value)}
                  />
                  <input
                    type="password"
                    className="input-control"
                    placeholder="登录密码"
                    value={loginPass}
                    onChange={(e) => setLoginPass(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') void handleLogin()
                    }}
                  />
                </div>
                <div>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={busy}
                    onClick={() => void handleLogin()}
                  >
                    <LogIn size={13} />
                    <span>{busy ? '登录中...' : '登录并切换工作区'}</span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {tab === 'register' && (
            <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div className="form-field">
                  <label className="form-label">用户名（必填，2~40位）</label>
                  <input
                    type="text"
                    className="input-control"
                    placeholder="如 alice / zhangsan"
                    value={regUser}
                    onChange={(e) => setRegUser(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label">显示昵称</label>
                  <input
                    type="text"
                    className="input-control"
                    placeholder="如 张三 / 工作号"
                    value={regDisplay}
                    onChange={(e) => setRegDisplay(e.target.value)}
                  />
                </div>
              </div>

              <div className="form-field">
                <label className="form-label">登录密码（必填，至少4位）</label>
                <input
                  type="password"
                  className="input-control"
                  placeholder="设置该账号独立登录密码"
                  value={regPass}
                  onChange={(e) => setRegPass(e.target.value)}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <div className="form-field">
                  <label className="form-label">绑定企业微信 UserID（可选）</label>
                  <input
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="如 ZhangSan"
                    value={regWecomUid}
                    onChange={(e) => setRegWecomUid(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label className="form-label">绑定个人微信号 wxid（可选）</label>
                  <input
                    type="text"
                    className="input-control mono-tabular"
                    placeholder="如 wxid_alice_02"
                    value={regWxid}
                    onChange={(e) => setRegWxid(e.target.value)}
                  />
                </div>
              </div>

              <div>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => void handleRegister()}
                >
                  <Plus size={14} />
                  <span>{busy ? '创建中...' : '创建独立账号并立即切换'}</span>
                </button>
              </div>
            </div>
          )}

          {tab === 'isolation' && (
            <div className="subtle-block" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div className="text-card-title">当前账号专属平台隔离目录（12306 / 携程 / 飞猪 / 美团 / 亚朵）</div>
              <div className="text-meta mono-tabular">
                隔离目录：{meInfo?.browser_profiles?.profiles_dir || '~/.runa/profiles'}
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {Object.entries(meInfo?.browser_profiles?.profiles || {}).map(([plat, ok]) => (
                  <span
                    key={plat}
                    className="text-meta mono-tabular"
                    style={{
                      padding: '4px 8px',
                      borderRadius: 6,
                      background: ok ? 'rgba(16,185,129,0.12)' : 'rgba(148,163,184,0.15)',
                      color: ok ? 'var(--jade-700)' : 'var(--ink-secondary)',
                    }}
                  >
                    {plat.toUpperCase()}: {ok ? '已授权' : '未登录'}
                  </span>
                ))}
              </div>
              <div className="text-meta mono-tabular" style={{ opacity: 0.85 }}>
                初始化当前账号独立平台登录态命令：
                <br />
                <code>
                  python scripts/login_platform.py --platform all
                  {current && current.id !== 'acc_owner_default' ? ` --account ${current.id}` : ''}
                </code>
              </div>
              <div>
                <button
                  type="button"
                  className="btn btn-sm btn-secondary"
                  onClick={() => {
                    onClose()
                    onOpenGatewayModal()
                  }}
                >
                  去管理多微信号 / 企微成员绑定 →
                </button>
              </div>
            </div>
          )}

          {feedback && (
            <div className="subtle-block text-meta" style={{ color: 'var(--jade-700)', fontWeight: 600 }}>
              {feedback}
            </div>
          )}
          {errorMsg && (
            <div className="subtle-block text-meta" style={{ color: 'var(--crimson-600)', fontWeight: 600 }}>
              {errorMsg}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
