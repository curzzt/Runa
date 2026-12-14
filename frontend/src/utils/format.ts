export function toNum(val: number | string | null | undefined): number | null {
  if (val === null || val === undefined || val === '') {
    return null
  }
  const parsed = typeof val === 'number' ? val : Number(val)
  return Number.isFinite(parsed) ? parsed : null
}

/**
 * 诚实渲染金额：缺失值绝不编造 0，统一输出等宽 —
 */
export function formatCny(
  val: number | string | null | undefined,
  includeSymbol = true,
): string {
  const num = toNum(val)
  if (num === null) {
    return '—'
  }
  const formatted = num.toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
  return includeSymbol ? `¥ ${formatted}` : formatted
}

export function shortHash(
  raw: string | null | undefined,
  head = 10,
  tail = 6,
): string {
  if (!raw) {
    return '—'
  }
  const clean = String(raw)
  if (clean.length <= head + tail + 3) {
    return clean
  }
  return `${clean.slice(0, head)}...${clean.slice(-tail)}`
}

export function formatIsoTime(iso: string | null | undefined): string {
  if (!iso) {
    return '—'
  }
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) {
      return String(iso)
    }
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(
      d.getHours(),
    )}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  } catch {
    return String(iso)
  }
}

export function formatShortClock(iso: string | null | undefined): string {
  if (!iso) {
    return ''
  }
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) {
      return ''
    }
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  } catch {
    return ''
  }
}

export function formatRelativeAge(
  iso: string | null | undefined,
  nowMs: number = Date.now(),
): string {
  if (!iso) {
    return '—'
  }
  const ts = new Date(iso).getTime()
  if (Number.isNaN(ts)) {
    return '刚刚'
  }
  const diffSec = Math.max(0, Math.floor((nowMs - ts) / 1000))
  if (diffSec < 5) return '刚刚'
  if (diffSec < 60) return `${diffSec} 秒前`
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`
  return `${Math.floor(diffSec / 86400)} 天前`
}

export function computeCountdown(
  expiresAt: string | null | undefined,
  nowMs: number,
): {
  text: string
  remainingSec: number
  isExpired: boolean
  isUrgent: boolean
} {
  if (!expiresAt) {
    return { text: '14:59', remainingSec: 899, isExpired: false, isUrgent: false }
  }
  const expMs = new Date(expiresAt).getTime()
  if (Number.isNaN(expMs)) {
    return { text: '14:59', remainingSec: 899, isExpired: false, isUrgent: false }
  }
  const remainingSec = Math.max(0, Math.floor((expMs - nowMs) / 1000))
  if (remainingSec <= 0) {
    return { text: '00:00', remainingSec: 0, isExpired: true, isUrgent: true }
  }
  const mins = Math.floor(remainingSec / 60)
  const secs = remainingSec % 60
  const text = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
  return {
    text,
    remainingSec,
    isExpired: false,
    isUrgent: remainingSec < 60,
  }
}

export function platformDisplayName(platform: string | null | undefined): string {
  const key = (platform ?? '').toLowerCase()
  switch (key) {
    case '12306':
      return '铁路 12306'
    case 'ctrip':
      return '携程旅行'
    case 'fliggy':
      return '飞猪旅行'
    case 'meituan':
      return '美团酒店'
    case 'atour':
      return '亚朵官方'
    case 'qunar':
      return '去哪儿网'
    case 'live_web':
    case 'web':
      return '实时网页探测源'
    default:
      return platform || '其他来源'
  }
}

export function accessTierBadge(tier: string | null | undefined): {
  label: string
  isAuth: boolean
} {
  const key = (tier ?? '').toUpperCase()
  if (key.includes('AUTH') || key.includes('TIER3') || key.includes('L3') || key.includes('SESSION')) {
    return { label: '三级·授权会话', isAuth: true }
  }
  if (key.includes('WEB') || key.includes('PLAYWRIGHT') || key.includes('TIER2') || key.includes('L2')) {
    return { label: '二级·确定性网页', isAuth: false }
  }
  return { label: '一级·官方接口', isAuth: false }
}

export function badgeVariantForStatus(
  status: string | null | undefined,
): 'jade' | 'amber' | 'cobalt' | 'cinnabar' | 'stone' {
  const s = (status ?? '').toUpperCase()
  if (
    s === 'VERIFIED' ||
    s === 'SUCCEEDED' ||
    s === 'AUTHORIZED' ||
    s === 'APPROVED' ||
    s === 'CONFIRMED' ||
    s === 'CONSUMED' ||
    s === 'ACTIVE' ||
    s === 'ALLOW' ||
    s === 'SAFE' ||
    s === 'PAID_VERIFIED' ||
    s === 'CONNECTED'
  ) {
    return 'jade'
  }
  if (
    s === 'WAITING_APPROVAL' ||
    s === 'WAITING_HUMAN' ||
    s === 'PENDING' ||
    s === 'BLOCKED_APPROVAL' ||
    s === 'BLOCKED_HUMAN' ||
    s === 'STALE' ||
    s === 'EXPIRED' ||
    s === 'SESSION_EXPIRED' ||
    s === 'LOCKED_CAPTCHA' ||
    s === 'PARTIAL' ||
    s === 'TRIGGERED' ||
    s === 'REQUIRE_APPROVAL' ||
    s === 'REQUIRE_HUMAN' ||
    s === 'WARN'
  ) {
    return 'amber'
  }
  if (
    s === 'EXECUTING' ||
    s === 'PLANNING' ||
    s === 'VERIFYING' ||
    s === 'RECONCILING' ||
    s === 'UNKNOWN_OUTCOME' ||
    s === 'RUNNING' ||
    s === 'INITIATED' ||
    s === 'RECONCILED'
  ) {
    return 'cobalt'
  }
  if (
    s === 'BLOCKED' ||
    s === 'BLOCK' ||
    s === 'FAILED' ||
    s === 'FAILED_NOT_CREATED' ||
    s === 'REJECTED' ||
    s === 'INVALIDATED_PARAM_DRIFT' ||
    s === 'CRITICAL' ||
    s === 'HIGH' ||
    s === 'REVOKED'
  ) {
    return 'cinnabar'
  }
  return 'stone'
}
