<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { Text } from 'troika-three-text'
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
import { animateGrabby, createGrabby, disposeGrabby } from './Grabby'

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
  fov: 46,
})

scene.background = new THREE.Color(0x040814)
scene.fog = new THREE.FogExp2(0x040814, 0.0085)

const orbitControls = useOrbitControls(camera, renderer, {
  minDistance: 6,
  maxDistance: 95,
  minPolarAngle: 0.12,
  maxPolarAngle: Math.PI * 0.86,
  verticalPan: true,
})
addToLoop(() => orbitControls.update())

const { hoveredId, selectedId, dblclickId } = useHexRaycaster(scene, camera, containerRef, {
  meshFilter: (obj) => obj.userData?.isHex === true || obj.userData?.hexId != null,
  preferClosestHit: true,
})

// Holographic subterranean lighting
const ambient = new THREE.AmbientLight(0xcbd5e1, 0.95)
scene.add(ambient)

const topDirLight = new THREE.DirectionalLight(0x7dd3fc, 1.2)
topDirLight.position.set(10, 22, 14)
scene.add(topDirLight)

const fillDirLight = new THREE.DirectionalLight(0x60a5fa, 0.55)
fillDirLight.position.set(-12, -10, 10)
scene.add(fillDirLight)

const elevatorLight = new THREE.PointLight(0xef4444, 1.6, 32)
elevatorLight.position.set(0, 0, 0)
scene.add(elevatorLight)

const hiveGroup = new THREE.Group()
scene.add(hiveGroup)

// Shared reusable geometries (disposed only on component unmount)
const MINI_SCALE = 0.62
const deckPlateGeo = new THREE.CylinderGeometry(4.85, 4.68, 0.24, 6)
const deckInnerCoreGeo = new THREE.CylinderGeometry(1.02, 1.02, 0.3, 6)
const miniCellGeo = new THREE.CylinderGeometry(
  HEX_SIZE * MINI_SCALE * 0.88,
  HEX_SIZE * MINI_SCALE * 0.88,
  0.1,
  6,
)
const ghostDeckGeo = new THREE.CylinderGeometry(4.45, 4.35, 0.14, 6)

const sharedGeos = new Set<THREE.BufferGeometry>([
  deckPlateGeo,
  deckInnerCoreGeo,
  miniCellGeo,
  ghostDeckGeo,
])

const robotEntries: Array<{ robot: THREE.Group; agent: HiveAgentSummary }> = []
const textEntries: Text[] = []
let elevatorCarriage: THREE.Group | null = null
let shaftTopY = SURFACE_Y - 0.8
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
  rotX = 0,
  anchorX: 'left' | 'center' | 'right' = 'center',
): Text {
  const t = new Text()
  t.text = content
  t.fontSize = fontSize
  t.color = color
  t.anchorX = anchorX
  t.anchorY = 'middle'
  t.position.set(pos[0], pos[1], pos[2])
  t.rotation.x = rotX
  t.sync()
  textEntries.push(t)
  return t
}

function mapAgentState(agent: HiveAgentSummary): { status: string; connected: boolean } {
  const online = agent.device_online !== false && agent.runtime_state !== 'offline'
  if (!online) {
    return { status: 'idle', connected: false }
  }
  if (agent.runtime_state === 'tool_running' || agent.runtime_state === 'replying') {
    return { status: 'running', connected: true }
  }
  if (agent.runtime_state === 'thinking') {
    return { status: 'thinking', connected: true }
  }
  if (agent.runtime_state === 'error') {
    return { status: 'error', connected: true }
  }
  return { status: 'idle', connected: true }
}

function clearHiveScene() {
  for (const entry of robotEntries) {
    entry.robot.removeFromParent()
    disposeGrabby(entry.robot)
  }
  robotEntries.length = 0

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

  // Outer armored blast hatch wireframe
  const outerRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(5.75, 0))
  const outerRingMat = new THREE.LineBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.72,
  })
  surfaceGroup.add(new THREE.Line(outerRingGeo, outerRingMat))

  const midRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(4.85, -0.15))
  const midRingMat = new THREE.LineBasicMaterial({
    color: 0x0ea5e9,
    transparent: true,
    opacity: 0.45,
  })
  surfaceGroup.add(new THREE.Line(midRingGeo, midRingMat))

  // Inner Red Queen crimson bio-containment seal ring
  const sealRingGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(1.35, 0.05))
  const sealRingMat = new THREE.LineBasicMaterial({
    color: 0xef4444,
    transparent: true,
    opacity: 0.9,
  })
  surfaceGroup.add(new THREE.Line(sealRingGeo, sealRingMat))

  // 6 radial blast hatch girders
  const girderPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    girderPts.push(
      new THREE.Vector3(1.35 * Math.cos(angle), 0.05, 1.35 * Math.sin(angle)),
      new THREE.Vector3(5.75 * Math.cos(angle), 0, 5.75 * Math.sin(angle)),
    )
  }
  const girderGeo = new THREE.BufferGeometry().setFromPoints(girderPts)
  const girderMat = new THREE.LineBasicMaterial({
    color: 0x1e3a5f,
    transparent: true,
    opacity: 0.75,
  })
  surfaceGroup.add(new THREE.LineSegments(girderGeo, girderMat))

  surfaceGroup.add(
    makeText('SURFACE 00 // RACCOON HIVE SHAFT', 0.4, 0x7dd3fc, [0, 0.85, 5.2], -0.18),
  )
  surfaceGroup.add(
    makeText('RED QUEEN SUBTERRANEAN MATRIX', 0.22, 0xf87171, [0, 0.38, 5.35], -0.18),
  )

  hiveGroup.add(surfaceGroup)
}

function buildVerticalShaftSpine(bottomY: number) {
  const topY = SURFACE_Y
  const lowestY = bottomY - 2.4
  const height = topY - lowestY
  const centerY = (topY + lowestY) * 0.5

  // Central laser energy spine
  const coreGeo = new THREE.CylinderGeometry(0.14, 0.14, height, 12)
  const coreMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.3,
    depthWrite: false,
  })
  const coreMesh = new THREE.Mesh(coreGeo, coreMat)
  coreMesh.position.set(0, centerY, 0)
  hiveGroup.add(coreMesh)

  const crimsonFilamentGeo = new THREE.CylinderGeometry(0.04, 0.04, height, 8)
  const crimsonFilamentMat = new THREE.MeshBasicMaterial({
    color: 0xef4444,
    transparent: true,
    opacity: 0.75,
  })
  const crimsonMesh = new THREE.Mesh(crimsonFilamentGeo, crimsonFilamentMat)
  crimsonMesh.position.set(0, centerY, 0)
  hiveGroup.add(crimsonMesh)

  // 6 inner elevator guide rails + 6 outer subterranean cavern ribs
  const innerRailPts: THREE.Vector3[] = []
  const outerWallPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    const ix = 0.96 * Math.cos(angle)
    const iz = 0.96 * Math.sin(angle)
    innerRailPts.push(new THREE.Vector3(ix, topY, iz), new THREE.Vector3(ix, lowestY, iz))

    const ox = 5.75 * Math.cos(angle)
    const oz = 5.75 * Math.sin(angle)
    outerWallPts.push(new THREE.Vector3(ox, topY, oz), new THREE.Vector3(ox, lowestY, oz))
  }

  const innerRailGeo = new THREE.BufferGeometry().setFromPoints(innerRailPts)
  const innerRailMat = new THREE.LineBasicMaterial({
    color: 0x0284c7,
    transparent: true,
    opacity: 0.65,
  })
  hiveGroup.add(new THREE.LineSegments(innerRailGeo, innerRailMat))

  const outerWallGeo = new THREE.BufferGeometry().setFromPoints(outerWallPts)
  const outerWallMat = new THREE.LineBasicMaterial({
    color: 0x1e293b,
    transparent: true,
    opacity: 0.65,
  })
  hiveGroup.add(new THREE.LineSegments(outerWallGeo, outerWallMat))

  // Depth tick rings along the outer shaft every half-level
  const tickPts: THREE.Vector3[] = []
  for (let y = SURFACE_Y - LEVEL_SPACING * 0.5; y >= lowestY; y -= LEVEL_SPACING * 0.5) {
    const loop = makeHexLoopPoints(5.75, y)
    for (let i = 0; i < 6; i++) {
      tickPts.push(loop[i], loop[i + 1])
    }
  }
  if (tickPts.length > 0) {
    const tickGeo = new THREE.BufferGeometry().setFromPoints(tickPts)
    const tickMat = new THREE.LineBasicMaterial({
      color: 0x0f172a,
      transparent: true,
      opacity: 0.9,
    })
    hiveGroup.add(new THREE.LineSegments(tickGeo, tickMat))
  }

  // Animated main shaft elevator carriage
  const carriage = new THREE.Group()
  const carTopRing = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(1.14, 0.36))
  const carBotRing = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(1.14, -0.36))
  const carMat = new THREE.LineBasicMaterial({ color: 0xef4444 })
  carriage.add(new THREE.Line(carTopRing, carMat))
  carriage.add(new THREE.Line(carBotRing, carMat))

  const carBodyGeo = new THREE.CylinderGeometry(0.86, 0.86, 0.68, 6)
  const carBodyMat = new THREE.MeshStandardMaterial({
    color: 0x1e1b4b,
    emissive: new THREE.Color(0xef4444),
    emissiveIntensity: 0.55,
    transparent: true,
    opacity: 0.55,
    metalness: 0.6,
    roughness: 0.25,
  })
  carriage.add(new THREE.Mesh(carBodyGeo, carBodyMat))
  hiveGroup.add(carriage)

  elevatorCarriage = carriage
  shaftTopY = SURFACE_Y - 1.1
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

  // Main hexagonal armored sector plate
  const plateMat = new THREE.MeshStandardMaterial({
    color: isSelected ? 0x13233f : 0x091326,
    emissive: new THREE.Color(isSelected ? 0x991b1b : isHovered ? 0x0369a1 : 0x0c1930),
    emissiveIntensity: isSelected ? 0.42 : isHovered ? 0.35 : 0.18,
    metalness: 0.55,
    roughness: 0.38,
    transparent: true,
    opacity: isSelected ? 0.86 : 0.66,
  })
  const plateMesh = new THREE.Mesh(deckPlateGeo, plateMat)
  plateMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(plateMesh)

  // Elevator shaft collar ring at center of deck
  const collarMat = new THREE.MeshStandardMaterial({
    color: 0x0f172a,
    emissive: new THREE.Color(isSelected ? 0xef4444 : 0x0284c7),
    emissiveIntensity: isSelected ? 0.6 : 0.35,
    metalness: 0.7,
    roughness: 0.25,
  })
  const collarMesh = new THREE.Mesh(deckInnerCoreGeo, collarMat)
  collarMesh.position.set(0, 0.04, 0)
  collarMesh.userData = { hexId: hexTag, isHex: true }
  floorGroup.add(collarMesh)

  // Crisp glowing perimeter rim
  const rimGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(4.92, 0.14))
  const rimMat = new THREE.LineBasicMaterial({
    color: isSelected ? 0xef4444 : isHovered ? 0x7dd3fc : 0x38bdf8,
    transparent: true,
    opacity: isSelected ? 1 : 0.72,
  })
  floorGroup.add(new THREE.Line(rimGeo, rimMat))

  // Secondary tactical halo when floor is selected
  if (isSelected) {
    const outerHaloGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(5.28, 0.16))
    const outerHaloMat = new THREE.LineBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.88,
    })
    floorGroup.add(new THREE.Line(outerHaloGeo, outerHaloMat))
  }

  // Outer shaft anchor struts linking deck corners to subterranean shaft wall
  const anchorPts: THREE.Vector3[] = []
  for (let i = 0; i < 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    anchorPts.push(
      new THREE.Vector3(4.86 * Math.cos(angle), 0.08, 4.86 * Math.sin(angle)),
      new THREE.Vector3(5.75 * Math.cos(angle), 0.35, 5.75 * Math.sin(angle)),
    )
  }
  const anchorGeo = new THREE.BufferGeometry().setFromPoints(anchorPts)
  const anchorMat = new THREE.LineBasicMaterial({
    color: isSelected ? 0xef4444 : 0x1e3a5f,
    transparent: true,
    opacity: 0.75,
  })
  floorGroup.add(new THREE.LineSegments(anchorGeo, anchorMat))

  // Inner honeycomb sub-cells (miniaturized office grid)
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
        color: 0x0f1f38,
        transparent: true,
        opacity: 0.42,
        roughness: 0.75,
      })
      const subHex = new THREE.Mesh(miniCellGeo, subMat)
      subHex.position.set(x * MINI_SCALE, 0.14, z * MINI_SCALE)
      subHex.userData = { hexId: hexTag, isHex: true }
      floorGroup.add(subHex)
    }
  }

  // Stationed AI agents + live animated 3D Grabby robots on this underground floor
  for (const { agent, q, r } of resolvedAgents) {
    const { x, y: z } = axialToWorld(q, r)
    const wx = x * MINI_SCALE
    const wz = z * MINI_SCALE

    const active =
      agent.runtime_state === 'thinking' ||
      agent.runtime_state === 'tool_running' ||
      agent.runtime_state === 'replying'

    const stationMat = new THREE.MeshStandardMaterial({
      color: active ? 0x1e3a5f : 0x172554,
      emissive: new THREE.Color(active ? 0x38bdf8 : isSelected ? 0xef4444 : 0x0284c7),
      emissiveIntensity: active ? 0.65 : 0.3,
      metalness: 0.5,
      roughness: 0.35,
    })
    const stationHex = new THREE.Mesh(miniCellGeo, stationMat)
    stationHex.position.set(wx, 0.16, wz)
    stationHex.userData = { hexId: hexTag, isHex: true }
    floorGroup.add(stationHex)

    const robot = createGrabby(agent.is_coordinator ? 0xef4444 : 0x38bdf8)
    robot.scale.setScalar(0.62)
    robot.position.set(wx, 0.24, wz)
    robot.userData.hexId = hexTag
    robot.traverse((obj) => {
      obj.userData.hexId = hexTag
    })
    floorGroup.add(robot)
    robotEntries.push({ robot, agent })

    // Data conduit connecting agent station to central shaft
    const linkGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0.2, 0),
      new THREE.Vector3(wx, 0.2, wz),
    ])
    const linkMat = new THREE.LineBasicMaterial({
      color: active ? 0x38bdf8 : isSelected ? 0xf87171 : 0x334155,
      transparent: true,
      opacity: 0.75,
    })
    floorGroup.add(new THREE.Line(linkGeo, linkMat))

    const agentTag = makeText(agent.display_name, 0.18, 0xe2e8f0, [wx, 0.88, wz + 0.35], -0.22)
    floorGroup.add(agentTag)
  }

  // Front holographic floor placard
  const titleColor = isSelected ? 0xf87171 : 0x7dd3fc
  floorGroup.add(
    makeText(`${code}  -${depthM}M // ${ws.name}`, 0.36, titleColor, [0, 0.68, 4.62], -0.2),
  )
  floorGroup.add(
    makeText(
      `${ws.slug}  //  ${ws.agents.length} 工位  //  双击进入办公室`,
      0.2,
      isSelected ? 0xe2e8f0 : 0x94a3b8,
      [0, 0.3, 4.78],
      -0.2,
    ),
  )

  hiveGroup.add(floorGroup)
}

function buildExcavationDeck(nextIndex: number) {
  const y = floorIndexToY(nextIndex)
  const code = floorCode(nextIndex)
  const depthM = floorDepthMeters(nextIndex)
  const hexTag = '__create_floor__'
  const isHovered = hoveredId.value === hexTag

  const ghostGroup = new THREE.Group()
  ghostGroup.position.set(0, y, 0)
  ghostGroup.userData = { hexId: hexTag, isHex: true }

  const ghostMat = new THREE.MeshStandardMaterial({
    color: 0x082f49,
    emissive: new THREE.Color(isHovered ? 0x38bdf8 : 0x0284c7),
    emissiveIntensity: isHovered ? 0.5 : 0.22,
    transparent: true,
    opacity: isHovered ? 0.38 : 0.18,
    roughness: 0.6,
  })
  const ghostMesh = new THREE.Mesh(ghostDeckGeo, ghostMat)
  ghostMesh.userData = { hexId: hexTag, isHex: true }
  ghostGroup.add(ghostMesh)

  const wireGeo = new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(4.5, 0.1))
  const wireMat = new THREE.LineBasicMaterial({
    color: isHovered ? 0x7dd3fc : 0x0284c7,
    transparent: true,
    opacity: isHovered ? 0.95 : 0.55,
  })
  ghostGroup.add(new THREE.Line(wireGeo, wireMat))

  ghostGroup.add(
    makeText(
      `+ EXCAVATE ${code} (-${depthM}M) // 掘进新蜂巢层`,
      0.3,
      isHovered ? 0x7dd3fc : 0x38bdf8,
      [0, 0.48, 4.25],
      -0.2,
    ),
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
  orbitControls.focusOnPoint(0, y, 0, [5.6, 3.9, 10.6])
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
    const wsId = id.slice(6)
    emit('select-floor', wsId)
  }
  selectedId.value = null
})

watch(dblclickId, (id) => {
  if (!id) return
  if (id === '__create_floor__') {
    emit('create-floor')
  } else if (id.startsWith('floor:')) {
    const wsId = id.slice(6)
    emit('enter-floor', wsId)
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

  for (const entry of robotEntries) {
    const { status, connected } = mapAgentState(entry.agent)
    animateGrabby(entry.robot, status, connected, elapsed)
  }

  if (elevatorCarriage) {
    const t = (Math.sin(elapsed * 0.55) + 1) * 0.5
    const curY = shaftTopY + (shaftBottomY - shaftTopY) * t
    elevatorCarriage.position.y = curY
    elevatorCarriage.rotation.y = elapsed * 0.35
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
  <div ref="containerRef" class="w-full h-full bg-[#040814] overflow-hidden relative select-none">
    <!-- Subtle holographic scanline grid overlay -->
    <div
      class="pointer-events-none absolute inset-0 opacity-20"
      style="background-image: radial-gradient(circle at 50% 18%, rgba(56, 189, 248, 0.16), transparent 55%), repeating-linear-gradient(to bottom, rgba(56, 189, 248, 0.06) 0px, rgba(56, 189, 248, 0.06) 1px, transparent 1px, transparent 4px);"
    />

    <!-- Bottom-left navigation legend -->
    <div
      class="absolute bottom-3 left-3 z-10 text-[11px] font-mono text-sky-200/80 bg-slate-950/80 backdrop-blur px-3 py-1.5 rounded-md border border-sky-500/25"
    >
      左键旋转竖井 / 右键上下平移井道 / 滚轮缩放 / 单击锁定楼层 / 双击进入办公室
    </div>
  </div>
</template>
