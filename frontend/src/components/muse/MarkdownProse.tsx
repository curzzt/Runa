import { Fragment, type ReactNode } from 'react'

interface MarkdownProseProps {
  text: string
  className?: string
}

function renderInline(line: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  // Match **bold**, `code`, [label](https://...), or bare https://...
  const pattern =
    /(\*\*[^*]+\*\*|`[^`]+`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s)）>]+))/g
  let lastIndex = 0
  let match: RegExpExecArray | null = pattern.exec(line)
  let partIdx = 0

  while (match !== null) {
    if (match.index > lastIndex) {
      nodes.push(line.slice(lastIndex, match.index))
    }
    const token = match[0]
    if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(
        <strong key={`${keyPrefix}-b-${partIdx}`}>
          {token.slice(2, -2)}
        </strong>,
      )
    } else if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(
        <code key={`${keyPrefix}-c-${partIdx}`}>{token.slice(1, -1)}</code>,
      )
    } else if (match[2] && match[3]) {
      nodes.push(
        <a
          key={`${keyPrefix}-a-${partIdx}`}
          href={match[3]}
          target="_blank"
          rel="noopener noreferrer"
        >
          {match[2]}
        </a>,
      )
    } else if (match[4]) {
      nodes.push(
        <a
          key={`${keyPrefix}-u-${partIdx}`}
          href={match[4]}
          target="_blank"
          rel="noopener noreferrer"
        >
          {match[4]}
        </a>,
      )
    } else {
      nodes.push(token)
    }
    lastIndex = pattern.lastIndex
    partIdx += 1
    match = pattern.exec(line)
  }

  if (lastIndex < line.length) {
    nodes.push(line.slice(lastIndex))
  }
  return nodes
}

export function MarkdownProse({ text, className = '' }: MarkdownProseProps) {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []

  let i = 0
  let blockKey = 0
  while (i < lines.length) {
    const raw = lines[i]
    const trimmed = raw.trim()

    if (!trimmed) {
      i += 1
      continue
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${blockKey++}`} />)
      i += 1
      continue
    }

    // Headings
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.*)$/)
    if (headingMatch) {
      const level = headingMatch[1].length
      const content = renderInline(headingMatch[2], `h-${blockKey}`)
      if (level <= 2) {
        blocks.push(<h2 key={`h2-${blockKey++}`}>{content}</h2>)
      } else {
        blocks.push(<h3 key={`h3-${blockKey++}`}>{content}</h3>)
      }
      i += 1
      continue
    }

    // Blockquote
    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i += 1
      }
      blocks.push(
        <blockquote key={`bq-${blockKey++}`}>
          {quoteLines.map((ql, idx) => (
            <Fragment key={idx}>
              {idx > 0 && <br />}
              {renderInline(ql, `bq-${blockKey}-${idx}`)}
            </Fragment>
          ))}
        </blockquote>,
      )
      continue
    }

    // Unordered list (- / * / •)
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•]\s+/, ''))
        i += 1
      }
      blocks.push(
        <ul key={`ul-${blockKey++}`}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item, `ul-${blockKey}-${idx}`)}</li>
          ))}
        </ul>,
      )
      continue
    }

    // Ordered list (1. / 2.)
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = []
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''))
        i += 1
      }
      blocks.push(
        <ol key={`ol-${blockKey++}`}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item, `ol-${blockKey}-${idx}`)}</li>
          ))}
        </ol>,
      )
      continue
    }

    // Regular paragraph (group consecutive non-special lines)
    const paraLines: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim()) &&
      !/^#{1,4}\s+/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith('>') &&
      !/^[-*•]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim())
      i += 1
    }
    blocks.push(
      <p key={`p-${blockKey++}`}>
        {paraLines.map((pl, idx) => (
          <Fragment key={idx}>
            {idx > 0 && <br />}
            {renderInline(pl, `p-${blockKey}-${idx}`)}
          </Fragment>
        ))}
      </p>,
    )
  }

  return <div className={`muse-prose ${className}`}>{blocks}</div>
}
