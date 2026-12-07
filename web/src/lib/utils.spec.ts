import { describe, expect, it } from 'vitest'
import { cn } from './utils'
import { axialToWorld, HEX_SIZE } from '@/composables/useHexLayout'

describe('web core helpers', () => {
  it('merges tailwind classes cleanly', () => {
    expect(cn('px-2 py-1', 'px-4')).toBe('py-1 px-4')
  })

  it('computes axial hex world coordinates', () => {
    expect(axialToWorld(0, 0)).toEqual({ x: 0, y: 0 })
    const neighbor = axialToWorld(1, 0)
    expect(neighbor.x).toBeCloseTo(HEX_SIZE * Math.sqrt(3))
    expect(neighbor.y).toBe(0)
  })
})
