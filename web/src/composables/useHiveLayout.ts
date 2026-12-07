export const LEVEL_SPACING = 6.2
export const DEPTH_PER_LEVEL_M = 120
export const SURFACE_Y = 3.8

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

export function hiveOverviewCamera(
  floorCount: number,
  fovDeg = 42,
): {
  camPos: [number, number, number]
  target: [number, number, number]
} {
  const effectiveLevels = Math.max(floorCount, 1)
  const topBoundY = SURFACE_Y + 1.4
  const bottomBoundY = floorIndexToY(effectiveLevels) - 1.4
  const midY = (topBoundY + bottomBoundY) * 0.5
  const halfSpan = Math.max((topBoundY - bottomBoundY) * 0.5, 6.5)
  const tanHalfFov = Math.tan((fovDeg * 0.5 * Math.PI) / 180)
  const dist = Math.min(Math.max((halfSpan * 1.24) / tanHalfFov + 6.5, 24), 165)

  // Keep camera above B1 (y = 0) so B1 sits cleanly near the top of the frame with its upper deck visible
  const camY = Math.max(midY + dist * 0.3, 4.8)
  const dy = camY - midY
  const horizDist = Math.sqrt(Math.max(dist * dist - dy * dy, 144))
  const azimuth = 0.36

  return {
    camPos: [horizDist * Math.sin(azimuth), camY, horizDist * Math.cos(azimuth)],
    target: [0, midY, 0],
  }
}
