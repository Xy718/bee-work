import { describe, expect, it } from 'vitest'
import { generateSafeSuffix, isValidDnsLabel, toDnsSlug } from './slug'

describe('toDnsSlug (nodeskclaw pinyin + DNS label rules)', () => {
  it('converts Chinese characters to toneless hyphenated pinyin', () => {
    expect(toDnsSlug('你好')).toBe('ni-hao')
    expect(toDnsSlug('核心研发室 V2')).toBe('he-xin-yan-fa-shi-v2')
    expect(toDnsSlug('绿色通道')).toBe('lv-se-tong-dao')
  })

  it('splits camelCase and sanitizes unsafe characters into hyphens', () => {
    expect(toDnsSlug('PaymentAPI_Worker!')).toBe('payment-api-worker')
    expect(toDnsSlug('  --Hello / World @ 2026--  ')).toBe('hello-world-2026')
  })

  it('generates valid RFC 1123 DNS labels with safe 6-char suffix', () => {
    const base = toDnsSlug('你好工蜂')
    const suffix = generateSafeSuffix(6)
    const full = `${base}-${suffix}`
    expect(suffix).toHaveLength(6)
    expect(isValidDnsLabel(base)).toBe(true)
    expect(isValidDnsLabel(full)).toBe(true)
    expect(isValidDnsLabel('-bad-start')).toBe(false)
    expect(isValidDnsLabel('BadUpper')).toBe(false)
  })
})
