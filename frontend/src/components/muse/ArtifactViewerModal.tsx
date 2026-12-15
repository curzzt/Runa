import { Code2, Download, FileText, Globe, Trash2, X } from 'lucide-react'
import type { MuseArtifact } from '../../types/runa'
import { formatIsoTime } from '../../utils/format'
import { MarkdownProse } from './MarkdownProse'

interface ArtifactViewerModalProps {
  artifact: MuseArtifact | null
  loading?: boolean
  onDelete?: (artifactId: string) => Promise<void>
  onClose: () => void
}

export function ArtifactViewerModal({
  artifact,
  loading = false,
  onDelete,
  onClose,
}: ArtifactViewerModalProps) {
  if (!artifact) return null

  const isHtml = artifact.artifact_type === 'HTML_APP'
  const isMd = artifact.artifact_type === 'MARKDOWN_DOC'

  const handleDownload = () => {
    const ext =
      artifact.artifact_type === 'HTML_APP'
        ? 'html'
        : artifact.artifact_type === 'CSV_TABLE'
          ? 'csv'
          : artifact.artifact_type === 'JSON_DATA'
            ? 'json'
            : 'md'
    const blob = new Blob([artifact.content || ''], {
      type: artifact.mime_type || 'text/plain;charset=utf-8',
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${artifact.title.replace(/[/\\:*?"<>|]/g, '_')}.${ext}`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div
      className="overlay-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={`成果预览：${artifact.title}`}
        style={{
          width: 'min(980px, 94vw)',
          maxWidth: '94vw',
          height: 'min(84vh, 820px)',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <div className="modal-header">
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="muse-nav-badge is-sage" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                {isHtml ? <Globe size={11} /> : isMd ? <FileText size={11} /> : <Code2 size={11} />}
                <span>
                  {isHtml
                    ? '交互应用 · Space'
                    : isMd
                      ? '深度文档'
                      : artifact.artifact_type === 'CSV_TABLE'
                        ? '数据表格 CSV'
                        : '结构化数据'}
                </span>
              </span>
              <h2 className="text-view-title" style={{ margin: 0, fontSize: 17 }}>
                {artifact.title}
              </h2>
            </div>
            <p className="text-meta" style={{ marginTop: 4 }}>
              {artifact.summary || '由 Runa 自主生成并归档至成果库'} · {formatIsoTime(artifact.created_at)}
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <button
              type="button"
              className="btn btn-sm btn-secondary"
              onClick={handleDownload}
              disabled={!artifact.content}
            >
              <Download size={13} />
              <span>下载</span>
            </button>
            {onDelete && (
              <button
                type="button"
                className="btn btn-sm btn-danger-outline"
                onClick={() => void onDelete(artifact.id)}
              >
                <Trash2 size={13} />
              </button>
            )}
            <button
              type="button"
              className="wechat-collapse-btn"
              onClick={onClose}
              aria-label="关闭成果预览"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        <div
          className="modal-body"
          style={{
            flex: 1,
            padding: isHtml ? 0 : '18px 22px',
            overflow: isHtml ? 'hidden' : 'auto',
            background: isHtml ? '#FFFFFF' : 'var(--muse-canvas-bg)',
          }}
        >
          {loading ? (
            <div style={{ padding: 32, textAlign: 'center', color: 'var(--muse-ink-3)' }}>
              正在加载成果内容...
            </div>
          ) : isHtml ? (
            <iframe
              title={artifact.title}
              sandbox="allow-scripts"
              srcDoc={artifact.content || ''}
              style={{
                width: '100%',
                height: '100%',
                border: 'none',
                display: 'block',
                background: '#FFFFFF',
              }}
            />
          ) : isMd ? (
            <div style={{ maxWidth: 760, margin: '0 auto' }}>
              <MarkdownProse text={artifact.content || ''} />
            </div>
          ) : (
            <pre
              className="mono-tabular"
              style={{
                margin: 0,
                padding: 16,
                borderRadius: 12,
                background: '#FFFFFF',
                border: '1px solid var(--muse-border)',
                fontSize: 12.5,
                lineHeight: 1.6,
                overflowX: 'auto',
                whiteSpace: 'pre-wrap',
              }}
            >
              {artifact.content || ''}
            </pre>
          )}
        </div>
      </div>
    </div>
  )
}
