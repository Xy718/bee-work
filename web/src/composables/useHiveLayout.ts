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
  const topY = SURFACE_Y
  const bottomY = floorIndexToY(effectiveLevels) - 1.2
  const outerRadius = 5.6
  const tanHalfFov = Math.tan((fovDeg * 0.5 * Math.PI) / 180)
  // Fill ~92% of viewport height (~4% top margin, ~4% bottom margin across full 360 rotation)
  const desiredNdc = 0.92
  const pitchRad = 0.25
  const minCamY = 4.8

  let targetY = (topY + bottomY) * 0.5
  let dist = Math.max(((topY - bottomY) * 0.5) / (tanHalfFov * desiredNdc), 15)

  for (let iter = 0; iter < 12; iter++) {
    const camY = Math.max(targetY + dist * Math.sin(pitchRad), minCamY)
    const dy = camY - targetY
    if (dy > dist * 0.62) {
      dist = dy / 0.62
    }
    const horizDist = Math.sqrt(Math.max(dist * dist - dy * dy, 64))
    const len = Math.hypot(horizDist, dy)
    const sinP = dy / len
    const cosP = horizDist / len

    const projectNdcY = (r: number, y: number): number => {
      const depth = (horizDist - r) * cosP + (camY - y) * sinP
      const yCam = (horizDist - r) * sinP + (y - camY) * cosP
      return yCam / (depth * tanHalfFov)
    }

    const maxTop = Math.max(projectNdcY(outerRadius, topY), projectNdcY(-outerRadius, topY))
    const minBot = Math.min(projectNdcY(outerRadius, bottomY), projectNdcY(-outerRadius, bottomY))
    const midNdc = (maxTop + minBot) * 0.5
    const spanNdc = (maxTop - minBot) * 0.5

    targetY += midNdc * dist * tanHalfFov * 0.85
    dist = Math.min(Math.max(dist * (spanNdc / desiredNdc), 15), 165)
  }

  const camY = Math.max(targetY + dist * Math.sin(pitchRad), minCamY)
  const dy = camY - targetY
  const horizDist = Math.sqrt(Math.max(dist * dist - dy * dy, 64))
  const azimuth = 0.36

  return {
    camPos: [horizDist * Math.sin(azimuth), camY, horizDist * Math.cos(azimuth)],
    target: [0, targetY, 0],
  }
}
