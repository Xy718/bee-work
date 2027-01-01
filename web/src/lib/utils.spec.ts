import { describe, expect, it } from 'vitest'
import { cn, shortSessionId } from './utils'
import { axialToWorld, HEX_SIZE } from '@/composables/useHexLayout'
import {
  DEPTH_PER_LEVEL_M,
  floorCode,
  floorDepthMeters,
  floorIndexToY,
  hiveOverviewCamera,
  LEVEL_SPACING,
} from '@/composables/useHiveLayout'

describe('web core helpers', () => {
  it('merges tailwind classes cleanly', () => {
    expect(cn('px-2 py-1', 'px-4')).toBe('py-1 px-4')
  })

  it('extracts distinct trailing random chars for UUIDv7 session IDs', () => {
    const s1 = '01a2d12f-ecf5-7310-9525-15cd17315335'
    const s2 = '01a2d12f-edce-7033-a094-d48e57d88591'
    expect(shortSessionId(s1, 6)).toBe('315335')
    expect(shortSessionId(s2, 6)).toBe('d88591')
    expect(shortSessionId(s1, 6)).not.toBe(shortSessionId(s2, 6))
  })

  it('computes axial hex world coordinates', () => {
    expect(axialToWorld(0, 0)).toEqual({ x: 0, y: 0 })
    const neighbor = axialToWorld(1, 0)
    expect(neighbor.x).toBeCloseTo(HEX_SIZE * Math.sqrt(3))
    expect(neighbor.y).toBe(0)
  })

  it('computes underground hive vertical stacking coordinates and global overview framing', () => {
    expect(floorIndexToY(0)).toBe(0)
    expect(floorIndexToY(1)).toBeCloseTo(-LEVEL_SPACING)
    expect(floorIndexToY(3)).toBeCloseTo(-3 * LEVEL_SPACING)
    expect(floorCode(0)).toBe('B1')
    expect(floorCode(3)).toBe('B4')
    expect(floorDepthMeters(0)).toBe(DEPTH_PER_LEVEL_M)
    expect(floorDepthMeters(3)).toBe(4 * DEPTH_PER_LEVEL_M)

    const overview4 = hiveOverviewCamera(4)
    const overview6 = hiveOverviewCamera(6)
    expect(overview4.camPos[1]).toBeGreaterThanOrEqual(8.5)
    expect(overview4.camPos[2]).toBeGreaterThan(12)
    expect(overview6.camPos[2]).toBeGreaterThan(overview4.camPos[2])
    expect(overview4.target[0]).toBe(0)
    expect(overview4.target[1]).toBeLessThan(0)
    expect(overview4.target[2]).toBe(0)
  })
})
