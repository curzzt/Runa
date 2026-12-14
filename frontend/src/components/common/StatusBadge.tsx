import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { badgeVariantForStatus, shortHash } from '../../utils/format'
import { translateEnum } from '../../utils/i18n'

interface StatusBadgeProps {
  status: string | null | undefined
  label?: string
  className?: string
}

export function StatusBadge({ status, label, className = '' }: StatusBadgeProps) {
  const raw = (status ?? 'UNKNOWN').toUpperCase()
  const variant = badgeVariantForStatus(raw)
  const display = translateEnum(label ?? raw)

  return (
    <span className={`semantic-badge semantic-badge--${variant} ${className}`.trim()}>
      <span className={`badge-dot badge-dot--${variant}`} aria-hidden="true" />
      <span>{display}</span>
    </span>
  )
}

interface HashChipProps {
  value: string | null | undefined
  prefix?: string
  head?: number
  tail?: number
}

export function HashChip({ value, prefix, head = 10, tail = 6 }: HashChipProps) {
  const [copied, setCopied] = useState(false)

  if (!value) {
    return <span className="hash-chip mono-tabular">—</span>
  }

  const normalized =
    prefix && !value.startsWith(prefix) ? `${prefix}${value}` : value

  const handleCopy = () => {
    if (navigator?.clipboard?.writeText) {
      void navigator.clipboard.writeText(value)
    }
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1200)
  }

  return (
    <button
      type="button"
      className="hash-chip mono-tabular"
      onClick={handleCopy}
      title={`点击复制完整摘要: ${value}`}
    >
      <span>{shortHash(normalized, head, tail)}</span>
      {copied ? <Check size={11} /> : <Copy size={11} />}
    </button>
  )
}
