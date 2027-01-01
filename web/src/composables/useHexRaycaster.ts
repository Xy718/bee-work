import { ref, shallowRef, triggerRef, onMounted, onUnmounted, type Ref } from 'vue'
import * as THREE from 'three'

const DRAG_THRESHOLD = 5

export function useHexRaycaster(
  scene: THREE.Scene,
  camera: THREE.PerspectiveCamera,
  containerRef: Ref<HTMLElement | null>,
  options?: {
    meshFilter?: (obj: THREE.Object3D) => boolean
    preferClosestHit?: boolean
    directMatchOnly?: boolean
  },
) {
  const raycaster = new THREE.Raycaster()
  raycaster.params.Line.threshold = 0.05
  const pointer = new THREE.Vector2()
  const hoveredId = ref<string | null>(null)
  const selectedId = shallowRef<string | null>(null)
  const dblclickId = shallowRef<string | null>(null)

  let downX = 0
  let downY = 0
  let isPointerDown = false
  let isDragging = false

  function clearHover() {
    if (hoveredId.value !== null) {
      hoveredId.value = null
    }
  }

  function isOwnedCanvasTarget(target: EventTarget | null, el: HTMLElement): boolean {
    return (
      target instanceof Element &&
      target.tagName.toUpperCase() === 'CANVAS' &&
      el.contains(target)
    )
  }

  function isInsideRect(e: MouseEvent, rect: DOMRect): boolean {
    return (
      rect.width > 0 &&
      rect.height > 0 &&
      e.clientX >= rect.left &&
      e.clientX <= rect.right &&
      e.clientY >= rect.top &&
      e.clientY <= rect.bottom
    )
  }

  function getHexId(obj: THREE.Object3D): string | null {
    let current: THREE.Object3D | null = obj
    while (current) {
      if (current.userData?.hexId) return current.userData.hexId as string
      current = current.parent
    }
    return null
  }

  function isPickableMesh(obj: THREE.Object3D): boolean {
    if (!(obj as THREE.Mesh).isMesh) return false
    // Exclude troika-three-text glyph meshes from hijacking floor clicks
    if ('isTroikaText' in obj || typeof (obj as { sync?: unknown }).sync === 'function') {
      return false
    }
    return true
  }

  function cast(e: MouseEvent): THREE.Intersection[] {
    const el = containerRef.value
    if (!el) return []
    const rect = el.getBoundingClientRect()
    if (!isInsideRect(e, rect)) return []
    pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1
    pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1
    raycaster.setFromCamera(pointer, camera)

    const rawHits = raycaster.intersectObjects(scene.children, true).filter((hit) => isPickableMesh(hit.object))
    if (!options?.meshFilter) return rawHits
    const filterFn = options.meshFilter
    if (options.directMatchOnly) {
      return rawHits.filter((hit) => filterFn(hit.object))
    }
    return rawHits.filter((hit) => {
      let cur: THREE.Object3D | null = hit.object
      while (cur) {
        if (filterFn(cur)) return true
        cur = cur.parent
      }
      return false
    })
  }

  const _proj = new THREE.Vector3()

  /**
   * When a ray hits multiple hex meshes (overlap zone due to cylinder side
   * faces at oblique camera angles), pick the hex whose ground-plane center
   * projects closest to the cursor in screen space (NDC).
   */
  function pickBestHexId(hits: THREE.Intersection[]): string | null {
    if (hits.length === 0) return null

    if (options?.preferClosestHit) {
      for (const hit of hits) {
        const hexId = getHexId(hit.object)
        if (hexId) return hexId
      }
      return null
    }

    const seen = new Set<string>()
    const candidates: { hexId: string; sx: number; sy: number }[] = []

    for (const hit of hits) {
      let obj: THREE.Object3D | null = hit.object
      while (obj && !obj.userData?.hexId) obj = obj.parent
      if (!obj) continue
      const hexId = obj.userData.hexId as string
      if (seen.has(hexId)) continue
      seen.add(hexId)

      obj.getWorldPosition(_proj)
      _proj.project(camera)
      candidates.push({ hexId, sx: _proj.x, sy: _proj.y })
    }

    if (candidates.length <= 1) return candidates[0]?.hexId ?? null

    let bestId: string | null = null
    let bestDist = Infinity
    for (const c of candidates) {
      const dx = c.sx - pointer.x
      const dy = c.sy - pointer.y
      const dist = dx * dx + dy * dy
      if (dist < bestDist) {
        bestDist = dist
        bestId = c.hexId
      }
    }
    return bestId
  }

  function onPointerMove(e: MouseEvent) {
    const el = containerRef.value
    if (!el || !isOwnedCanvasTarget(e.target, el)) {
      clearHover()
      return
    }
    if (isPointerDown) {
      if (e.buttons === 0) {
        isPointerDown = false
        isDragging = false
      } else {
        const dx = e.clientX - downX
        const dy = e.clientY - downY
        if (isDragging || dx * dx + dy * dy > DRAG_THRESHOLD * DRAG_THRESHOLD) {
          isDragging = true
          clearHover()
          return
        }
      }
    }
    const hits = cast(e)
    hoveredId.value = pickBestHexId(hits)
  }

  function onPointerDown(e: MouseEvent) {
    const el = containerRef.value
    if (!el || !isOwnedCanvasTarget(e.target, el)) return
    downX = e.clientX
    downY = e.clientY
    isPointerDown = true
    isDragging = false
  }

  function onPointerUp(e: MouseEvent) {
    const wasDragging = isDragging
    isPointerDown = false
    isDragging = false
    const el = containerRef.value
    if (!el) {
      clearHover()
      return
    }
    if (!isInsideRect(e, el.getBoundingClientRect())) {
      clearHover()
      return
    }
    if (wasDragging) {
      const topEl =
        typeof document !== 'undefined' && typeof document.elementFromPoint === 'function'
          ? document.elementFromPoint(e.clientX, e.clientY)
          : null
      if (topEl && isOwnedCanvasTarget(topEl, el)) {
        hoveredId.value = pickBestHexId(cast(e))
      } else {
        clearHover()
      }
    }
  }

  function onWindowPointerMove(e: PointerEvent) {
    if (hoveredId.value === null) return
    const el = containerRef.value
    if (!el || !isOwnedCanvasTarget(e.target, el) || !isInsideRect(e, el.getBoundingClientRect())) {
      clearHover()
    }
  }

  function onVisibilityChange() {
    if (typeof document !== 'undefined' && document.hidden) {
      isPointerDown = false
      isDragging = false
      clearHover()
    }
  }

  function onWindowBlur() {
    isPointerDown = false
    isDragging = false
    clearHover()
  }

  function onClick(e: MouseEvent) {
    const el = containerRef.value
    if (!el || !isOwnedCanvasTarget(e.target, el)) return
    const dx = e.clientX - downX
    const dy = e.clientY - downY
    if (dx * dx + dy * dy > DRAG_THRESHOLD * DRAG_THRESHOLD) return

    const hits = cast(e)
    const id = pickBestHexId(hits)
    if (id) {
      selectedId.value = id
      triggerRef(selectedId)
    }
  }

  function onDblClick(e: MouseEvent) {
    const el = containerRef.value
    if (!el || !isOwnedCanvasTarget(e.target, el)) return
    const hits = cast(e)
    const id = pickBestHexId(hits)
    if (id) {
      dblclickId.value = id
      triggerRef(dblclickId)
    }
  }

  onMounted(() => {
    const el = containerRef.value
    if (!el) return
    el.addEventListener('pointermove', onPointerMove)
    el.addEventListener('pointerdown', onPointerDown)
    el.addEventListener('pointerup', onPointerUp)
    el.addEventListener('pointerleave', clearHover)
    el.addEventListener('mouseleave', clearHover)
    el.addEventListener('pointercancel', onWindowBlur)
    el.addEventListener('lostpointercapture', onPointerUp)
    el.addEventListener('click', onClick)
    el.addEventListener('dblclick', onDblClick)
    window.addEventListener('pointermove', onWindowPointerMove, { capture: true, passive: true })
    window.addEventListener('blur', onWindowBlur)
    document.addEventListener('visibilitychange', onVisibilityChange)
  })

  onUnmounted(() => {
    const el = containerRef.value
    if (el) {
      el.removeEventListener('pointermove', onPointerMove)
      el.removeEventListener('pointerdown', onPointerDown)
      el.removeEventListener('pointerup', onPointerUp)
      el.removeEventListener('pointerleave', clearHover)
      el.removeEventListener('mouseleave', clearHover)
      el.removeEventListener('pointercancel', onWindowBlur)
      el.removeEventListener('lostpointercapture', onPointerUp)
      el.removeEventListener('click', onClick)
      el.removeEventListener('dblclick', onDblClick)
    }
    window.removeEventListener('pointermove', onWindowPointerMove, { capture: true })
    window.removeEventListener('blur', onWindowBlur)
    document.removeEventListener('visibilitychange', onVisibilityChange)
  })

  return { hoveredId, selectedId, dblclickId }
}
