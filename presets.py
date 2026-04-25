"""Topologias prontas para testar rapidamente."""
from __future__ import annotations

from .engine import Engine


def apply_preset(engine: Engine, name: str) -> None:
    engine.clear_all()
    if name == "linear":
        _linear(engine)
    elif name == "star":
        _star(engine)
    elif name == "mesh":
        _mesh(engine)
    elif name == "tree":
        _tree(engine)


def _linear(engine: Engine) -> None:
    h1 = engine.add_node("host", 80, 300, label="H1")
    s1 = engine.add_node("switch", 250, 300, tier=1, label="S1")
    s2 = engine.add_node("switch", 450, 300, tier=2, label="S2")
    s3 = engine.add_node("switch", 650, 300, tier=1, label="S3")
    h2 = engine.add_node("host", 820, 300, label="H2")
    for a, b in [(h1, s1), (s1, s2), (s2, s3), (s3, h2)]:
        engine.add_link(a.id, b.id, bandwidth_bps=1_000_000, propagation_ms=5)


def _star(engine: Engine) -> None:
    hub = engine.add_node("switch", 450, 300, tier=3, label="HUB")
    for i, (x, y) in enumerate(
        [(150, 120), (750, 120), (150, 480), (750, 480), (450, 60), (450, 540)]
    ):
        h = engine.add_node("host", x, y, label=f"H{i+1}")
        engine.add_link(h.id, hub.id, bandwidth_bps=2_000_000, propagation_ms=4)


def _mesh(engine: Engine) -> None:
    grid: dict[tuple[int, int], str] = {}
    for r in range(2):
        for c in range(4):
            x = 150 + c * 200
            y = 180 + r * 220
            sw = engine.add_node("switch", x, y, tier=2, label=f"S{r}{c}")
            grid[(r, c)] = sw.id
    # links horizontal/vertical
    for r in range(2):
        for c in range(4):
            if c < 3:
                engine.add_link(grid[(r, c)], grid[(r, c + 1)], bandwidth_bps=2_000_000)
            if r < 1:
                engine.add_link(grid[(r, c)], grid[(r + 1, c)], bandwidth_bps=2_000_000)
    # hosts nas pontas
    h1 = engine.add_node("host", 60, 180, label="H1")
    h2 = engine.add_node("host", 940, 180, label="H2")
    h3 = engine.add_node("host", 60, 400, label="H3")
    h4 = engine.add_node("host", 940, 400, label="H4")
    engine.add_link(h1.id, grid[(0, 0)])
    engine.add_link(h2.id, grid[(0, 3)])
    engine.add_link(h3.id, grid[(1, 0)])
    engine.add_link(h4.id, grid[(1, 3)])


def _tree(engine: Engine) -> None:
    core = engine.add_node("switch", 450, 80, tier=3, label="CORE")
    a1 = engine.add_node("switch", 250, 220, tier=2, label="A1")
    a2 = engine.add_node("switch", 650, 220, tier=2, label="A2")
    engine.add_link(core.id, a1.id, bandwidth_bps=10_000_000, propagation_ms=2)
    engine.add_link(core.id, a2.id, bandwidth_bps=10_000_000, propagation_ms=2)
    edges = []
    for i, x in enumerate([120, 380]):
        sw = engine.add_node("switch", x, 360, tier=1, label=f"E{i+1}")
        engine.add_link(a1.id, sw.id, bandwidth_bps=4_000_000)
        edges.append(sw)
    for i, x in enumerate([520, 780]):
        sw = engine.add_node("switch", x, 360, tier=1, label=f"E{i+3}")
        engine.add_link(a2.id, sw.id, bandwidth_bps=4_000_000)
        edges.append(sw)
    # 2 hosts por edge
    host_count = 1
    for ix, sw in enumerate(edges):
        for j, dx in enumerate([-60, 60]):
            h = engine.add_node(
                "host", sw.x + dx, sw.y + 130, label=f"H{host_count}"
            )
            host_count += 1
            engine.add_link(h.id, sw.id, bandwidth_bps=1_000_000)
