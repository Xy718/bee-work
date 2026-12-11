<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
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

const props = defineProps<{
  agents: WorkspaceAgentItem[]
  selectedAgentId: string | null
}>()

const emit = defineEmits<{
  (e: 'agent-click', agent: WorkspaceAgentItem): void
  (e: 'empty-click', coord: { q: number; r: number }): void
  (e: 'blackboard-click'): void
}>()

const containerRef = ref<HTMLElement | null>(null)
const { scene, camera, renderer, addToLoop } = useThreeScene(containerRef, {
  cameraPos: [0, 7.2, 9.2],
  fov: 46,
})

scene.background = new THREE.Color(0x0a0a0b)

const orbitControls = useOrbitControls(camera, renderer, {
  minDistance: 4,
  maxDistance: 22,
})
addToLoop(() => orbitControls.update())

const { hoveredId, selectedId } = useHexRaycaster(scene, camera, containerRef, {
  meshFilter: (obj) => obj.userData?.isHex === true || obj.userData?.hexId != null,
  preferClosestHit: true,
})

// Warm carbon lighting (zero blue/purple)
const ambient = new THREE.AmbientLight(0xf4f4f5, 0.95)
scene.add(ambient)
const dirLight = new THREE.DirectionalLight(0xfef3c7, 1.1)
dirLight.position.set(6, 14, 8)
scene.add(dirLight)

const gridHelper = new THREE.GridHelper(24, 24, 0x26262a, 0x161618)
gridHelper.position.y = -0.08
scene.add(gridHelper)

const worldGroup = new THREE.Group()
scene.add(worldGroup)

const spawnFxGroup = new THREE.Group()
scene.add(spawnFxGroup)

const hexGeo = new THREE.CylinderGeometry(HEX_SIZE * 0.9, HEX_SIZE * 0.9, 0.14, 6)
const plinthGeo = new THREE.CylinderGeometry(0.42, 0.52, 0.14, 6)
const corePrismGeo = new THREE.CylinderGeometry(0.2, 0.2, 0.34, 6)
const bbConsoleGeo = new THREE.CylinderGeometry(0.48, 0.56, 0.2, 6)

const sharedGeos = new Set<THREE.BufferGeometry>([hexGeo, plinthGeo, corePrismGeo, bbConsoleGeo])

interface CoreAnimItem {
  agentId: string
  mesh: THREE.Object3D
  baseY: number
  active: boolean
  phase: number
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
const spawnAnims: SpawnFxAnim[] = []
const spawnStartTimes = new Map<string, number>()
const textEntries: Text[] = []

function makeHexLoopPoints(radius: number, y = 0): THREE.Vector3[] {
  const pts: THREE.Vector3[] = []
  for (let i = 0; i <= 6; i++) {
    const angle = (Math.PI / 3) * i + Math.PI / 6
    pts.push(new THREE.Vector3(radius * Math.cos(angle), y, radius * Math.sin(angle)))
  }
  return pts
}

function clearWorldGroup() {
  coreAnims.length = 0
  for (const t of textEntries) {
    t.removeFromParent()
    t.dispose()
  }
  textEntries.length = 0

  while (worldGroup.children.length > 0) {
    const child = worldGroup.children[0]
    worldGroup.remove(child)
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

function makeLabel(text: string, color: number, y: number): Text {
  const label = new Text()
  label.text = text
  label.fontSize = 0.2
  label.color = color
  label.anchorX = 'center'
  label.anchorY = 'middle'
  label.position.set(0, y, 0.88)
  label.rotation.x = -Math.PI / 5
  label.sync()
  textEntries.push(label)
  return label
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

function rebuildScene() {
  clearWorldGroup()

  // Center (0, 0): Shared Blackboard Command Core
  const bbHovered = hoveredId.value === '__blackboard__'
  const bbGroup = new THREE.Group()
  bbGroup.position.set(0, 0, 0)
  bbGroup.userData = { hexId: '__blackboard__', isHex: true }

  const bbMat = new THREE.MeshStandardMaterial({
    color: 0x18181b,
    emissive: new THREE.Color(bbHovered ? 0xd97706 : 0x78350f),
    emissiveIntensity: bbHovered ? 0.35 : 0.18,
    metalness: 0.5,
    roughness: 0.4,
  })
  const bbHex = new THREE.Mesh(hexGeo, bbMat)
  bbHex.userData = { hexId: '__blackboard__', isHex: true }
  bbGroup.add(bbHex)

  const bbConsoleMat = new THREE.MeshStandardMaterial({
    color: 0x222226,
    emissive: new THREE.Color(0xd97706),
    emissiveIntensity: 0.28,
    metalness: 0.65,
    roughness: 0.3,
  })
  const bbConsole = new THREE.Mesh(bbConsoleGeo, bbConsoleMat)
  bbConsole.position.set(0, 0.16, 0)
  bbConsole.userData = { hexId: '__blackboard__', isHex: true }
  bbGroup.add(bbConsole)

  bbGroup.add(
    new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(HEX_SIZE * 0.91, 0.08)),
      new THREE.LineBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.85 }),
    ),
  )
  bbGroup.add(makeLabel('黑板', 0xfbbf24, 0.2))
  worldGroup.add(bbGroup)

  const occupied = new Set<string>(['0:0'])
  props.agents.forEach((agent, idx) => {
    occupied.add(`${agent.hex_q}:${agent.hex_r}`)
    const { x, y: z } = axialToWorld(agent.hex_q, agent.hex_r)
    const hexTag = `agent:${agent.id}`
    const isSelected = agent.id === props.selectedAgentId
    const isHovered = hoveredId.value === hexTag
    const { color: statusColor, active } = resolveAgentStatus(agent)

    const agentGroup = new THREE.Group()
    agentGroup.position.set(x, 0, z)
    agentGroup.userData = { hexId: hexTag, isHex: true }

    // Hexagonal base tile
    const baseMat = new THREE.MeshStandardMaterial({
      color: isSelected ? 0x24221d : 0x161619,
      emissive: new THREE.Color(isSelected ? 0x92400e : isHovered ? 0x27272a : 0x09090b),
      emissiveIntensity: isSelected ? 0.35 : 0.15,
      metalness: 0.45,
      roughness: 0.45,
    })
    const hexMesh = new THREE.Mesh(hexGeo, baseMat)
    hexMesh.userData = { hexId: hexTag, isHex: true }
    agentGroup.add(hexMesh)

    // Perimeter rim
    agentGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(HEX_SIZE * 0.91, 0.08)),
        new THREE.LineBasicMaterial({
          color: isSelected ? 0xf59e0b : isHovered ? 0xd4d4d8 : 0x3f3f46,
          transparent: true,
          opacity: isSelected ? 1 : 0.75,
        }),
      ),
    )

    // Precision architectural terminal plinth
    const plinthMat = new THREE.MeshStandardMaterial({
      color: 0x242428,
      metalness: 0.65,
      roughness: 0.32,
    })
    const plinthMesh = new THREE.Mesh(plinthGeo, plinthMat)
    plinthMesh.position.set(0, 0.14, 0)
    plinthMesh.userData = { hexId: hexTag, isHex: true }
    agentGroup.add(plinthMesh)

    // Status light ring on top of plinth
    agentGroup.add(
      new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(0.43, 0.22)),
        new THREE.LineBasicMaterial({ color: statusColor }),
      ),
    )

    // Coordinator outer gold accent ring
    if (agent.is_coordinator) {
      agentGroup.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(0.62, 0.09)),
          new THREE.LineBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.7 }),
        ),
      )
    }

    // Floating geometric core monolith (replaces cartoon robot)
    const coreMat = new THREE.MeshStandardMaterial({
      color: 0x18181b,
      emissive: new THREE.Color(statusColor),
      emissiveIntensity: active ? 0.85 : 0.38,
      metalness: 0.7,
      roughness: 0.22,
    })
    const coreMesh = new THREE.Mesh(corePrismGeo, coreMat)
    coreMesh.position.set(0, 0.46, 0)
    coreMesh.userData = { hexId: hexTag, isHex: true }

    const coreEdges = new THREE.LineSegments(
      new THREE.EdgesGeometry(corePrismGeo),
      new THREE.LineBasicMaterial({ color: statusColor, transparent: true, opacity: 0.9 }),
    )
    coreMesh.add(coreEdges)
    agentGroup.add(coreMesh)

    coreAnims.push({
      agentId: agent.id,
      mesh: coreMesh,
      baseY: 0.46,
      active,
      phase: idx * 1.3,
    })

    const baseLabel = agent.display_name || `@${agent.slug}`
    const tagLabel = agent.external_session_id
      ? `${baseLabel} #${agent.external_session_id.slice(0, 6)}`
      : baseLabel
    agentGroup.add(makeLabel(tagLabel, isSelected ? 0xfbbf24 : 0xe4e4e7, 0.2))

    // Circuit trace to central blackboard
    const lineGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0.08, 0),
      new THREE.Vector3(x, 0.08, z),
    ])
    const lineMat = new THREE.LineBasicMaterial({
      color: active ? 0xf59e0b : isSelected ? 0xb45309 : 0x2e2e33,
      transparent: true,
      opacity: 0.75,
    })
    worldGroup.add(new THREE.Line(lineGeo, lineMat))
    worldGroup.add(agentGroup)
  })

  // Empty clickable hex slots (radius 1 and 2)
  for (let q = -2; q <= 2; q++) {
    for (let r = -2; r <= 2; r++) {
      if (Math.abs(q + r) > 2) continue
      const key = `${q}:${r}`
      if (occupied.has(key)) continue
      const hexTag = `empty:${q}:${r}`
      const isHovered = hoveredId.value === hexTag
      const { x, y: z } = axialToWorld(q, r)

      const emptyGroup = new THREE.Group()
      emptyGroup.position.set(x, -0.02, z)
      emptyGroup.userData = { hexId: hexTag, isHex: true }

      const emptyMat = new THREE.MeshStandardMaterial({
        color: 0x141416,
        transparent: true,
        opacity: isHovered ? 0.7 : 0.35,
        roughness: 0.85,
      })
      const emptyHex = new THREE.Mesh(hexGeo, emptyMat)
      emptyHex.userData = { hexId: hexTag, isHex: true }
      emptyGroup.add(emptyHex)

      emptyGroup.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(makeHexLoopPoints(HEX_SIZE * 0.9, 0.08)),
          new THREE.LineBasicMaterial({
            color: isHovered ? 0xf59e0b : 0x27272a,
            transparent: true,
            opacity: isHovered ? 0.85 : 0.45,
          }),
        ),
      )

      worldGroup.add(emptyGroup)
    }
  }
}

watch(
  () => [props.agents, props.selectedAgentId, hoveredId.value],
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
  } else if (id.startsWith('agent:')) {
    const agentId = id.slice(6)
    const found = props.agents.find((a) => a.id === agentId)
    if (found) emit('agent-click', found)
  }
  selectedId.value = null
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
      mat.forEach((m) => m.dispose?.())
    } else if (mat) {
      ;(mat as THREE.Material).dispose?.()
    }
  })
}

function triggerSpawnEffect(agentId: string) {
  const agent = props.agents.find((a) => a.id === agentId)
  if (!agent) return
  const { x, y: z } = axialToWorld(agent.hex_q, agent.hex_r)
  spawnStartTimes.set(agentId, elapsed)

  // Tactical camera glide toward newly deployed station
  orbitControls.animateToView(
    [x * 0.45, 6.1, z * 0.45 + 7.6],
    [x * 0.62, 0.25, z * 0.62],
  )

  const fxRoot = new THREE.Group()
  spawnFxGroup.add(fxRoot)

  // 1. Vertical golden orbital drop pillar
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

  // 2. Dual staggered hexagonal shockwave rings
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

  // 3. Circuit trace link pulse from central blackboard (0,0) -> station (x,z)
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
  while (spawnFxGroup.children.length > 0) {
    const c = spawnFxGroup.children[0]
    spawnFxGroup.remove(c)
    disposeObjectTree(c)
  }
  spawnAnims.length = 0
  for (const geo of sharedGeos) {
    geo.dispose()
  }
})
</script>

<template>
  <div ref="containerRef" class="w-full h-full min-h-[420px] bg-[#0a0a0b] rounded-lg border border-zinc-800/80 overflow-hidden relative select-none">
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
        title="视角复位"
        class="p-1.5 rounded text-zinc-400 hover:text-amber-400 hover:bg-zinc-800 transition-colors"
        @click="orbitControls.resetView()"
      >
        <RotateCcw class="w-3.5 h-3.5" />
      </button>
    </div>
  </div>
</template>
