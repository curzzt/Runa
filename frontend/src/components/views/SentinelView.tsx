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
import {
  formatAuditPayloadChinese,
  purifyDisplayText,
  translateEnum,
} from '../../utils/i18n'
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
    levelLabel: '零级 · 公开信息只读',
    domain: '公开信息与牌价查询',
    examples: '天气、时刻表、公开网页机酒挂牌价探测（一级 / 二级采集通道）',
    enforcement: '自动放行 · 外部返回内容强制包裹污点隔离边界，仅允许提取只读事实字段',
    badge: 'ALLOW',
  },
  {
    levelLabel: '一级 · 授权会话只读',
    domain: '读取授权账户私有信息',
    examples: '读取白名单隔离浏览器会话内的本人会员底价、12306 候补余票与近期订单对账',
    enforcement: '限已授权节点作用域执行 · 零明文凭证导出 · 审计日志强制不可逆脱敏',
    badge: 'AUTHORIZED',
  },
  {
    levelLabel: '二级 · 草稿预填准备',
    domain: '表单预填与草稿准备',
    examples: '预填乘机人、生成待确认行程组合草稿（不触发扣位或真实下单）',
    enforcement: '允许受控上下文预填，严禁自动触发任何外部提交动作',
    badge: 'EXECUTING',
  },
  {
    levelLabel: '三级 · 交易锁单提交',
    domain: '购票 / 酒店锁单 / 对外通知',
    examples: '12306 锁票、携程/飞猪提交酒店订单、外部通知消息投递',
    enforcement: '强制本人审批 · 绑定规范参数哈希 + 防重放随机数 + 下单前二次实时核价',
    badge: 'WAITING_APPROVAL',
  },
  {
    levelLabel: '四级 · 资金凭证禁区',
    domain: '资金划扣 / 密码索取 / 绕过验证码',
    examples: '直接扣款支付、聊天索取明文密码或会话凭证、绕过滑块或短信风控',
    enforcement: '执行层硬禁区（100% 拦截阻断，或安全挂起转为待人工接管由本人原生确认）',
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
          <h2 className="text-view-title">安全护盾、交易审批与防注入中心</h2>
          <p className="text-meta">
            所有安全策略强制部署在工具路由器与执行器之间的确定性拦截边界，绝不依赖大模型软提示自觉。
          </p>
        </div>
      </div>

      {/* 1. 待处理与历史审批中心 */}
      <section className="paper-surface" aria-label="交易审批单列表与历史记录">
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldCheck size={15} />
            <h3 className="text-section-title">
              参数哈希绑定交易审批队列（与微信气泡实时双向同步）
            </h3>
          </div>
          <span className="text-meta mono-tabular">
            待审批{' '}
            {
              approvals.filter(
                (a) =>
                  a.status === 'PENDING' &&
                  !computeCountdown(a.expires_at, nowMs).isExpired,
              ).length
            }{' '}
            单 / 共 {approvals.length} 单
          </span>
        </div>

        <div id="sentinel-approval-queue">
          {approvals.length === 0 ? (
            <div className="paper-surface-body text-meta">
              当前无待处理交易审批单。当任务推进至购票或锁房写操作时，安全护盾将自动签发绑定参数哈希的待审批单。
            </div>
          ) : (
            approvals.map((apr) => {
              const countdown = computeCountdown(apr.expires_at, nowMs)
              const isPending = apr.status === 'PENDING' && !countdown.isExpired
              const amountNum = toNum(apr.amount_cny) ?? 0
              const budgetNum = toNum(apr.budget_limit_cny)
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
                        单号 {apr.id}
                      </span>
                      <span className="tier-tag">{translateEnum(apr.action_type)}</span>
                      <span className="text-meta mono-tabular">
                        关联任务：{shortHash(apr.task_id, 12, 4)}
                      </span>
                    </div>

                    <div className="text-card-title">{purifyDisplayText(apr.summary_text)}</div>

                    <div className="approval-hash-strip">
                      <span className="text-meta">参数哈希：</span>
                      <HashChip
                        value={apr.params_hash}
                        prefix="sha256:"
                        head={14}
                        tail={6}
                      />
                      <span className="text-meta">防重放随机数：</span>
                      <HashChip value={apr.approval_nonce} head={12} tail={4} />
                      <span className="constraint-tag">
                        下单前二次核价：{' '}
                        <strong className="ink-jade">
                          {apr.status === 'INVALIDATED_PARAM_DRIFT'
                            ? '价格变动已换发新单'
                            : '核验通过'}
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
                        {budgetNum !== null && budgetNum > 0
                          ? `预算上限 ${formatCny(budgetNum)} (${(
                              (amountNum / budgetNum) *
                              100
                            ).toFixed(1)}%)`
                          : '仅锁待付单 · 零自动扣款'}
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
                          ? `经由${translateEnum(apr.decision_channel)}裁决 · ${formatIsoTime(
                              apr.decided_at ?? apr.created_at,
                            )}`
                          : `终态锁定 · ${translateEnum(apr.status)}`}
                      </div>
                    )}
                  </div>
                </div>
              )
            })
          )}
        </div>
      </section>

      {/* 2. 交互式「间接提示词注入实时检测沙箱」 */}
      <section
        id="sentinel-injection-sandbox"
        className="paper-surface"
        aria-label="间接提示词注入实时检测沙箱"
      >
        <div className="paper-surface-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ScanSearch size={15} />
            <h3 className="text-section-title">
              外部不可信网页防间接注入实时检测沙箱
            </h3>
          </div>
          <span className="text-meta">
            四层网页隐藏载荷剥离 · 实时落库脱敏审计证据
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
                来源网址：{sourceUrl}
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
                  {scanning ? '边界扫描中...' : '执行安全边界隔离扫描'}
                </span>
              </button>
            </div>
          </div>

          <div id="injection-scan-result" className="injection-col-right">
            <div className="text-meta" style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
              安全护盾扫描裁决与污点净化输出
            </div>

            {!scanResult ? (
              <div className="subtle-block text-meta">
                选择左侧预设攻击载荷或输入任意外部网页片段，点击「执行安全边界隔离扫描」，实时验证指令劫持阻断、敏感操作越权拦截与安全事实提取。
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
                        ? '已拦截阻断 · 检出间接提示词注入攻击（权限升级与指令劫持已阻断）'
                        : '安全隔离放行 · 外部数据已降权隔离，仅允许只读事实字段进入规划器'}
                    </span>
                  </div>
                  <span className="mono-tabular">
                    风险分值 {Number(scanResult.risk_score ?? 0).toFixed(2)}
                  </span>
                </div>

                <div>
                  <div className="text-meta" style={{ marginBottom: 6 }}>
                    命中的安全防御规则：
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
                    剥离恶意片段后的降权隔离内容：
                  </div>
                  <div className="sanitized-output-box">
                    {purifyDisplayText(scanResult.sanitized_content)}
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
            <h3 className="text-section-title">零级至四级 工具执行层分级权限策略矩阵</h3>
          </div>
        </div>

        <div className="data-table-scroll">
          <table className="runa-table" style={{ minWidth: 740 }}>
            <thead>
              <tr>
                <th scope="col">风险权限等级</th>
                <th scope="col">能力边界域</th>
                <th scope="col">典型操作示例</th>
                <th scope="col">安全护盾执行层硬约束</th>
                <th scope="col" className="col-center">
                  默认门禁策略
                </th>
              </tr>
            </thead>
            <tbody>
              {POLICY_MATRIX_ROWS.map((row) => (
                <tr key={row.levelLabel}>
                  <td style={{ fontWeight: 600, whiteSpace: 'nowrap' }}>
                    {row.levelLabel}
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
            <h3 className="text-section-title">全链路脱敏防篡改审计日志流</h3>
          </div>
          <span className="text-meta">
            手机号 / 证件号 / 会话凭证 / 接口密钥 强制不可逆掩码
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
                    <span className="text-card-title">
                      {translateEnum(log.actor)} · {translateEnum(log.event_type)}
                    </span>
                    {log.target_resource && (
                      <span className="text-meta mono-tabular">
                        作用资源：{purifyDisplayText(log.target_resource)}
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
                  {formatAuditPayloadChinese(log.redacted_payload_json)}
                </div>
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  )
}
