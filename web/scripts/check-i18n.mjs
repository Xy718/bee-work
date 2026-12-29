#!/usr/bin/env node
// Strict Commit-Blocking i18n & Copy Hygiene Linter for bee-work Web
//
// Enforces:
// 1. 100% key parity, non-empty strings, and identical {interpolation} placeholders between zh-CN.ts and en-US.ts.
// 2. Zero untranslated CJK characters inside en-US.ts (except intentional nav.switchLocale = '中文').
// 3. Every static t('...') / $t('...') / te('...') key in web/src/ (.vue/.ts) exists in locale dictionaries.
// 4. Zero hardcoded CJK UI strings in web/src/ (.vue/.ts) outside web/src/i18n/ and unit tests.
// 5. Zero middle-dot (U+00B7) characters anywhere in locales or UI code.

import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { fileURLToPath } from 'node:url'
import { baseCompile } from '@intlify/message-compiler'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const webRoot = path.resolve(__dirname, '..')
const srcRoot = path.join(webRoot, 'src')
const zhPath = path.join(srcRoot, 'i18n', 'locales', 'zh-CN.ts')
const enPath = path.join(srcRoot, 'i18n', 'locales', 'en-US.ts')

const CJK_RE = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/
const MIDDLE_DOT = '\u00b7'
const ALLOWED_EN_CJK_KEYS = new Set(['nav.switchLocale'])

function loadLocaleObject(filePath) {
  const raw = fs.readFileSync(filePath, 'utf8')
  const expr = raw.replace(/^\s*export\s+default\s+/, '(').replace(/;\s*$/, '') + '\n)'
  return vm.runInNewContext(expr, Object.create(null), { filename: filePath })
}

function flattenLocale(obj, prefix = '', out = new Map()) {
  for (const [k, v] of Object.entries(obj || {})) {
    const key = prefix ? `${prefix}.${k}` : k
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      flattenLocale(v, key, out)
    } else {
      out.set(key, v)
    }
  }
  return out
}

function extractPlaceholders(str) {
  const set = new Set()
  for (const m of String(str).matchAll(/\{([A-Za-z0-9_]+)\}/g)) {
    set.add(m[1])
  }
  return [...set].sort().join(',')
}

/**
 * Strips JS/TS // and /* ... * / comments while preserving string/template literals and line numbers.
 */
function stripJsCommentsPreservingLines(code) {
  let out = ''
  let i = 0
  const n = code.length
  let quote = null

  while (i < n) {
    const ch = code[i]
    const next = code[i + 1]

    if (quote) {
      out += ch
      if (ch === '\\' && i + 1 < n) {
        out += code[i + 1]
        i += 2
        continue
      }
      if (ch === quote) {
        quote = null
      }
      i++
      continue
    }

    if (ch === "'" || ch === '"' || ch === '`') {
      quote = ch
      out += ch
      i++
      continue
    }

    if (ch === '/' && next === '/') {
      while (i < n && code[i] !== '\n') {
        i++
      }
      continue
    }

    if (ch === '/' && next === '*') {
      i += 2
      while (i < n && !(code[i] === '*' && code[i + 1] === '/')) {
        if (code[i] === '\n') out += '\n'
        i++
      }
      i += 2
      continue
    }

    out += ch
    i++
  }
  return out
}

/**
 * Strips HTML comments <!-- ... --> and <style>...</style> blocks in Vue SFCs while preserving line numbers.
 */
function sanitizeSourceForUiScan(raw, isVue) {
  let text = raw
  if (isVue) {
    text = text.replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '))
    text = text.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, (m) => m.replace(/[^\n]/g, ' '))
    // Strip JS comments inside <script> blocks
    text = text.replace(/(<script\b[^>]*>)([\s\S]*?)(<\/script>)/gi, (_all, open, body, close) => {
      return open + stripJsCommentsPreservingLines(body) + close
    })
    return text
  }
  return stripJsCommentsPreservingLines(text)
}

function walkFiles(dir, acc = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      walkFiles(full, acc)
    } else if (entry.isFile() && (full.endsWith('.vue') || full.endsWith('.ts'))) {
      acc.push(full)
    }
  }
  return acc
}

const errors = []

// 1. Validate zh-CN.ts and en-US.ts parity & hygiene
let zhMap = new Map()
let enMap = new Map()
try {
  zhMap = flattenLocale(loadLocaleObject(zhPath))
  enMap = flattenLocale(loadLocaleObject(enPath))
} catch (err) {
  console.error(`[i18n-lint] Failed to parse locale files: ${err.message}`)
  process.exit(1)
}

function validateVueI18nSyntax(localeLabel, key, val) {
  const compileErrors = []
  try {
    baseCompile(String(val), {
      onError(err) {
        compileErrors.push(err.message || `code ${err.code}`)
      },
    })
  } catch (err) {
    compileErrors.push(err.message || String(err))
  }
  if (compileErrors.length > 0) {
    errors.push(
      `locales/${localeLabel}: key "${key}" invalid vue-i18n message syntax (${compileErrors.join('; ')}) — escape literal @ / | / { / } via {'@'}`,
    )
  }
}

for (const [key, zhVal] of zhMap.entries()) {
  if (typeof zhVal !== 'string' || !zhVal.trim()) {
    errors.push(`locales/zh-CN.ts: key "${key}" must be a non-empty string`)
  } else {
    if (zhVal.includes(MIDDLE_DOT)) {
      errors.push(`locales/zh-CN.ts: key "${key}" contains forbidden middle-dot (U+00B7)`)
    }
    validateVueI18nSyntax('zh-CN.ts', key, zhVal)
  }
  if (!enMap.has(key)) {
    errors.push(`locales/en-US.ts: missing translation key "${key}" (present in zh-CN.ts)`)
    continue
  }
  const enVal = enMap.get(key)
  if (typeof enVal !== 'string' || !enVal.trim()) {
    errors.push(`locales/en-US.ts: key "${key}" must be a non-empty string`)
    continue
  }
  if (enVal.includes(MIDDLE_DOT)) {
    errors.push(`locales/en-US.ts: key "${key}" contains forbidden middle-dot (U+00B7)`)
  }
  validateVueI18nSyntax('en-US.ts', key, enVal)
  if (!ALLOWED_EN_CJK_KEYS.has(key) && CJK_RE.test(enVal)) {
    errors.push(`locales/en-US.ts: key "${key}" contains untranslated CJK text: "${enVal}"`)
  }
  const zhVars = extractPlaceholders(zhVal)
  const enVars = extractPlaceholders(enVal)
  if (zhVars !== enVars) {
    errors.push(
      `locales parity: key "${key}" placeholder mismatch (zh-CN: {${zhVars}} vs en-US: {${enVars}})`,
    )
  }
}

for (const key of enMap.keys()) {
  if (!zhMap.has(key)) {
    errors.push(`locales/zh-CN.ts: missing translation key "${key}" (present in en-US.ts)`)
  }
}

// 2. Scan all web/src/**/*.{vue,ts} files
const files = walkFiles(srcRoot)
const I18N_CALL_RE = /(?:\$t|\bi18n\.global\.t|\bt|\bte)\(\s*(['"])([A-Za-z0-9_.-]+)\1/g

for (const file of files) {
  const rel = path.relative(webRoot, file).replace(/\\/g, '/')
  if (rel.endsWith('.test.ts') || rel.endsWith('.spec.ts') || rel.endsWith('.d.ts')) {
    continue
  }
  const isLocaleFile = rel.startsWith('src/i18n/')
  const raw = fs.readFileSync(file, 'utf8')
  const cleaned = sanitizeSourceForUiScan(raw, file.endsWith('.vue'))
  const lines = cleaned.split('\n')

  lines.forEach((line, idx) => {
    const lineNo = idx + 1

    // Check t('...') / $t('...') key existence
    for (const m of line.matchAll(I18N_CALL_RE)) {
      const key = m[2]
      if (!zhMap.has(key) || !enMap.has(key)) {
        errors.push(`${rel}:${lineNo}: unknown i18n key "${key}"`)
      }
    }

    if (!isLocaleFile) {
      if (line.includes(MIDDLE_DOT)) {
        errors.push(`${rel}:${lineNo}: forbidden middle-dot (U+00B7): ${line.trim()}`)
      }
      if (CJK_RE.test(line)) {
        errors.push(
          `${rel}:${lineNo}: hardcoded CJK UI string detected (move to src/i18n/locales/{zh-CN,en-US}.ts): ${line.trim()}`,
        )
      }
    }
  })
}

if (errors.length > 0) {
  console.error(`\n[i18n-lint] FAILED with ${errors.length} violation(s):\n`)
  for (const err of errors) {
    console.error(`  - ${err}`)
  }
  console.error(
    '\nFix all hardcoded CJK strings, missing locale keys, or forbidden middle-dots before building or committing.\n',
  )
  process.exit(1)
}

console.log(
  `[i18n-lint] OK (${zhMap.size} bilingual keys verified across ${files.length} source files, zero hardcoded CJK or forbidden middle-dots).`,
)
