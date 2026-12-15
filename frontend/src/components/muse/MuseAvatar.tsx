import type { MusePersonaId } from '../../types/runa'

interface MuseAvatarProps {
  persona: MusePersonaId
  size?: number
  working?: boolean
}

export const MUSE_PERSONAS: Array<{
  id: MusePersonaId
  label: string
  tagline: string
}> = [
  { id: 'marlo', label: '绿芽', tagline: '沉稳温暖 · 默认搭档' },
  { id: 'nova', label: '琥珀', tagline: '敏锐高效 · 差旅能手' },
  { id: 'cloud', label: '云朵', tagline: '轻盈柔和 · 生活管家' },
  { id: 'aura', label: '星核', tagline: '理性克制 · 深度推理' },
]

export function MuseAvatar({ persona, size = 38, working = false }: MuseAvatarProps) {
  return (
    <span
      className={`muse-avatar-wrap ${working ? 'is-working' : ''}`}
      style={{ width: size, height: size }}
      aria-hidden="true"
    >
      {persona === 'marlo' && (
        <svg viewBox="0 0 64 64" width={size} height={size}>
          <defs>
            <linearGradient id="marloBg" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#E6F5EC" />
              <stop offset="100%" stopColor="#CBEAD7" />
            </linearGradient>
            <linearGradient id="marloBody" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#46A672" />
              <stop offset="100%" stopColor="#2B8455" />
            </linearGradient>
          </defs>
          <circle cx="32" cy="32" r="31" fill="url(#marloBg)" stroke="#B6DEC6" strokeWidth="1.5" />
          {/* Little plush cactus arms */}
          <rect x="13" y="28" width="10" height="14" rx="5" fill="#359462" />
          <rect x="41" y="26" width="10" height="14" rx="5" fill="#359462" />
          {/* Main plush cactus body */}
          <rect x="20" y="16" width="24" height="36" rx="12" fill="url(#marloBody)" />
          {/* Tiny warm flower sprout */}
          <circle cx="32" cy="14" r="4" fill="#F59E0B" />
          <circle cx="32" cy="14" r="1.8" fill="#FEF3C7" />
          {/* Expressive eyes & gentle smile */}
          <circle cx="27.5" cy="31" r="2.3" fill="#17241C" />
          <circle cx="36.5" cy="31" r="2.3" fill="#17241C" />
          <circle cx="28.2" cy="30.2" r="0.8" fill="#FFFFFF" />
          <circle cx="37.2" cy="30.2" r="0.8" fill="#FFFFFF" />
          <circle cx="23.5" cy="34.5" r="2.2" fill="#FDA4AF" opacity="0.65" />
          <circle cx="40.5" cy="34.5" r="2.2" fill="#FDA4AF" opacity="0.65" />
          <path d="M28.5 36.2 Q32 39.2 35.5 36.2" fill="none" stroke="#17241C" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      )}

      {persona === 'nova' && (
        <svg viewBox="0 0 64 64" width={size} height={size}>
          <defs>
            <linearGradient id="novaBg" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#FEF3E2" />
              <stop offset="100%" stopColor="#FDE2B8" />
            </linearGradient>
            <linearGradient id="novaBody" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#F28C38" />
              <stop offset="100%" stopColor="#D96B1B" />
            </linearGradient>
          </defs>
          <circle cx="32" cy="32" r="31" fill="url(#novaBg)" stroke="#F5CEA0" strokeWidth="1.5" />
          {/* Fox ears */}
          <path d="M18 28 L20 14 L30 22 Z" fill="url(#novaBody)" />
          <path d="M46 28 L44 14 L34 22 Z" fill="url(#novaBody)" />
          <path d="M20.5 25 L21.6 17.5 L27.5 22.5 Z" fill="#FDE6CC" />
          <path d="M43.5 25 L42.4 17.5 L36.5 22.5 Z" fill="#FDE6CC" />
          {/* Face */}
          <ellipse cx="32" cy="36" rx="16" ry="14" fill="url(#novaBody)" />
          <ellipse cx="32" cy="41" rx="11" ry="8" fill="#FFF7ED" />
          <circle cx="26.5" cy="34" r="2.2" fill="#291D14" />
          <circle cx="37.5" cy="34" r="2.2" fill="#291D14" />
          <circle cx="27.2" cy="33.2" r="0.8" fill="#FFFFFF" />
          <circle cx="38.2" cy="33.2" r="0.8" fill="#FFFFFF" />
          <ellipse cx="32" cy="38.5" rx="2.4" ry="1.7" fill="#291D14" />
          <path d="M29 41.5 Q32 43.8 35 41.5" fill="none" stroke="#291D14" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
      )}

      {persona === 'cloud' && (
        <svg viewBox="0 0 64 64" width={size} height={size}>
          <defs>
            <linearGradient id="cloudBg" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#EAF2FE" />
              <stop offset="100%" stopColor="#D4E5FD" />
            </linearGradient>
          </defs>
          <circle cx="32" cy="32" r="31" fill="url(#cloudBg)" stroke="#BDD6FA" strokeWidth="1.5" />
          {/* Fluffy cloud sprite */}
          <circle cx="23" cy="36" r="10" fill="#FFFFFF" />
          <circle cx="41" cy="36" r="10" fill="#FFFFFF" />
          <circle cx="32" cy="29" r="12" fill="#FFFFFF" />
          <rect x="20" y="34" width="24" height="12" rx="6" fill="#FFFFFF" />
          <circle cx="27.5" cy="34" r="2.1" fill="#1E293B" />
          <circle cx="36.5" cy="34" r="2.1" fill="#1E293B" />
          <circle cx="23.5" cy="37" r="2.2" fill="#FBCFE8" opacity="0.85" />
          <circle cx="40.5" cy="37" r="2.2" fill="#FBCFE8" opacity="0.85" />
          <path d="M29 38.2 Q32 40.8 35 38.2" fill="none" stroke="#1E293B" strokeWidth="1.7" strokeLinecap="round" />
        </svg>
      )}

      {persona === 'aura' && (
        <svg viewBox="0 0 64 64" width={size} height={size}>
          <defs>
            <radialGradient id="auraCore" cx="38%" cy="32%" r="65%">
              <stop offset="0%" stopColor="#52525B" />
              <stop offset="60%" stopColor="#27272A" />
              <stop offset="100%" stopColor="#18181B" />
            </radialGradient>
          </defs>
          <circle cx="32" cy="32" r="31" fill="#EFECE6" stroke="#D6D1C7" strokeWidth="1.5" />
          <circle cx="32" cy="32" r="20" fill="url(#auraCore)" />
          <path
            d="M32 20 L34.8 29.2 L44 32 L34.8 34.8 L32 44 L29.2 34.8 L20 32 L29.2 29.2 Z"
            fill="#FAF8F5"
          />
        </svg>
      )}

      {working && (
        <span className="muse-avatar-laptop" title="Runa 正在后台执行中">
          💻
        </span>
      )}
    </span>
  )
}
