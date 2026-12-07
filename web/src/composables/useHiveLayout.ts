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
  const bottomY = floorIndexToY(effectiveLevels)
  const outerRadius = 5.6
  const tanHalfFov = Math.tan((fovDeg * 0.5 * Math.PI) / 180)
  // Frame top 00M ring ~3.2% from top (+0.936) and bottom foundation ring ~2.5% from bottom (-0.95)
  const targetTopNdc = 0.936
  const targetBotNdc = -0.95
  const desiredMid = (targetTopNdc + targetBotNdc) * 0.5
  const desiredSpan = (targetTopNdc - targetBotNdc) * 0.5
  const pitchRad = 0.24
  const minCamY = 4.8

  let targetY = (topY + bottomY) * 0.5
  let dist = Math.max(((topY - bottomY) * 0.5) / (tanHalfFov * desiredSpan), 14)

  for (let iter = 0; iter < 16; iter++) {
    const camY = Math.max(targetY + dist * Math.sin(pitchRad), minCamY)
    const dy = camY - targetY
    if (dy > dist * 0.62) {
      dist = dy / 0.62
    }
    const horizDist = Math.sqrt(Math.max(dist * dist - dy * dy, 49))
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
    const curMid = (maxTop + minBot) * 0.5
    const curSpan = (maxTop - minBot) * 0.5

    targetY += (curMid - desiredMid) * dist * tanHalfFov * 0.85
    dist = Math.min(Math.max(dist * (curSpan / desiredSpan), 14), 165)
  }

  const camY = Math.max(targetY + dist * Math.sin(pitchRad), minCamY)
  const dy = camY - targetY
  const horizDist = Math.sqrt(Math.max(dist * dist - dy * dy, 49))
  const azimuth = 0.36

  return {
    camPos: [horizDist * Math.sin(azimuth), camY, horizDist * Math.cos(azimuth)],
    target: [0, targetY, 0],
  }
}
