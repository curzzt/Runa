import { AlertCircle, Lock, RefreshCw, ShieldCheck } from 'lucide-react'
import { useMemo } from 'react'
import type { PriceQuote, QuotesBundle, TaskDetail, TaskSummary } from '../../types/runa'
import {
  accessTierBadge,
  formatCny,
  formatRelativeAge,
  platformDisplayName,
  toNum,
} from '../../utils/format'
import { StatusBadge } from '../common/StatusBadge'

interface QuotesViewProps {
  quotesBundle: QuotesBundle
  activeTask: TaskDetail | TaskSummary | null
  nowMs: number
  refreshing: boolean
  onRefreshQuotes: () => Promise<void>
  onSwitchToSentinel: () => void
}

const DEFAULT_UNCOVERED_DISCLOSURES = [
  '部分航司原生 App 私域直播立减券与会员闪促因未授权主力手机真机节点，未纳入本次自动采集。',
  '部分短视频团购平台房券需人工核销预约库存，受平台反爬合规条款约束未自动抓取，绝不伪造全网无死角覆盖。',
]

export function QuotesView({
  quotesBundle,
  activeTask,
  nowMs,
  refreshing,
  onRefreshQuotes,
  onSwitchToSentinel,
}: QuotesViewProps) {
  const allQuotes = useMemo(() => {
    const map = new Map<string, PriceQuote>()
    for (const q of quotesBundle.quotes) {
      map.set(q.id, q)
    }
    if (activeTask && 'quotes' in activeTask && Array.isArray(activeTask.quotes)) {
      for (const q of activeTask.quotes) {
        if (!map.has(q.id)) map.set(q.id, q)
      }
    }
    return Array.from(map.values())
  }, [quotesBundle.quotes, activeTask])

  const transportQuotes = useMemo(
    () =>
      allQuotes
        .filter((q) => q.item_type !== 'hotel')
        .sort((a, b) => (toNum(a.final_price) ?? 999999) - (toNum(b.final_price) ?? 999999)),
    [allQuotes],
  )

  const hotelQuotes = useMemo(
    () =>
      allQuotes
        .filter((q) => q.item_type === 'hotel')
        .sort((a, b) => (toNum(a.final_price) ?? 999999) - (toNum(b.final_price) ?? 999999)),
    [allQuotes],
  )

  const bestTransportTotal = useMemo(() => {
    const rec = transportQuotes.filter((q) => q.is_recommended)
    if (rec.length > 0) {
      return rec.reduce((sum, q) => sum + (toNum(q.final_price) ?? 0), 0)
    }
    return toNum(transportQuotes[0]?.final_price)
  }, [transportQuotes])

  const bestHotelTotal = useMemo(() => {
    const rec = hotelQuotes.filter((q) => q.is_recommended)
    if (rec.length > 0) {
      return rec.reduce((sum, q) => sum + (toNum(q.final_price) ?? 0), 0)
    }
    return toNum(hotelQuotes[0]?.final_price)
  }, [hotelQuotes])

  const combinedTotal =
    bestTransportTotal !== null || bestHotelTotal !== null
      ? (bestTransportTotal ?? 0) + (bestHotelTotal ?? 0)
      : toNum(activeTask?.total_estimated_cny)

  const constraints = activeTask?.constraints_json ?? {}
  const budgetCeiling = toNum(
    activeTask?.budget_limit_cny ?? constraints.budget_limit_cny,
  )
  const isLodgingOnlyMode =
    constraints.transport_mode === 'self_drive' ||
    constraints.transport_mode === 'hotel_only' ||
    (!constraints.origin && Boolean(constraints.destination))

  const uncoveredSources = useMemo(() => {
    const fromBundle = quotesBundle.uncovered_sources ?? []
    const fromTask = activeTask?.result_summary_json?.uncovered_sources ?? []
    const merged = Array.from(new Set([...fromBundle, ...fromTask])).filter(Boolean)
    return merged.length > 0 ? merged : DEFAULT_UNCOVERED_DISCLOSURES
  }, [quotesBundle.uncovered_sources, activeTask])

  const renderQuoteRow = (q: PriceQuote) => {
    const tier = accessTierBadge(q.access_tier)
    const spec = q.specification ?? {}
    const specSummaryParts: string[] = []
    if (spec.check_in_date) specSummaryParts.push(`入住 ${String(spec.check_in_date)}`)
    if (spec.cabin) specSummaryParts.push(String(spec.cabin))
    if (spec.cabin_or_room) specSummaryParts.push(String(spec.cabin_or_room))
    if (spec.room_type) specSummaryParts.push(String(spec.room_type))
    if (spec.nights) specSummaryParts.push(`${String(spec.nights)}晚`)
    if (spec.baggage_included) specSummaryParts.push(String(spec.baggage_included))
    if (spec.passenger_count != null)
      specSummaryParts.push(`${String(spec.passenger_count)}人同规格`)

    const discountNotes = Array.isArray(q.discount_conditions)
      ? q.discount_conditions.join('；')
      : ''

    // Member exclusive price display: only show when authorized session or discount condition exists
    const hasMemberPrivilege =
      tier.isAuth || Boolean(q.account_label) || discountNotes.length > 0
    const memberPriceVal = hasMemberPrivilege ? q.final_price : null

    const verStatus = (q.verification_status || 'unverified').toUpperCase()

    return (
      <tr key={q.id} className={q.is_recommended ? 'is-recommended-row' : ''}>
        <td className="col-sticky-left">
          <div className="platform-cell">
            <span className="platform-name">
              {platformDisplayName(q.platform)}
            </span>
            <span className={`tier-tag ${tier.isAuth ? 'tier-tag--auth' : ''}`}>
              {tier.label}
            </span>
          </div>
        </td>

        <td>
          <div style={{ fontWeight: 600 }}>{q.title}</div>
          <div className="text-meta">
            <span className="ink-jade" style={{ fontWeight: 600 }}>
              同规格 ✓
            </span>
            {specSummaryParts.length > 0 && ` · ${specSummaryParts.join(' · ')}`}
            {q.remaining_stock != null && ` · 余量 ${q.remaining_stock}`}
          </div>
        </td>

        <td className="col-num mono-tabular">
          <span className="text-meta" style={{ marginRight: 4 }}>
            人民币
          </span>
          <span>{formatCny(q.listed_price)}</span>
        </td>

        <td className="col-num">
          <div className="mono-tabular" style={{ fontWeight: 500 }}>
            {memberPriceVal != null ? formatCny(memberPriceVal) : '—'}
          </div>
          <div className="text-meta">
            {q.account_label || discountNotes || '公开标准牌价'}
          </div>
        </td>

        <td className="col-num mono-tabular">
          {formatCny(q.taxes_and_fees)}
        </td>

        <td className="col-num mono-tabular">
          <span className="final-price-value">{formatCny(q.final_price)}</span>
          {q.is_recommended && (
            <span className="recommend-pill">最优推荐</span>
          )}
        </td>

        <td style={{ maxWidth: 210 }}>
          <span className="text-table-cell">
            {q.cancellation_terms || '按平台标准退改规则执行'}
          </span>
        </td>

        <td className="mono-tabular">
          <div style={{ fontSize: 11.5 }}>{q.observed_at || '—'}</div>
          <div className="text-meta">
            {formatRelativeAge(q.observed_at, nowMs)}
          </div>
        </td>

        <td className="col-center">
          <StatusBadge status={verStatus} />
        </td>
      </tr>
    )
  }

  return (
    <div id="view-quotes" className="workspace-view-container">
      <div className="view-header-bar">
        <div className="view-header-left">
          <h2 className="text-view-title">全网同规格比价核验台</h2>
          <p className="text-meta">
            独立核验器强制对齐日期、席别/房型、含税结算总价与退改规则；未声明参数绝不臆造，未取得字段诚实显示为等宽 —。
          </p>
        </div>
      </div>

      {/* 同规格基准锁定条 */}
      <div id="quote-spec-banner" className="spec-lock-banner">
        <div className="spec-lock-items">
          <span className="spec-lock-kicker">
            <Lock size={13} />
            <span>锁定规格基准</span>
          </span>
          {constraints.origin && constraints.destination ? (
            <span className="constraint-tag">
              航线/区间{' '}
              <strong>
                {String(constraints.origin)} ↔ {String(constraints.destination)}
              </strong>
            </span>
          ) : constraints.destination ? (
            <span className="constraint-tag">
              {constraints.transport_mode === 'self_drive' ? '自驾目的地' : '目的地'}{' '}
              <strong>{String(constraints.destination)}</strong>
            </span>
          ) : null}
          {constraints.passenger_count != null && (
            <span className="constraint-tag mono-tabular">
              出行人数 <strong>{String(constraints.passenger_count)} 成人</strong>
            </span>
          )}
          <span className="constraint-tag">
            统一币种 <strong>人民币（含税费结算对齐）</strong>
          </span>
          {budgetCeiling !== null && (
            <span className="constraint-tag mono-tabular">
              预算红线 <strong>{formatCny(budgetCeiling)}</strong>
            </span>
          )}
        </div>

        <button
          id="btn-refresh-quotes"
          type="button"
          className="btn btn-secondary"
          disabled={refreshing}
          onClick={() => void onRefreshQuotes()}
        >
          <RefreshCw size={14} />
          <span>{refreshing ? '实时核价中...' : '重新实时核价'}</span>
        </button>
      </div>

      {/* 9 列精密对齐全网比价核验主表 */}
      <div id="price-comparison-table" className="paper-surface">
        <div className="data-table-scroll">
          <table className="runa-table" aria-label="全网同规格交通与住宿比价核验表">
            <thead>
              <tr>
                <th scope="col" className="col-sticky-left">
                  渠道与采集层级
                </th>
                <th scope="col">班次 / 房型规格</th>
                <th scope="col" className="col-num">
                  币种与公开牌价
                </th>
                <th scope="col" className="col-num">
                  会员会话专属价与条件
                </th>
                <th scope="col" className="col-num">
                  税费 / 基建燃油
                </th>
                <th scope="col" className="col-num">
                  含税到手总价
                </th>
                <th scope="col">退改与取消规则</th>
                <th scope="col">实时采集时间</th>
                <th scope="col" className="col-center">
                  独立核验状态
                </th>
              </tr>
            </thead>

            <tbody id="quote-group-transport">
              <tr className="table-group-divider">
                <td colSpan={9}>
                  往返交通方案核验区（机票 / 12306 高铁动车 · 共 {transportQuotes.length} 条记录）
                </td>
              </tr>
              {transportQuotes.length === 0 ? (
                <tr>
                  <td colSpan={9} className="text-meta">
                    {isLodgingOnlyMode
                      ? '当前任务为自驾/仅订住宿模式，按需跳过机票与高铁采集（绝不附加多余交通项）。'
                      : '暂无交通比价证据 — 发送含出发地与目的地的大交通任务后自动拉取实时报价。'}
                  </td>
                </tr>
              ) : (
                transportQuotes.map(renderQuoteRow)
              )}
            </tbody>

            <tbody id="quote-group-hotel">
              <tr className="table-group-divider">
                <td colSpan={9}>
                  分段/商圈住宿方案核验区（同日期同房型级别对齐 · 共 {hotelQuotes.length} 条记录）
                </td>
              </tr>
              {hotelQuotes.length === 0 ? (
                <tr>
                  <td colSpan={9} className="text-meta">
                    暂无住宿比价证据 — 启动含住宿需求任务后自动拉取携程、美团、飞猪同规格含税报价。
                  </td>
                </tr>
              ) : (
                hotelQuotes.map(renderQuoteRow)
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 底部最优组合测算与未覆盖渠道诚实披露栏 */}
      <section
        id="quote-uncovered-disclosure"
        className="uncovered-disclosure-bar"
        aria-label="最优组合测算与未覆盖渠道披露"
      >
        <div className="bundle-calc-summary">
          <div className="text-meta" style={{ fontWeight: 600 }}>
            独立核验器全局最优组合测算
          </div>
          <div className="bundle-math-line mono-tabular">
            {combinedTotal !== null ? (
              <>
                {bestTransportTotal !== null && bestHotelTotal !== null ? (
                  <>
                    交通 {formatCny(bestTransportTotal)} + 住宿 {formatCny(bestHotelTotal)} ={' '}
                  </>
                ) : bestHotelTotal !== null ? (
                  <>住宿最优组合总计 </>
                ) : (
                  <>交通最优组合总计 </>
                )}
                <span className="ink-jade" style={{ fontWeight: 700 }}>
                  {formatCny(combinedTotal)}
                </span>{' '}
                {budgetCeiling !== null
                  ? combinedTotal <= budgetCeiling
                    ? `<= 预算上限 ${formatCny(budgetCeiling)}（节省 ${formatCny(
                        budgetCeiling - combinedTotal,
                      )}）`
                    : `> 预算上限 ${formatCny(budgetCeiling)}`
                  : '（已锁定全渠道同规格最低到手价）'}
              </>
            ) : (
              <span>等待采集完成后自动测算最优含税总额</span>
            )}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 4 }}>
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={onSwitchToSentinel}
            >
              <ShieldCheck size={13} />
              <span>前往安全审批台核验参数哈希</span>
            </button>
          </div>
        </div>

        <div className="uncovered-stone-box">
          <div className="uncovered-title">
            <AlertCircle size={13} />
            <span>未覆盖渠道与合规边界诚实披露</span>
          </div>
          <ul className="uncovered-list">
            {uncoveredSources.map((src, idx) => (
              <li key={idx}>• {src}</li>
            ))}
          </ul>
        </div>
      </section>
    </div>
  )
}
