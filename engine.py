"""Motor de simulação discreta orientada a eventos.

Modelo:
- Cada enlace tem dois canais (um por direção). Cada canal tem fila FIFO ou por prioridade,
  pacote em transmissão e reservas de banda para circuitos.
- Eventos discretos: TX_START, TX_END (transmissão termina), PROP_END (propagação termina).
- Comutação por pacotes: cada pacote disputa a banda livre dos canais.
- Comutação por circuito: SETUP -> ACK -> reservas -> dados -> TEARDOWN -> libera reservas.
"""
from __future__ import annotations

import heapq
import itertools
import random
from dataclasses import dataclass, field
from typing import Callable, Optional

from .topology import channel_key, find_link_between, shortest_path

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class SimNode:
    id: str
    kind: str  # 'host' | 'switch'
    label: str
    x: float
    y: float
    tier: int = 1  # 1, 2, 3 para switches
    buffer_bits: int = 64_000
    processing_ms: float = 1.0
    discipline: str = "FIFO"  # 'FIFO' | 'PRIORITY'


@dataclass
class SimLink:
    id: str
    a: str
    b: str
    bandwidth_bps: int = 1_000_000  # 1 Mbps
    propagation_ms: float = 5.0


@dataclass
class Reservation:
    circuit_id: str
    bandwidth_bps: int


@dataclass
class LinkChannel:
    """Uma direção de um enlace (from_id -> to_id)."""

    link_id: str
    from_id: str
    to_id: str
    queue: list = field(default_factory=list)
    queued_bits: int = 0
    transmitting: Optional["Packet"] = None
    transmit_start: float = 0.0
    transmit_end: float = 0.0
    reservations: list[Reservation] = field(default_factory=list)


@dataclass
class Packet:
    id: str
    flow_id: str
    kind: str  # 'data' | 'circuit_setup' | 'circuit_teardown'
    size_bits: int
    color: str
    priority: int
    src_id: str
    dst_id: str
    born_at: float
    seq: int
    path: list[str]
    on_arrive: Optional[Callable[[], None]] = None
    prop_start: float = 0.0
    prop_end: float = 0.0
    prop_from_id: Optional[str] = None
    prop_to_id: Optional[str] = None


@dataclass
class Flow:
    id: str
    mode: str  # 'packet' | 'circuit'
    src_id: str
    dst_id: str
    color: str
    born_at: float
    total_bits: int
    packet_size_bits: int
    header_bits: int
    priority: int
    packets_sent: int = 0
    packets_delivered: int = 0
    packets_dropped: int = 0
    bits_delivered: int = 0
    completed: bool = False
    circuit_id: Optional[str] = None
    circuit_state: Optional[str] = None  # 'setup' | 'active' | 'teardown' | 'done'
    circuit_bandwidth_bps: int = 0


@dataclass
class Stats:
    packets_sent: int = 0
    packets_delivered: int = 0
    packets_dropped: int = 0
    bits_delivered: int = 0
    total_latency_ms: float = 0.0
    flows_active: int = 0
    flows_completed: int = 0


@dataclass
class EventLogEntry:
    time: float
    kind: str  # 'tx_start', 'tx_end', 'prop_end', 'node_arrive', 'drop', 'deliver', ...
    message: str


@dataclass
class NetworkState:
    time: float = 0.0
    nodes: dict[str, SimNode] = field(default_factory=dict)
    links: dict[str, SimLink] = field(default_factory=dict)
    channels: dict[str, LinkChannel] = field(default_factory=dict)
    flows: dict[str, Flow] = field(default_factory=dict)
    packets: dict[str, Packet] = field(default_factory=dict)
    events: list[EventLogEntry] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

PALETTE = [
    "#0ea5e9",
    "#a855f7",
    "#f97316",
    "#22c55e",
    "#ef4444",
    "#eab308",
    "#06b6d4",
    "#ec4899",
    "#14b8a6",
    "#f59e0b",
]


class Engine:
    MAX_EVENTS = 500

    def __init__(self) -> None:
        self.state = NetworkState()
        self._heap: list[tuple[float, int, Callable[[], None]]] = []
        self._seq = itertools.count()
        self._uid = itertools.count(1)
        self._color_idx = 0
        self._listeners: list[Callable[[], None]] = []

    # -------------------- listeners --------------------
    def subscribe(self, fn: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(fn)

        def unsub() -> None:
            try:
                self._listeners.remove(fn)
            except ValueError:
                pass

        return unsub

    def _notify(self) -> None:
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:
                pass

    # -------------------- ids --------------------
    def _next_id(self, prefix: str) -> str:
        return f"{prefix}{next(self._uid)}"

    def _next_color(self) -> str:
        c = PALETTE[self._color_idx % len(PALETTE)]
        self._color_idx += 1
        return c

    # -------------------- event scheduling --------------------
    def _schedule(self, delay_ms: float, callback: Callable[[], None]) -> None:
        when = self.state.time + max(0.0, delay_ms)
        heapq.heappush(self._heap, (when, next(self._seq), callback))

    def advance(self, dt_ms: float) -> None:
        target = self.state.time + max(0.0, dt_ms)
        while self._heap and self._heap[0][0] <= target:
            when, _seq, cb = heapq.heappop(self._heap)
            self.state.time = when
            try:
                cb()
            except Exception as e:
                self._log_event("error", f"Erro no evento: {e}")
        self.state.time = target
        self._notify()

    def step_one(self) -> None:
        if not self._heap:
            return
        when, _seq, cb = heapq.heappop(self._heap)
        self.state.time = when
        try:
            cb()
        except Exception as e:
            self._log_event("error", f"Erro no evento: {e}")
        self._notify()

    def reset_clock(self) -> None:
        self.state.time = 0.0
        self.state.events.clear()
        self.state.stats = Stats()
        self._notify()

    def clear_all(self) -> None:
        self.state = NetworkState()
        self._heap.clear()
        self._notify()

    # -------------------- log --------------------
    def _log_event(self, kind: str, message: str) -> None:
        self.state.events.append(
            EventLogEntry(time=self.state.time, kind=kind, message=message)
        )
        if len(self.state.events) > self.MAX_EVENTS:
            del self.state.events[: len(self.state.events) - self.MAX_EVENTS]

    # -------------------- topology mutations --------------------
    def add_node(
        self,
        kind: str,
        x: float,
        y: float,
        *,
        tier: int = 1,
        label: str | None = None,
        processing_ms: float | None = None,
        buffer_bits: int | None = None,
    ) -> SimNode:
        node_id = self._next_id("h" if kind == "host" else "s")
        if label is None:
            label = ("H" if kind == "host" else "S") + str(
                sum(1 for n in self.state.nodes.values() if n.kind == kind) + 1
            )
        defaults = {
            1: dict(processing_ms=1.0, buffer_bits=64_000),
            2: dict(processing_ms=0.5, buffer_bits=256_000),
            3: dict(processing_ms=0.2, buffer_bits=1_000_000),
        }
        d = defaults.get(tier, defaults[1])
        node = SimNode(
            id=node_id,
            kind=kind,
            label=label,
            x=x,
            y=y,
            tier=tier,
            processing_ms=processing_ms if processing_ms is not None else d["processing_ms"],
            buffer_bits=buffer_bits if buffer_bits is not None else d["buffer_bits"],
        )
        self.state.nodes[node_id] = node
        self._notify()
        return node

    def update_node(self, node_id: str, **kwargs) -> None:
        n = self.state.nodes.get(node_id)
        if not n:
            return
        for k, v in kwargs.items():
            if hasattr(n, k):
                setattr(n, k, v)
        self._notify()

    def move_node(self, node_id: str, x: float, y: float) -> None:
        n = self.state.nodes.get(node_id)
        if not n:
            return
        n.x = x
        n.y = y
        self._notify()

    def remove_node(self, node_id: str) -> None:
        if node_id not in self.state.nodes:
            return
        for lid in [l.id for l in self.state.links.values() if l.a == node_id or l.b == node_id]:
            self.remove_link(lid)
        del self.state.nodes[node_id]
        self._notify()

    def add_link(
        self,
        a: str,
        b: str,
        *,
        bandwidth_bps: int = 1_000_000,
        propagation_ms: float = 5.0,
    ) -> SimLink | None:
        if a == b or a not in self.state.nodes or b not in self.state.nodes:
            return None
        # já existe?
        for link in self.state.links.values():
            if (link.a == a and link.b == b) or (link.a == b and link.b == a):
                return link
        link_id = self._next_id("l")
        link = SimLink(
            id=link_id, a=a, b=b, bandwidth_bps=bandwidth_bps, propagation_ms=propagation_ms
        )
        self.state.links[link_id] = link
        self.state.channels[channel_key(link_id, a)] = LinkChannel(
            link_id=link_id, from_id=a, to_id=b
        )
        self.state.channels[channel_key(link_id, b)] = LinkChannel(
            link_id=link_id, from_id=b, to_id=a
        )
        self._notify()
        return link

    def update_link(self, link_id: str, **kwargs) -> None:
        link = self.state.links.get(link_id)
        if not link:
            return
        for k, v in kwargs.items():
            if hasattr(link, k):
                setattr(link, k, v)
        self._notify()

    def remove_link(self, link_id: str) -> None:
        if link_id not in self.state.links:
            return
        link = self.state.links[link_id]
        # remova canais e pacotes em flight
        for from_id in (link.a, link.b):
            ch = self.state.channels.pop(channel_key(link_id, from_id), None)
            if ch:
                if ch.transmitting:
                    self.state.packets.pop(ch.transmitting.id, None)
                for p in ch.queue:
                    self.state.packets.pop(p.id, None)
        del self.state.links[link_id]
        self._notify()

    # -------------------- flow injection --------------------
    def inject_flow(
        self,
        *,
        src_id: str,
        dst_id: str,
        total_bits: int,
        packet_size_bits: int,
        header_bits: int,
        priority: int,
        mode: str,
        circuit_bandwidth_bps: int = 0,
        setup_ms: float = 20.0,
        teardown_ms: float = 10.0,
    ) -> dict:
        if src_id == dst_id:
            return {"error": "Origem e destino são iguais."}
        src = self.state.nodes.get(src_id)
        dst = self.state.nodes.get(dst_id)
        if not src or not dst:
            return {"error": "Origem ou destino inválidos."}
        if src.kind != "host" or dst.kind != "host":
            return {"error": "Apenas hosts podem ser origem/destino."}
        path = shortest_path(self, src_id, dst_id)
        if not path or len(path) < 2:
            return {"error": "Sem caminho entre os hosts (verifique enlaces)."}

        flow_id = self._next_id("f")
        color = self._next_color()
        flow = Flow(
            id=flow_id,
            mode=mode,
            src_id=src_id,
            dst_id=dst_id,
            color=color,
            born_at=self.state.time,
            total_bits=total_bits,
            packet_size_bits=packet_size_bits,
            header_bits=header_bits,
            priority=priority,
        )
        self.state.flows[flow_id] = flow
        self.state.stats.flows_active += 1

        if mode == "packet":
            self._start_packet_flow(flow, path)
        else:
            flow.circuit_id = self._next_id("c")
            flow.circuit_state = "setup"
            flow.circuit_bandwidth_bps = circuit_bandwidth_bps
            self._start_circuit_flow(
                flow, path, setup_ms=setup_ms, teardown_ms=teardown_ms
            )
        self._log_event(
            "flow_new",
            f"Fluxo {flow_id} ({mode}) {src.label}→{dst.label}, caminho {len(path)-1} enlaces",
        )
        self._notify()
        return {"flow_id": flow_id, "path": path}

    # -------------------- packet-mode --------------------
    def _start_packet_flow(self, flow: Flow, path: list[str]) -> None:
        n_packets = max(1, -(-flow.total_bits // flow.packet_size_bits))  # ceil
        for i in range(n_packets):
            payload = min(flow.packet_size_bits, flow.total_bits - i * flow.packet_size_bits)
            pkt = Packet(
                id=self._next_id("p"),
                flow_id=flow.id,
                kind="data",
                size_bits=payload + flow.header_bits,
                color=flow.color,
                priority=flow.priority,
                src_id=flow.src_id,
                dst_id=flow.dst_id,
                born_at=self.state.time,
                seq=i,
                path=path,
            )
            # Schedule a small spread between packets so they enter the network sequentially
            self._schedule(0.001 * i, lambda p=pkt: self._launch_packet(p))
        flow.packets_sent = n_packets
        self.state.stats.packets_sent += n_packets

    def _launch_packet(self, pkt: Packet) -> None:
        self.state.packets[pkt.id] = pkt
        self._process_node_for_packet(pkt, hop_index=0)

    # -------------------- circuit-mode --------------------
    def _start_circuit_flow(
        self,
        flow: Flow,
        path: list[str],
        *,
        setup_ms: float,
        teardown_ms: float,
    ) -> None:
        # 1) Pacote de SETUP forward
        setup_pkt = self._make_control_packet(flow, path, "circuit_setup")
        self.state.packets[setup_pkt.id] = setup_pkt

        def on_setup_arrive() -> None:
            # 2) ACK volta pelo caminho reverso
            ack_path = list(reversed(path))
            ack_pkt = self._make_control_packet(flow, ack_path, "circuit_setup")
            self.state.packets[ack_pkt.id] = ack_pkt

            def on_ack_arrive() -> None:
                # 3) Reserva banda nos canais (sentido src->dst)
                channels = self._channels_along(path)
                for ch in channels:
                    ch.reservations.append(
                        Reservation(circuit_id=flow.circuit_id, bandwidth_bps=flow.circuit_bandwidth_bps)
                    )
                flow.circuit_state = "active"
                self._log_event(
                    "circuit_setup_done",
                    f"Circuito {flow.circuit_id} estabelecido, {flow.circuit_bandwidth_bps/1000:.0f} kbps reservados",
                )
                # 4) começa a enviar dados (modo pacote, mas usando a reserva)
                self._start_packet_flow(flow, path)
                # 5) agenda TEARDOWN após a duração estimada
                tx_time_ms = (flow.total_bits / max(1, flow.circuit_bandwidth_bps)) * 1000.0
                self._schedule(tx_time_ms + 5.0, lambda: self._start_teardown(flow, path, teardown_ms))

            ack_pkt.on_arrive = on_ack_arrive
            self._process_node_for_packet(ack_pkt, hop_index=0)

        setup_pkt.on_arrive = on_setup_arrive
        self._process_node_for_packet(setup_pkt, hop_index=0)

    def _start_teardown(self, flow: Flow, path: list[str], teardown_ms: float) -> None:
        flow.circuit_state = "teardown"
        tear_pkt = self._make_control_packet(flow, path, "circuit_teardown")
        self.state.packets[tear_pkt.id] = tear_pkt

        def on_tear_arrive() -> None:
            # libera reservas
            for ch in self._channels_along(path):
                ch.reservations = [r for r in ch.reservations if r.circuit_id != flow.circuit_id]
            flow.circuit_state = "done"
            self._log_event(
                "circuit_teardown_done",
                f"Circuito {flow.circuit_id} liberado",
            )

        tear_pkt.on_arrive = on_tear_arrive
        self._process_node_for_packet(tear_pkt, hop_index=0)

    def _make_control_packet(self, flow: Flow, path: list[str], kind: str) -> Packet:
        return Packet(
            id=self._next_id("p"),
            flow_id=flow.id,
            kind=kind,
            size_bits=200,  # cabeçalho de controle
            color=flow.color,
            priority=9,  # alta prioridade
            src_id=path[0],
            dst_id=path[-1],
            born_at=self.state.time,
            seq=-1,
            path=path,
        )

    def _channels_along(self, path: list[str]) -> list[LinkChannel]:
        result: list[LinkChannel] = []
        for i in range(len(path) - 1):
            link = find_link_between(self, path[i], path[i + 1])
            if not link:
                continue
            ch = self.state.channels.get(channel_key(link.id, path[i]))
            if ch:
                result.append(ch)
        return result

    # -------------------- core packet flow --------------------
    def _process_node_for_packet(self, pkt: Packet, hop_index: int) -> None:
        """Pacote acabou de chegar ao nó pkt.path[hop_index].
        Se for o destino, entrega. Senão, agenda processamento e enfileira para o próximo hop."""
        node_id = pkt.path[hop_index]
        node = self.state.nodes.get(node_id)
        if not node:
            return
        # entregue?
        if hop_index == len(pkt.path) - 1:
            self._deliver_packet(pkt)
            return

        next_hop = pkt.path[hop_index + 1]
        link = find_link_between(self, node_id, next_hop)
        if not link:
            self._drop_packet(pkt, "enlace ausente")
            return
        ch = self.state.channels.get(channel_key(link.id, node_id))
        if not ch:
            self._drop_packet(pkt, "canal ausente")
            return

        # tempo de processamento
        proc_ms = node.processing_ms if node.kind == "switch" else 0.0

        def after_processing() -> None:
            # buffer overflow check
            if (
                node.kind == "switch"
                and ch.queued_bits + pkt.size_bits > node.buffer_bits
                and pkt.kind == "data"
            ):
                self._drop_packet(pkt, f"buffer cheio em {node.label}")
                return
            # enfileira por disciplina
            ch.queue.append(pkt)
            ch.queued_bits += pkt.size_bits
            if node.kind == "switch" and node.discipline == "PRIORITY":
                ch.queue.sort(key=lambda p: -p.priority)
            self._log_event(
                "node_arrive",
                f"{pkt.kind[:4]}#{pkt.seq} chegou em {node.label} (fila p/ {self.state.nodes[next_hop].label})",
            )
            # tenta começar a transmissão
            self._try_start_tx(ch, hop_index)

        self._schedule(proc_ms, after_processing)

    def _try_start_tx(self, ch: LinkChannel, current_hop_index: int) -> None:
        if ch.transmitting is not None:
            return
        if not ch.queue:
            return
        link = self.state.links.get(ch.link_id)
        if not link:
            return
        # banda efetiva = total - reservas (a menos que o pacote pertença a um circuito que reservou aqui)
        pkt = ch.queue[0]
        flow = self.state.flows.get(pkt.flow_id)
        reserved_total = sum(r.bandwidth_bps for r in ch.reservations)
        my_reservation = 0
        if flow and flow.circuit_id:
            for r in ch.reservations:
                if r.circuit_id == flow.circuit_id:
                    my_reservation = r.bandwidth_bps
                    break
        if my_reservation > 0:
            bw = my_reservation
        else:
            bw = max(1, link.bandwidth_bps - reserved_total)

        ch.queue.pop(0)
        ch.queued_bits -= pkt.size_bits
        ch.transmitting = pkt
        tx_ms = (pkt.size_bits / bw) * 1000.0
        ch.transmit_start = self.state.time
        ch.transmit_end = self.state.time + tx_ms
        from_n = self.state.nodes.get(ch.from_id)
        to_n = self.state.nodes.get(ch.to_id)
        self._log_event(
            "tx_start",
            f"{pkt.kind[:4]}#{pkt.seq} TX em {from_n.label}→{to_n.label} ({tx_ms:.2f} ms, {bw/1000:.0f} kbps)",
        )

        def on_tx_end() -> None:
            ch.transmitting = None
            # propagação
            pkt.prop_start = self.state.time
            pkt.prop_end = self.state.time + link.propagation_ms
            pkt.prop_from_id = ch.from_id
            pkt.prop_to_id = ch.to_id

            def on_prop_end() -> None:
                pkt.prop_from_id = None
                pkt.prop_to_id = None
                self._process_node_for_packet(pkt, current_hop_index + 1)
                # tenta despachar próximo na fila
                self._try_start_tx(ch, current_hop_index)

            self._schedule(link.propagation_ms, on_prop_end)
            # também tenta despachar próximo (poderia haver janela durante a propagação)
            self._try_start_tx(ch, current_hop_index)

        self._schedule(tx_ms, on_tx_end)

    def _deliver_packet(self, pkt: Packet) -> None:
        flow = self.state.flows.get(pkt.flow_id)
        latency = self.state.time - pkt.born_at
        if pkt.kind == "data" and flow:
            flow.packets_delivered += 1
            useful = max(0, pkt.size_bits - flow.header_bits)
            flow.bits_delivered += useful
            self.state.stats.packets_delivered += 1
            self.state.stats.bits_delivered += useful
            self.state.stats.total_latency_ms += latency
            self._log_event(
                "deliver",
                f"data#{pkt.seq} entregue em {self.state.nodes[pkt.dst_id].label} (lat {latency:.2f} ms)",
            )
            if (
                flow.packets_delivered + flow.packets_dropped >= flow.packets_sent
                and not flow.completed
                and flow.mode == "packet"
            ):
                flow.completed = True
                self.state.stats.flows_active -= 1
                self.state.stats.flows_completed += 1
                self._log_event("flow_done", f"Fluxo {flow.id} concluído")
        elif pkt.kind in ("circuit_setup", "circuit_teardown"):
            self._log_event(
                pkt.kind,
                f"{pkt.kind} chegou em {self.state.nodes[pkt.dst_id].label} (lat {latency:.2f} ms)",
            )
        # call on_arrive AFTER cleanup
        on_arrive = pkt.on_arrive
        self.state.packets.pop(pkt.id, None)
        if on_arrive:
            on_arrive()

    def _drop_packet(self, pkt: Packet, reason: str) -> None:
        flow = self.state.flows.get(pkt.flow_id)
        if pkt.kind == "data" and flow:
            flow.packets_dropped += 1
            self.state.stats.packets_dropped += 1
            self._log_event("drop", f"data#{pkt.seq} descartado: {reason}")
            if (
                flow.packets_delivered + flow.packets_dropped >= flow.packets_sent
                and not flow.completed
                and flow.mode == "packet"
            ):
                flow.completed = True
                self.state.stats.flows_active -= 1
                self.state.stats.flows_completed += 1
                self._log_event("flow_done", f"Fluxo {flow.id} concluído (com perdas)")
        else:
            self._log_event("drop", f"{pkt.kind} descartado: {reason}")
        self.state.packets.pop(pkt.id, None)
