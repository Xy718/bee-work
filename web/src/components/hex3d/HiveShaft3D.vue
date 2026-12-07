<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { Text } from 'troika-three-text'
import { Maximize2, Minus, Plus } from 'lucide-vue-next'
import { useThreeScene } from '@/composables/useThreeScene'
import { useOrbitControls } from '@/composables/useOrbitControls'
import { useHexRaycaster } from '@/composables/useHexRaycaster'
import { axialToWorld, HEX_SIZE, spiralLayout } from '@/composables/useHexLayout'
import {
  floorCode,
  floorDepthMeters,
  floorIndexToY,
  hiveOverviewCamera,
  LEVEL_SPACING,
  SURFACE_Y,
} from '@/composables/useHiveLayout'

export interface HiveAgentSummary {
  id: string
  slug?: string
  display_name: string
  provider_id: string
  runtime_state: string
  device_online?: boolean
  is_coordinator?: boolean
  hex_q?: number
  hex_r?: number
}

export interface HiveWorkspaceFloor {
  id: string
  slug: string
  name: string
  description: string
  agents: HiveAgentSummary[]
}

const props = defineProps<{
  workspaces: HiveWorkspaceFloor[]
  selectedWorkspaceId: string | null
}>()

const emit = defineEmits<{
  (e: 'select-floor', workspaceId: string): void
  (e: 'enter-floor', workspaceId: string): void
  (e: 'create-floor'): void
}>()

const containerRef = ref<HTMLElement | null>(null)
const initialView = hiveOverviewCamera(Math.max(props.workspaces.length, 3))

const { scene, camera, renderer, addToLoop } = useThreeScene(containerRef, {
  cameraPos: initialView.camPos,
  fov: 44,
})

scene.background = new THREE.Color(0x0a0a0b)
scene.fog = new THREE.FogExp2(0x0a0a0b, 0.0072)

const orbitControls = useOrbitControls(camera, renderer, {
  minDistance: 6,
  maxDistance: 95,
  minPolarAngle: 0.14,
  maxPolarAngle: Math.PI * 0.85,
  verticalPan: true,
})
addToLoop(() => orbitControls.update())

const { hoveredId, selectedId, dblclickId } = useHexRaycaster(scene, camera, containerRef, {
  meshFilter: (obj) => obj.userData?.isHex === true || obj.userData?.hexId != null,
  preferClosestHit: true,
})

// Architectural warm-carbon studio lighting (zero blue/purple)
const ambient = new THREE.AmbientLight(0xf4f4f5, 0.95)
scene.add(ambient)

const keyLight = new THREE.DirectionalLight(0xfef3c7, 1.15)
keyLight.position.set(12, 24, 16)
scene.add(keyLight)

const rimLight = new THREE.DirectionalLight(0xd4d4d8, 0.45)
rimLight.position.set(-14, -8, 10)
scene.add(rimLight)

const elevatorLight = new THREE.PointLight(0xf59e0b, 1.25, 26)
elevatorLight.position.set(0, 0, 0)
scene.add(elevatorLight)

const hiveGroup = new THREE.Group()
scene.add(hiveGroup)

// Shared reusable geometries
const MINI_SCALE = 0.62
const deckPlateGeo = new THREE.CylinderGeometry(4.85, 4.72, 0.2, 6)
const deckCollarGeo = new THREE.CylinderGeometry(0.96, 0.96, 0.26, 6)
const miniCellGeo = new THREE.CylinderGeometry(
  HEX_SIZE * MINI_SCALE * 0.86,
  HEX_SIZE * MINI_SCALE * 0.86,
  0.08,
  6,
)
const nodePedestalGeo = new THREE.CylinderGeometry(0.25, 0.31, 0.14, 6)
const nodeCoreGeo = new THREE.CylinderGeometry(0.13, 0.13, 0.24, 6)
const ghostDeckGeo = new THREE.CylinderGeometry(4.5, 4.42, 0.1, 6)

const sharedGeos = new Set<THREE.BufferGeometry>([
  deckPlateGeo,
  deckCollarGeo,
  miniCellGeo,
  nodePedestalGeo,
  nodeCoreGeo,
  ghostDeckGeo,
])

interface AnimatedCoreNode {
  core: THREE.Object3D
  baseY: number
  active: boolean
  phase: number
}

const animatedNodes: AnimatedCoreNode[] = []
const textEntries: Text[] = []
let elevatorCarriage: THREE.Group | null = null
let shaftTopY = SURFACE_Y - 0.9
let shaftBottomY = -LEVEL_SPACING
let hasInitializedCamera = false

function makeHexLoopPoints(radius: number, y = 0): THREE.Vector3[] {
  const pts: THREE.Vector3[] = []
  for (let i = 0; i <= 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    pts.push(new THREE.Vector3(radius * Math.cos(angle), y, radius * Math.sin(angle)))
  }
  return pts
}

function makeText(
  content: string,
  fontSize: number,
  color: number,
  pos: [number, number, number],
  anchorX: 'left' | 'center' | 'right' = 'left',
): Text {
  const t = new Text()
  t.text = content
  t.fontSize = fontSize
  t.color = color
  t.anchorX = anchorX
  t.anchorY = 'middle'
  t.position.set(pos[0], pos[1], pos[2])
  t.sync()
  textEntries.push(t)
  return t
}

function resolveStatusColor(agent: HiveAgentSummary): {
  color: number
  active: boolean
} {
  const online = agent.device_online !== false && agent.runtime_state !== 'offline'
  if (!online) {
    return { color: 0x52525b, active: false }
  }
  if (
    agent.runtime_state === 'thinking' ||
    agent.runtime_state === 'tool_running' ||
    agent.runtime_state === 'replying'
  ) {
    return { color: 0xfbbf24, active: true }
  }
  if (agent.runtime_state === 'error') {
    return { color: 0xef4444, active: false }
  }
  return { color: 0x10b981, active: false }
}

function clearHiveScene() {
  animatedNodes.length = 0

  for (const t of textEntries) {
    t.removeFromParent()
    t.dispose()
  }
  textEntries.length = 0

  elevatorCarriage = null

  while (hiveGroup.children.length > 0) {
    const child = hiveGroup.children[0]
    hiveGroup.remove(child)
    child.traverse((obj) => {
      const geo = (obj as THREE.Mesh).geometry
      if (geo && !sharedGeos.has(geo)) {
        geo.dispose?.()
      }
      const mat = (obj as THREE.Mesh).material
      if (Array.isArray(mat)) {
        mat.forEach((m) => m.dispose?.())
      } else if (mat) {
        ;(mat as THREE.Material).dispose?.()
      }
    })
  }
}

function buildSurfaceDatum() {
  const surfaceGroup = new THREE.Group()
  surfaceGroup.position.set(0, SURFACE_Y, 0)

  const outerRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(5.6, 0))
  const outerRingMat = new THREE.LineBasicMaterial({
    color: 0x3f3f46,
    transparent: true,
    opacity: 0.8,
  })
  surfaceGroup.add(new THREE.Line(outerRingGeo, outerRingMat))

  const innerRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(1.25, 0))
  const innerRingMat = new THREE.LineBasicMaterial({
    color: 0xd97706,
    transparent: true,
    opacity: 0.75,
  })
  surfaceGroup.add(new THREE.Line(innerRingGeo, innerRingMat))

  const girderPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    girderPts.push(
      new THREE.Vector3(1.25 * Math.cos(angle), 0, 1.25 * Math.sin(angle)),
      new THREE.Vector3(5.6 * Math.cos(angle), 0, 5.6 * Math.sin(angle)),
    )
  }
  const girderGeo = new THREE.BufferGeometry().setFromPoints(girderPts)
  const girderMat = new THREE.LineBasicMaterial({
    color: 0x27272a,
    transparent: true,
    opacity: 0.75,
  })
  surfaceGroup.add(new THREE.LineSegments(girderGeo, girderMat))

  // Minimal surface datum callout
  const leaderGeo = new THREE.BufferGeometry().setFromPoints([
    new THREE.Vector3(4.85, 0, 0),
    new THREE.Vector3(6.1, 0, 0),
  ])
  surfaceGroup.add(
    new THREE.Line(
      leaderGeo,
      new THREE.LineBasicMaterial({ color: 0x3f3f46, transparent: true, opacity: 0.7 }),
    ),
  )
  surfaceGroup.add(makeText('00M', 0.24, 0x71717a, [6.35, 0, 0], 'left'))

  hiveGroup.add(surfaceGroup)
}

function buildVerticalShaftSpine(bottomY: number) {
  const topY = SURFACE_Y
  const lowestY = bottomY - 2.2
  const height = topY - lowestY
  const centerY = (topY + lowestY) * 0.5

  // Central amber laser filament + subtle warm sheath
  const sheathGeo = new THREE.CylinderGeometry(0.11, 0.11, height, 12)
  const sheathMat = new THREE.MeshBasicMaterial({
    color: 0xf59e0b,
    transparent: true,
    opacity: 0.14,
    depthWrite: false,
  })
  const sheathMesh = new THREE.Mesh(sheathGeo, sheathMat)
  sheathMesh.position.set(0, centerY, 0)
  hiveGroup.add(sheathMesh)

  const filamentGeo = new THREE.CylinderGeometry(0.03, 0.03, height, 8)
  const filamentMat = new THREE.MeshBasicMaterial({
    color: 0xf59e0b,
    transparent: true,
    opacity: 0.75,
  })
  const filamentMesh = new THREE.Mesh(filamentGeo, filamentMat)
  filamentMesh.position.set(0, centerY, 0)
  hiveGroup.add(filamentMesh)

  // 6 inner elevator guide rails + 6 outer shaft structural columns
  const innerRailPts: THREE.Vector3[] = []
  const outerWallPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    const ix = 0.88 * Math.cos(angle)
    const iz = 0.88 * Math.sin(angle)
    innerRailPts.push(new THREE.Vector3(ix, topY, iz), new THREE.Vector3(ix, lowestY, iz))

    const ox = 5.6 * Math.cos(angle)
    const oz = 5.6 * Math.sin(angle)
    outerWallPts.push(new THREE.Vector3(ox, topY, oz), new THREE.Vector3(ox, lowestY, oz))
  }

  hiveGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(innerRailPts),
      new THREE.LineBasicMaterial({ color: 0x3f3f46, transparent: true, opacity: 0.75 }),
    ),
  )

  hiveGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(outerWallPts),
      new THREE.LineBasicMaterial({ color: 0x1f1f23, transparent: true, opacity: 0.85 }),
    ),
  )

  // Sleek architectural hexagonal elevator platform
  const carriage = new THREE.Group()
  const carTopRing = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(1.06, 0.18))
  const carBotRing = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(1.06, -0.18))
  const carMat = new THREE.LineBasicMaterial({ color: 0xf59e0b })
  carriage.add(new THREE.Line(carTopRing, carMat))
  carriage.add(new THREE.Line(carBotRing, carMat))

  const carDeckGeo = new THREE.CylinderGeometry(0.82, 0.82, 0.3, 6)
  const carDeckMat = new THREE.MeshStandardMaterial({
    color: 0x1c1c1f,
    emissive: new THREE.Color(0xd97706),
    emissiveIntensity: 0.35,
    transparent: true,
    opacity: 0.72,
    metalness: 0.6,
    roughness: 0.3,
  })
  carriage.add(new THREE.Mesh(carDeckGeo, carDeckMat))
  hiveGroup.add(carriage)

  elevatorCarriage = carriage
  shaftTopY = SURFACE_Y - 1.0
  shaftBottomY = Math.min(bottomY + 0.4, -2.0)
}

function buildFloorDeck(ws: HiveWorkspaceFloor, idx: number) {
  const y = floorIndexToY(idx)
  const code = floorCode(idx)
  const depthM = floorDepthMeters(idx)
  const hexTag = `floor:${ws.id}`
  const isSelected = props.selectedWorkspaceId === ws.id
  const isHovered = hoveredId.value === hexTag

  const floorGroup = new THREE.Group()
  floorGroup.position.set(0, y, 0)
  floorGroup.userData = { hexId: hexTag, isHex: true }

  // Matte graphite hexagonal deck slab
  const plateMat = new THREE.MeshStandardMaterial({
    color: isSelected ? 0x1c1b18 : 0x131315,
    emissive: new THREE.Color(isSelected ? 0x78350f : isHovered ? 0x27272a : 0x09090b),
    emissiveIntensity: isSelected ? 0.32 : isHovered ? 0.25 : 0.1,
    metalness: 0.45,
    roughness: 0.5,
    transparent: true,
    opacity: isSelected ? 0.92 : 0.74,
  })
  const plateMesh = new THREE.Mesh(deckPlateGeo, plateMat)
  plateMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(plateMesh)

  // Central shaft collar
  const collarMat = new THREE.MeshStandardMaterial({
    color: 0x18181b,
    emissive: new THREE.Color(isSelected ? 0xd97706 : 0x27272a),
    emissiveIntensity: isSelected ? 0.45 : 0.2,
    metalness: 0.65,
    roughness: 0.3,
  })
  const collarMesh = new THREE.Mesh(deckCollarGeo, collarMat)
  collarMesh.position.set(0, 0.03, 0)
  collarMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(collarMesh)

  // Crisp perimeter rim
  const rimColor = isSelected ? 0xf59e0b : isHovered ? 0xe4e4e7 : 0x3f3f46
  const rimGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(4.9, 0.11))
  const rimMat = new THREE.LineBasicMaterial({
    color: rimColor,
    transparent: true,
    opacity: isSelected ? 1 : 0.8,
  })
  floorGroup.add(new THREE.Line(rimGeo, rimMat))

  if (isSelected) {
    const haloGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(5.2, 0.12))
    const haloMat = new THREE.LineBasicMaterial({
      color: 0xfbbf24,
      transparent: true,
      opacity: 0.55,
    })
    floorGroup.add(new THREE.Line(haloGeo, haloMat))
  }

  // Structural anchor struts to outer shaft columns
  const anchorPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    anchorPts.push(
      new THREE.Vector3(4.86 * Math.cos(angle), 0.06, 4.86 * Math.sin(angle)),
      new THREE.Vector3(5.6 * Math.cos(angle), 0.26, 5.6 * Math.sin(angle)),
    )
  }
  floorGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(anchorPts),
      new THREE.LineBasicMaterial({
        color: isSelected ? 0xd97706 : 0x27272a,
        transparent: true,
        opacity: 0.75,
      }),
    ),
  )

  // Inner honeycomb sub-cells
  const fallbackCoords = spiralLayout(Math.max(ws.agents.length + 2, 6))
  const occupied = new Set<string>(['0:0'])
  const resolvedAgents = ws.agents.map((ag, agIdx) => {
    let q = typeof ag.hex_q === 'number' ? ag.hex_q : 0
    let r = typeof ag.hex_r === 'number' ? ag.hex_r : 0
    if ((q === 0 && r === 0) || occupied.has(`${q}:${r}`) || Math.abs(q) > 2 || Math.abs(r) > 2) {
      const fb = fallbackCoords[agIdx] ?? { q: 1, r: 0 }
      q = fb.q
      r = fb.r
    }
    occupied.add(`${q}:${r}`)
    return { agent: ag, q, r }
  })

  for (let q = -2; q <= 2; q++) {
    for (let r = -2; r <= 2; r++) {
      if (Math.abs(q + r) > 2 || (q === 0 && r === 0)) continue
      if (occupied.has(`${q}:${r}`)) continue
      const { x, y: z } = axialToWorld(q, r)
      const subMat = new THREE.MeshStandardMaterial({
        color: 0x1c1c1f,
        transparent: true,
        opacity: 0.5,
        roughness: 0.8,
      })
      const subHex = new THREE.Mesh(miniCellGeo, subMat)
      subHex.position.set(x * MINI_SCALE, 0.12, z * MINI_SCALE)
      subHex.userData = { hexId: hexTag, isHex: true }
      floorGroup.add(subHex)
    }
  }

  // Precision architectural terminal nodes for stationed agents (no robots)
  resolvedAgents.forEach(({ agent, q, r }, stationIdx) => {
    const { x, y: z } = axialToWorld(q, r)
    const wx = x * MINI_SCALE
    const wz = z * MINI_SCALE
    const { color: statusColor, active } = resolveStatusColor(agent)

    const cellMat = new THREE.MeshStandardMaterial({
      color: 0x222226,
      metalness: 0.5,
      roughness: 0.4,
    })
    const cellMesh = new THREE.Mesh(miniCellGeo, cellMat)
    cellMesh.position.set(wx, 0.14, wz)
    cellMesh.userData = { hexId: hexTag, isHex: true }
    floorGroup.add(cellMesh)

    const pedMat = new THREE.MeshStandardMaterial({
      color: 0x27272a,
      metalness: 0.65,
      roughness: 0.32,
    })
    const pedMesh = new THREE.Mesh(nodePedestalGeo, pedMat)
    pedMesh.position.set(wx, 0.24, wz)
    pedMesh.userData = { hexId: hexTag, isHex: true }
    floorGroup.add(pedMesh)

    // Glowing hexagonal core prism
    const coreMat = new THREE.MeshStandardMaterial({
      color: 0x18181b,
      emissive: new THREE.Color(statusColor),
      emissiveIntensity: active ? 0.9 : 0.45,
      metalness: 0.6,
      roughness: 0.25,
    })
    const coreMesh = new THREE.Mesh(nodeCoreGeo, coreMat)
    coreMesh.position.set(wx, 0.44, wz)
    coreMesh.userData = { hexId: hexTag, isHex: true }
    floorGroup.add(coreMesh)

    animatedNodes.push({
      core: coreMesh,
      baseY: 0.44,
      active,
      phase: idx * 1.1 + stationIdx * 1.7,
    })

    // Crisp status ring on pedestal
    const ringPts = makeHexLoopPoints(agent.is_coordinator ? 0.36 : 0.28, 0.32).map(
      (p) => new THREE.Vector3(p.x + wx, p.y, p.z + wz),
    )
    floorGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(ringPts),
        new THREE.LineBasicMaterial({ color: statusColor, transparent: true, opacity: 0.9 }),
      ),
    )

    // Circuit trace back to central shaft
    const linkGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0.16, 0),
      new THREE.Vector3(wx, 0.16, wz),
    ])
    floorGroup.add(
      new THREE.Line(
        linkGeo,
        new THREE.LineBasicMaterial({
          color: active ? 0xf59e0b : isSelected ? 0xa16207 : 0x2e2e33,
          transparent: true,
          opacity: 0.8,
        }),
      ),
    )
  })

  // Clean horizontal architectural side callout (zero overlap with 3D shaft)
  const leaderPts = [
    new THREE.Vector3(4.25, 0.12, 2.45),
    new THREE.Vector3(6.15, 0.12, 2.45),
  ]
  floorGroup.add(
    new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(leaderPts),
      new THREE.LineBasicMaterial({
        color: isSelected ? 0xf59e0b : 0x3f3f46,
        transparent: true,
        opacity: isSelected ? 0.95 : 0.7,
      }),
    ),
  )

  const titleColor = isSelected ? 0xfbbf24 : isHovered ? 0xf4f4f5 : 0xd4d4d8
  floorGroup.add(makeText(`${code}  ${ws.name}`, 0.33, titleColor, [6.4, 0.26, 2.45], 'left'))
  floorGroup.add(
    makeText(
      `-${depthM}m  /  ${ws.agents.length} 工位`,
      0.19,
      isSelected ? 0xa1a1aa : 0x71717a,
      [6.4, -0.08, 2.45],
      'left',
    ),
  )

  hiveGroup.add(floorGroup)
}

function buildExcavationDeck(nextIndex: number) {
  const y = floorIndexToY(nextIndex)
  const code = floorCode(nextIndex)
  const hexTag = '__create_floor__'
  const isHovered = hoveredId.value === hexTag

  const ghostGroup = new THREE.Group()
  ghostGroup.position.set(0, y, 0)
  ghostGroup.userData = { hexId: hexTag, isHex: true }

  const ghostMat = new THREE.MeshStandardMaterial({
    color: 0x18181b,
    emissive: new THREE.Color(isHovered ? 0xd97706 : 0x27272a),
    emissiveIntensity: isHovered ? 0.35 : 0.1,
    transparent: true,
    opacity: isHovered ? 0.35 : 0.14,
    roughness: 0.7,
  })
  const ghostMesh = new THREE.Mesh(ghostDeckGeo, ghostMat)
  ghostMesh.userData = { hexId: hexTag, isHex: true }
  ghostGroup.add(ghostMesh)

  const wireGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(4.55, 0.06))
  const wireMat = new THREE.LineBasicMaterial({
    color: isHovered ? 0xf59e0b : 0x3f3f46,
    transparent: true,
    opacity: isHovered ? 0.9 : 0.45,
  })
  ghostGroup.add(new THREE.Line(wireGeo, wireMat))

  ghostGroup.add(
    new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(3.95, 0.06, 2.28),
        new THREE.Vector3(6.15, 0.06, 2.28),
      ]),
      new THREE.LineBasicMaterial({
        color: isHovered ? 0xf59e0b : 0x27272a,
        transparent: true,
        opacity: 0.7,
      }),
    ),
  )
  ghostGroup.add(
    makeText(`+ ${code}`, 0.28, isHovered ? 0xfbbf24 : 0x71717a, [6.4, 0.08, 2.28], 'left'),
  )

  hiveGroup.add(ghostGroup)
}

function rebuildHive() {
  clearHiveScene()

  const count = props.workspaces.length
  const bottomY = floorIndexToY(count)

  buildSurfaceDatum()
  buildVerticalShaftSpine(bottomY)

  props.workspaces.forEach((ws, idx) => {
    buildFloorDeck(ws, idx)
  })

  buildExcavationDeck(count)

  if (!hasInitializedCamera && count > 0) {
    hasInitializedCamera = true
    const overview = hiveOverviewCamera(count)
    orbitControls.animateToView(overview.camPos, overview.target)
  }
}

function focusFloor(index: number) {
  const y = floorIndexToY(index)
  orbitControls.focusOnPoint(1.2, y, 0, [5.4, 3.8, 11.2])
}

function focusOverview() {
  const overview = hiveOverviewCamera(props.workspaces.length)
  orbitControls.animateToView(overview.camPos, overview.target)
}

defineExpose({
  focusFloor,
  focusOverview,
})

watch(
  () => [props.workspaces, props.selectedWorkspaceId, hoveredId.value],
  () => rebuildHive(),
  { deep: true, immediate: true },
)

watch(selectedId, (id) => {
  if (!id) return
  if (id === '__create_floor__') {
    emit('create-floor')
  } else if (id.startsWith('floor:')) {
    emit('select-floor', id.slice(6))
  }
  selectedId.value = null
})

watch(dblclickId, (id) => {
  if (!id) return
  if (id === '__create_floor__') {
    emit('create-floor')
  } else if (id.startsWith('floor:')) {
    emit('enter-floor', id.slice(6))
  }
  dblclickId.value = null
})

watch(hoveredId, (id) => {
  if (containerRef.value) {
    containerRef.value.style.cursor = id ? 'pointer' : 'grab'
  }
})

let elapsed = 0
addToLoop((delta) => {
  elapsed += delta

  for (const item of animatedNodes) {
    if (item.active) {
      item.core.position.y = item.baseY + Math.sin(elapsed * 3.2 + item.phase) * 0.06
      item.core.rotation.y = elapsed * 1.4 + item.phase
    } else {
      item.core.position.y = item.baseY + Math.sin(elapsed * 1.1 + item.phase) * 0.015
      item.core.rotation.y = elapsed * 0.25 + item.phase
    }
  }

  if (elevatorCarriage) {
    const t = (Math.sin(elapsed * 0.45) + 1) * 0.5
    const curY = shaftTopY + (shaftBottomY - shaftTopY) * t
    elevatorCarriage.position.y = curY
    elevatorLight.position.set(0, curY, 0)
  }
})

onUnmounted(() => {
  clearHiveScene()
  for (const geo of sharedGeos) {
    geo.dispose()
  }
})
</script>

<template>
  <div ref="containerRef" class="w-full h-full bg-[#0a0a0b] overflow-hidden relative select-none">
    <!-- Minimalist camera control pill -->
    <div
      class="absolute bottom-3 right-3 z-10 flex items-center gap-0.5 rounded-md border border-zinc-800 bg-zinc-950/85 backdrop-blur p-0.5"
    >
      <button
        type="button"
        title="放大"
        class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.zoomIn()"
      >
        <Plus class="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        title="缩小"
        class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.zoomOut()"
      >
        <Minus class="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        title="全景复位"
        class="p-1.5 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
        @click="focusOverview()"
      >
        <Maximize2 class="w-3.5 h-3.5" />
      </button>
    </div>
  </div>
</template>
