from __future__ import annotations

from collections import deque
from typing import Any

from app.models.agent import AgentProfile

HEX_DIRECTIONS: tuple[tuple[int, int], ...] = (
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, 0),
    (-1, 1),
    (0, 1),
)

Coord = tuple[int, int]


def hex_distance(aq: int, ar: int, bq: int, br: int) -> int:
    dq = aq - bq
    dr = ar - br
    return (abs(dq) + abs(dq + dr) + abs(dr)) // 2


class WorkspaceTopology:
    """六边形工作区真实物理连通图：仅相邻已占用节点（黑板、驻扎工蜂、显式过道）形成连通边。"""

    def __init__(
        self,
        agents: list[AgentProfile],
        corridors: list[dict[str, Any]] | None = None,
    ) -> None:
        self._agents = list(agents)
        self._agent_by_id: dict[str, AgentProfile] = {a.id: a for a in self._agents}
        self._corridors = [c for c in (corridors or []) if isinstance(c, dict)]

        self._occupied: set[Coord] = {(0, 0)}
        for c in self._corridors:
            self._occupied.add((int(c.get("hex_q", 0)), int(c.get("hex_r", 0))))
        for a in self._agents:
            self._occupied.add((int(a.hex_q or 0), int(a.hex_r or 0)))

        self._adj: dict[Coord, list[Coord]] = {coord: [] for coord in self._occupied}
        for q, r in sorted(self._occupied):
            for dq, dr in HEX_DIRECTIONS:
                nb = (q + dq, r + dr)
                if nb in self._occupied:
                    self._adj[(q, r)].append(nb)

        self._blackboard_component: set[Coord] = set(self._bfs_distances((0, 0)).keys())

    @property
    def occupied_coords(self) -> set[Coord]:
        return set(self._occupied)

    def _bfs_distances(self, start: Coord) -> dict[Coord, int]:
        if start not in self._occupied:
            return {}
        dist: dict[Coord, int] = {start: 0}
        q: deque[Coord] = deque([start])
        while q:
            cur = q.popleft()
            d = dist[cur]
            for nb in self._adj.get(cur, ()):
                if nb not in dist:
                    dist[nb] = d + 1
                    q.append(nb)
        return dist

    def shortest_path_coords(self, start: Coord, goal: Coord) -> list[list[int]]:
        if start == goal:
            return [[start[0], start[1]]]
        if start not in self._occupied or goal not in self._occupied:
            return [[start[0], start[1]], [goal[0], goal[1]]]

        prev: dict[Coord, Coord | None] = {start: None}
        q: deque[Coord] = deque([start])
        while q:
            cur = q.popleft()
            if cur == goal:
                break
            for nb in self._adj.get(cur, ()):
                if nb not in prev:
                    prev[nb] = cur
                    q.append(nb)

        if goal not in prev:
            return [[start[0], start[1]], [goal[0], goal[1]]]

        path: list[list[int]] = []
        node: Coord | None = goal
        while node is not None:
            path.append([node[0], node[1]])
            node = prev[node]
        path.reverse()
        return path

    def is_connected_to_blackboard(self, agent_id: str) -> bool:
        agent = self._agent_by_id.get(agent_id)
        if not agent:
            return False
        coord = (int(agent.hex_q or 0), int(agent.hex_r or 0))
        return coord in self._blackboard_component

    def blackboard_agent_ids(self) -> list[str]:
        return [a.id for a in self._agents if self.is_connected_to_blackboard(a.id)]

    def isolated_agent_ids(self) -> list[str]:
        return [a.id for a in self._agents if not self.is_connected_to_blackboard(a.id)]

    def reachable_peers_for(self, agent_id: str) -> list[dict[str, Any]]:
        caller = self._agent_by_id.get(agent_id)
        if not caller:
            return []
        start = (int(caller.hex_q or 0), int(caller.hex_r or 0))
        dists = self._bfs_distances(start)
        peers: list[dict[str, Any]] = []
        for other in self._agents:
            if other.id == caller.id:
                continue
            target = (int(other.hex_q or 0), int(other.hex_r or 0))
            if target not in dists:
                continue
            peers.append(
                {
                    "id": other.id,
                    "slug": other.slug,
                    "display_name": other.display_name,
                    "role_title": other.role_title,
                    "provider_id": other.provider_id,
                    "working_dir": other.working_dir,
                    "hex_q": int(other.hex_q or 0),
                    "hex_r": int(other.hex_r or 0),
                    "hop_distance": dists[target],
                    "connected_to_blackboard": target in self._blackboard_component,
                    "path": self.shortest_path_coords(start, target),
                }
            )
        peers.sort(key=lambda item: (int(item["hop_distance"]), str(item["slug"])))
        return peers

    def edges(self) -> list[dict[str, list[int]]]:
        seen: set[tuple[Coord, Coord]] = set()
        out: list[dict[str, list[int]]] = []
        for u in sorted(self._occupied):
            for v in self._adj.get(u, ()):
                pair = (u, v) if u <= v else (v, u)
                if pair in seen:
                    continue
                seen.add(pair)
                out.append({"from": [pair[0][0], pair[0][1]], "to": [pair[1][0], pair[1][1]]})
        return out

    def to_dict(self) -> dict[str, Any]:
        reachability: dict[str, dict[str, Any]] = {}
        for a in self._agents:
            peers = self.reachable_peers_for(a.id)
            reachability[a.id] = {
                "connected_to_blackboard": self.is_connected_to_blackboard(a.id),
                "reachable_peer_ids": [p["id"] for p in peers],
                "reachable_peer_slugs": [p["slug"] for p in peers],
            }
        return {
            "blackboard_agent_ids": self.blackboard_agent_ids(),
            "isolated_agent_ids": self.isolated_agent_ids(),
            "agent_reachability": reachability,
            "edges": self.edges(),
        }


def build_workspace_topology(
    agents: list[AgentProfile],
    corridors: list[dict[str, Any]] | None = None,
) -> WorkspaceTopology:
    return WorkspaceTopology(agents=agents, corridors=corridors)


def resolve_roundtable_order(
    layout_config: dict[str, Any] | None,
    agents: list[AgentProfile],
) -> list[str]:
    """解析群聊圆桌应答顺位：保留已配置顺位，未配置或新加入的工蜂严格按创建时间追加在队尾。"""
    if not agents:
        return []
    cfg = layout_config if isinstance(layout_config, dict) else {}
    raw_saved = cfg.get("roundtable_order")
    has_saved = isinstance(raw_saved, list) and len(raw_saved) > 0

    valid_ids = {a.id for a in agents}
    ordered: list[str] = []
    seen: set[str] = set()
    if has_saved:
        for item in raw_saved:
            aid = str(item or "").strip()
            if aid in valid_ids and aid not in seen:
                seen.add(aid)
                ordered.append(aid)

    remaining = [a for a in agents if a.id not in seen]
    if has_saved:
        # 已有顺位配置时，所有新加入工蜂严格按创建时间排在最后
        remaining.sort(key=lambda a: (a.created_at.timestamp() if a.created_at else 0.0, a.id))
    else:
        # 历史未初始化过顺位的房间：同批次模板工蜂优先把统筹放首位，后续按创建时间排在后面
        remaining.sort(
            key=lambda a: (
                0 if a.is_coordinator else 1,
                a.created_at.timestamp() if a.created_at else 0.0,
                a.id,
            )
        )

    ordered.extend(a.id for a in remaining)
    return ordered


def order_agents_by_roundtable(
    layout_config: dict[str, Any] | None,
    agents: list[AgentProfile],
) -> list[AgentProfile]:
    """按群聊圆桌应答顺位返回排序后的工蜂列表。"""
    order_ids = resolve_roundtable_order(layout_config, agents)
    rank = {aid: idx for idx, aid in enumerate(order_ids)}
    return sorted(agents, key=lambda a: rank.get(a.id, len(order_ids)))
