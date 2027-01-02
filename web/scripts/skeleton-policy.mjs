//零依赖零位移像素级骨架屏静态门禁核心(skeleton-loading)

const RAW_LOADING_TEXT_RE =
  /^(?:(?:数据|列表|内容|页面|文件|会话|详情|配置|日志|记录|资源|模块)?(?:正在)?加载中|正在(?:加载|获取|读取|请求)(?:数据|列表|内容|页面|文件|详情|中)?|[Ll]oading(?:\s+(?:data|items|list|content|page|files))?)(?:\s*(?:\.{2,3}|…))?$/

const INTERACTIVE_HOST_TAGS = new Set([
  'button',
  'a',
  'option',
  'summary',
  'title',
])

const EXEMPT_HTML_TAGS = new Set(['pre', 'code', 'script', 'style'])

const BLOCK_CONTAINER_TAGS = new Set([
  'div',
  'section',
  'main',
  'aside',
  'article',
  'ul',
  'ol',
  'p',
])

const NON_UI_CALLEES = new Set([
  'console.log',
  'console.info',
  'console.warn',
  'console.error',
  'console.debug',
  'Error',
  'TypeError',
  'RangeError',
  'RegExp',
  'querySelector',
  'querySelectorAll',
  'closest',
  'matches',
])

const REGEX_PRECEDERS = new Set([
  '(', '[', '{', '=', ':', ',', ';', '!', '&', '|', '?', '+', '-', '*', '%', '~', '^', '<', '>',
  'return', 'case', 'throw', 'delete', 'void', 'typeof', 'instanceof', 'in', 'of',
])

export function buildLineStarts(text) {
  const starts = [0]
  for (let i = 0; i < text.length; i++) {
    if (text.charCodeAt(i) === 10) starts.push(i + 1)
  }
  return starts
}

export function indexToLineCol(lineStarts, index) {
  let lo = 0
  let hi = lineStarts.length - 1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (lineStarts[mid] <= index) lo = mid + 1
    else hi = mid - 1
  }
  return { line: hi + 1, col: index - lineStarts[hi] + 1 }
}

export function isRawLoadingPlaceholderText(raw) {
  const trimmed = String(raw || '').trim()
  if (!trimmed || trimmed.length > 32) return false
  return RAW_LOADING_TEXT_RE.test(trimmed)
}

function maskHtmlExemptBlocks(source) {
  let out = source.replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '))
  for (const tag of EXEMPT_HTML_TAGS) {
    const re = new RegExp(`<${tag}\\b[^>]*>[\\s\\S]*?<\\/${tag}>`, 'gi')
    out = out.replace(re, (m) => m.replace(/[^\n]/g, ' '))
  }
  return out
}

function extractStaticAttr(tagRaw, attrName) {
  const re = new RegExp(`\\b${attrName}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, 'i')
  const m = re.exec(tagRaw)
  if (!m) return null
  return m[1] ?? m[2] ?? ''
}

function hasLoadingConditionAttr(tagRaw) {
  return /\b(?:v-if|v-else-if|v-show)\s*=\s*(?:"[^"]*\b(?:loading[A-Za-z0-9_]*|isLoading|isPending|pending|isFetching|fetching)\b[^"]*"|'[^']*\b(?:loading[A-Za-z0-9_]*|isLoading|isPending|pending|isFetching|fetching)\b[^']*')/i.test(
    tagRaw
  )
}

function isSkeletonTagOrClass(tagNameLower, classVal, tagRaw) {
  if (tagNameLower === 'skeleton' || tagNameLower.endsWith('-skeleton')) return true
  if (/\b(?:bee-skeleton|ui-skeleton|skeleton)\b/.test(classVal || '')) return true
  if (/\bdata-slot\s*=\s*(?:"skeleton"|'skeleton')/i.test(tagRaw)) return true
  return false
}

function isSpinnerElement(tagNameRaw, classVal, tagRaw) {
  if (/\bdata-inline-spinner\b/i.test(tagRaw)) return false
  if (/\b(?:animate-spin|loading-spinner|spinner-border)\b/.test(classVal || '')) return true
  if (/(?:^|:)(?:Loader2?|Spinner)$/i.test(tagNameRaw) && /\banimate-spin\b/.test(tagRaw)) return true
  return false
}

function checkScrollGridOverflowClass(classVal, tagIndex, file, lineStarts, tagRaw, issues) {
  if (!classVal) return
  if (/\bstyle\s*=\s*["'][^"']*grid-template-columns/i.test(tagRaw)) return
  const tokens = classVal.trim().split(/\s+/).filter(Boolean)
  const cleanTokens = tokens.map((t) => t.split(':').pop() || t)
  const hasGrid = cleanTokens.includes('grid')
  const hasScrollY =
    cleanTokens.includes('overflow-y-auto') ||
    cleanTokens.includes('overflow-y-scroll') ||
    cleanTokens.includes('overflow-auto')
  if (!hasGrid || !hasScrollY) return
  const hasCols = cleanTokens.some(
    (t) => t.startsWith('grid-cols-') || t === 'grid-flow-col'
  )
  if (!hasCols) {
    const pos = indexToLineCol(lineStarts, tagIndex)
    issues.push({
      file,
      line: pos.line,
      col: pos.col,
      rule: 'skeleton-scroll-grid-overflow',
      message:
        '纵向滚动Grid容器未声明grid-cols-*列宽约束(推荐grid-cols-[minmax(0,1fr)] overflow-x-hidden)，真实长文本加载后会按min-content横向撑爆弹窗或面板',
    })
  }
}

export function lintSkeletonComponent(source, file) {
  const issues = []
  const lineStarts = buildLineStarts(source)
  if (!/\baria-hidden\s*=\s*(?:"true"|'true'|\{\s*true\s*\})/.test(source)) {
    const pos = indexToLineCol(lineStarts, 0)
    issues.push({
      file,
      line: pos.line,
      col: pos.col,
      rule: 'skeleton-a11y-hidden',
      message: '共享Skeleton基础组件必须声明 aria-hidden="true"，避免读屏器播报空白占位图元',
    })
  }
  return issues
}

export function lintHtmlSkeletons(source, file) {
  const issues = []
  const lineStarts = buildLineStarts(source)
  const sanitized = maskHtmlExemptBlocks(source)

  const tagRe = /<\/?[A-Za-z][A-Za-z0-9:._-]*(?:\s(?:[^<>"']|"[^"]*"|'[^']*')*)?>/g
  const stack = []
  let lastEnd = 0
  let m

  const isInsideInteractive = () =>
    stack.some(
      (fr) =>
        INTERACTIVE_HOST_TAGS.has(fr.lower) ||
        fr.rawName === 'Button' ||
        fr.lower.endsWith('-button')
    )

  const isInsideAriaBusy = () => stack.some((fr) => fr.ariaBusy)

  const checkVisibleText = (seg, offset) => {
    const trimmed = seg.trim()
    if (!trimmed) return
    if (stack.length > 0) {
      stack[stack.length - 1].hasText = true
    }
    if (isInsideInteractive()) return
    if (!trimmed.includes('{{') && !trimmed.includes('{')) {
      if (isRawLoadingPlaceholderText(trimmed)) {
        const rel = seg.indexOf(trimmed)
        const pos = indexToLineCol(lineStarts, offset + (rel >= 0 ? rel : 0))
        issues.push({
          file,
          line: pos.line,
          col: pos.col,
          rule: 'no-raw-loading-text',
          message: `禁止使用裸文字 "${trimmed}" 充当区块加载占位，请改用匹配真实DOM尺寸的<Skeleton>骨架屏`,
        })
      }
      return
    }
    const exprStrRe = /(?:"([^"\n]+)"|'([^'\n]+)')/g
    let em
    while ((em = exprStrRe.exec(seg)) !== null) {
      const val = em[1] ?? em[2] ?? ''
      if (isRawLoadingPlaceholderText(val)) {
        const pos = indexToLineCol(lineStarts, offset + em.index + 1)
        issues.push({
          file,
          line: pos.line,
          col: pos.col,
          rule: 'no-raw-loading-text',
          message: `模板插值禁止渲染裸文字 "${val.trim()}" 充当加载占位，请改用等尺寸<Skeleton>组件`,
        })
      }
    }
  }

  while ((m = tagRe.exec(sanitized)) !== null) {
    if (m.index > lastEnd) {
      checkVisibleText(sanitized.slice(lastEnd, m.index), lastEnd)
    }
    const tagRaw = m[0]
    const isClosing = tagRaw.startsWith('</')
    const selfClosing = !isClosing && (/\/>\s*$/.test(tagRaw) || /^<(?:img|input|br|hr|meta|link)\b/i.test(tagRaw))
    const nameMatch = /^<\/?([A-Za-z][A-Za-z0-9:._-]*)/.exec(tagRaw)
    const rawName = nameMatch ? nameMatch[1] : ''
    const lower = rawName.toLowerCase()

    if (!isClosing) {
      const staticClass = extractStaticAttr(tagRaw, 'class') ?? extractStaticAttr(tagRaw, 'className') ?? ''
      const boundClass = extractStaticAttr(tagRaw, ':class') ?? ''
      const mergedClass = `${staticClass} ${boundClass}`

      checkScrollGridOverflowClass(staticClass, m.index, file, lineStarts, tagRaw, issues)

      const isSkel = isSkeletonTagOrClass(lower, mergedClass, tagRaw)
      const isSpin = isSpinnerElement(rawName, mergedClass, tagRaw)
      const hasAriaBusy = /\baria-busy\s*=\s*(?:"true"|'true'|\{\s*true\s*\})/i.test(tagRaw)
      const condLoading = hasLoadingConditionAttr(tagRaw)

      if (stack.length > 0) {
        const parent = stack[stack.length - 1]
        if (isSkel) {
          parent.skeletonChildren++
          if (!hasAriaBusy && !parent.ariaBusy) parent.unbusySkeletonChildren++
        } else if (isSpin) {
          parent.spinnerChildren++
          if (!parent.firstSpinnerOffset) parent.firstSpinnerOffset = m.index
        } else if (lower !== 'template') {
          parent.otherChildren++
        }
      }

      if (!selfClosing) {
        stack.push({
          rawName,
          lower,
          index: m.index,
          ariaBusy: hasAriaBusy || isInsideAriaBusy(),
          ownAriaBusy: hasAriaBusy,
          condLoading,
          isInteractiveHost:
            INTERACTIVE_HOST_TAGS.has(lower) || rawName === 'Button' || lower.endsWith('-button'),
          isSkelSelf: isSkel,
          isSpinSelf: isSpin,
          skeletonChildren: 0,
          unbusySkeletonChildren: 0,
          spinnerChildren: 0,
          firstSpinnerOffset: 0,
          otherChildren: 0,
          hasText: false,
        })
      }
    } else {
      let popped = null
      for (let s = stack.length - 1; s >= 0; s--) {
        if (stack[s].lower === lower) {
          popped = stack.splice(s, 1)[0]
          break
        }
      }
      if (popped) {
        if (stack.length > 0) {
          const upper = stack[stack.length - 1]
          if (popped.skeletonChildren > 0 || popped.isSkelSelf) {
            upper.skeletonChildren += popped.skeletonChildren + (popped.isSkelSelf ? 1 : 0)
            if (!popped.ownAriaBusy && !popped.condLoading) {
              upper.unbusySkeletonChildren +=
                popped.unbusySkeletonChildren + (!popped.ariaBusy && popped.isSkelSelf ? 1 : 0)
            }
            upper.otherChildren = Math.max(0, upper.otherChildren - 1)
          } else if (
            popped.spinnerChildren > 0 &&
            !popped.hasText &&
            popped.otherChildren === 0
          ) {
            upper.spinnerChildren += popped.spinnerChildren
            if (!upper.firstSpinnerOffset) upper.firstSpinnerOffset = popped.firstSpinnerOffset || popped.index
            upper.otherChildren = Math.max(0, upper.otherChildren - 1)
          } else if (popped.hasText) {
            upper.hasText = true
          }
        }

        const insideBtn =
          popped.isInteractiveHost ||
          stack.some((fr) => fr.isInteractiveHost)

        if (
          !insideBtn &&
          BLOCK_CONTAINER_TAGS.has(popped.lower) &&
          popped.spinnerChildren > 0 &&
          popped.skeletonChildren === 0 &&
          popped.otherChildren === 0 &&
          !popped.hasText
        ) {
          const pos = indexToLineCol(lineStarts, popped.firstSpinnerOffset || popped.index)
          issues.push({
            file,
            line: pos.line,
            col: pos.col,
            rule: 'no-block-spinner-placeholder',
            message:
              '禁止使用整块孤立旋转Spinner充当容器加载占位，请按真实DOM几何尺寸替换为<Skeleton>骨架屏',
          })
        }

        if (
          BLOCK_CONTAINER_TAGS.has(popped.lower) &&
          popped.condLoading &&
          popped.unbusySkeletonChildren > 0 &&
          !popped.ariaBusy
        ) {
          const pos = indexToLineCol(lineStarts, popped.index)
          issues.push({
            file,
            line: pos.line,
            col: pos.col,
            rule: 'skeleton-a11y-busy',
            message: `条件骨架屏容器<${popped.rawName}>缺少aria-busy="true"无障碍标记`,
          })
        }
      }
    }

    lastEnd = m.index + tagRaw.length
  }

  if (lastEnd < sanitized.length) {
    checkVisibleText(sanitized.slice(lastEnd), lastEnd)
  }

  return issues
}

function scanJsLiteralsAndMask(source) {
  const literals = []
  const mask = source.split('')
  let i = 0
  const n = source.length
  let lastTok = '('

  const blank = (a, b) => {
    for (let k = a; k < b; k++) {
      if (mask[k] !== '\n') mask[k] = ' '
    }
  }

  const snapCtx = () => {
    const lb = source.slice(Math.max(0, i - 96), i)
    const callM = /([A-Za-z0-9_$.]+)\s*\(\s*(?:[^(),]*,\s*)*$/.exec(lb)
    const assignM = /([A-Za-z0-9_$.]+)\s*=\s*$/.exec(lb)
    return {
      callee: callM ? callM[1] : '',
      assignTarget: assignM ? assignM[1] : '',
    }
  }

  const readQuote = (q) => {
    const ctx = snapCtx()
    const start = i
    i++
    let val = ''
    while (i < n) {
      const ch = source[i]
      if (ch === '\\' && i + 1 < n) {
        val += source.slice(i, i + 2)
        i += 2
        continue
      }
      if (ch === q) {
        i++
        blank(start, i)
        literals.push({ start, value: val, quote: q, ...ctx })
        lastTok = 'str'
        return
      }
      val += ch
      i++
    }
    blank(start, i)
  }

  const readTpl = () => {
    const ctx = snapCtx()
    const start = i
    mask[i] = ' '
    i++
    let val = ''
    while (i < n) {
      const ch = source[i]
      if (ch === '\\' && i + 1 < n) {
        val += source.slice(i, i + 2)
        blank(i, i + 2)
        i += 2
        continue
      }
      if (ch === '$' && source[i + 1] === '{') {
        blank(i, i + 2)
        i += 2
        let depth = 1
        while (i < n && depth > 0) {
          if (source[i] === "'" || source[i] === '"') {
            readQuote(source[i])
            continue
          }
          if (source[i] === '`') {
            readTpl()
            continue
          }
          if (source[i] === '{') depth++
          else if (source[i] === '}') depth--
          i++
        }
        val += '${...}'
        continue
      }
      if (ch === '`') {
        mask[i] = ' '
        i++
        literals.push({ start, value: val, quote: '`', ...ctx })
        lastTok = 'str'
        return
      }
      val += ch
      if (mask[i] !== '\n') mask[i] = ' '
      i++
    }
  }

  const skipRegex = () => {
    const s = i
    i++
    let inCls = false
    while (i < n && source[i] !== '\n') {
      if (source[i] === '\\' && i + 1 < n) {
        i += 2
        continue
      }
      if (source[i] === '[') inCls = true
      else if (source[i] === ']') inCls = false
      else if (source[i] === '/' && !inCls) {
        i++
        while (i < n && /[a-z]/i.test(source[i])) i++
        blank(s, i)
        return
      }
      i++
    }
  }

  while (i < n) {
    const ch = source[i]
    const nx = source[i + 1]
    if (ch === '/' && nx === '/') {
      const s = i
      i += 2
      while (i < n && source[i] !== '\n') i++
      blank(s, i)
      continue
    }
    if (ch === '/' && nx === '*') {
      const s = i
      i += 2
      while (i < n && !(source[i] === '*' && source[i + 1] === '/')) i++
      if (i < n) i += 2
      blank(s, i)
      continue
    }
    if (ch === "'" || ch === '"') {
      readQuote(ch)
      continue
    }
    if (ch === '`') {
      readTpl()
      continue
    }
    if (ch === '/' && nx !== '/' && nx !== '*' && REGEX_PRECEDERS.has(lastTok)) {
      skipRegex()
      lastTok = 'regex'
      continue
    }
    if (/[A-Za-z0-9_$]/.test(ch)) {
      let w = ''
      while (i < n && /[A-Za-z0-9_$.]/.test(source[i])) {
        w += source[i]
        i++
      }
      lastTok = w.split('.').pop() || w
      continue
    }
    if (!/\s/.test(ch)) lastTok = ch
    i++
  }

  return { literals, masked: mask.join('') }
}

export function lintScriptSkeletons(
  source,
  file,
  { allowLocaleFiles = true, allowFiles = new Set() } = {}
) {
  const issues = []
  if (allowFiles.has(file)) return issues
  if (allowLocaleFiles && /(?:^|\/)(?:locales?|i18n)(?:\/|$)/i.test(file)) return issues

  const lineStarts = buildLineStarts(source)
  const { literals } = scanJsLiteralsAndMask(source)

  for (const lit of literals) {
    if (!lit.value) continue
    const calleeTail = (lit.callee || '').split('.').pop() || ''
    if (
      NON_UI_CALLEES.has(lit.callee) ||
      NON_UI_CALLEES.has(calleeTail) ||
      (lit.callee || '').startsWith('console.')
    ) {
      continue
    }

    if (/<[A-Za-z][A-Za-z0-9:-]*(?:\s[^<>]*)?>/.test(lit.value)) {
      const subIssues = lintHtmlSkeletons(lit.value, file)
      const basePos = indexToLineCol(lineStarts, lit.start)
      for (const sub of subIssues) {
        issues.push({
          ...sub,
          line: basePos.line + sub.line - 1,
          col: sub.line === 1 ? basePos.col + sub.col : sub.col,
        })
      }
      continue
    }

    const isDomAssign = /\.(?:textContent|innerText|innerHTML)$/.test(lit.assignTarget || '')
    if (isRawLoadingPlaceholderText(lit.value) && (isDomAssign || /\.(?:jsx|tsx)$/i.test(file))) {
      const pos = indexToLineCol(lineStarts, lit.start + 1)
      issues.push({
        file,
        line: pos.line,
        col: pos.col,
        rule: 'no-raw-loading-text',
        message: `禁止写入裸文字 "${lit.value.trim()}" 充当加载占位，请改用匹配真实DOM尺寸的<Skeleton>组件`,
      })
    }
  }

  if (/\.(?:jsx|tsx)$/i.test(file)) {
    const jsxTagIssues = lintHtmlSkeletons(source, file)
    const seen = new Set(issues.map((x) => `${x.rule}:${x.line}`))
    for (const ji of jsxTagIssues) {
      const key = `${ji.rule}:${ji.line}`
      if (!seen.has(key)) {
        seen.add(key)
        issues.push(ji)
      }
    }
  }

  issues.sort((a, b) => a.line - b.line || a.col - b.col)
  return issues
}

export function lintCssSkeletons(source, file) {
  const issues = []
  const lineStarts = buildLineStarts(source)
  const sanitized = source.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))

  const skelSelectorRe =
    /(?:\.[A-Za-z0-9_-]*skeleton[A-Za-z0-9_-]*|\[data-slot\s*=\s*["']?skeleton["']?\])/i

  let i = 0
  const n = sanitized.length
  const blockStack = []
  let headerStart = 0

  while (i < n) {
    const ch = sanitized[i]
    if (ch === '{') {
      const header = sanitized.slice(headerStart, i).trim()
      const isLayer = /^@layer\b/i.test(header) && !header.includes(';')
      const isAtRule = header.startsWith('@')
      blockStack.push({
        header,
        headerOffset: headerStart,
        bodyStart: i + 1,
        isLayer,
        isAtRule,
      })
      i++
      headerStart = i
      continue
    }
    if (ch === '}') {
      const blk = blockStack.pop()
      if (blk && !blk.isAtRule) {
        const inLayer = blockStack.some((b) => b.isLayer)
        if (!inLayer) {
          const selectors = blk.header
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean)
          const targetsBaseSkeleton = selectors.some(
            (sel) => skelSelectorRe.test(sel) && !/::?(?:before|after)\s*$/i.test(sel)
          )
          if (targetsBaseSkeleton) {
            const body = sanitized.slice(blk.bodyStart, i)
            const posMatch = /\bposition\s*:\s*relative\b/i.exec(body)
            if (posMatch) {
              const pos = indexToLineCol(lineStarts, blk.bodyStart + posMatch.index)
              issues.push({
                file,
                line: pos.line,
                col: pos.col,
                rule: 'skeleton-css-unlayered-position',
                message: `非@layer骨架选择器 "${blk.header}" 硬写 position: relative 会覆盖Tailwind @layer utilities中的 absolute/fixed 定位导致像素级偏移，请移至组件cn()/twMerge或放入@layer components`,
              })
            }
          }
        }
      }
      i++
      headerStart = i
      continue
    }
    if (ch === ';' && blockStack.length === 0) {
      i++
      headerStart = i
      continue
    }
    i++
  }

  return issues
}
