import type { PriceQuote } from '../types/runa'
import { toNum } from './format'

export const FEED_LIVE_EVENTS_LIMIT = 12
export const FEED_AUDIT_LOGS_LIMIT = 15

/**
 * Deduplicate price quotes by normalized (platform, title, price) while preserving
 * newest-first order (first occurrence wins) and upgrading `is_recommended` if any
 * duplicate record for the same offer was marked recommended.
 */
export function deduplicateQuotes(quotes: PriceQuote[]): PriceQuote[] {
  const seen = new Map<string, PriceQuote>()
  for (const q of quotes) {
    const platformKey = (q.platform ?? '').trim().toLowerCase()
    const titleKey = (q.title ?? '').trim()
    const priceVal = toNum(q.final_price ?? q.listed_price)
    const priceKey = priceVal !== null ? priceVal.toFixed(2) : String(q.final_price ?? q.listed_price ?? '')
    const key = `${platformKey}|${titleKey}|${priceKey}`

    const existing = seen.get(key)
    if (!existing) {
      seen.set(key, q)
    } else if (!existing.is_recommended && q.is_recommended) {
      seen.set(key, { ...existing, is_recommended: true })
    }
  }
  return Array.from(seen.values())
}
