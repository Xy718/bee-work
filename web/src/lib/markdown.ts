import { Marked } from 'marked'

export type MarkdownSegment =
  | { kind: 'html'; html: string }
  | { kind: 'code'; lang: string; code: string }

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function isSafeHref(href: string): boolean {
  const clean = (href || '').trim()
  if (!clean) return false
  if (clean.startsWith('/') || clean.startsWith('#')) return true
  return /^(https?:|mailto:)/i.test(clean)
}

const safeMarked = new Marked({
  gfm: true,
  breaks: true,
  renderer: {
    // Escape raw HTML tokens so <script>/<img onerror> cannot execute and <Component> placeholders stay visible
    html({ text }) {
      return escapeHtml(text)
    },
    link({ href, title, tokens }) {
      const inner = this.parser.parseInline(tokens)
      if (!href || !isSafeHref(href)) {
        return inner
      }
      const safeHref = escapeHtml(href.trim())
      const titleAttr = title ? ` title="${escapeHtml(title)}"` : ''
      return `<a href="${safeHref}"${titleAttr} target="_blank" rel="noopener noreferrer">${inner}</a>`
    },
    image({ href, text }) {
      const alt = escapeHtml(text || 'image')
      if (!href || !isSafeHref(href)) {
        return alt
      }
      return `<a href="${escapeHtml(href.trim())}" target="_blank" rel="noopener noreferrer">[${alt}]</a>`
    },
  },
})

function renderSafeProseHtml(
  rawMarkdown: string,
  checkboxCounter?: { index: number },
): string {
  const trimmed = rawMarkdown.trim()
  if (!trimmed) return ''
  let html = (safeMarked.parse(trimmed, { async: false }) as string).trim()
  if (checkboxCounter) {
    html = html.replace(/<input\s+([^>]*?)type="checkbox"([^>]*)>/gi, (_full, pre, post) => {
      const attrs = `${pre} ${post}`
      const isChecked = /\bchecked\b/i.test(attrs)
      const idx = checkboxCounter.index++
      return `<input type="checkbox" data-task-idx="${idx}"${isChecked ? ' checked' : ''} class="accent-amber-500 cursor-pointer mr-1.5 align-middle">`
    })
  }
  return html
}

/**
 * Toggles the N-th GFM task list item (`- [ ]` <-> `- [x]`) outside fenced code blocks.
 */
export function toggleMarkdownCheckboxAt(source: string, targetIndex: number): string {
  const lines = (source || '').replace(/\r\n/g, '\n').split('\n')
  let inCode = false
  let fenceMarker = ''
  let currentIdx = 0

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (!inCode) {
      const openMatch = line.match(/^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_+#.-]*)\s*$/)
      if (openMatch) {
        inCode = true
        fenceMarker = openMatch[1]
        continue
      }
      const taskMatch = line.match(/^(\s*[-*+]\s+\[)([ xX])(\]\s+.*)$/)
      if (taskMatch) {
        if (currentIdx === targetIndex) {
          const nextMark = taskMatch[2].toLowerCase() === 'x' ? ' ' : 'x'
          lines[i] = `${taskMatch[1]}${nextMark}${taskMatch[3]}`
          return lines.join('\n')
        }
        currentIdx++
      }
    } else {
      const closeChar = fenceMarker[0]
      const minLen = fenceMarker.length
      const closeRegex = new RegExp(`^\\s*\\${closeChar}{${minLen},}\\s*$`)
      if (closeRegex.test(line)) {
        inCode = false
        fenceMarker = ''
      }
    }
  }
  return lines.join('\n')
}

/**
 * Splits Markdown content into prose HTML blocks and fenced code blocks.
 * Gracefully handles unclosed trailing fenced code blocks during live SSE streaming.
 */
export function parseMarkdownSegments(
  source: string,
  options?: { interactiveCheckboxes?: boolean },
): MarkdownSegment[] {
  const input = (source || '').replace(/\r\n/g, '\n')
  if (!input.trim()) return []

  const lines = input.split('\n')
  const segments: MarkdownSegment[] = []
  let proseBuf: string[] = []
  let inCode = false
  let fenceMarker = ''
  let codeLang = ''
  let codeBuf: string[] = []
  const checkboxCounter = options?.interactiveCheckboxes ? { index: 0 } : undefined

  const flushProse = () => {
    if (proseBuf.length === 0) return
    const html = renderSafeProseHtml(proseBuf.join('\n'), checkboxCounter)
    proseBuf = []
    if (html) {
      segments.push({ kind: 'html', html })
    }
  }

  for (const line of lines) {
    if (!inCode) {
      const openMatch = line.match(/^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_+#.-]*)\s*$/)
      if (openMatch) {
        flushProse()
        inCode = true
        fenceMarker = openMatch[1]
        codeLang = (openMatch[2] || '').toLowerCase()
        codeBuf = []
        continue
      }
      proseBuf.push(line)
    } else {
      const closeChar = fenceMarker[0]
      const minLen = fenceMarker.length
      const closeRegex = new RegExp(`^\\s*\\${closeChar}{${minLen},}\\s*$`)
      if (closeRegex.test(line)) {
        segments.push({
          kind: 'code',
          lang: codeLang || 'text',
          code: codeBuf.join('\n'),
        })
        inCode = false
        fenceMarker = ''
        codeLang = ''
        codeBuf = []
      } else {
        codeBuf.push(line)
      }
    }
  }

  if (inCode) {
    segments.push({
      kind: 'code',
      lang: codeLang || 'text',
      code: codeBuf.join('\n'),
    })
  } else {
    flushProse()
  }

  return segments
}
