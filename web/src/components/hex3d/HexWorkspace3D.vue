<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as THREE from 'three'
import { Text } from 'troika-three-text'
import { Minus, Plus, RotateCcw } from 'lucide-vue-next'
import { useThreeScene } from '@/composables/useThreeScene'
import { useOrbitControls } from '@/composables/useOrbitControls'
import { useHexRaycaster } from '@/composables/useHexRaycaster'
import { axialToWorld, HEX_SIZE } from '@/composables/useHexLayout'

export interface WorkspaceAgentItem {
  id: string
  slug: string
  display_name: string
  role_title: string
  provider_id: string
  driver_id: string | null
  model: string
  working_dir: string
  permission_mode?: string
  device_id: string | null
  device_online: boolean
  is_coordinator: boolean
  external_session_id?: string | null
  session_title?: string
  hex_q: number
  hex_r: number
  runtime_state: string
  last_error: string
}

export interface WorkspaceCorridorItem {
  id: string
  hex_q: number
  hex_r: number
  label?: string
}

export interface WorkspaceDelegationLink {
  fromAgentId: string
  toAgentId: string
}

const props = defineProps<{
  agents: WorkspaceAgentItem[]
  corridors?: WorkspaceCorridorItem[]
  delegations?: WorkspaceDelegationLink[]
  selectedAgentId: string | null
  selectedSlot?: { q: number; r: number } | null
  selectedCorridorId?: string | null
}>()

const emit = defineEmits<{
  (e: 'agent-click', agent: WorkspaceAgentItem): void
  (e: 'empty-click', coord: { q: number; r: number }): void
  (e: 'empty-dblclick', coord: { q: number; r: number }): void
  (e: 'corridor-click', corridor: WorkspaceCorridorItem): void
  (e: 'blackboard-click'): void
}>()

const { t, locale } = useI18n()

const AXIAL_DIRS: [number, number][] = [
  [1, 0],
  [0, 1],
  [-1, 1],
  [-1, 0],
  [0, -1],
  [1, -1],
]

const HEX_CENTER_DIST = HEX_SIZE * Math.sqrt(3)
const HALF_CENTER_DIST = HEX_CENTER_DIST * 0.5

const DIR_VECTORS: Array<{ dx: number; dz: number; angle: number }> = AXIAL_DIRS.map(([dq, dr]) => {
  const { x, y: z } = axialToWorld(dq, dr)
  const len = Math.hypot(x, z) || 1
  const dx = x / len
  const dz = z / len
  return { dx, dz, angle: Math.atan2(dx, dz) }
})

function coordKey(q: number, r: number): string {
  return `${q}:${r}`
}

function hexDistance(aq: number, ar: number, bq: number, br: number): number {
  const dq = aq - bq
  const dr = ar - br
  return (Math.abs(dq) + Math.abs(dr) + Math.abs(dq + dr)) / 2
}

const containerRef = ref<HTMLElement | null>(null)
const { scene, camera, renderer, addToLoop } = useThreeScene(containerRef, {
  cameraPos: [0, 7.4, 9.4],
  fov: 46,
})

scene.background = new THREE.Color(0x0a0a0b)
scene.fog = new THREE.FogExp2(0x0a0a0b, 0.022)

const orbitControls = useOrbitControls(camera, renderer, {
  minDistance: 4,
  maxDistance: 26,
})
addToLoop(() => orbitControls.update())

// Strictly raycast explicit 3D hit plates & station cores (never THREE.Line or Text)
const { hoveredId, selectedId, dblclickId } = useHexRaycaster(scene, camera, containerRef, {
  meshFilter: (obj) => obj.userData?.isHexHit === true,
  preferClosestHit: true,
  directMatchOnly: true,
})

// Warm carbon lighting (zero blue/purple)
const ambient = new THREE.AmbientLight(0xf4f4f5, 1.0)
scene.add(ambient)
const dirLight = new THREE.DirectionalLight(0xfef3c7, 1.15)
dirLight.position.set(6, 14, 8)
scene.add(dirLight)

// Background honeycomb hex lattice (replaces Cartesian square GridHelper)
function createBackgroundHoneycombLattice(range = 7): THREE.LineSegments {
  const vertices: number[] = []
  const angles = Array.from({ length: 6 }, (_, i) => (Math.PI / 3) * i + Math.PI / 6)
  for (let q = -range; q <= range; q++) {
    for (let r = -range; r <= range; r++) {
      if (hexDistance(q, r, 0, 0) > range) continue
      const { x, y: z } = axialToWorld(q, r)
      for (let i = 0; i < 6; i++) {
        const a1 = angles[i]
        const a2 = angles[(i + 1) % 6]
        vertices.push(x + HEX_SIZE * Math.cos(a1), -0.055, z + HEX_SIZE * Math.sin(a1))
        vertices.push(x + HEX_SIZE * Math.cos(a2), -0.055, z + HEX_SIZE * Math.sin(a2))
      }
    }
  }
  const geo = new THREE.BufferGeometry()
  geo.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3))
  const mat = new THREE.LineBasicMaterial({
    color: 0x242429,
    transparent: true,
    opacity: 0.65,
  })
  return new THREE.LineSegments(geo, mat)
}

const honeycombLattice = createBackgroundHoneycombLattice(7)
scene.add(honeycombLattice)

const worldGroup = new THREE.Group()
scene.add(worldGroup)

const pulseGroup = new THREE.Group()
scene.add(pulseGroup)

const spawnFxGroup = new THREE.Group()
scene.add(spawnFxGroup)

// Shared geometries (0.84 platform footprint creates crisp Division-style inter-hex bridge channels while hit plates stay 0.98)
const PLATFORM_RIM_OFFSET = 0.84
const hexGeo = new THREE.CylinderGeometry(HEX_SIZE * 0.84, HEX_SIZE * 0.84, 0.13, 6)
const emptyPadGeo = new THREE.CylinderGeometry(HEX_SIZE * 0.88, HEX_SIZE * 0.88, 0.04, 6)
const corridorDeckGeo = new THREE.CylinderGeometry(HEX_SIZE * 0.84, HEX_SIZE * 0.86, 0.06, 6)
const corridorHubGeo = new THREE.CylinderGeometry(0.25, 0.29, 0.06, 6)
const corridorBeaconGeo = new THREE.CylinderGeometry(0.075, 0.075, 0.065, 6)
// Full-cell flat hit plate covering 98% of the true hexagon right up to the honeycomb border
const fullHexHitGeo = new THREE.CylinderGeometry(HEX_SIZE * 0.98, HEX_SIZE * 0.98, 0.03, 6)
const plinthGeo = new THREE.CylinderGeometry(0.4, 0.5, 0.13, 6)
const corePrismGeo = new THREE.CylinderGeometry(0.2, 0.2, 0.34, 6)
const bbConsoleGeo = new THREE.CylinderGeometry(0.46, 0.54, 0.19, 6)
const pulseChevronGeo = new THREE.CylinderGeometry(0.065, 0.065, 0.04, 6)
const tieBarGeo = new THREE.BoxGeometry(0.26, 0.024, 0.036)
const dockingCollarGeo = new THREE.BoxGeometry(0.35, 0.034, 0.056)
const hitInvisibleMat = new THREE.MeshBasicMaterial({ visible: false, side: THREE.DoubleSide })

const sharedGeos = new Set<THREE.BufferGeometry>([
  hexGeo,
  emptyPadGeo,
  corridorDeckGeo,
  corridorHubGeo,
  corridorBeaconGeo,
  fullHexHitGeo,
  plinthGeo,
  corePrismGeo,
  bbConsoleGeo,
  pulseChevronGeo,
  tieBarGeo,
  dockingCollarGeo,
])

interface CoreAnimItem {
  agentId: string
  mesh: THREE.Object3D
  baseY: number
  active: boolean
  phase: number
}

interface CorridorPulseRoute {
  points: THREE.Vector3[]
  cumLengths: number[]
  totalLength: number
  cycleLength: number
  speed: number
  peakOpacity: number
  offsetDist: number
  mesh: THREE.Mesh
  mat: THREE.MeshBasicMaterial
}

interface SpawnFxAnim {
  root: THREE.Group
  beamMat: THREE.MeshBasicMaterial
  beamMesh: THREE.Mesh
  ring1: THREE.Line
  ring1Mat: THREE.LineBasicMaterial
  ring2: THREE.Line
  ring2Mat: THREE.LineBasicMaterial
  packet: THREE.Mesh
  packetMat: THREE.MeshBasicMaterial
  targetX: number
  targetZ: number
  startTime: number
  duration: number
}

const coreAnims: CoreAnimItem[] = []
const pulseRoutes: CorridorPulseRoute[] = []
const spawnAnims: SpawnFxAnim[] = []
const spawnStartTimes = new Map<string, number>()
const labelCache = new Map<string, Text>()
const activeLabels: Text[] = []

function makeHexLoopPoints(radius: number, y = 0): THREE.Vector3[] {
  const pts: THREE.Vector3[] = []
  for (let i = 0; i <= 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    pts.push(new THREE.Vector3(radius * Math.cos(angle), y, radius * Math.sin(angle)))
  }
  return pts
}

function addFullHexHitPlate(parent: THREE.Object3D, hexId: string, localY: number) {
  const hitMesh = new THREE.Mesh(fullHexHitGeo, hitInvisibleMat)
  hitMesh.position.set(0, localY, 0)
  hitMesh.userData = { hexId, isHexHit: true }
  parent.add(hitMesh)
}

function disposeGroupChildren(group: THREE.Group) {
  while (group.children.length > 0) {
    const child = group.children[0]
    group.remove(child)
    child.traverse((obj) => {
      if ('isTroikaText' in obj || typeof (obj as { sync?: unknown }).sync === 'function') {
        return
      }
      const geo = (obj as THREE.Mesh).geometry
      if (geo && !sharedGeos.has(geo)) {
        geo.dispose?.()
      }
      const mat = (obj as THREE.Mesh).material
      if (Array.isArray(mat)) {
        mat.forEach((m) => {
          if (m !== hitInvisibleMat) m.dispose?.()
        })
      } else if (mat && mat !== hitInvisibleMat) {
        ;(mat as THREE.Material).dispose?.()
      }
    })
  }
}

function clearWorldGroup() {
  coreAnims.length = 0
  pulseRoutes.length = 0
  for (const lbl of activeLabels) {
    lbl.removeFromParent()
  }
  activeLabels.length = 0
  disposeGroupChildren(worldGroup)
  disposeGroupChildren(pulseGroup)
}

function acquireBillboardLabel(
  cacheKey: string,
  usedKeys: Set<string>,
  text: string,
  color: number,
  y: number,
  fontSize = 0.17,
): Text {
  usedKeys.add(cacheKey)
  let label = labelCache.get(cacheKey)
  let needsSync = false
  if (!label) {
    label = new Text()
    label.anchorX = 'center'
    label.anchorY = 'middle'
    const styled = label as Text & {
      outlineWidth?: number
      outlineColor?: number
      material?: THREE.Material | THREE.Material[]
    }
    styled.outlineWidth = 0.018
    styled.outlineColor = 0x09090b
    label.renderOrder = 12
    label.raycast = () => {}
    if (styled.material) {
      const mats = Array.isArray(styled.material) ? styled.material : [styled.material]
      for (const m of mats) {
        m.depthTest = false
        m.depthWrite = false
      }
    }
    labelCache.set(cacheKey, label)
    needsSync = true
  }
  if (label.text !== text) {
    label.text = text
    needsSync = true
  }
  if (label.fontSize !== fontSize) {
    label.fontSize = fontSize
    needsSync = true
  }
  if (label.color !== color) {
    label.color = color
  }
  label.position.set(0, y, 0)
  label.quaternion.copy(camera.quaternion)
  if (needsSync) {
    label.sync()
  }
  activeLabels.push(label)
  return label
}

function pruneUnusedLabels(usedKeys: Set<string>) {
  for (const [k, lbl] of labelCache.entries()) {
    if (!usedKeys.has(k)) {
      lbl.removeFromParent()
      lbl.dispose()
      labelCache.delete(k)
    }
  }
}

function resolveAgentStatus(agent: WorkspaceAgentItem): { color: number; active: boolean } {
  if (!agent.device_online || agent.runtime_state === 'offline') {
    return { color: 0x52525b, active: false }
  }
  if (
    agent.runtime_state === 'thinking' ||
    agent.runtime_state === 'tool_running' ||
    agent.runtime_state === 'replying'
  ) {
    return { color: 0xfbbf24, active: true }
  }
  if (agent.runtime_state === 'passed') {
    return { color: 0xa1a1aa, active: false }
  }
  if (agent.runtime_state === 'error') {
    return { color: 0xef4444, active: false }
  }
  return { color: 0x10b981, active: false }
}

/**
 * 构建一段 3D 双轨发光战术栈桥（从 local origin 沿 dirIdx 方向，起点 startOffset 到终点 endOffset）
 */
function buildDualRailCatwalkSegment(
  parent: THREE.Group,
  originX: number,
  originZ: number,
  dirIdx: number,
  startOffset: number,
  endOffset: number,
  opts: {
    y?: number
    highlighted?: boolean
    active?: boolean
    ghostConduit?: boolean
    withDockCollars?: boolean
  } = {},
) {
  const segLen = endOffset - startOffset
  if (segLen <= 0.05) return
  const { dx, dz, angle } = DIR_VECTORS[dirIdx]
  const midDist = (startOffset + endOffset) * 0.5
  const midX = originX + dx * midDist
  const midZ = originZ + dz * midDist
  const perpX = -dz
  const perpZ = dx
  const y = opts.y ?? 0.082

  const isHot = Boolean(opts.active)
  const isHi = Boolean(opts.highlighted || opts.active)
  const isGhost = Boolean(opts.ghostConduit)

  // 1. Central metallic walkway deck plank
  const deckWidth = isGhost ? 0.18 : 0.27
  const deckGeo = new THREE.BoxGeometry(deckWidth, isGhost ? 0.014 : 0.022, segLen)
  const deckMat = new THREE.MeshStandardMaterial({
    color: isHi ? 0x292218 : 0x1c1a17,
    emissive: new THREE.Color(isHot ? 0xb45309 : isHi ? 0x78350f : 0x27201a),
    emissiveIntensity: isHot ? 0.45 : isHi ? 0.3 : 0.18,
    metalness: 0.55,
    roughness: 0.42,
    transparent: isGhost,
    opacity: isGhost ? 0.72 : 1,
  })
  const deckMesh = new THREE.Mesh(deckGeo, deckMat)
  deckMesh.position.set(midX, y, midZ)
  deckMesh.rotation.y = angle
  parent.add(deckMesh)

  // 2. Dual raised glowing amber guide rails
  const railOffset = isGhost ? 0.105 : 0.148
  const railWidth = isGhost ? 0.03 : 0.042
  const railHeight = isGhost ? 0.024 : 0.034
  const railGeo = new THREE.BoxGeometry(railWidth, railHeight, segLen + 0.02)
  const railColor = isHot ? 0xfde68a : isHi ? 0xfbbf24 : 0xf59e0b
  const railEmissive = isHot ? 0xfbbf24 : isHi ? 0xf59e0b : 0xd97706
  const railMat = new THREE.MeshStandardMaterial({
    color: railColor,
    emissive: new THREE.Color(railEmissive),
    emissiveIntensity: isHot ? 1.1 : isHi ? 0.85 : isGhost ? 0.45 : 0.68,
    metalness: 0.35,
    roughness: 0.25,
    transparent: isGhost,
    opacity: isGhost ? 0.78 : 0.96,
  })

  const leftRail = new THREE.Mesh(railGeo, railMat)
  leftRail.position.set(midX + perpX * railOffset, y + 0.012, midZ + perpZ * railOffset)
  leftRail.rotation.y = angle
  parent.add(leftRail)

  const rightRail = new THREE.Mesh(railGeo, railMat)
  rightRail.position.set(midX - perpX * railOffset, y + 0.012, midZ - perpZ * railOffset)
  rightRail.rotation.y = angle
  parent.add(rightRail)

  // 3. Center fiber-optic conduit line
  const spineGeo = new THREE.BoxGeometry(0.02, 0.01, segLen * 0.94)
  const spineMat = new THREE.MeshBasicMaterial({
    color: isHot ? 0xfef3c7 : isHi ? 0xfbbf24 : 0xd97706,
    transparent: true,
    opacity: isHot ? 0.95 : isHi ? 0.8 : 0.52,
  })
  const spineMesh = new THREE.Mesh(spineGeo, spineMat)
  spineMesh.position.set(midX, y + 0.015, midZ)
  spineMesh.rotation.y = angle
  parent.add(spineMesh)

  // 4. Transverse deck tie-bars & platform docking collars
  if (!isGhost) {
    const tieCount = Math.max(2, Math.floor(segLen / 0.28))
    const tieMat = new THREE.MeshStandardMaterial({
      color: 0x3f3a32,
      emissive: new THREE.Color(0x78350f),
      emissiveIntensity: 0.2,
      metalness: 0.6,
      roughness: 0.35,
    })
    for (let k = 1; k <= tieCount; k++) {
      const d = startOffset + (segLen * k) / (tieCount + 1)
      const tie = new THREE.Mesh(tieBarGeo, tieMat)
      tie.position.set(originX + dx * d, y + 0.006, originZ + dz * d)
      tie.rotation.y = angle
      parent.add(tie)
    }
  }

  if (opts.withDockCollars) {
    const collarMat = new THREE.MeshStandardMaterial({
      color: 0x27241d,
      emissive: new THREE.Color(isHi ? 0xd97706 : 0x92400e),
      emissiveIntensity: isHi ? 0.55 : 0.32,
      metalness: 0.65,
      roughness: 0.3,
    })
    const collarOffsets =
      startOffset > 0.1 ? [startOffset + 0.03, endOffset - 0.03] : [endOffset - 0.03]
    for (const d of collarOffsets) {
      const collar = new THREE.Mesh(dockingCollarGeo, collarMat)
      collar.position.set(originX + dx * d, y + 0.01, originZ + dz * d)
      collar.rotation.y = angle
      parent.add(collar)
    }
  }
}

/**
 * 在已铺设/自动连通的真实栈桥无向图上求两点间最短节点序列
 */
function findShortestCatwalkPath(
  startKey: string,
  goalKey: string,
  graph: Map<string, Set<string>>,
): string[] {
  if (startKey === goalKey) return [startKey]
  if (!graph.has(startKey) || !graph.has(goalKey)) return []
  const prev = new Map<string, string>()
  const visited = new Set<string>([startKey])
  const queue: string[] = [startKey]

  while (queue.length > 0) {
    const cur = queue.shift()!
    if (cur === goalKey) break
    for (const nxt of graph.get(cur) || []) {
      if (visited.has(nxt)) continue
      visited.add(nxt)
      prev.set(nxt, cur)
      queue.push(nxt)
    }
  }

  if (!prev.has(goalKey)) return []
  const path: string[] = []
  let cursor: string | undefined = goalKey
  while (cursor) {
    path.unshift(cursor)
    cursor = prev.get(cursor)
  }
  return path
}

/**
 * 求选中工蜂通过直接连桥或中转过道直达的所有关联台面路径（不穿过其他工蜂台面中转）
 */
function findDirectCatwalkNeighborPaths(
  sourceKey: string,
  graph: Map<string, Set<string>>,
  platformKeys: Set<string>,
): string[][] {
  if (!graph.has(sourceKey)) return []
  const prev = new Map<string, string>()
  const visited = new Set<string>([sourceKey])
  const queue: string[] = [sourceKey]
  const reachedPlatforms: string[] = []

  while (queue.length > 0) {
    const cur = queue.shift()!
    // Reached another station platform: record it and do not expand through its deck
    if (cur !== sourceKey && platformKeys.has(cur)) {
      reachedPlatforms.push(cur)
      continue
    }
    for (const nxt of graph.get(cur) || []) {
      if (visited.has(nxt)) continue
      visited.add(nxt)
      prev.set(nxt, cur)
      queue.push(nxt)
    }
  }

  return reachedPlatforms.map((targetKey) => {
    const path: string[] = []
    let cursor: string | undefined = targetKey
    while (cursor) {
      path.unshift(cursor)
      cursor = prev.get(cursor)
    }
    return path
  })
}

function keyToWorldXZ(key: string): { x: number; z: number } {
  const [qStr, rStr] = key.split(':')
  const { x, y: z } = axialToWorld(Number(qStr), Number(rStr))
  return { x, z }
}

/**
 * 将节点路径裁剪到工位外缘锁扣处（避免信号小球钻进黑板或工蜂中心实心底座里隐身）
 */
function buildRimClippedPolyline(pathKeys: string[], platformKeys: Set<string>): THREE.Vector3[] {
  if (pathKeys.length < 2) return []
  const raw = pathKeys.map((k) => keyToWorldXZ(k))
  const y = 0.108
  const pts = raw.map((p) => new THREE.Vector3(p.x, y, p.z))

  if (platformKeys.has(pathKeys[0])) {
    const dir = new THREE.Vector3().subVectors(pts[1], pts[0])
    const len = dir.length()
    if (len > PLATFORM_RIM_OFFSET + 0.05) {
      pts[0].addScaledVector(dir.normalize(), PLATFORM_RIM_OFFSET)
    }
  }

  const lastIdx = pathKeys.length - 1
  if (platformKeys.has(pathKeys[lastIdx])) {
    const dir = new THREE.Vector3().subVectors(pts[lastIdx - 1], pts[lastIdx])
    const len = dir.length()
    if (len > PLATFORM_RIM_OFFSET + 0.05) {
      pts[lastIdx].addScaledVector(dir.normalize(), PLATFORM_RIM_OFFSET)
    }
  }

  return pts
}

function registerPulsePolyline(
  pts: THREE.Vector3[],
  opts: { color: number; speed: number; peakOpacity: number; phaseIndex: number },
) {
  if (pts.length < 2) return
  const cumLengths: number[] = [0]
  let total = 0
  for (let i = 0; i < pts.length - 1; i++) {
    total += pts[i].distanceTo(pts[i + 1])
    cumLengths.push(total)
  }
  if (total < 0.12) return

  const cycleLength = Math.max(total + 0.72, 1.35)
  const pMat = new THREE.MeshBasicMaterial({
    color: opts.color,
    transparent: true,
    opacity: 0,
  })
  const pMesh = new THREE.Mesh(pulseChevronGeo, pMat)
  pMesh.position.copy(pts[0])
  pMesh.visible = false
  pulseGroup.add(pMesh)

  pulseRoutes.push({
    points: pts,
    cumLengths,
    totalLength: total,
    cycleLength,
    speed: opts.speed,
    peakOpacity: opts.peakOpacity,
    offsetDist: (opts.phaseIndex * 0.43) % cycleLength,
    mesh: pMesh,
    mat: pMat,
  })
}
/**
 * 计算工蜂回到中央黑板 (0, 0) 的最优六边形路径（优先走显式过道与相邻已占用节点）
 */
function findBestHexRouteToBlackboard(
  targetQ: number,
  targetR: number,
  corridorSet: Set<string>,
  agentSet: Set<string>,
  maxRadius: number,
): Array<{ q: number; r: number }> {
  const startKey = '0:0'
  const goalKey = coordKey(targetQ, targetR)
  if (startKey === goalKey) return [{ q: 0, r: 0 }]

  // Dijkstra: corridor step cost 1, occupied agent/blackboard step cost 2, empty cell fallback cost 6
  const dist = new Map<string, number>([[startKey, 0]])
  const prev = new Map<string, string>()
  const queue: Array<{ q: number; r: number; cost: number }> = [{ q: 0, r: 0, cost: 0 }]

  while (queue.length > 0) {
    queue.sort((a, b) => a.cost - b.cost)
    const cur = queue.shift()!
    const curKey = coordKey(cur.q, cur.r)
    if (curKey === goalKey) break
    if (cur.cost > (dist.get(curKey) ?? Infinity)) continue

    for (const [dq, dr] of AXIAL_DIRS) {
      const nq = cur.q + dq
      const nr = cur.r + dr
      if (hexDistance(nq, nr, 0, 0) > maxRadius + 1) continue
      const nKey = coordKey(nq, nr)
      let stepCost = 6
      if (nKey === goalKey || corridorSet.has(nKey)) {
        stepCost = 1
      } else if (agentSet.has(nKey) || nKey === startKey) {
        stepCost = 2
      }
      const nextCost = cur.cost + stepCost
      if (nextCost < (dist.get(nKey) ?? Infinity)) {
        dist.set(nKey, nextCost)
        prev.set(nKey, curKey)
        queue.push({ q: nq, r: nr, cost: nextCost })
      }
    }
  }

  const path: Array<{ q: number; r: number }> = []
  let cursor: string | undefined = goalKey
  if (!prev.has(goalKey)) {
    return [
      { q: 0, r: 0 },
      { q: targetQ, r: targetR },
    ]
  }
  while (cursor) {
    const [qStr, rStr] = cursor.split(':')
    path.unshift({ q: Number(qStr), r: Number(rStr) })
    cursor = prev.get(cursor)
  }
  return path
}

function rebuildScene() {
  clearWorldGroup()
  const usedLabelKeys = new Set<string>()

  const corridors = props.corridors || []
  const corridorMap = new Map<string, WorkspaceCorridorItem>()
  for (const c of corridors) {
    corridorMap.set(coordKey(c.hex_q, c.hex_r), c)
  }
  const corridorSet = new Set<string>(corridorMap.keys())
  const agentMap = new Map<string, WorkspaceAgentItem>()
  for (const ag of props.agents) {
    agentMap.set(coordKey(ag.hex_q, ag.hex_r), ag)
  }
  const agentSet = new Set<string>(agentMap.keys())

  const occupied = new Set<string>(['0:0', ...corridorSet, ...agentSet])

  let maxRing = 3
  for (const ag of props.agents) {
    maxRing = Math.max(maxRing, hexDistance(ag.hex_q, ag.hex_r, 0, 0) + 1)
  }
  for (const c of corridors) {
    maxRing = Math.max(maxRing, hexDistance(c.hex_q, c.hex_r, 0, 0) + 1)
  }
  maxRing = Math.min(maxRing, 6)

  // Record every rendered catwalk edge into a unified graph for demand-driven signal pulse routing
  const catwalkGraph = new Map<string, Set<string>>()
  function linkCatwalkNodes(aKey: string, bKey: string) {
    if (!catwalkGraph.has(aKey)) catwalkGraph.set(aKey, new Set())
    if (!catwalkGraph.has(bKey)) catwalkGraph.set(bKey, new Set())
    catwalkGraph.get(aKey)!.add(bKey)
    catwalkGraph.get(bKey)!.add(aKey)
  }
  // Precompute unoccupied cells acting as auto-transit corridor junctions
  const autoTransitCells = new Map<string, { q: number; r: number }>()
  for (const ag of props.agents) {
    const route = findBestHexRouteToBlackboard(ag.hex_q, ag.hex_r, corridorSet, agentSet, maxRing)
    for (const step of route) {
      const sKey = coordKey(step.q, step.r)
      if (!occupied.has(sKey)) {
        autoTransitCells.set(sKey, { q: step.q, r: step.r })
      }
    }
  }

  // 1. Center (0, 0): Shared Blackboard Command Core
  const bbHovered = hoveredId.value === '__blackboard__'
  const bbGroup = new THREE.Group()
  bbGroup.position.set(0, 0, 0)

  const bbMat = new THREE.MeshStandardMaterial({
    color: 0x1b1815,
    emissive: new THREE.Color(bbHovered ? 0xf59e0b : 0x92400e),
    emissiveIntensity: bbHovered ? 0.42 : 0.24,
    metalness: 0.5,
    roughness: 0.38,
  })
  const bbHex = new THREE.Mesh(hexGeo, bbMat)
  bbGroup.add(bbHex)

  const bbConsoleMat = new THREE.MeshStandardMaterial({
    color: 0x24201a,
    emissive: new THREE.Color(0xd97706),
    emissiveIntensity: bbHovered ? 0.45 : 0.3,
    metalness: 0.65,
    roughness: 0.3,
  })
  const bbConsole = new THREE.Mesh(bbConsoleGeo, bbConsoleMat)
  bbConsole.position.set(0, 0.16, 0)
  bbConsole.userData = { hexId: '__blackboard__', isHexHit: true }
  bbGroup.add(bbConsole)

  addFullHexHitPlate(bbGroup, '__blackboard__', 0.075)

  bbGroup.add(
    new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(HEX_SIZE * 0.85, 0.068)),
      new THREE.LineBasicMaterial({
        color: bbHovered ? 0xfbbf24 : 0xf59e0b,
        transparent: true,
        opacity: bbHovered ? 1 : 0.88,
      }),
    ),
  )
  bbGroup.add(
    acquireBillboardLabel(
      '__blackboard__',
      usedLabelKeys,
      t('workspace.blackboard'),
      0xfbbf24,
      0.46,
      0.185,
    ),
  )
  worldGroup.add(bbGroup)

  // 2. Explicit Corridor Hex Nodes (过道节点)
  for (const corridor of corridors) {
    const cKey = coordKey(corridor.hex_q, corridor.hex_r)
    if (cKey === '0:0' || agentSet.has(cKey)) continue
    const { x, y: z } = axialToWorld(corridor.hex_q, corridor.hex_r)
    const hexTag = `corridor:${corridor.id}`
    const isHovered = hoveredId.value === hexTag
    const isSelected =
      props.selectedCorridorId === corridor.id ||
      (props.selectedSlot?.q === corridor.hex_q && props.selectedSlot?.r === corridor.hex_r)

    const cGroup = new THREE.Group()
    cGroup.position.set(x, 0, z)

    // Recessed hexagonal transit deck
    const deckMat = new THREE.MeshStandardMaterial({
      color: isSelected || isHovered ? 0x262017 : 0x171614,
      emissive: new THREE.Color(isSelected ? 0xb45309 : isHovered ? 0x92400e : 0x451a03),
      emissiveIntensity: isSelected ? 0.42 : isHovered ? 0.32 : 0.2,
      metalness: 0.48,
      roughness: 0.45,
    })
    const deckMesh = new THREE.Mesh(corridorDeckGeo, deckMat)
    deckMesh.position.set(0, 0.015, 0)
    cGroup.add(deckMesh)

    // Outer & inner hexagonal tactical rims
    cGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(HEX_SIZE * 0.85, 0.048)),
        new THREE.LineBasicMaterial({
          color: isSelected || isHovered ? 0xfbbf24 : 0xd97706,
          transparent: true,
          opacity: isSelected || isHovered ? 0.98 : 0.72,
        }),
      ),
    )

    // Central hexagonal transit junction hub
    const hubMat = new THREE.MeshStandardMaterial({
      color: 0x272118,
      emissive: new THREE.Color(isSelected || isHovered ? 0xf59e0b : 0xb45309),
      emissiveIntensity: isSelected || isHovered ? 0.65 : 0.4,
      metalness: 0.6,
      roughness: 0.32,
    })
    const hubMesh = new THREE.Mesh(corridorHubGeo, hubMat)
    hubMesh.position.set(0, 0.056, 0)
    cGroup.add(hubMesh)

    cGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(0.27, 0.09)),
        new THREE.LineBasicMaterial({
          color: isSelected || isHovered ? 0xfde68a : 0xf59e0b,
          transparent: true,
          opacity: 0.95,
        }),
      ),
    )

    const beaconMat = new THREE.MeshBasicMaterial({
      color: isSelected || isHovered ? 0xfef3c7 : 0xfbbf24,
    })
    const beacon = new THREE.Mesh(corridorBeaconGeo, beaconMat)
    beacon.position.set(0, 0.078, 0)
    cGroup.add(beacon)

    // Radiate dual-rail illuminated catwalk arms to every adjacent occupied hex
    let connectedArms = 0
    for (let dirIdx = 0; dirIdx < 6; dirIdx++) {
      const [dq, dr] = AXIAL_DIRS[dirIdx]
      const nKey = coordKey(corridor.hex_q + dq, corridor.hex_r + dr)
      if (!occupied.has(nKey) && !autoTransitCells.has(nKey)) continue
      connectedArms++
      linkCatwalkNodes(cKey, nKey)
      // Dock cleanly onto neighbor platform's outer rim (HEX_CENTER_DIST - PLATFORM_RIM_OFFSET) without invading its deck
      const neighborIsPlatform = nKey === '0:0' || agentSet.has(nKey)
      const neighborAg = agentMap.get(nKey)
      const armActive = Boolean(
        neighborAg &&
          (neighborAg.runtime_state === 'thinking' ||
            neighborAg.runtime_state === 'tool_running' ||
            neighborAg.runtime_state === 'replying'),
      )
      const armHighlighted =
        isSelected || isHovered || Boolean(neighborAg && neighborAg.id === props.selectedAgentId)
      buildDualRailCatwalkSegment(
        cGroup,
        0,
        0,
        dirIdx,
        0.23,
        neighborIsPlatform ? HEX_CENTER_DIST - PLATFORM_RIM_OFFSET : HALF_CENTER_DIST,
        {
          y: 0.068,
          highlighted: armHighlighted,
          active: armActive,
          withDockCollars: neighborIsPlatform,
        },
      )
    }

    // If isolated corridor (no adjacent occupied hex yet), show sleek perimeter edge-docking ports
    if (connectedArms === 0) {
      for (let dirIdx = 0; dirIdx < 6; dirIdx++) {
        buildDualRailCatwalkSegment(cGroup, 0, 0, dirIdx, 0.66, 0.84, {
          y: 0.056,
          highlighted: isSelected || isHovered,
        })
      }
    }

    addFullHexHitPlate(cGroup, hexTag, 0.075)
    cGroup.add(
      acquireBillboardLabel(
        hexTag,
        usedLabelKeys,
        corridor.label || t('workspace.corridor'),
        isSelected || isHovered ? 0xfef3c7 : 0xfbbf24,
        0.34,
        0.15,
      ),
    )
    worldGroup.add(cGroup)
  }

  // 3. Worker Bee Stations (工蜂工位)
  props.agents.forEach((agent, idx) => {
    const { x, y: z } = axialToWorld(agent.hex_q, agent.hex_r)
    const hexTag = `agent:${agent.id}`
    const isSelected = agent.id === props.selectedAgentId
    const isHovered = hoveredId.value === hexTag
    const { color: statusColor, active } = resolveAgentStatus(agent)

    const agentGroup = new THREE.Group()
    agentGroup.position.set(x, 0, z)

    const baseMat = new THREE.MeshStandardMaterial({
      color: isSelected ? 0x26221b : isHovered ? 0x1e1d1a : 0x161619,
      emissive: new THREE.Color(isSelected ? 0x92400e : isHovered ? 0x3f3f46 : 0x09090b),
      emissiveIntensity: isSelected ? 0.38 : 0.18,
      metalness: 0.45,
      roughness: 0.44,
    })
    const hexMesh = new THREE.Mesh(hexGeo, baseMat)
    agentGroup.add(hexMesh)

    agentGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(HEX_SIZE * 0.85, 0.068)),
        new THREE.LineBasicMaterial({
          color: isSelected ? 0xf59e0b : isHovered ? 0xe4e4e7 : 0x4b4b55,
          transparent: true,
          opacity: isSelected ? 1 : 0.82,
        }),
      ),
    )

    const plinthMat = new THREE.MeshStandardMaterial({
      color: 0x242428,
      metalness: 0.65,
      roughness: 0.32,
    })
    const plinthMesh = new THREE.Mesh(plinthGeo, plinthMat)
    plinthMesh.position.set(0, 0.14, 0)
    plinthMesh.userData = { hexId: hexTag, isHexHit: true }
    agentGroup.add(plinthMesh)

    agentGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(0.43, 0.22)),
        new THREE.LineBasicMaterial({ color: statusColor }),
      ),
    )

    if (agent.is_coordinator) {
      agentGroup.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(0.62, 0.09)),
          new THREE.LineBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.75 }),
        ),
      )
    }

    const coreMat = new THREE.MeshStandardMaterial({
      color: statusColor,
      emissive: new THREE.Color(statusColor),
      emissiveIntensity: active ? 0.68 : 0.3,
      metalness: 0.22,
      roughness: 0.36,
    })
    const coreMesh = new THREE.Mesh(corePrismGeo, coreMat)
    coreMesh.position.set(0, 0.45, 0)
    coreMesh.userData = { hexId: hexTag, isHexHit: true }

    const coreEdges = new THREE.LineSegments(
      new THREE.EdgesGeometry(corePrismGeo),
      new THREE.LineBasicMaterial({ color: 0xfef3c7, transparent: true, opacity: 0.35 }),
    )
    coreMesh.add(coreEdges)
    agentGroup.add(coreMesh)

    addFullHexHitPlate(agentGroup, hexTag, 0.075)

    coreAnims.push({
      agentId: agent.id,
      mesh: coreMesh,
      baseY: 0.45,
      active,
      phase: idx * 1.3,
    })

    const baseLabel = agent.display_name || `@${agent.slug}`
    const tagLabel = agent.external_session_id
      ? `${baseLabel} #${agent.external_session_id.slice(0, 6)}`
      : baseLabel
    agentGroup.add(
      acquireBillboardLabel(
        hexTag,
        usedLabelKeys,
        tagLabel,
        isSelected ? 0xfbbf24 : 0xf4f4f5,
        0.86,
        0.165,
      ),
    )
    worldGroup.add(agentGroup)
  })

  // 4. Direct Tactical Bridges & Multi-Way Auto-Transit Corridor Junctions
  const drawnPlatformBridges = new Set<string>()

  // 4a. Spanning catwalk bridges between ALL adjacent non-corridor platforms (Blackboard <-> Agent, Agent <-> Agent)
  const platformCoords: Array<{ q: number; r: number; id: string; active: boolean; selected: boolean }> = [
    { q: 0, r: 0, id: '__blackboard__', active: false, selected: false },
    ...props.agents.map((ag) => {
      const st = resolveAgentStatus(ag)
      return {
        q: ag.hex_q,
        r: ag.hex_r,
        id: ag.id,
        active: st.active,
        selected: ag.id === props.selectedAgentId,
      }
    }),
  ]
  const platformByCoord = new Map(platformCoords.map((p) => [coordKey(p.q, p.r), p]))

  for (const p of platformCoords) {
    const { x: ox, y: oz } = axialToWorld(p.q, p.r)
    for (let dirIdx = 0; dirIdx < 6; dirIdx++) {
      const [dq, dr] = AXIAL_DIRS[dirIdx]
      const nKey = coordKey(p.q + dq, p.r + dr)
      const neighbor = platformByCoord.get(nKey)
      if (!neighbor) continue
      const pairKey = [coordKey(p.q, p.r), nKey].sort().join('<->')
      if (drawnPlatformBridges.has(pairKey)) continue
      drawnPlatformBridges.add(pairKey)
      linkCatwalkNodes(coordKey(p.q, p.r), nKey)

      buildDualRailCatwalkSegment(
        worldGroup,
        ox,
        oz,
        dirIdx,
        PLATFORM_RIM_OFFSET,
        HEX_CENTER_DIST - PLATFORM_RIM_OFFSET,
        {
          y: 0.07,
          active: p.active || neighbor.active,
          highlighted: p.selected || neighbor.selected,
          withDockCollars: true,
        },
      )
    }
  }

  // 4b. Auto-transit corridor cells: connect into ALL adjacent occupied stations & neighboring transit/corridor cells
  for (const [, tCell] of autoTransitCells) {
    const { x: tx, y: tz } = axialToWorld(tCell.q, tCell.r)
    const connectedNeighbors: Array<{
      dirIdx: number
      nKey: string
      isPlatform: boolean
      active: boolean
      highlighted: boolean
    }> = []

    for (let dirIdx = 0; dirIdx < 6; dirIdx++) {
      const [dq, dr] = AXIAL_DIRS[dirIdx]
      const nKey = coordKey(tCell.q + dq, tCell.r + dr)
      if (!occupied.has(nKey) && !autoTransitCells.has(nKey)) continue
      linkCatwalkNodes(coordKey(tCell.q, tCell.r), nKey)
      const neighborPlat = platformByCoord.get(nKey)
      connectedNeighbors.push({
        dirIdx,
        nKey,
        isPlatform: Boolean(neighborPlat),
        active: Boolean(neighborPlat?.active),
        highlighted: Boolean(neighborPlat?.selected),
      })
    }

    if (connectedNeighbors.length === 0) continue

    const isStraightPassThrough =
      connectedNeighbors.length === 2 &&
      Math.abs(connectedNeighbors[0].dirIdx - connectedNeighbors[1].dirIdx) === 3
    const needsJunctionHub = !isStraightPassThrough

    if (needsJunctionHub) {
      const anyActive = connectedNeighbors.some((n) => n.active)
      const anyHi = connectedNeighbors.some((n) => n.highlighted)
      const hubMat = new THREE.MeshStandardMaterial({
        color: 0x262017,
        emissive: new THREE.Color(anyActive ? 0xf59e0b : anyHi ? 0xd97706 : 0x92400e),
        emissiveIntensity: anyActive ? 0.65 : anyHi ? 0.5 : 0.36,
        metalness: 0.58,
        roughness: 0.34,
      })
      const hubMesh = new THREE.Mesh(corridorHubGeo, hubMat)
      hubMesh.position.set(tx, 0.056, tz)
      worldGroup.add(hubMesh)

      const hubRim = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(0.265, 0.089)),
        new THREE.LineBasicMaterial({
          color: anyActive || anyHi ? 0xfde68a : 0xf59e0b,
          transparent: true,
          opacity: 0.92,
        }),
      )
      hubRim.position.set(tx, 0, tz)
      worldGroup.add(hubRim)
    }

    for (const nb of connectedNeighbors) {
      const startOff = needsJunctionHub ? 0.23 : 0
      const endOff = nb.isPlatform ? HEX_CENTER_DIST - PLATFORM_RIM_OFFSET : HALF_CENTER_DIST
      buildDualRailCatwalkSegment(worldGroup, tx, tz, nb.dirIdx, startOff, endOff, {
        y: 0.07,
        active: nb.active,
        highlighted: nb.highlighted,
        withDockCollars: nb.isPlatform,
      })
    }
  }

  // 4c. Demand-driven signal pulses: silent when idle; active only on thinking/replying, peer delegation, or selected worker
  const platformKeySet = new Set<string>(platformByCoord.keys())
  const emittedRouteKeys = new Set<string>()
  let pulsePhaseIdx = 0

  function emitGraphPulse(
    pathKeys: string[],
    opts: { color: number; speed: number; peakOpacity: number },
  ) {
    if (pathKeys.length < 2) return
    const sig = pathKeys.join('->')
    if (emittedRouteKeys.has(sig)) return
    emittedRouteKeys.add(sig)
    const pts = buildRimClippedPolyline(pathKeys, platformKeySet)
    registerPulsePolyline(pts, { ...opts, phaseIndex: pulsePhaseIdx++ })
  }

  // (i) Peer-to-peer delegation links (fromAgent -> toAgent)
  const delegatedTargetIds = new Set<string>()
  for (const d of props.delegations || []) {
    const fromAg = props.agents.find((a) => a.id === d.fromAgentId)
    const toAg = props.agents.find((a) => a.id === d.toAgentId)
    if (!fromAg || !toAg) continue
    const fromKey = coordKey(fromAg.hex_q, fromAg.hex_r)
    const toKey = coordKey(toAg.hex_q, toAg.hex_r)
    const path = findShortestCatwalkPath(fromKey, toKey, catwalkGraph)
    if (path.length >= 2) {
      delegatedTargetIds.add(toAg.id)
      emitGraphPulse(path, { color: 0xfef3c7, speed: 1.9, peakOpacity: 0.96 })
    }
  }

  // (ii) Currently active workers (thinking / tool_running / replying): Blackboard -> Worker (if not already driven by peer delegation)
  for (const ag of props.agents) {
    const st = resolveAgentStatus(ag)
    if (!st.active || delegatedTargetIds.has(ag.id)) continue
    const agKey = coordKey(ag.hex_q, ag.hex_r)
    const path = findShortestCatwalkPath('0:0', agKey, catwalkGraph)
    emitGraphPulse(path, { color: 0xfef3c7, speed: 1.85, peakOpacity: 0.95 })
  }

  // (iii) Currently selected worker: radiate gentle tactical pulses from selected worker across all its connected catwalk branches
  if (props.selectedAgentId) {
    const selAg = props.agents.find((a) => a.id === props.selectedAgentId)
    if (selAg) {
      const selKey = coordKey(selAg.hex_q, selAg.hex_r)
      const branchPaths = findDirectCatwalkNeighborPaths(selKey, catwalkGraph, platformKeySet)
      let reachedBlackboard = false
      for (const bp of branchPaths) {
        if (bp[bp.length - 1] === '0:0') reachedBlackboard = true
        emitGraphPulse(bp, { color: 0xfbbf24, speed: 1.25, peakOpacity: 0.88 })
      }
      if (!reachedBlackboard) {
        const toBb = findShortestCatwalkPath(selKey, '0:0', catwalkGraph)
        emitGraphPulse(toBb, { color: 0xfbbf24, speed: 1.25, peakOpacity: 0.88 })
      }
    }
  }

  // 5. Empty Interactive Hex Slots (100% full-cell trigger plates + tactical hover/lock-on reticle)
  for (let q = -maxRing; q <= maxRing; q++) {
    for (let r = -maxRing; r <= maxRing; r++) {
      if (hexDistance(q, r, 0, 0) > maxRing) continue
      const key = coordKey(q, r)
      if (occupied.has(key)) continue
      const hexTag = `empty:${q}:${r}`
      const isHovered = hoveredId.value === hexTag
      const isSlotSelected = props.selectedSlot?.q === q && props.selectedSlot?.r === r
      const { x, y: z } = axialToWorld(q, r)

      const emptyGroup = new THREE.Group()
      emptyGroup.position.set(x, 0, z)

      const emptyMat = new THREE.MeshStandardMaterial({
        color: isSlotSelected ? 0x292115 : isHovered ? 0x221d15 : 0x121215,
        emissive: new THREE.Color(isSlotSelected ? 0xb45309 : isHovered ? 0x92400e : 0x09090b),
        emissiveIntensity: isSlotSelected ? 0.45 : isHovered ? 0.32 : 0.08,
        transparent: true,
        opacity: isSlotSelected ? 0.88 : isHovered ? 0.82 : 0.52,
        roughness: 0.82,
      })
      const emptyHex = new THREE.Mesh(emptyPadGeo, emptyMat)
      emptyHex.position.set(0, -0.02, 0)
      emptyGroup.add(emptyHex)

      // Crisp hex perimeter outline
      emptyGroup.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(HEX_SIZE * 0.87, 0.015)),
          new THREE.LineBasicMaterial({
            color: isSlotSelected ? 0xfbbf24 : isHovered ? 0xf59e0b : 0x34343d,
            transparent: true,
            opacity: isSlotSelected ? 1 : isHovered ? 0.95 : 0.65,
          }),
        ),
      )

      // Full-footprint flat hit plate at y=0.075 (zero blind spots!)
      addFullHexHitPlate(emptyGroup, hexTag, 0.075)
      worldGroup.add(emptyGroup)
    }
  }

  pruneUnusedLabels(usedLabelKeys)
}

watch(
  () => [
    props.agents,
    props.corridors,
    props.delegations,
    props.selectedAgentId,
    props.selectedSlot,
    props.selectedCorridorId,
    hoveredId.value,
    locale.value,
  ],
  () => rebuildScene(),
  { deep: true, immediate: true },
)

watch(selectedId, (id) => {
  if (!id) return
  if (id === '__blackboard__') {
    emit('blackboard-click')
  } else if (id.startsWith('empty:')) {
    const [, q, r] = id.split(':')
    emit('empty-click', { q: Number(q), r: Number(r) })
  } else if (id.startsWith('corridor:')) {
    const cid = id.slice(9)
    const found = (props.corridors || []).find((c) => c.id === cid)
    if (found) emit('corridor-click', found)
  } else if (id.startsWith('agent:')) {
    const agentId = id.slice(6)
    const found = props.agents.find((a) => a.id === agentId)
    if (found) emit('agent-click', found)
  }
  selectedId.value = null
})

watch(dblclickId, (id) => {
  if (!id) return
  if (id.startsWith('empty:')) {
    const [, q, r] = id.split(':')
    emit('empty-dblclick', { q: Number(q), r: Number(r) })
  }
  dblclickId.value = null
})

watch(hoveredId, (id) => {
  if (containerRef.value) {
    containerRef.value.style.cursor = id ? 'pointer' : 'grab'
  }
})

let elapsed = 0

function disposeObjectTree(root: THREE.Object3D) {
  root.traverse((obj) => {
    const geo = (obj as THREE.Mesh).geometry
    if (geo && !sharedGeos.has(geo)) {
      geo.dispose?.()
    }
    const mat = (obj as THREE.Mesh).material
    if (Array.isArray(mat)) {
      mat.forEach((m) => {
        if (m !== hitInvisibleMat) m.dispose?.()
      })
    } else if (mat && mat !== hitInvisibleMat) {
      ;(mat as THREE.Material).dispose?.()
    }
  })
}

function triggerSpawnEffect(agentId: string) {
  const agent = props.agents.find((a) => a.id === agentId)
  if (!agent) return
  const { x, y: z } = axialToWorld(agent.hex_q, agent.hex_r)
  spawnStartTimes.set(agentId, elapsed)

  // Dynamically frame camera height & pull-back so foreground hex labels never clip
  let maxRadius = Math.hypot(x, z)
  for (const ag of props.agents) {
    const pos = axialToWorld(ag.hex_q, ag.hex_r)
    maxRadius = Math.max(maxRadius, Math.hypot(pos.x, pos.y))
  }
  for (const c of props.corridors || []) {
    const pos = axialToWorld(c.hex_q, c.hex_r)
    maxRadius = Math.max(maxRadius, Math.hypot(pos.x, pos.y))
  }
  const camY = Math.min(11.5, Math.max(7.2, 5.2 + maxRadius * 0.72))
  const pullZ = Math.min(14.5, Math.max(9.2, 6.4 + maxRadius * 1.05))
  orbitControls.animateToView(
    [x * 0.36, camY, z * 0.36 + pullZ],
    [x * 0.38, 0.15, z * 0.38 + 0.35],
  )

  const fxRoot = new THREE.Group()
  spawnFxGroup.add(fxRoot)

  const beamGeo = new THREE.CylinderGeometry(0.24, 0.48, 5.2, 6, 1, true)
  const beamMat = new THREE.MeshBasicMaterial({
    color: 0xf59e0b,
    transparent: true,
    opacity: 0.42,
    side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  const beamMesh = new THREE.Mesh(beamGeo, beamMat)
  beamMesh.position.set(x, 2.7, z)
  fxRoot.add(beamMesh)

  const baseRingPts = makeHexLoopPoints(1.0, 0.11)
  const ring1Mat = new THREE.LineBasicMaterial({
    color: 0xfbbf24,
    transparent: true,
    opacity: 0.95,
  })
  const ring1 = new THREE.Line(new THREE.BufferGeometry().setFromPoints(baseRingPts), ring1Mat)
  ring1.position.set(x, 0, z)
  fxRoot.add(ring1)

  const ring2Mat = new THREE.LineBasicMaterial({
    color: 0xf59e0b,
    transparent: true,
    opacity: 0.85,
  })
  const ring2 = new THREE.Line(new THREE.BufferGeometry().setFromPoints(baseRingPts), ring2Mat)
  ring2.position.set(x, 0, z)
  fxRoot.add(ring2)

  const packetGeo = new THREE.CylinderGeometry(0.09, 0.09, 0.06, 6)
  const packetMat = new THREE.MeshBasicMaterial({
    color: 0xfde68a,
    transparent: true,
    opacity: 0.95,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  const packet = new THREE.Mesh(packetGeo, packetMat)
  packet.position.set(0, 0.12, 0)
  fxRoot.add(packet)

  spawnAnims.push({
    root: fxRoot,
    beamMat,
    beamMesh,
    ring1,
    ring1Mat,
    ring2,
    ring2Mat,
    packet,
    packetMat,
    targetX: x,
    targetZ: z,
    startTime: elapsed,
    duration: 1.45,
  })
}

defineExpose({
  triggerSpawnEffect,
})

addToLoop((delta) => {
  elapsed += delta
  for (const lbl of activeLabels) {
    lbl.quaternion.copy(camera.quaternion)
  }
  for (const item of coreAnims) {
    const spawnAt = spawnStartTimes.get(item.agentId)
    if (spawnAt !== undefined) {
      const dropProgress = (elapsed - spawnAt) / 0.82
      if (dropProgress < 1) {
        const eased = 1 - Math.pow(1 - Math.max(0, dropProgress), 3)
        item.mesh.position.y = 2.6 - (2.6 - item.baseY) * eased
        item.mesh.rotation.y = (1 - eased) * 5.2 + elapsed * 0.4
        continue
      } else {
        spawnStartTimes.delete(item.agentId)
      }
    }

    if (item.active) {
      item.mesh.position.y = item.baseY + Math.sin(elapsed * 3.4 + item.phase) * 0.07
      item.mesh.rotation.y = elapsed * 1.5 + item.phase
    } else {
      item.mesh.position.y = item.baseY + Math.sin(elapsed * 1.2 + item.phase) * 0.018
      item.mesh.rotation.y = elapsed * 0.3 + item.phase
    }
  }

  // Corridor signal pulses gliding at uniform world speed along exposed catwalk segments
  for (const pr of pulseRoutes) {
    const dist = (elapsed * pr.speed + pr.offsetDist) % pr.cycleLength
    if (dist > pr.totalLength) {
      pr.mesh.visible = false
      continue
    }
    pr.mesh.visible = true
    let segIdx = 0
    while (segIdx < pr.cumLengths.length - 2 && pr.cumLengths[segIdx + 1] < dist) {
      segIdx++
    }
    const segStart = pr.cumLengths[segIdx]
    const segLen = Math.max(0.0001, pr.cumLengths[segIdx + 1] - segStart)
    const localT = (dist - segStart) / segLen
    pr.mesh.position.lerpVectors(pr.points[segIdx], pr.points[segIdx + 1], localT)

    const normProgress = dist / pr.totalLength
    const edgeFade = Math.sin(normProgress * Math.PI)
    pr.mat.opacity = pr.peakOpacity * Math.min(1, edgeFade * 2.2)
  }

  for (let i = spawnAnims.length - 1; i >= 0; i--) {
    const fx = spawnAnims[i]
    const p = (elapsed - fx.startTime) / fx.duration
    if (p >= 1) {
      spawnFxGroup.remove(fx.root)
      disposeObjectTree(fx.root)
      spawnAnims.splice(i, 1)
      continue
    }

    const fade = Math.pow(1 - p, 1.8)
    fx.beamMat.opacity = 0.46 * fade
    const beamScale = 1 - p * 0.35
    fx.beamMesh.scale.set(beamScale, 1, beamScale)

    const r1 = 0.35 + Math.min(1, p / 0.78) * 1.65
    fx.ring1.scale.set(r1, 1, r1)
    fx.ring1Mat.opacity = Math.max(0, 1 - p / 0.78)

    const p2 = Math.max(0, (p - 0.18) / 0.82)
    const r2 = 0.35 + p2 * 1.85
    fx.ring2.scale.set(r2, 1, r2)
    fx.ring2Mat.opacity = p < 0.18 ? 0 : Math.max(0, (1 - p2) * 0.85)

    const linkT = Math.min(1, p / 0.62)
    const linkEased = 1 - Math.pow(1 - linkT, 2)
    fx.packet.position.set(fx.targetX * linkEased, 0.12, fx.targetZ * linkEased)
    fx.packetMat.opacity = p < 0.65 ? 0.95 : Math.max(0, (1 - p) * 2.5)
  }
})

onUnmounted(() => {
  clearWorldGroup()
  for (const lbl of labelCache.values()) {
    lbl.removeFromParent()
    lbl.dispose()
  }
  labelCache.clear()
  honeycombLattice.geometry.dispose()
  ;(honeycombLattice.material as THREE.Material).dispose()
  while (spawnFxGroup.children.length > 0) {
    const c = spawnFxGroup.children[0]
    spawnFxGroup.remove(c)
    disposeObjectTree(c)
  }
  spawnAnims.length = 0
  hitInvisibleMat.dispose()
  for (const geo of sharedGeos) {
    geo.dispose()
  }
})
</script>

<template>
  <div ref="containerRef" class="w-full h-full min-h-[420px] bg-[#0a0a0b] overflow-hidden relative select-none">
    <div
      class="absolute top-3.5 right-3.5 z-10 flex items-center gap-0.5 rounded-md border border-zinc-800 bg-zinc-950/85 backdrop-blur p-0.5"
      @pointerdown.stop
      @pointermove.stop
      @click.stop
      @dblclick.stop
    >
      <button
        type="button"
        :title="t('workspace.zoomIn')"
        class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.zoomIn()"
      >
        <Plus class="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        :title="t('workspace.zoomOut')"
        class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.zoomOut()"
      >
        <Minus class="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        :title="t('workspace.resetView')"
        class="p-1.5 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.resetView()"
      >
        <RotateCcw class="w-3.5 h-3.5" />
      </button>
    </div>
  </div>
</template>
