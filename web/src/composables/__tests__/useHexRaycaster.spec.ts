// @vitest-environment happy-dom
import { defineComponent, h, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import * as THREE from 'three'
import { useHexRaycaster } from '@/composables/useHexRaycaster'

function createRaycasterHarness() {
  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100)
  camera.position.set(0, 10, 0)
  camera.lookAt(0, 0, 0)
  camera.updateMatrixWorld()
  camera.updateProjectionMatrix()

  const tile = new THREE.Mesh(
    new THREE.BoxGeometry(4, 0.2, 4),
    new THREE.MeshBasicMaterial(),
  )
  tile.userData = { hexId: 'empty:1:0', isHexHit: true }
  tile.updateMatrixWorld()
  scene.add(tile)

  let exposed!: ReturnType<typeof useHexRaycaster>

  const Harness = defineComponent({
    setup() {
      const containerRef = ref<HTMLElement | null>(null)
      exposed = useHexRaycaster(scene, camera, containerRef, {
        meshFilter: (obj) => obj.userData?.isHexHit === true,
        preferClosestHit: true,
        directMatchOnly: true,
      })
      return () =>
        h('div', { class: 'root' }, [
          h('div', { ref: containerRef, class: 'canvas-wrap' }, [
            h('canvas', { class: 'three-canvas' }),
            h('button', { type: 'button', class: 'hud-btn' }, 'Zoom'),
          ]),
          h('aside', { class: 'chat-sidebar' }, 'Chat'),
        ])
    },
  })

  const wrapper = mount(Harness, { attachTo: document.body })
  const container = wrapper.find('.canvas-wrap').element as HTMLElement
  const canvas = wrapper.find('canvas.three-canvas').element as HTMLCanvasElement
  const hudBtn = wrapper.find('button.hud-btn').element as HTMLButtonElement
  const sidebar = wrapper.find('aside.chat-sidebar').element as HTMLElement

  const rect = {
    x: 0,
    y: 0,
    left: 0,
    top: 0,
    right: 400,
    bottom: 400,
    width: 400,
    height: 400,
    toJSON: () => ({}),
  } as DOMRect
  container.getBoundingClientRect = () => rect

  return { wrapper, container, canvas, hudBtn, sidebar, exposed }
}

describe('useHexRaycaster hover lifecycle', () => {
  it('clears hoveredId when pointer leaves the 3D container into adjacent UI', () => {
    const { wrapper, container, canvas, exposed } = createRaycasterHarness()

    canvas.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 200, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBe('empty:1:0')

    container.dispatchEvent(
      new MouseEvent('pointerleave', { bubbles: false, clientX: 420, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBeNull()

    wrapper.unmount()
  })

  it('clears hoveredId when pointer moves onto child HUD controls or sibling panels', () => {
    const { wrapper, canvas, hudBtn, sidebar, exposed } = createRaycasterHarness()

    canvas.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 200, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBe('empty:1:0')

    // Moving onto an inner HUD button inside containerRef clears hover and ignores click
    hudBtn.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 200, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBeNull()

    hudBtn.dispatchEvent(
      new MouseEvent('click', { bubbles: true, clientX: 200, clientY: 200 }),
    )
    expect(exposed.selectedId.value).toBeNull()

    // Re-hover canvas, then move directly to sibling chat sidebar (even if pointerleave is missed)
    canvas.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 200, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBe('empty:1:0')

    sidebar.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 450, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBeNull()

    wrapper.unmount()
  })

  it('clears hoveredId on out-of-bounds captured drag and window blur', () => {
    const { wrapper, canvas, exposed } = createRaycasterHarness()

    canvas.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 200, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBe('empty:1:0')

    // Captured pointer move outside container bounds (e.g. dragging camera into sidebar)
    canvas.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 460, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBeNull()

    // Re-hover, then window loses focus
    canvas.dispatchEvent(
      new MouseEvent('pointermove', { bubbles: true, clientX: 200, clientY: 200 }),
    )
    expect(exposed.hoveredId.value).toBe('empty:1:0')

    window.dispatchEvent(new Event('blur'))
    expect(exposed.hoveredId.value).toBeNull()

    wrapper.unmount()
  })
})
