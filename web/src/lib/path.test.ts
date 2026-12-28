import { describe, expect, it } from 'vitest'
import { formatCompactPath } from './path'

describe('formatCompactPath', () => {
  it('preserves trailing project segments for deep POSIX paths', () => {
    expect(formatCompactPath('/Users/alice/workspace/bee-work/bridge')).toBe('…/bee-work/bridge')
    expect(formatCompactPath('/Users/alice/workspace/ce-shi-fdbqmm/')).toBe('…/workspace/ce-shi-fdbqmm')
  })

  it('keeps short paths intact without unnecessary ellipsis', () => {
    expect(formatCompactPath('/opt/app')).toBe('/opt/app')
    expect(formatCompactPath('/')).toBe('/')
    expect(formatCompactPath('')).toBe('')
  })

  it('supports Windows backslash paths cleanly', () => {
    expect(formatCompactPath('C:\\Users\\dev\\repos\\bee-work\\bridge')).toBe('…\\bee-work\\bridge')
  })
})
