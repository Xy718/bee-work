import { describe, expect, it } from 'vitest'
import { computeWorkspaceTopology, hexAxialDistance } from '../topology'

describe('computeWorkspaceTopology', () => {
  it('connects adjacent Ring-1 workers to Blackboard while isolating unbridged Ring-2 workers', () => {
    expect(hexAxialDistance(0, 0, 1, 0)).toBe(1)
    expect(hexAxialDistance(0, 0, 0, 2)).toBe(2)

    const agents = [
      { id: 'a1', slug: 'arch', hex_q: 1, hex_r: 0 },
      { id: 'a2', slug: 'isolated', hex_q: 0, hex_r: 2 },
      { id: 'a3', slug: 'pair-l', hex_q: -3, hex_r: 0 },
      { id: 'a4', slug: 'pair-r', hex_q: -3, hex_r: 1 },
    ]

    const unbridged = computeWorkspaceTopology(agents, [])
    expect([...unbridged.blackboardAgentIds]).toEqual(['a1'])
    expect([...unbridged.isolatedAgentIds]).toEqual(['a2', 'a3', 'a4'])
    expect(unbridged.peerIdsByAgent.a2).toEqual([])
    // Private outer focus pair connects to each other without joining (0, 0) Roundtable
    expect(unbridged.peerIdsByAgent.a3).toEqual(['a4'])

    const bridged = computeWorkspaceTopology(agents, [{ id: 'c1', hex_q: 0, hex_r: 1 }])
    expect([...bridged.blackboardAgentIds]).toEqual(['a1', 'a2'])
    expect(bridged.peerIdsByAgent.a2).toEqual(['a1'])
  })
})
