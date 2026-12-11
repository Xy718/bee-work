import { pinyin } from 'pinyin-pro'

const DNS_LABEL_RE = /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/
const SUFFIX_ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789'

/**
 * 将任意中英文名称转换为符合 RFC 1123 DNS Label 规范的短标识（与 nodeskclaw 保持一致）：
 * - 中文自动转无声调拼音（ü -> v）
 * - 驼峰命名自动按词切分
 * - 空格与不适合的特殊字符统一替换为 `-`，去除首尾多余 `-`
 */
export function toDnsSlug(input: string, maxLen = 28): string {
  const trimmed = (input || '').trim()
  if (!trimmed) return ''

  const segments = trimmed.match(/[\u4e00-\u9fa5]+|[^\u4e00-\u9fa5]+/g) || []
  const parts: string[] = []
  for (const seg of segments) {
    if (/[\u4e00-\u9fa5]/.test(seg)) {
      parts.push(...pinyin(seg, { toneType: 'none', type: 'array', v: true }))
    } else {
      parts.push(seg.trim())
    }
  }

  let result = parts
    .filter(Boolean)
    .join('-')
    .replace(/([a-z0-9])([A-Z])/g, '$1-$2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1-$2')
    .toLowerCase()
    .replace(/[^a-z0-9-]/g, '-')
    .replace(/-{2,}/g, '-')
    .replace(/^-+|-+$/g, '')

  if (maxLen > 0 && result.length > maxLen) {
    result = result.slice(0, maxLen)
    const lastDash = result.lastIndexOf('-')
    if (lastDash > Math.floor(maxLen / 2)) {
      result = result.slice(0, lastDash)
    }
    result = result.replace(/-+$/, '')
  }

  return result
}

export function generateSafeSuffix(length = 6): string {
  let out = ''
  for (let i = 0; i < length; i++) {
    out += SUFFIX_ALPHABET[Math.floor(Math.random() * SUFFIX_ALPHABET.length)]
  }
  return out
}

export function isValidDnsLabel(label: string): boolean {
  if (!label || label.length > 63) return false
  return DNS_LABEL_RE.test(label)
}
