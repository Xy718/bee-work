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

export const DEFAULT_HIVE_FOV = 60

export function hiveOverviewCamera(
  floorCount: number,
  fovDeg = DEFAULT_HIVE_FOV,
): {
  camPos: [number, number, number]
  target: [number, number, number]
} {
  const effectiveLevels = Math.max(floorCount, 1)
  const topY = SURFACE_Y
  const bottomY = floorIndexToY(effectiveLevels)
  const topOuterRadius = 6.15
  const bottomOuterRadius = 5.65
  const tanHalfFov = Math.tan((fovDeg * 0.5 * Math.PI) / 180)

  // Wide-angle 3-point perspective: top portal ~2.8% from top (+0.944), bottom base ~2.5% from bottom (-0.95)
  const targetTopNdc = 0.944
  const targetBotNdc = -0.95
  const desiredMid = (targetTopNdc + targetBotNdc) * 0.5
  const desiredSpan = (targetTopNdc - targetBotNdc) * 0.5
  // Plunging ~31.5 deg downward pitch from above the surface portal for dramatic vertical convergence
  const pitchRad = 0.55
  const minCamY = 8.6
  const minHorizDist = 13.5

  let targetY = (topY + bottomY) * 0.45
  let dist = Math.max(((topY - bottomY) * 0.5) / (tanHalfFov * desiredSpan), 16)

  for (let iter = 0; iter < 20; iter++) {
    const camY = Math.max(targetY + dist * Math.sin(pitchRad), minCamY)
    const dy = camY - targetY
    const minDistForHoriz = Math.hypot(minHorizDist, dy)
    if (dist < minDistForHoriz) {
      dist = minDistForHoriz
    }
    const horizDist = Math.sqrt(Math.max(dist * dist - dy * dy, minHorizDist * minHorizDist))
    const len = Math.hypot(horizDist, dy)
    const sinP = dy / len
    const cosP = horizDist / len

    const projectNdcY = (r: number, y: number): number => {
      const depth = (horizDist - r) * cosP + (camY - y) * sinP
      const yCam = (horizDist - r) * sinP + (y - camY) * cosP
      return yCam / (depth * tanHalfFov)
    }

    const maxTop = Math.max(
      projectNdcY(topOuterRadius, topY),
      projectNdcY(-topOuterRadius, topY),
    )
    const minBot = Math.min(
      projectNdcY(bottomOuterRadius, bottomY),
      projectNdcY(-bottomOuterRadius, bottomY),
    )
    const curMid = (maxTop + minBot) * 0.5
    const curSpan = (maxTop - minBot) * 0.5

    targetY += (curMid - desiredMid) * dist * tanHalfFov * 0.75
    dist = Math.min(Math.max(dist * (curSpan / desiredSpan), minDistForHoriz), 165)
  }

  const camY = Math.max(targetY + dist * Math.sin(pitchRad), minCamY)
  const dy = camY - targetY
  const horizDist = Math.sqrt(Math.max(dist * dist - dy * dy, minHorizDist * minHorizDist))
  const azimuth = 0.4

  return {
    camPos: [horizDist * Math.sin(azimuth), camY, horizDist * Math.cos(azimuth)],
    target: [0, targetY, 0],
  }
}
