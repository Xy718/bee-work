export const LEVEL_SPACING = 6.2
export const DEPTH_PER_LEVEL_M = 120
export const SURFACE_Y = 4.4

export function floorIndexToY(index: number): number {
  const val = -index * LEVEL_SPACING
  return val === 0 ? 0 : val
}

export function floorCode(index: number): string {
  return `B${index + 1}`
}

export function floorDepthMeters(index: number): number {
  return (index + 1) * DEPTH_PER_LEVEL_M
}

export function hiveOverviewCamera(floorCount: number): {
  camPos: [number, number, number]
  target: [number, number, number]
} {
  const effectiveLevels = Math.max(floorCount, 1)
  const bottomY = floorIndexToY(effectiveLevels)
  const midY = (SURFACE_Y + bottomY) * 0.5
  const span = Math.max(SURFACE_Y - bottomY, 12)
  const dist = Math.min(Math.max(span * 0.95, 16), 68)
  return {
    camPos: [dist * 0.42, midY + span * 0.16, dist * 0.92],
    target: [0, midY - 0.6, 0],
  }
}
