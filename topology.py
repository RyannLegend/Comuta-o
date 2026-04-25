"""Algoritmos de grafo: caminho mais curto."""
from __future__ import annotations

import heapq
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .engine import Engine


def channel_key(link_id: str, from_id: str) -> str:
    return f"{link_id}|{from_id}"


def shortest_path(engine: "Engine", src_id: str, dst_id: str) -> list[str] | None:
    """Dijkstra com peso = atraso por enlace + processamento dos nós.

    Hosts só podem aparecer como origem ou destino — nunca como nó intermediário.
    """
    nodes = engine.state.nodes
    if src_id not in nodes or dst_id not in nodes:
        return None
    if src_id == dst_id:
        return [src_id]

    dist: dict[str, float] = {nid: float("inf") for nid in nodes}
    prev: dict[str, str | None] = {nid: None for nid in nodes}
    dist[src_id] = 0.0
    heap: list[tuple[float, str]] = [(0.0, src_id)]
    visited: set[str] = set()

    while heap:
        d, u = heapq.heappop(heap)
        if u in visited:
            continue
        visited.add(u)
        if u == dst_id:
            break
        u_node = nodes[u]
        # Hosts só podem ser intermediários se forem origem (já visitamos no início).
        if u_node.kind == "host" and u != src_id:
            continue
        for link in engine.state.links.values():
            if link.a == u:
                v = link.b
            elif link.b == u:
                v = link.a
            else:
                continue
            v_node = nodes.get(v)
            if v_node is None:
                continue
            # Não use host como passo intermediário.
            if v_node.kind == "host" and v != dst_id:
                continue
            base = link.propagation_ms + (
                v_node.processing_ms if v_node.kind == "switch" else 0.0
            )
            nd = d + base
            if nd < dist[v]:
                dist[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))

    if dist.get(dst_id, float("inf")) == float("inf"):
        return None

    path: list[str] = []
    cur: str | None = dst_id
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    path.reverse()
    return path


def find_link_between(engine: "Engine", a: str, b: str):
    for link in engine.state.links.values():
        if (link.a == a and link.b == b) or (link.a == b and link.b == a):
            return link
    return None
