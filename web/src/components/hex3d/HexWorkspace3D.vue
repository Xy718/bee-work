<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { Text } from 'troika-three-text'
import { useThreeScene } from '@/composables/useThreeScene'
import { useOrbitControls } from '@/composables/useOrbitControls'
import { useHexRaycaster } from '@/composables/useHexRaycaster'
import { axialToWorld, HEX_SIZE } from '@/composables/useHexLayout'
import { animateGrabby, createGrabby, disposeGrabby } from './Grabby'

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
  cameraPos: [0, 7.5, 9.5],
  fov: 48,
})

const orbitControls = useOrbitControls(camera, renderer, {
  minDistance: 4,
  maxDistance: 22,
})
addToLoop(() => orbitControls.update())

const { hoveredId, selectedId } = useHexRaycaster(scene, camera, containerRef, {
  meshFilter: (obj) => obj.userData?.isHex === true || obj.userData?.hexId != null,
})

const ambient = new THREE.AmbientLight(0xdbeafe, 0.9)
scene.add(ambient)
const dirLight = new THREE.DirectionalLight(0xffffff, 1.1)
dirLight.position.set(6, 12, 8)
scene.add(dirLight)

const gridHelper = new THREE.GridHelper(24, 24, 0x334155, 0x1e293b)
gridHelper.position.y = -0.05
scene.add(gridHelper)

const worldGroup = new THREE.Group()
scene.add(worldGroup)

const robotEntries: Array<{ robot: THREE.Group; agent: WorkspaceAgentItem }> = []
const hexGeo = new THREE.CylinderGeometry(HEX_SIZE * 0.9, HEX_SIZE * 0.9, 0.14, 6)

function clearWorldGroup() {
  for (const entry of robotEntries) {
    disposeGrabby(entry.robot)
  }
  robotEntries.length = 0
  while (worldGroup.children.length > 0) {
    const child = worldGroup.children[0]
    worldGroup.remove(child)
    child.traverse((obj) => {
      if ((obj as THREE.Mesh).geometry && (obj as THREE.Mesh).geometry !== hexGeo) {
        ;(obj as THREE.Mesh).geometry.dispose?.()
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
  label.fontSize = 0.22
  label.color = color
  label.anchorX = 'center'
  label.anchorY = 'middle'
  label.position.set(0, y, 0.95)
  label.rotation.x = -Math.PI / 5
  label.sync()
  return label
}

function mapAgentState(agent: WorkspaceAgentItem): { status: string; connected: boolean } {
  if (!agent.device_online || agent.runtime_state === 'offline') {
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

function rebuildScene() {
  clearWorldGroup()

  // Center (0, 0): Shared Blackboard Hex
  const bbGroup = new THREE.Group()
  bbGroup.position.set(0, 0, 0)
  bbGroup.userData = { hexId: '__blackboard__', isHex: true }
  const bbMat = new THREE.MeshStandardMaterial({
    color: 0x0f172a,
    emissive: new THREE.Color(0x0284c7),
    emissiveIntensity: 0.25,
    metalness: 0.4,
    roughness: 0.35,
  })
  const bbHex = new THREE.Mesh(hexGeo, bbMat)
  bbHex.userData = { hexId: '__blackboard__', isHex: true }
  bbGroup.add(bbHex)
  bbGroup.add(makeLabel('Blackboard', 0x7dd3fc, 0.24))
  worldGroup.add(bbGroup)

  const occupied = new Set<string>(['0:0'])
  for (const agent of props.agents) {
    occupied.add(`${agent.hex_q}:${agent.hex_r}`)
    const { x, y } = axialToWorld(agent.hex_q, agent.hex_r)
    const isSelected = agent.id === props.selectedAgentId
    const agentGroup = new THREE.Group()
    agentGroup.position.set(x, 0, y)
    agentGroup.userData = { hexId: `agent:${agent.id}`, isHex: true }

    const baseMat = new THREE.MeshStandardMaterial({
      color: isSelected ? 0x1e3a5f : 0x162238,
      emissive: new THREE.Color(isSelected ? 0x38bdf8 : 0x1e293b),
      emissiveIntensity: isSelected ? 0.35 : 0.15,
      metalness: 0.5,
      roughness: 0.4,
    })
    const hexMesh = new THREE.Mesh(hexGeo, baseMat)
    hexMesh.userData = { hexId: `agent:${agent.id}`, isHex: true }
    agentGroup.add(hexMesh)

    const robot = createGrabby(agent.is_coordinator ? 0x38bdf8 : 0x67e8f9)
    robot.position.set(0, 0.12, 0)
    robot.userData.hexId = `agent:${agent.id}`
    robot.traverse((obj) => {
      obj.userData.hexId = `agent:${agent.id}`
    })
    agentGroup.add(robot)
    robotEntries.push({ robot, agent })

    agentGroup.add(makeLabel(`${agent.display_name} (${agent.provider_id})`, 0xe2e8f0, 0.24))

    // Link line to center blackboard
    const lineGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0.08, 0),
      new THREE.Vector3(x, 0.08, y),
    ])
    const lineMat = new THREE.LineBasicMaterial({
      color: agent.runtime_state === 'thinking' || agent.runtime_state === 'tool_running' ? 0x38bdf8 : 0x334155,
      transparent: true,
      opacity: 0.65,
    })
    worldGroup.add(new THREE.Line(lineGeo, lineMat))
    worldGroup.add(agentGroup)
  }

  // Empty clickable hex ring (radius 1 and 2)
  for (let q = -2; q <= 2; q++) {
    for (let r = -2; r <= 2; r++) {
      if (Math.abs(q + r) > 2) continue
      const key = `${q}:${r}`
      if (occupied.has(key)) continue
      const { x, y } = axialToWorld(q, r)
      const emptyMat = new THREE.MeshStandardMaterial({
        color: 0x0f172a,
        transparent: true,
        opacity: 0.35,
        roughness: 0.8,
      })
      const emptyHex = new THREE.Mesh(hexGeo, emptyMat)
      emptyHex.position.set(x, -0.02, y)
      emptyHex.userData = { hexId: `empty:${q}:${r}`, isHex: true }
      worldGroup.add(emptyHex)
    }
  }
}

watch(
  () => [props.agents, props.selectedAgentId],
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
addToLoop((delta) => {
  elapsed += delta
  for (const entry of robotEntries) {
    const { status, connected } = mapAgentState(entry.agent)
    animateGrabby(entry.robot, status, connected, elapsed)
  }
})

onUnmounted(() => {
  clearWorldGroup()
  hexGeo.dispose()
})
</script>

<template>
  <div ref="containerRef" class="w-full h-full min-h-[420px] bg-slate-950 rounded-xl overflow-hidden relative">
    <div class="absolute bottom-3 left-3 z-10 text-xs text-slate-400 bg-slate-900/75 backdrop-blur px-2.5 py-1.5 rounded-md border border-slate-800">
      拖拽旋转视野 / 滚轮缩放 / 点击空白六边形新增 AI 员工
    </div>
  </div>
</template>
