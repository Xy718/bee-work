export interface TopologyAgentNode {
  id: string
  slug: string
  hex_q: number
  hex_r: number
}

export interface TopologyCorridorNode {
  id: string
  hex_q: number
  hex_r: number
}

export interface ComputedWorkspaceTopology {
  blackboardAgentIds: Set<string>
  isolatedAgentIds: Set<string>
  peerIdsByAgent: Record<string, string[]>
  edges: Array<{ from: [number, number]; to: [number, number] }>
}

const HEX_DIRS: ReadonlyArray<readonly [number, number]> = [
  [1, 0],
  [1, -1],
  [0, -1],
  [-1, 0],
  [-1, 1],
  [0, 1],
]

export function hexAxialDistance(aq: number, ar: number, bq: number, br: number): number {
  const dq = aq - bq
  const dr = ar - br
  return (Math.abs(dq) + Math.abs(dq + dr) + Math.abs(dr)) / 2
}

function keyOf(q: number, r: number): string {
  return `${q}:${r}`
}

function parseKey(key: string): [number, number] {
  const [qs, rs] = key.split(':')
  return [Number(qs), Number(rs)]
}

/**
 * 计算工作区真实物理六边形连通域：
 * - 距离 = 1 的紧邻已占用节点（中央黑板 (0,0)、工蜂工位、显式过道）自动连通；
 * - 隔开空位（距离 >= 2）的节点严格断开，必须铺设显式过道才可连通。
 */
export function computeWorkspaceTopology(
  agents: ReadonlyArray<TopologyAgentNode>,
  corridors: ReadonlyArray<TopologyCorridorNode> = [],
): ComputedWorkspaceTopology {
  const occupied = new Set<string>(['0:0'])
  for (const c of corridors) {
    occupied.add(keyOf(c.hex_q, c.hex_r))
  }
  for (const a of agents) {
    occupied.add(keyOf(a.hex_q, a.hex_r))
  }

  const adj = new Map<string, string[]>()
  const edgeSeen = new Set<string>()
  const edges: Array<{ from: [number, number]; to: [number, number] }> = []

  for (const uKey of occupied) {
    const [q, r] = parseKey(uKey)
    const neighbors: string[] = []
    for (const [dq, dr] of HEX_DIRS) {
      const vKey = keyOf(q + dq, r + dr)
      if (!occupied.has(vKey)) continue
      neighbors.push(vKey)
      const pairSig = uKey < vKey ? `${uKey}<->${vKey}` : `${vKey}<->${uKey}`
      if (!edgeSeen.has(pairSig)) {
        edgeSeen.add(pairSig)
        edges.push({ from: [q, r], to: [q + dq, r + dr] })
      }
    }
    adj.set(uKey, neighbors)
  }

  function bfsComponent(startKey: string): Set<string> {
    const visited = new Set<string>()
    if (!occupied.has(startKey)) return visited
    visited.add(startKey)
    const queue: string[] = [startKey]
    while (queue.length > 0) {
      const cur = queue.shift()!
      for (const nxt of adj.get(cur) || []) {
        if (!visited.has(nxt)) {
          visited.add(nxt)
          queue.push(nxt)
        }
      }
    }
    return visited
  }

  const blackboardComp = bfsComponent('0:0')
  const blackboardAgentIds = new Set<string>()
  const isolatedAgentIds = new Set<string>()
  const peerIdsByAgent: Record<string, string[]> = {}

  for (const a of agents) {
    const aKey = keyOf(a.hex_q, a.hex_r)
    if (blackboardComp.has(aKey)) {
      blackboardAgentIds.add(a.id)
    } else {
      isolatedAgentIds.add(a.id)
    }
    const comp = blackboardComp.has(aKey) ? blackboardComp : bfsComponent(aKey)
    peerIdsByAgent[a.id] = agents
      .filter((other) => other.id !== a.id && comp.has(keyOf(other.hex_q, other.hex_r)))
      .map((other) => other.id)
  }

  return {
    blackboardAgentIds,
    isolatedAgentIds,
    peerIdsByAgent,
    edges,
  }
}
