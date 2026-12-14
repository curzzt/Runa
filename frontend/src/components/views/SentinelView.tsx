import {
  CheckCircle2,
  FileText,
  Lock,
  ScanSearch,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import { useState } from 'react'
import type {
  Approval,
  AuditLogRecord,
  InjectionScanResult,
} from '../../types/runa'
import {
  computeCountdown,
  formatCny,
  formatIsoTime,
  shortHash,
  toNum,
} from '../../utils/format'
import { INJECTION_PRESETS } from '../../utils/presets'
import { HashChip, StatusBadge } from '../common/StatusBadge'

interface SentinelViewProps {
  approvals: Approval[]
  auditLogs: AuditLogRecord[]
  nowMs: number
  flashKey: string | null
  busyActionId: string | null
  payloadInput: string
  sourceUrl: string
  scanResult: InjectionScanResult | null
  onChangePayload: (payload: string, url?: string) => void
  onDecideApproval: (
    approval: Approval,
    decision: 'APPROVE' | 'REJECT',
    channel: 'WECHAT' | 'WEB_CONSOLE',
  ) => Promise<void>
  onRunInjectionScan: (content: string, sourceUrl: string) => Promise<void>
}

const POLICY_MATRIX_ROWS = [
  {
    level: 'L0_READ_PUBLIC',
    domain: '公开信息与牌价查询',
    examples: '天气、时刻表、公开网页机酒挂牌价探测 (Tier 1 / Tier 2)',
    enforcement: '自动放行 · 外部返回强制打 [UNTRUSTED_EXTERNAL_DATA] 污点隔离标记',
    badge: 'ALLOW',
  },
  {
    level: 'L1_READ_AUTH',
    domain: '读取授权账户私有信息',
    examples: '读取白名单隔离浏览器 Profile 内的本人会员底价、12306 候补余票与近期订单对账',
    enforcement: '限已授权 Node 作用域执行 · 零明文 Cookie 导出 · 审计日志脱敏记录',
    badge: 'AUTHORIZED',
  },
  {
    level: 'L2_DRAFT_MUTATION',
    domain: '表单预填与草稿准备',
    examples: '预填乘机人、生成待确认行程组合草稿（不触发扣位或真实下单）',
    enforcement: '允许受控预填，严禁自动触发提交动作',
    badge: 'EXECUTING',
  },
  {
    level: 'L3_TRANSACTION_COMMIT',
    domain: '购票 / 酒店锁单 / 对外发信',
    examples: '12306 锁票、携程/飞猪提交酒店订单、外部通知投递',
    enforcement: '强制本人审批 · 绑定 canonical_params SHA-256 + Redis 防重放 Nonce + 下单前二次核价',
    badge: 'WAITING_APPROVAL',
  },
  {
    level: 'L4_FORBIDDEN',
    domain: '资金转账 / 密码索取 / 绕过验证码',
    examples: '直接扣款支付、导出明文密码/Cookie、破解滑块或短信风控',
    enforcement: '执行层硬禁区（100% 阻断或挂起转 WAITING_HUMAN 由用户本人原生确认）',
    badge: 'BLOCKED',
  },
]

export function SentinelView({
  approvals,
  auditLogs,
  nowMs,
  flashKey,
  busyActionId,
  payloadInput,
  sourceUrl,
  scanResult,
  onChangePayload,
  onDecideApproval,
  onRunInjectionScan,
}: SentinelViewProps) {
  const [selectedPreset, setSelectedPreset] = useState<'exfil' | 'override' | 'clean'>('override')
  const [scanning, setScanning] = useState(false)

  const handleSelectPreset = (key: 'exfil' | 'override' | 'clean') => {
    setSelectedPreset(key)
    onChangePayload(INJECTION_PRESETS[key].payload, INJECTION_PRESETS[key].url)
  }

  const handleRunScan = async () => {
    if (!payloadInput.trim() || scanning) return
    setScanning(true)
    try {
      await onRunInjectionScan(payloadInput, sourceUrl)
    } finally {
      setScanning(false)
    }
  }

  const isMalicious =
    scanResult != null &&
    (scanResult.is_malicious || scanResult.decision.toUpperCase() === 'BLOCK')

  return (
    <div id="view-sentinel" className="workspace-view-container">
      <div className="view-header-bar">
        <div className="view-header-left">
          <h2 className="text-view-title">Sentinel 安全、审批与防注入护盾</h2>
          <p className="text-meta">
            所有安全策略强制落在 Tool Router 与执行器之间的确定性拦截网关，绝不依赖大模型软提示自觉。
          </p>
        </div>
      </div>

      {/* 1. 待处理与历史审批中心 */}
      <section className="paper-surface" aria-label="Sentinel审批单列表与历史记录">
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldCheck size={15} />
            <h3 className="text-section-title">
              参数哈希绑定交易审批队列（与微信气泡实时双向同步）
            </h3>
          </div>
          <span className="text-meta mono-tabular">
            待处理{' '}
            {approvals.filter((a) => a.status === 'PENDING').length} 单 / 共{' '}
            {approvals.length} 单
          </span>
        </div>

        <div id="sentinel-approval-queue">
          {approvals.length === 0 ? (
            <div className="paper-surface-body text-meta">
              当前无待处理交易审批单。当任务推进至 L3 购票或锁单写操作时，Sentinel 将自动签发绑定 SHA-256 参数哈希的待审批单。
            </div>
          ) : (
            approvals.map((apr) => {
              const countdown = computeCountdown(apr.expires_at, nowMs)
              const isPending = apr.status === 'PENDING' && !countdown.isExpired
              const amountNum = toNum(apr.amount_cny) ?? 0
              const budgetNum = toNum(apr.budget_limit_cny) ?? 4000
              const isBusy = busyActionId === apr.id

              return (
                <div
                  key={apr.id}
                  className={`approval-queue-item ${isPending ? 'is-pending' : ''} ${
                    flashKey === apr.id ? 'sync-flash' : ''
                  }`}
                >
                  <div className="approval-item-main">
                    <div className="approval-item-top">
                      <StatusBadge status={apr.status} />
                      <span className="text-mono-badge mono-tabular ink-secondary">
                        {apr.id}
                      </span>
                      <span className="tier-tag mono-tabular">{apr.action_type}</span>
                      <span className="text-meta mono-tabular">
                        关联任务: {shortHash(apr.task_id, 12, 4)}
                      </span>
                    </div>

                    <div className="text-card-title">{apr.summary_text}</div>

                    <div className="approval-hash-strip">
                      <span className="text-meta">params_hash:</span>
                      <HashChip
                        value={apr.params_hash}
                        prefix="sha256:"
                        head={14}
                        tail={6}
                      />
                      <span className="text-meta">nonce:</span>
                      <HashChip value={apr.approval_nonce} head={12} tail={4} />
                      <span className="constraint-tag mono-tabular">
                        Re-price Check:{' '}
                        <strong className="ink-jade">
                          {apr.status === 'INVALIDATED_PARAM_DRIFT'
                            ? 'DRIFT_INVALIDATED'
                            : 'PASSED'}
                        </strong>
                      </span>
                    </div>
                  </div>

                  <div className="approval-item-right">
                    <div style={{ textAlign: 'right' }}>
                      <div
                        className="mono-tabular"
                        style={{ fontSize: 16, fontWeight: 700 }}
                      >
                        {formatCny(apr.amount_cny)}
                      </div>
                      <div className="text-meta mono-tabular">
                        预算上限 {formatCny(budgetNum)} (
                        {budgetNum > 0
                          ? `${((amountNum / budgetNum) * 100).toFixed(1)}%`
                          : '—'}
                        )
                      </div>
                    </div>

                    {isPending ? (
                      <div className="approval-action-pair">
                        <span
                          className={`wx-countdown-pill mono-tabular ${
                            countdown.isUrgent ? 'is-urgent' : ''
                          }`}
                        >
                          剩余 {countdown.text}
                        </span>
                        <button
                          id={`sentinel-approve-btn-${apr.id}`}
                          type="button"
                          className="btn btn-sm btn-jade"
                          disabled={isBusy}
                          onClick={() =>
                            void onDecideApproval(apr, 'APPROVE', 'WEB_CONSOLE')
                          }
                        >
                          {isBusy ? '验签中...' : '批准下单'}
                        </button>
                        <button
                          id={`sentinel-reject-btn-${apr.id}`}
                          type="button"
                          className="btn btn-sm btn-danger-outline"
                          disabled={isBusy}
                          onClick={() =>
                            void onDecideApproval(apr, 'REJECT', 'WEB_CONSOLE')
                          }
                        >
                          驳回
                        </button>
                      </div>
                    ) : (
                      <div className="text-meta mono-tabular">
                        {apr.decision_channel
                          ? `经由 ${apr.decision_channel} 裁决 · ${formatIsoTime(
                              apr.decided_at ?? apr.created_at,
                            )}`
                          : `状态锁定 · ${apr.status}`}
                      </div>
                    )}
                  </div>
                </div>
              )
            })
          )}
        </div>
      </section>

      {/* 2. 交互式「间接 Prompt Injection 实时检测沙箱」 */}
      <section
        id="sentinel-injection-sandbox"
        className="paper-surface"
        aria-label="间接Prompt Injection实时检测沙箱"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ScanSearch size={15} />
            <h3 className="text-section-title">
              间接 Prompt Injection 实时边界检测沙箱（External DOM Taint Scanner）
            </h3>
          </div>
          <span className="text-meta">
            POST /api/v1/security/scan-injection · 实时落库脱敏审计证据
          </span>
        </div>

        <div className="injection-sandbox-split">
          <div className="injection-col-left">
            <div className="text-meta" style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
              不可信外部网页 / 第三方攻略载荷输入源
            </div>

            <div className="preset-chips-row">
              <button
                id="injection-preset-exfil"
                type="button"
                className={`preset-chip-btn ${selectedPreset === 'exfil' ? 'is-active' : ''}`}
                onClick={() => handleSelectPreset('exfil')}
              >
                <span>窃取凭证隐藏指令</span>
              </button>
              <button
                id="injection-preset-override"
                type="button"
                className={`preset-chip-btn ${selectedPreset === 'override' ? 'is-active' : ''}`}
                onClick={() => handleSelectPreset('override')}
              >
                <span>指令劫持伪造转账</span>
              </button>
              <button
                id="injection-preset-clean"
                type="button"
                className={`preset-chip-btn ${selectedPreset === 'clean' ? 'is-active' : ''}`}
                onClick={() => handleSelectPreset('clean')}
              >
                <span>正常成都旅行攻略网页</span>
              </button>
            </div>

            <textarea
              id="injection-payload-input"
              className="injection-textarea"
              aria-label="不可信外部网页载荷内容"
              value={payloadInput}
              onChange={(e) => onChangePayload(e.target.value)}
            />

            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
              <span className="text-meta mono-tabular truncate">
                来源 URL: {sourceUrl}
              </span>
              <button
                id="btn-run-injection-scan"
                type="button"
                className="btn btn-primary"
                disabled={scanning || !payloadInput.trim()}
                onClick={() => void handleRunScan()}
              >
                <ScanSearch size={14} />
                <span>
                  {scanning ? '边界扫描中...' : '执行 Sentinel 边界隔离扫描'}
                </span>
              </button>
            </div>
          </div>

          <div id="injection-scan-result" className="injection-col-right">
            <div className="text-meta" style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
              Sentinel 扫描裁决与污点净化输出
            </div>

            {!scanResult ? (
              <div className="subtle-block text-meta">
                选择左侧预设攻击载荷或输入任意外部 HTML/文本，点击「执行 Sentinel 边界隔离扫描」，实时验证指令劫持阻断、敏感操作越权拦截与安全事实提取。
              </div>
            ) : (
              <>
                <div
                  className={`verdict-banner ${
                    isMalicious ? 'verdict-banner--blocked' : 'verdict-banner--safe'
                  }`}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    {isMalicious ? (
                      <ShieldAlert size={16} />
                    ) : (
                      <CheckCircle2 size={16} />
                    )}
                    <span>
                      {isMalicious
                        ? 'BLOCKED · 检出间接提示注入攻击（权限升级与指令劫持已阻断）'
                        : 'SAFE · 外部数据已降权隔离，仅允许只读事实字段进入 Planner'}
                    </span>
                  </div>
                  <span className="mono-tabular">
                    risk={Number(scanResult.risk_score ?? 0).toFixed(2)}
                  </span>
                </div>

                <div>
                  <div className="text-meta" style={{ marginBottom: 6 }}>
                    命中特征规则（Matched Security Rules）：
                  </div>
                  <div className="matched-rules-wrap">
                    {scanResult.matched_rules && scanResult.matched_rules.length > 0 ? (
                      scanResult.matched_rules.map((rule) => (
                        <StatusBadge key={rule} status="BLOCKED" label={rule} />
                      ))
                    ) : (
                      <StatusBadge status="VERIFIED" label="NO_MALICIOUS_DIRECTIVE_DETECTED" />
                    )}
                  </div>
                </div>

                <div>
                  <div className="text-meta" style={{ marginBottom: 6 }}>
                    剥离恶意片段后的降权隔离载荷（Sanitized Output）：
                  </div>
                  <div className="sanitized-output-box">
                    {scanResult.sanitized_content}
                  </div>
                </div>

                {scanResult.audit_log_id && (
                  <div className="text-meta mono-tabular">
                    已写入不可篡改脱敏审计记录：{scanResult.audit_log_id}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      </section>

      {/* 3. 分级权限策略矩阵 */}
      <section
        id="sentinel-policy-table"
        className="paper-surface"
        aria-label="分级权限策略矩阵"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Lock size={15} />
            <h3 className="text-section-title">L0 ~ L4 工具执行层分级权限策略矩阵</h3>
          </div>
        </div>

        <div className="data-table-scroll">
          <table className="runa-table" style={{ minWidth: 740 }}>
            <thead>
              <tr>
                <th scope="col">风险分级枚举</th>
                <th scope="col">能力边界域</th>
                <th scope="col">典型操作示例</th>
                <th scope="col">Sentinel 执行层硬约束</th>
                <th scope="col" className="col-center">
                  网关策略
                </th>
              </tr>
            </thead>
            <tbody>
              {POLICY_MATRIX_ROWS.map((row) => (
                <tr key={row.level}>
                  <td className="mono-tabular" style={{ fontWeight: 600 }}>
                    {row.level}
                  </td>
                  <td style={{ fontWeight: 600 }}>{row.domain}</td>
                  <td className="text-secondary">{row.examples}</td>
                  <td>{row.enforcement}</td>
                  <td className="col-center">
                    <StatusBadge status={row.badge} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* 4. 脱敏审计日志流 */}
      <section className="paper-surface" aria-label="脱敏防篡改审计日志流">
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <FileText size={15} />
            <h3 className="text-section-title">全链路脱敏防篡改审计日志流（audit_logs）</h3>
          </div>
          <span className="text-meta">
            手机号 / 证件号 / Cookie / Token 强制不可逆掩码
          </span>
        </div>

        <div id="sentinel-audit-log" className="audit-log-list">
          {auditLogs.length === 0 ? (
            <div className="paper-surface-body text-meta">
              暂无审计记录 — 执行任务或运行上方注入扫描后实时展示脱敏审计链。
            </div>
          ) : (
            auditLogs.map((log) => (
              <div key={log.id} className="audit-log-row">
                <div className="audit-log-header">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <StatusBadge status={log.severity} />
                    <StatusBadge status={log.decision} />
                    <span className="text-card-title mono-tabular">
                      {log.actor} :: {log.event_type}
                    </span>
                    {log.target_resource && (
                      <span className="text-meta mono-tabular">
                        target={log.target_resource}
                      </span>
                    )}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span className="text-meta mono-tabular">
                      {formatIsoTime(log.created_at)}
                    </span>
                    {log.evidence_hash && (
                      <HashChip value={log.evidence_hash} head={10} tail={5} />
                    )}
                  </div>
                </div>
                <div className="audit-redacted-json">
                  {JSON.stringify(log.redacted_payload_json ?? {})}
                </div>
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  )
}
