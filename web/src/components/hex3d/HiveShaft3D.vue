<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as THREE from 'three'
import { Text } from 'troika-three-text'
import { Maximize2, Minus, Pause, Play, Plus } from 'lucide-vue-next'
import { useThreeScene } from '@/composables/useThreeScene'
import { useOrbitControls } from '@/composables/useOrbitControls'
import { useHexRaycaster } from '@/composables/useHexRaycaster'
import { axialToWorld, HEX_SIZE, spiralLayout } from '@/composables/useHexLayout'
import {
  DEFAULT_HIVE_FOV,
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
  external_session_id?: string | null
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
  corridors?: Array<{ id: string; hex_q: number; hex_r: number; label?: string }>
  agents: HiveAgentSummary[]
}

const props = defineProps<{
  workspaces: HiveWorkspaceFloor[]
  selectedWorkspaceId: string | null
  safeInsetRight?: number
}>()

const emit = defineEmits<{
  (e: 'select-floor', workspaceId: string): void
  (e: 'enter-floor', workspaceId: string): void
  (e: 'create-floor'): void
}>()

const { t, locale } = useI18n()
const FOV = DEFAULT_HIVE_FOV
const CALLOUT_OPTICAL_BIAS_PX = 28
const containerRef = ref<HTMLElement | null>(null)
const autoRotateEnabled = ref(true)
const initialView = hiveOverviewCamera(Math.max(props.workspaces.length, 4), FOV)

function computeOpticalOffsetX(): number {
  return (props.safeInsetRight ?? 0) * 0.5 + CALLOUT_OPTICAL_BIAS_PX
}

const { scene, camera, renderer, setCenterOffset, addToLoop } = useThreeScene(containerRef, {
  cameraPos: initialView.camPos,
  fov: FOV,
  centerOffset: [computeOpticalOffsetX(), 0],
})

watch(
  () => props.safeInsetRight,
  () => {
    setCenterOffset(computeOpticalOffsetX(), 0)
  },
)

scene.background = new THREE.Color(0x0a0a0b)
scene.fog = new THREE.FogExp2(0x0a0a0b, 0.0068)

const orbitControls = useOrbitControls(camera, renderer, {
  minDistance: 6,
  maxDistance: 185,
  minPolarAngle: 0.14,
  maxPolarAngle: Math.PI * 0.85,
  verticalPan: true,
  autoRotate: true,
  autoRotateSpeed: 0.55,
  initialTarget: initialView.target,
})

const { hoveredId, selectedId, dblclickId } = useHexRaycaster(scene, camera, containerRef, {
  meshFilter: (obj) => obj.userData?.isHex === true || obj.userData?.hexId != null,
  preferClosestHit: true,
})

// Architectural warm-carbon studio lighting (zero blue/purple)
const ambient = new THREE.AmbientLight(0xf4f4f5, 1.0)
scene.add(ambient)

const keyLight = new THREE.DirectionalLight(0xfef3c7, 1.2)
keyLight.position.set(14, 28, 18)
scene.add(keyLight)

const rimLight = new THREE.DirectionalLight(0xd4d4d8, 0.5)
rimLight.position.set(-16, -6, -12)
scene.add(rimLight)

const elevatorLight = new THREE.PointLight(0xf59e0b, 1.25, 26)
elevatorLight.position.set(0, 0, 0)
scene.add(elevatorLight)

const hiveGroup = new THREE.Group()
scene.add(hiveGroup)

// Shared reusable geometries
const MINI_SCALE = 0.62
const deckPlateGeo = new THREE.CylinderGeometry(4.88, 4.74, 0.22, 6)
const deckUnderHullGeo = new THREE.CylinderGeometry(4.68, 3.35, 0.46, 6)
const deckSpineConeGeo = new THREE.CylinderGeometry(1.18, 0.52, 0.82, 6)
const deckCollarGeo = new THREE.CylinderGeometry(0.98, 0.98, 0.28, 6)
const miniCellGeo = new THREE.CylinderGeometry(
  HEX_SIZE * MINI_SCALE * 0.86,
  HEX_SIZE * MINI_SCALE * 0.86,
  0.08,
  6,
)
const nodePedestalGeo = new THREE.CylinderGeometry(0.25, 0.31, 0.14, 6)
const nodeCoreGeo = new THREE.CylinderGeometry(0.13, 0.13, 0.24, 6)
const ghostDeckGeo = new THREE.CylinderGeometry(4.55, 4.42, 0.12, 6)

const sharedGeos = new Set<THREE.BufferGeometry>([
  deckPlateGeo,
  deckUnderHullGeo,
  deckSpineConeGeo,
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
const calloutPivots: THREE.Group[] = []
const textEntries: Text[] = []
let elevatorCarriage: THREE.Group | null = null
let shaftTopY = SURFACE_Y - 0.8
let shaftBottomY = -LEVEL_SPACING
let lastFittedFloorCount = -1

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

function syncCalloutOrientations() {
  const azimuth = Math.atan2(camera.position.x, camera.position.z)
  for (const pivot of calloutPivots) {
    pivot.rotation.y = azimuth
  }
}

function clearHiveScene() {
  animatedNodes.length = 0
  calloutPivots.length = 0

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

  // Monumental wide-rim surface portal collar for strong foreground perspective scale
  const portalOuterGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(6.15, 0.18))
  const portalOuterMat = new THREE.LineBasicMaterial({
    color: 0x71717a,
    transparent: true,
    opacity: 0.9,
  })
  surfaceGroup.add(new THREE.Line(portalOuterGeo, portalOuterMat))

  const outerRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(5.65, 0))
  const outerRingMat = new THREE.LineBasicMaterial({
    color: 0x52525b,
    transparent: true,
    opacity: 0.88,
  })
  surfaceGroup.add(new THREE.Line(outerRingGeo, outerRingMat))

  const innerRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(1.38, 0))
  const innerRingMat = new THREE.LineBasicMaterial({
    color: 0xf59e0b,
    transparent: true,
    opacity: 0.92,
  })
  surfaceGroup.add(new THREE.Line(innerRingGeo, innerRingMat))

  const girderPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    const ca = Math.cos(angle)
    const sa = Math.sin(angle)
    girderPts.push(
      new THREE.Vector3(1.38 * ca, 0, 1.38 * sa),
      new THREE.Vector3(5.65 * ca, 0, 5.65 * sa),
      new THREE.Vector3(5.65 * ca, 0, 5.65 * sa),
      new THREE.Vector3(6.15 * ca, 0.18, 6.15 * sa),
    )
  }
  surfaceGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(girderPts),
      new THREE.LineBasicMaterial({
        color: 0x38383f,
        transparent: true,
        opacity: 0.85,
      }),
    ),
  )

  const calloutPivot = new THREE.Group()
  calloutPivot.add(
    new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(6.25, 0.12, 0),
        new THREE.Vector3(7.05, 0.12, 0),
      ]),
      new THREE.LineBasicMaterial({ color: 0x52525b, transparent: true, opacity: 0.8 }),
    ),
  )
  calloutPivot.add(makeText('00M', 0.28, 0xa1a1aa, [7.28, 0.12, 0], 'left'))
  surfaceGroup.add(calloutPivot)
  calloutPivots.push(calloutPivot)

  hiveGroup.add(surfaceGroup)
}

function buildVerticalShaftSpine(bottomY: number, floorCount: number) {
  const topY = SURFACE_Y
  const lowestY = bottomY
  const height = topY - lowestY
  const centerY = (topY + lowestY) * 0.5

  // Central amber laser filament + warm volumetric sheath
  const sheathGeo = new THREE.CylinderGeometry(0.13, 0.1, height, 12)
  const sheathMat = new THREE.MeshBasicMaterial({
    color: 0xf59e0b,
    transparent: true,
    opacity: 0.18,
    depthWrite: false,
  })
  const sheathMesh = new THREE.Mesh(sheathGeo, sheathMat)
  sheathMesh.position.set(0, centerY, 0)
  hiveGroup.add(sheathMesh)

  const filamentGeo = new THREE.CylinderGeometry(0.042, 0.032, height, 8)
  const filamentMat = new THREE.MeshBasicMaterial({
    color: 0xfbbf24,
    transparent: true,
    opacity: 0.9,
  })
  const filamentMesh = new THREE.Mesh(filamentGeo, filamentMat)
  filamentMesh.position.set(0, centerY, 0)
  hiveGroup.add(filamentMesh)

  // 6 inner elevator guide rails + 6 outer shaft structural columns converging in 3-point perspective
  const innerRailPts: THREE.Vector3[] = []
  const outerWallPts: THREE.Vector3[] = []
  const shaftRadius = 5.65
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    const ix = 0.9 * Math.cos(angle)
    const iz = 0.9 * Math.sin(angle)
    innerRailPts.push(new THREE.Vector3(ix, topY, iz), new THREE.Vector3(ix, lowestY, iz))

    const ox = shaftRadius * Math.cos(angle)
    const oz = shaftRadius * Math.sin(angle)
    outerWallPts.push(new THREE.Vector3(ox, topY, oz), new THREE.Vector3(ox, lowestY, oz))
  }

  hiveGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(innerRailPts),
      new THREE.LineBasicMaterial({ color: 0x45454d, transparent: true, opacity: 0.85 }),
    ),
  )

  hiveGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(outerWallPts),
      new THREE.LineBasicMaterial({ color: 0x383840, transparent: true, opacity: 0.9 }),
    ),
  )

  // Periodic outer shaft compression rings + diagonal truss bracing to accentuate vertical perspective taper
  const trussPts: THREE.Vector3[] = []
  const totalBays = Math.max(floorCount, 1) + 1
  for (let bay = 0; bay < totalBays; bay++) {
    const bayTopY = bay === 0 ? topY : floorIndexToY(bay - 1)
    const bayBotY = floorIndexToY(bay)
    const midBayY = (bayTopY + bayBotY) * 0.5

    // Mid-bay perimeter tension ring
    const midRingPts = makeHexLoopPoints(shaftRadius, midBayY)
    for (let s = 0; s < 6; s++) {
      trussPts.push(midRingPts[s], midRingPts[s + 1])
    }

    // Diagonal cross-braces on outer shaft wall panels
    for (let i = 0; i < 6; i++) {
      const a1 = (Math.PI / 3) * i + Math.PI / 6
      const a2 = (Math.PI / 3) * ((i + 1) % 6) + Math.PI / 6
      const pTop = new THREE.Vector3(
        shaftRadius * Math.cos(i % 2 === 0 ? a1 : a2),
        bayTopY,
        shaftRadius * Math.sin(i % 2 === 0 ? a1 : a2),
      )
      const pBot = new THREE.Vector3(
        shaftRadius * Math.cos(i % 2 === 0 ? a2 : a1),
        bayBotY,
        shaftRadius * Math.sin(i % 2 === 0 ? a2 : a1),
      )
      trussPts.push(pTop, pBot)
    }
  }

  hiveGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(trussPts),
      new THREE.LineBasicMaterial({ color: 0x222227, transparent: true, opacity: 0.72 }),
    ),
  )

  // Crisp bottom hexagonal shaft foundation ring
  const baseOuterRingGeo = new THREE.BufferGeometry().setFromPoints(
    makeHexLoopPoints(shaftRadius, lowestY),
  )
  const baseOuterRingMat = new THREE.LineBasicMaterial({
    color: 0x52525b,
    transparent: true,
    opacity: 0.85,
  })
  hiveGroup.add(new THREE.Line(baseOuterRingGeo, baseOuterRingMat))

  // Fading abyssal continuation below foundation ring to suggest infinite subterranean depth
  const abyssDepth = 10.5
  const abyssPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    const ox = shaftRadius * Math.cos(angle)
    const oz = shaftRadius * Math.sin(angle)
    abyssPts.push(
      new THREE.Vector3(ox, lowestY, oz),
      new THREE.Vector3(ox, lowestY - abyssDepth, oz),
    )
  }
  abyssPts.push(new THREE.Vector3(0, lowestY, 0), new THREE.Vector3(0, lowestY - abyssDepth, 0))
  hiveGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(abyssPts),
      new THREE.LineBasicMaterial({ color: 0x1d1d22, transparent: true, opacity: 0.45 }),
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
    opacity: 0.75,
    metalness: 0.6,
    roughness: 0.3,
  })
  carriage.add(new THREE.Mesh(carDeckGeo, carDeckMat))
  hiveGroup.add(carriage)

  elevatorCarriage = carriage
  shaftTopY = SURFACE_Y - 0.85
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
    color: isSelected ? 0x1f1d18 : 0x151518,
    emissive: new THREE.Color(isSelected ? 0x78350f : isHovered ? 0x27272a : 0x0c0c0e),
    emissiveIntensity: isSelected ? 0.32 : isHovered ? 0.25 : 0.12,
    metalness: 0.45,
    roughness: 0.48,
    transparent: true,
    opacity: isSelected ? 0.93 : 0.78,
  })
  const plateMesh = new THREE.Mesh(deckPlateGeo, plateMat)
  plateMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(plateMesh)

  // Tapered architectural under-deck hull + central reactor spine cone for heavy 3D structural mass
  const underHullMat = new THREE.MeshStandardMaterial({
    color: 0x101013,
    emissive: new THREE.Color(isSelected ? 0x451a03 : 0x09090b),
    emissiveIntensity: isSelected ? 0.3 : 0.1,
    metalness: 0.55,
    roughness: 0.55,
    transparent: true,
    opacity: 0.9,
  })
  const underHullMesh = new THREE.Mesh(deckUnderHullGeo, underHullMat)
  underHullMesh.position.set(0, -0.34, 0)
  underHullMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(underHullMesh)

  const spineConeMat = new THREE.MeshStandardMaterial({
    color: 0x18181c,
    emissive: new THREE.Color(isSelected ? 0xb45309 : 0x27272a),
    emissiveIntensity: isSelected ? 0.35 : 0.15,
    metalness: 0.7,
    roughness: 0.35,
  })
  const spineConeMesh = new THREE.Mesh(deckSpineConeGeo, spineConeMat)
  spineConeMesh.position.set(0, -0.52, 0)
  spineConeMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(spineConeMesh)

  // Central shaft collar
  const collarMat = new THREE.MeshStandardMaterial({
    color: 0x1c1c20,
    emissive: new THREE.Color(isSelected ? 0xd97706 : 0x27272a),
    emissiveIntensity: isSelected ? 0.45 : 0.2,
    metalness: 0.65,
    roughness: 0.3,
  })
  const collarMesh = new THREE.Mesh(deckCollarGeo, collarMat)
  collarMesh.position.set(0, 0.03, 0)
  collarMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(collarMesh)

  // Crisp perimeter rim + outer shaft structural ring
  const rimColor = isSelected ? 0xf59e0b : isHovered ? 0xf4f4f5 : 0x52525b
  const rimGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(4.92, 0.11))
  const rimMat = new THREE.LineBasicMaterial({
    color: rimColor,
    transparent: true,
    opacity: isSelected ? 1 : 0.88,
  })
  floorGroup.add(new THREE.Line(rimGeo, rimMat))

  const shaftRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(5.65, 0.28))
  const shaftRingMat = new THREE.LineBasicMaterial({
    color: isSelected ? 0xb45309 : 0x32323a,
    transparent: true,
    opacity: isSelected ? 0.85 : 0.72,
  })
  floorGroup.add(new THREE.Line(shaftRingGeo, shaftRingMat))

  if (isSelected) {
    const haloGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(5.26, 0.12))
    const haloMat = new THREE.LineBasicMaterial({
      color: 0xfbbf24,
      transparent: true,
      opacity: 0.65,
    })
    floorGroup.add(new THREE.Line(haloGeo, haloMat))
  }

  // Structural anchor struts to outer shaft columns + under-hull ribs
  const anchorPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    const ca = Math.cos(angle)
    const sa = Math.sin(angle)
    anchorPts.push(
      new THREE.Vector3(4.88 * ca, 0.08, 4.88 * sa),
      new THREE.Vector3(5.65 * ca, 0.28, 5.65 * sa),
      new THREE.Vector3(3.35 * ca, -0.57, 3.35 * sa),
      new THREE.Vector3(5.65 * ca, 0.28, 5.65 * sa),
    )
  }
  floorGroup.add(
    new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(anchorPts),
      new THREE.LineBasicMaterial({
        color: isSelected ? 0xd97706 : 0x323238,
        transparent: true,
        opacity: 0.8,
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
        color: 0x1e1e22,
        transparent: true,
        opacity: 0.58,
        roughness: 0.8,
      })
      const subHex = new THREE.Mesh(miniCellGeo, subMat)
      subHex.position.set(x * MINI_SCALE, 0.12, z * MINI_SCALE)
      subHex.userData = { hexId: hexTag, isHex: true }
      floorGroup.add(subHex)
    }
  }

  // Precision architectural terminal nodes for stationed agents
  resolvedAgents.forEach(({ agent, q, r }, stationIdx) => {
    const { x, y: z } = axialToWorld(q, r)
    const wx = x * MINI_SCALE
    const wz = z * MINI_SCALE
    const { color: statusColor, active } = resolveStatusColor(agent)

    const cellMat = new THREE.MeshStandardMaterial({
      color: 0x242429,
      metalness: 0.5,
      roughness: 0.4,
    })
    const cellMesh = new THREE.Mesh(miniCellGeo, cellMat)
    cellMesh.position.set(wx, 0.14, wz)
    cellMesh.userData = { hexId: hexTag, isHex: true }
    floorGroup.add(cellMesh)

    const pedMat = new THREE.MeshStandardMaterial({
      color: 0x2a2a30,
      metalness: 0.65,
      roughness: 0.32,
    })
    const pedMesh = new THREE.Mesh(nodePedestalGeo, pedMat)
    pedMesh.position.set(wx, 0.24, wz)
    pedMesh.userData = { hexId: hexTag, isHex: true }
    floorGroup.add(pedMesh)

    const coreMat = new THREE.MeshStandardMaterial({
      color: 0x18181b,
      emissive: new THREE.Color(statusColor),
      emissiveIntensity: active ? 0.95 : 0.5,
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

    const ringPts = makeHexLoopPoints(agent.is_coordinator ? 0.36 : 0.28, 0.32).map(
      (p) => new THREE.Vector3(p.x + wx, p.y, p.z + wz),
    )
    floorGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(ringPts),
        new THREE.LineBasicMaterial({ color: statusColor, transparent: true, opacity: 0.92 }),
      ),
    )

    const linkGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0.16, 0),
      new THREE.Vector3(wx, 0.16, wz),
    ])
    floorGroup.add(
      new THREE.Line(
        linkGeo,
        new THREE.LineBasicMaterial({
          color: active ? 0xfbbf24 : isSelected ? 0xf59e0b : 0x78350f,
          transparent: true,
          opacity: active || isSelected ? 0.92 : 0.72,
        }),
      ),
    )
  })

  for (const cor of ws.corridors || []) {
    const rawPos = axialToWorld(cor.hex_q, cor.hex_r)
    const cx = rawPos.x * MINI_SCALE
    const cz = rawPos.y * MINI_SCALE
    if (Math.hypot(cx, cz) > 3.95) continue
    const corRing = makeHexLoopPoints(HEX_SIZE * MINI_SCALE * 0.72, 0.15).map(
      (p) => new THREE.Vector3(p.x + cx, p.y, p.z + cz),
    )
    floorGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(corRing),
        new THREE.LineBasicMaterial({
          color: isSelected ? 0xfbbf24 : 0xd97706,
          transparent: true,
          opacity: isSelected ? 0.9 : 0.65,
        }),
      ),
    )
  }

  // Camera-facing right-side architectural elevation callout (stays screen-right during 360 rotation)
  const calloutPivot = new THREE.Group()
  calloutPivot.add(
    new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(5.35, 0.12, 0),
        new THREE.Vector3(6.65, 0.12, 0),
      ]),
      new THREE.LineBasicMaterial({
        color: isSelected ? 0xf59e0b : 0x3f3f46,
        transparent: true,
        opacity: isSelected ? 0.95 : 0.75,
      }),
    ),
  )

  const titleColor = isSelected ? 0xfbbf24 : isHovered ? 0xf4f4f5 : 0xd4d4d8
  calloutPivot.add(makeText(`${code}  ${ws.name}`, 0.36, titleColor, [6.9, 0.28, 0], 'left'))
  calloutPivot.add(
    makeText(
      `-${depthM}m  /  ${t('home.stationCount', { count: ws.agents.length })}`,
      0.21,
      isSelected ? 0xa1a1aa : 0x71717a,
      [6.9, -0.1, 0],
      'left',
    ),
  )

  floorGroup.add(calloutPivot)
  calloutPivots.push(calloutPivot)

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
    emissiveIntensity: isHovered ? 0.35 : 0.12,
    transparent: true,
    opacity: isHovered ? 0.38 : 0.16,
    roughness: 0.7,
  })
  const ghostMesh = new THREE.Mesh(ghostDeckGeo, ghostMat)
  ghostMesh.userData = { hexId: hexTag, isHex: true }
  ghostGroup.add(ghostMesh)

  const wireGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(4.55, 0.06))
  const wireMat = new THREE.LineBasicMaterial({
    color: isHovered ? 0xf59e0b : 0x52525b,
    transparent: true,
    opacity: isHovered ? 0.92 : 0.72,
  })
  ghostGroup.add(new THREE.Line(wireGeo, wireMat))

  const calloutPivot = new THREE.Group()
  calloutPivot.add(
    new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(5.0, 0.06, 0),
        new THREE.Vector3(6.65, 0.06, 0),
      ]),
      new THREE.LineBasicMaterial({
        color: isHovered ? 0xf59e0b : 0x2e2e33,
        transparent: true,
        opacity: 0.75,
      }),
    ),
  )
  calloutPivot.add(
    makeText(`+ ${code}`, 0.3, isHovered ? 0xfbbf24 : 0x71717a, [6.9, 0.08, 0], 'left'),
  )
  ghostGroup.add(calloutPivot)
  calloutPivots.push(calloutPivot)

  hiveGroup.add(ghostGroup)
}

function rebuildHive() {
  clearHiveScene()

  const count = props.workspaces.length
  const bottomY = floorIndexToY(count)

  buildSurfaceDatum()
  buildVerticalShaftSpine(bottomY, count)

  props.workspaces.forEach((ws, idx) => {
    buildFloorDeck(ws, idx)
  })

  buildExcavationDeck(count)

  if (count > 0 && lastFittedFloorCount === -1) {
    lastFittedFloorCount = count
    const overview = hiveOverviewCamera(count, FOV)
    orbitControls.jumpToView(overview.camPos, overview.target)
  }

  syncCalloutOrientations()
}

function focusFloor(index: number) {
  const y = floorIndexToY(index)
  orbitControls.focusOnPoint(0, y, 0, [3.9, 3.8, 8.4])
}

function focusOverview() {
  const overview = hiveOverviewCamera(props.workspaces.length, FOV)
  orbitControls.animateToView(overview.camPos, overview.target)
}

function toggleAutoRotate() {
  autoRotateEnabled.value = !autoRotateEnabled.value
  orbitControls.setAutoRotate(autoRotateEnabled.value && !hoveredId.value)
}

defineExpose({
  focusFloor,
  focusOverview,
})

watch(
  () => [props.workspaces, props.selectedWorkspaceId, hoveredId.value, locale.value],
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
  // Pause orbital rotation while hovering an interactive floor so clicks never slip
  orbitControls.setAutoRotate(autoRotateEnabled.value && !id)
})

let elapsed = 0
addToLoop((delta) => {
  elapsed += delta
  orbitControls.update()
  syncCalloutOrientations()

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
    const t = (Math.sin(elapsed * 0.42) + 1) * 0.5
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
    <div
      class="absolute bottom-3 right-3 z-10 flex items-center gap-0.5 rounded-md border border-zinc-800 bg-zinc-950/85 backdrop-blur p-0.5"
      @pointerdown.stop
      @click.stop
      @dblclick.stop
    >
      <button
        type="button"
        :title="autoRotateEnabled ? t('home.pauseRotate') : t('home.resumeRotate')"
        class="p-1.5 rounded transition-colors"
        :class="
          autoRotateEnabled
            ? 'text-amber-400 hover:bg-zinc-800'
            : 'text-zinc-500 hover:text-zinc-200 hover:bg-zinc-800'
        "
        @click="toggleAutoRotate"
      >
        <Pause v-if="autoRotateEnabled" class="w-3.5 h-3.5" />
        <Play v-else class="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        :title="t('home.zoomIn')"
        class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.zoomIn()"
      >
        <Plus class="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        :title="t('home.zoomOut')"
        class="p-1.5 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.zoomOut()"
      >
        <Minus class="w-3.5 h-3.5" />
      </button>
      <button
        type="button"
        :title="t('home.resetOverview')"
        class="p-1.5 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
        @click="focusOverview()"
      >
        <Maximize2 class="w-3.5 h-3.5" />
      </button>
    </div>
  </div>
</template>
