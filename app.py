"""Aplicação Tkinter — UI interativa para o simulador.

Layout:
- Topo: barra de ferramentas (Executar/Pausar/Passo, velocidade, relógio, ferramentas, presets).
- Centro-esq: canvas com a topologia (arrastável, com pacotes animados).
- Direita: notebook com abas Injetar / Inspecionar / Métricas.
- Rodapé: log de eventos discretos.
"""
from __future__ import annotations

import math
import time
import tkinter as tk
from tkinter import ttk

from .engine import Engine, SimNode, SimLink, Packet
from .presets import apply_preset
from .topology import channel_key

# ---------------------------------------------------------------------------
# Cores
# ---------------------------------------------------------------------------
BG = "#f8fafc"
FG = "#0f172a"
MUTED = "#64748b"
BORDER = "#e2e8f0"
CARD = "#ffffff"
PRIMARY = "#0ea5e9"
PRIMARY_FG = "#ffffff"
ACCENT = "#0284c7"
GOOD = "#22c55e"
BAD = "#ef4444"
WARN = "#f59e0b"

SWITCH_TIER_COLORS = {
    1: ("#e0f2fe", "#0284c7"),  # T1 sky
    2: ("#f3e8ff", "#9333ea"),  # T2 purple
    3: ("#ffedd5", "#ea580c"),  # T3 orange
}

EVENT_COLORS = {
    "tx_start": "#0284c7",
    "tx_end": MUTED,
    "prop_end": MUTED,
    "node_arrive": FG,
    "drop": BAD,
    "deliver": GOOD,
    "circuit_setup_done": "#9333ea",
    "circuit_teardown_done": "#9333ea",
    "circuit_setup": MUTED,
    "circuit_teardown": MUTED,
    "flow_done": GOOD,
    "flow_new": ACCENT,
    "error": BAD,
}


def fmt_bps(bps: int | float) -> str:
    if bps >= 1e9:
        return f"{bps/1e9:.1f} Gbps"
    if bps >= 1e6:
        return f"{bps/1e6:.1f} Mbps"
    if bps >= 1e3:
        return f"{bps/1e3:.0f} kbps"
    return f"{int(bps)} bps"


def fmt_ms(ms: float) -> str:
    if ms >= 1000:
        return f"{ms/1000:.3f} s"
    return f"{ms:.2f} ms"


# ---------------------------------------------------------------------------
# Main App
# ---------------------------------------------------------------------------


class NetSimApp:
    NODE_RADIUS_HOST = 22
    NODE_RADIUS_SWITCH = 26

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Simulador de Comutação de Redes")
        self.root.geometry("1400x860")
        self.root.configure(bg=BG)

        self.engine = Engine()
        self.running = False
        self.speed = 1.0
        self.last_wall_time = time.perf_counter()

        # Tool state
        self.tool = tk.StringVar(value="select")
        self.selected: tuple[str, str] | None = None  # ('node'|'link', id)

        # Drag
        self._drag_node_id: str | None = None
        self._drag_offset = (0.0, 0.0)
        self._link_from_id: str | None = None
        self._temp_link_xy: tuple[float, float] | None = None

        self._setup_styles()
        self._build_ui()
        self._bind_canvas()

        # Bootstrap
        apply_preset(self.engine, "linear")

        # Render loop
        self.root.after(33, self._tick)

    # ------------------------------------------------------------------
    # UI build
    # ------------------------------------------------------------------
    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        # Use clam as the most theme-able built-in
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=BG, foreground=FG, font=("Segoe UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD)
        style.configure("Toolbar.TFrame", background=CARD, relief="flat")
        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Card.TLabel", background=CARD, foreground=FG)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=CARD, foreground=FG, font=("Segoe UI", 12, "bold"))
        style.configure(
            "TButton",
            background=CARD,
            foreground=FG,
            borderwidth=1,
            focusthickness=0,
            padding=6,
        )
        style.map(
            "TButton",
            background=[("active", BORDER), ("pressed", BORDER)],
            foreground=[("disabled", MUTED)],
        )
        style.configure(
            "Primary.TButton",
            background=PRIMARY,
            foreground=PRIMARY_FG,
            padding=6,
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("active", ACCENT), ("pressed", ACCENT)],
        )
        style.configure(
            "Tool.TButton",
            background=CARD,
            foreground=FG,
            padding=4,
        )
        style.configure(
            "ToolActive.TButton",
            background=PRIMARY,
            foreground=PRIMARY_FG,
            padding=4,
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "Danger.TButton",
            background=CARD,
            foreground=BAD,
            padding=6,
        )
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=BG,
            foreground=MUTED,
            padding=(12, 6),
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", CARD)],
            foreground=[("selected", FG)],
        )
        style.configure("TEntry", fieldbackground=CARD)
        style.configure("TCombobox", fieldbackground=CARD)
        style.configure("TSpinbox", fieldbackground=CARD)
        style.configure(
            "Horizontal.TScale", background=BG, troughcolor=BORDER
        )
        style.configure(
            "TSeparator", background=BORDER
        )

    def _build_ui(self) -> None:
        # Header
        header = tk.Frame(self.root, bg=CARD, height=52)
        header.pack(side="top", fill="x")
        header.pack_propagate(False)
        tk.Label(
            header,
            text="●",
            bg=CARD,
            fg=PRIMARY,
            font=("Segoe UI", 20),
        ).pack(side="left", padx=(16, 4))
        title_box = tk.Frame(header, bg=CARD)
        title_box.pack(side="left", pady=6)
        tk.Label(
            title_box,
            text="Simulador de Comutação de Redes",
            bg=CARD,
            fg=FG,
            font=("Segoe UI", 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="Discreto · orientado a eventos · circuitos vs. pacotes em tempo real",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w")
        tk.Frame(self.root, bg=BORDER, height=1).pack(side="top", fill="x")

        # Toolbar
        self._build_toolbar()
        tk.Frame(self.root, bg=BORDER, height=1).pack(side="top", fill="x")

        # Body (canvas + right panel)
        body = tk.Frame(self.root, bg=BG)
        body.pack(side="top", fill="both", expand=True)

        # Right pane FIRST (so it gets reserved width)
        right = tk.Frame(body, bg=BG, width=380)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self._build_right_panel(right)

        # Canvas area
        canvas_wrap = tk.Frame(body, bg=BG)
        canvas_wrap.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(
            canvas_wrap,
            bg=BG,
            highlightthickness=0,
            cursor="arrow",
        )
        self.canvas.pack(fill="both", expand=True)

        # Event log at bottom
        tk.Frame(self.root, bg=BORDER, height=1).pack(side="top", fill="x")
        log_wrap = tk.Frame(self.root, bg=CARD, height=180)
        log_wrap.pack(side="bottom", fill="x")
        log_wrap.pack_propagate(False)
        self._build_event_log(log_wrap)

    def _build_toolbar(self) -> None:
        bar = tk.Frame(self.root, bg=CARD)
        bar.pack(side="top", fill="x")

        # Run/pause/step/reset
        self.btn_run = ttk.Button(
            bar, text="▶ Executar", style="Primary.TButton", command=self._toggle_run
        )
        self.btn_run.pack(side="left", padx=(12, 4), pady=8)
        ttk.Button(bar, text="⏭ Passo", command=self._step_one).pack(side="left", padx=2)
        ttk.Button(bar, text="⟲ Zerar relógio", command=self._reset_clock).pack(side="left", padx=2)

        ttk.Separator(bar, orient="vertical").pack(side="left", padx=10, fill="y", pady=8)

        tk.Label(bar, text="Velocidade", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        self.speed_var = tk.DoubleVar(value=1.0)
        scale = ttk.Scale(
            bar,
            from_=0.1,
            to=20,
            variable=self.speed_var,
            length=140,
            command=self._on_speed_change,
        )
        scale.pack(side="left", padx=6)
        self.speed_label = tk.Label(bar, text="1.0x", bg=CARD, fg=FG, width=5, font=("Consolas", 10))
        self.speed_label.pack(side="left")

        ttk.Separator(bar, orient="vertical").pack(side="left", padx=10, fill="y", pady=8)
        tk.Label(bar, text="t =", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        self.clock_label = tk.Label(
            bar, text="0.00 ms", bg=CARD, fg=FG, font=("Consolas", 11, "bold"), width=12
        )
        self.clock_label.pack(side="left", padx=(4, 12))

        # Right-aligned tools
        tk.Frame(bar, bg=CARD, width=20).pack(side="left", expand=True, fill="x")

        self.tool_buttons: dict[str, tk.Button] = {}
        for key, label in [
            ("select", "↖ Selecionar"),
            ("host", "🖥 Host"),
            ("switch1", "● T1"),
            ("switch2", "◆ T2"),
            ("switch3", "▲ T3"),
            ("link", "↔ Enlace"),
        ]:
            b = tk.Button(
                bar,
                text=label,
                relief="flat",
                bg=CARD,
                fg=FG,
                activebackground=BORDER,
                cursor="hand2",
                bd=1,
                highlightthickness=0,
                padx=8,
                pady=4,
                font=("Segoe UI", 9),
                command=lambda k=key: self._set_tool(k),
            )
            b.pack(side="left", padx=2, pady=8)
            self.tool_buttons[key] = b
        self._refresh_tool_buttons()

        ttk.Separator(bar, orient="vertical").pack(side="left", padx=10, fill="y", pady=8)
        self.preset_var = tk.StringVar(value="")
        preset_box = ttk.Combobox(
            bar,
            textvariable=self.preset_var,
            state="readonly",
            width=24,
            values=[
                "Linear (3 comutadores)",
                "Estrela (hub central)",
                "Malha 2×4",
                "Árvore hierárquica",
            ],
        )
        preset_box.set("Topologias prontas…")
        preset_box.pack(side="left", padx=4)
        preset_box.bind("<<ComboboxSelected>>", self._on_preset)
        self._preset_box = preset_box

        ttk.Button(bar, text="🗑 Limpar", style="Danger.TButton", command=self._clear_all).pack(
            side="left", padx=(8, 12), pady=8
        )

    def _refresh_tool_buttons(self) -> None:
        cur = self.tool.get()
        for key, btn in self.tool_buttons.items():
            if key == cur:
                btn.configure(bg=PRIMARY, fg=PRIMARY_FG, font=("Segoe UI", 9, "bold"))
            else:
                btn.configure(bg=CARD, fg=FG, font=("Segoe UI", 9))

    def _build_right_panel(self, parent: tk.Frame) -> None:
        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True, padx=8, pady=8)

        # Inject tab
        self.tab_inject = tk.Frame(nb, bg=CARD)
        nb.add(self.tab_inject, text="Injetar")
        self._build_inject_tab(self.tab_inject)

        # Inspector tab
        self.tab_inspect = tk.Frame(nb, bg=CARD)
        nb.add(self.tab_inspect, text="Inspecionar")
        self.inspect_container = tk.Frame(self.tab_inspect, bg=CARD)
        self.inspect_container.pack(fill="both", expand=True)
        self._render_inspector()

        # Stats tab
        self.tab_stats = tk.Frame(nb, bg=CARD)
        nb.add(self.tab_stats, text="Métricas")
        self.stats_container = tk.Frame(self.tab_stats, bg=CARD)
        self.stats_container.pack(fill="both", expand=True)

    def _build_inject_tab(self, parent: tk.Frame) -> None:
        wrap = tk.Frame(parent, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)

        # mode
        self.mode_var = tk.StringVar(value="packet")
        mode_frame = tk.Frame(wrap, bg=CARD)
        mode_frame.pack(fill="x")

        def set_mode(m: str) -> None:
            self.mode_var.set(m)
            self._refresh_mode_widgets()

        self.mode_btn_p = tk.Button(
            mode_frame, text="Pacotes", relief="flat", bd=1,
            command=lambda: set_mode("packet"), cursor="hand2",
        )
        self.mode_btn_c = tk.Button(
            mode_frame, text="Circuito", relief="flat", bd=1,
            command=lambda: set_mode("circuit"), cursor="hand2",
        )
        self.mode_btn_p.pack(side="left", expand=True, fill="x", padx=(0, 2))
        self.mode_btn_c.pack(side="left", expand=True, fill="x", padx=(2, 0))

        self.mode_help = tk.Label(
            wrap, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9),
            wraplength=320, justify="left",
        )
        self.mode_help.pack(fill="x", pady=(8, 8))

        # src/dst
        row = tk.Frame(wrap, bg=CARD)
        row.pack(fill="x", pady=2)
        tk.Label(row, text="Origem", bg=CARD, fg=FG, width=10, anchor="w").grid(row=0, column=0, sticky="w")
        tk.Label(row, text="Destino", bg=CARD, fg=FG, width=10, anchor="w").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.src_var = tk.StringVar()
        self.dst_var = tk.StringVar()
        self.src_combo = ttk.Combobox(row, textvariable=self.src_var, state="readonly", width=14)
        self.dst_combo = ttk.Combobox(row, textvariable=self.dst_var, state="readonly", width=14)
        self.src_combo.grid(row=1, column=0, sticky="ew", pady=(2, 6))
        self.dst_combo.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(2, 6))
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, weight=1)

        # numeric fields
        self.fields: dict[str, tk.StringVar] = {}
        defaults = {
            "total_bits": ("Tamanho da mensagem (bits)", "40000"),
            "packet_size_bits": ("Tamanho do pacote (bits)", "1000"),
            "header_bits": ("Cabeçalho (bits)", "80"),
            "priority": ("Prioridade (0–9)", "1"),
            "circuit_bandwidth_bps": ("Banda reservada (bps)", "200000"),
            "setup_ms": ("Setup (ms)", "20"),
        }
        self.field_widgets: dict[str, tk.Frame] = {}
        for key, (label, val) in defaults.items():
            f = tk.Frame(wrap, bg=CARD)
            tk.Label(f, text=label, bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(side="left")
            var = tk.StringVar(value=val)
            self.fields[key] = var
            ent = ttk.Entry(f, textvariable=var, width=12, font=("Consolas", 10), justify="right")
            ent.pack(side="right")
            f.pack(fill="x", pady=3)
            self.field_widgets[key] = f

        # message + button
        self.inject_msg = tk.Label(wrap, text="", bg=CARD, fg=BAD, font=("Segoe UI", 9), wraplength=320, justify="left")
        self.inject_msg.pack(fill="x", pady=(6, 4))
        ttk.Button(wrap, text="🚀  Injetar", style="Primary.TButton", command=self._do_inject).pack(fill="x", pady=(2, 0))

        self._refresh_mode_widgets()

    def _refresh_mode_widgets(self) -> None:
        m = self.mode_var.get()
        if m == "packet":
            self.mode_btn_p.configure(bg=PRIMARY, fg=PRIMARY_FG, font=("Segoe UI", 9, "bold"))
            self.mode_btn_c.configure(bg=CARD, fg=FG, font=("Segoe UI", 9))
            self.mode_help.configure(
                text="Envia uma mensagem fragmentada. Cada pacote disputa a banda dos enlaces e pode ficar enfileirado nos comutadores."
            )
            for k in ("circuit_bandwidth_bps", "setup_ms"):
                self.field_widgets[k].pack_forget()
            for k in ("packet_size_bits", "header_bits", "priority"):
                self.field_widgets[k].pack(fill="x", pady=3, before=self.inject_msg)
        else:
            self.mode_btn_c.configure(bg=PRIMARY, fg=PRIMARY_FG, font=("Segoe UI", 9, "bold"))
            self.mode_btn_p.configure(bg=CARD, fg=FG, font=("Segoe UI", 9))
            self.mode_help.configure(
                text="Estabelece um circuito com banda reservada ao longo do caminho. Pacotes de SETUP/TEARDOWN trafegam visualmente."
            )
            for k in ("priority",):
                self.field_widgets[k].pack_forget()
            for k in ("packet_size_bits", "header_bits", "circuit_bandwidth_bps", "setup_ms"):
                self.field_widgets[k].pack(fill="x", pady=3, before=self.inject_msg)

    def _build_event_log(self, parent: tk.Frame) -> None:
        head = tk.Frame(parent, bg=CARD)
        head.pack(fill="x")
        self.log_title = tk.Label(
            head,
            text="EVENTOS DISCRETOS · 0",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self.log_title.pack(side="left", padx=12, pady=(8, 4))

        self.event_text = tk.Text(
            parent,
            wrap="none",
            font=("Consolas", 9),
            bg=CARD,
            fg=FG,
            relief="flat",
            highlightthickness=0,
            state="disabled",
            cursor="arrow",
        )
        self.event_text.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        # configure tags
        for kind, color in EVENT_COLORS.items():
            self.event_text.tag_configure(kind, foreground=color)
        self.event_text.tag_configure("time", foreground=MUTED)
        self._last_log_count = 0

    # ------------------------------------------------------------------
    # Canvas
    # ------------------------------------------------------------------
    def _bind_canvas(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.canvas.bind("<Motion>", self._on_canvas_motion)

    def _node_at(self, x: float, y: float) -> SimNode | None:
        for n in self.engine.state.nodes.values():
            r = self.NODE_RADIUS_HOST if n.kind == "host" else self.NODE_RADIUS_SWITCH
            if math.hypot(n.x - x, n.y - y) <= r:
                return n
        return None

    def _link_at(self, x: float, y: float, tol: float = 8.0) -> SimLink | None:
        nodes = self.engine.state.nodes
        for link in self.engine.state.links.values():
            a = nodes.get(link.a)
            b = nodes.get(link.b)
            if not a or not b:
                continue
            d = _dist_point_to_segment(x, y, a.x, a.y, b.x, b.y)
            if d <= tol:
                return link
        return None

    def _on_canvas_press(self, event: tk.Event) -> None:
        x, y = event.x, event.y
        node = self._node_at(x, y)
        tool = self.tool.get()

        if tool == "link":
            if node:
                self._link_from_id = node.id
                self._temp_link_xy = (x, y)
            return

        if tool in ("host", "switch1", "switch2", "switch3"):
            if node:
                return
            if tool == "host":
                self.engine.add_node("host", x, y)
            else:
                tier = int(tool[-1])
                self.engine.add_node("switch", x, y, tier=tier)
            self._refresh_inject_dropdowns()
            self.tool.set("select")
            self._refresh_tool_buttons()
            return

        # select tool
        if node:
            self.selected = ("node", node.id)
            self._drag_node_id = node.id
            self._drag_offset = (node.x - x, node.y - y)
            self._render_inspector()
            return
        link = self._link_at(x, y)
        if link:
            self.selected = ("link", link.id)
            self._render_inspector()
            return
        self.selected = None
        self._render_inspector()

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if self._drag_node_id:
            ox, oy = self._drag_offset
            self.engine.move_node(self._drag_node_id, event.x + ox, event.y + oy)
        if self._link_from_id:
            self._temp_link_xy = (event.x, event.y)

    def _on_canvas_motion(self, event: tk.Event) -> None:
        # update cursor depending on tool
        tool = self.tool.get()
        if tool == "select":
            n = self._node_at(event.x, event.y)
            if n:
                self.canvas.configure(cursor="fleur")
            elif self._link_at(event.x, event.y):
                self.canvas.configure(cursor="hand2")
            else:
                self.canvas.configure(cursor="arrow")
        elif tool == "link":
            self.canvas.configure(cursor="crosshair")
        else:
            self.canvas.configure(cursor="crosshair")

    def _on_canvas_release(self, event: tk.Event) -> None:
        if self._drag_node_id:
            self._drag_node_id = None
        if self._link_from_id:
            target = self._node_at(event.x, event.y)
            if target and target.id != self._link_from_id:
                self.engine.add_link(self._link_from_id, target.id)
            self._link_from_id = None
            self._temp_link_xy = None
            self.tool.set("select")
            self._refresh_tool_buttons()

    # ------------------------------------------------------------------
    # Tool / preset / playback handlers
    # ------------------------------------------------------------------
    def _set_tool(self, tool: str) -> None:
        self.tool.set(tool)
        self._refresh_tool_buttons()

    def _on_speed_change(self, _val: str) -> None:
        v = float(self.speed_var.get())
        self.speed = v
        self.speed_label.configure(text=f"{v:.1f}x")

    def _on_preset(self, _evt) -> None:
        idx = self._preset_box.current()
        names = ["linear", "star", "mesh", "tree"]
        if 0 <= idx < len(names):
            apply_preset(self.engine, names[idx])
            self._refresh_inject_dropdowns()
            self.selected = None
            self._render_inspector()
        # reset display so user can pick again
        self._preset_box.set("Topologias prontas…")

    def _toggle_run(self) -> None:
        self.running = not self.running
        if self.running:
            self.last_wall_time = time.perf_counter()
            self.btn_run.configure(text="⏸ Pausar")
        else:
            self.btn_run.configure(text="▶ Executar")

    def _step_one(self) -> None:
        # advance by 1 ms and also step a single event
        self.engine.advance(1.0)

    def _reset_clock(self) -> None:
        self.engine.reset_clock()

    def _clear_all(self) -> None:
        self.engine.clear_all()
        self.selected = None
        self._refresh_inject_dropdowns()
        self._render_inspector()

    # ------------------------------------------------------------------
    # Inject form
    # ------------------------------------------------------------------
    def _refresh_inject_dropdowns(self) -> None:
        hosts = [
            (n.id, n.label)
            for n in self.engine.state.nodes.values()
            if n.kind == "host"
        ]
        labels = [f"{lbl} ({nid})" for nid, lbl in hosts]
        self.src_combo["values"] = labels
        self.dst_combo["values"] = labels
        if labels and self.src_var.get() not in labels:
            self.src_var.set(labels[0])
        if len(labels) > 1 and self.dst_var.get() not in labels:
            self.dst_var.set(labels[1])

    def _do_inject(self) -> None:
        self.inject_msg.configure(text="", fg=BAD)
        try:
            src_lbl = self.src_var.get()
            dst_lbl = self.dst_var.get()
            if not src_lbl or not dst_lbl:
                self.inject_msg.configure(text="Escolha origem e destino.")
                return
            src_id = src_lbl.split("(")[-1].rstrip(")")
            dst_id = dst_lbl.split("(")[-1].rstrip(")")
            kwargs = dict(
                src_id=src_id,
                dst_id=dst_id,
                total_bits=int(float(self.fields["total_bits"].get())),
                packet_size_bits=int(float(self.fields["packet_size_bits"].get())),
                header_bits=int(float(self.fields["header_bits"].get())),
                priority=int(float(self.fields["priority"].get())),
                mode=self.mode_var.get(),
                circuit_bandwidth_bps=int(float(self.fields["circuit_bandwidth_bps"].get())),
                setup_ms=float(self.fields["setup_ms"].get()),
                teardown_ms=float(self.fields["setup_ms"].get()) / 2,
            )
        except ValueError:
            self.inject_msg.configure(text="Valores numéricos inválidos.")
            return
        result = self.engine.inject_flow(**kwargs)
        if "error" in result:
            self.inject_msg.configure(text=result["error"], fg=BAD)
        else:
            self.inject_msg.configure(
                text=f"✓ Fluxo {result['flow_id']} injetado ({len(result['path'])-1} enlaces).",
                fg=GOOD,
            )

    # ------------------------------------------------------------------
    # Inspector
    # ------------------------------------------------------------------
    def _render_inspector(self) -> None:
        for w in self.inspect_container.winfo_children():
            w.destroy()
        if not self.selected:
            tk.Label(
                self.inspect_container,
                text="Selecione um nó ou enlace na rede\npara inspecionar e editar.",
                bg=CARD, fg=MUTED, font=("Segoe UI", 10), justify="center",
            ).pack(pady=40, padx=20)
            return
        kind, eid = self.selected
        if kind == "node":
            self._render_node_inspector(eid)
        else:
            self._render_link_inspector(eid)

    def _render_node_inspector(self, node_id: str) -> None:
        n = self.engine.state.nodes.get(node_id)
        if not n:
            self.selected = None
            self._render_inspector()
            return
        wrap = tk.Frame(self.inspect_container, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=12, pady=12)

        head = tk.Frame(wrap, bg=CARD)
        head.pack(fill="x")
        kind_text = f"Comutador T{n.tier}" if n.kind == "switch" else "Host"
        tk.Label(head, text=kind_text.upper(), bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(head, text=n.label, bg=CARD, fg=FG, font=("Segoe UI", 13, "bold")).pack(anchor="w")

        ttk.Button(
            head, text="🗑 Remover", style="Danger.TButton",
            command=lambda: (self.engine.remove_node(node_id), setattr(self, "selected", None), self._render_inspector(), self._refresh_inject_dropdowns()),
        ).pack(anchor="e", pady=(4, 8))

        self._labeled_entry(wrap, "Rótulo", n.label, lambda v: self.engine.update_node(node_id, label=v))

        if n.kind == "switch":
            self._labeled_combo(
                wrap,
                "Camada",
                str(n.tier),
                ["1", "2", "3"],
                lambda v: self.engine.update_node(node_id, tier=int(v)),
                fmt={"1": "T1 — Borda", "2": "T2 — Agregação", "3": "T3 — Núcleo"},
            )
            self._labeled_entry(
                wrap, "Buffer total (bits)", str(n.buffer_bits),
                lambda v: self.engine.update_node(node_id, buffer_bits=_safe_int(v, n.buffer_bits)),
                numeric=True,
            )
            self._labeled_entry(
                wrap, "Processamento por pacote (ms)", str(n.processing_ms),
                lambda v: self.engine.update_node(node_id, processing_ms=_safe_float(v, n.processing_ms)),
                numeric=True,
            )
            self._labeled_combo(
                wrap, "Disciplina de fila", n.discipline,
                ["FIFO", "PRIORITY"],
                lambda v: self.engine.update_node(node_id, discipline=v),
                fmt={"FIFO": "FIFO", "PRIORITY": "Por prioridade"},
            )

    def _render_link_inspector(self, link_id: str) -> None:
        link = self.engine.state.links.get(link_id)
        if not link:
            self.selected = None
            self._render_inspector()
            return
        a = self.engine.state.nodes.get(link.a)
        b = self.engine.state.nodes.get(link.b)
        wrap = tk.Frame(self.inspect_container, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=12, pady=12)

        tk.Label(wrap, text="ENLACE", bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(
            wrap, text=f"{a.label if a else '?'} ↔ {b.label if b else '?'}",
            bg=CARD, fg=FG, font=("Segoe UI", 13, "bold"),
        ).pack(anchor="w")
        ttk.Button(
            wrap, text="🗑 Remover", style="Danger.TButton",
            command=lambda: (self.engine.remove_link(link_id), setattr(self, "selected", None), self._render_inspector()),
        ).pack(anchor="e", pady=(4, 8))

        self._labeled_entry(
            wrap, "Largura de banda (bps)", str(link.bandwidth_bps),
            lambda v: self.engine.update_link(link_id, bandwidth_bps=max(1, _safe_int(v, link.bandwidth_bps))),
            numeric=True,
            help_text=fmt_bps(link.bandwidth_bps),
        )
        self._labeled_entry(
            wrap, "Atraso de propagação (ms)", str(link.propagation_ms),
            lambda v: self.engine.update_link(link_id, propagation_ms=_safe_float(v, link.propagation_ms)),
            numeric=True,
        )

        # Reservations
        res_frame = tk.LabelFrame(
            wrap, text="Reservas de circuito", bg=CARD, fg=FG, padx=8, pady=6,
            font=("Segoe UI", 9, "bold"),
        )
        res_frame.pack(fill="x", pady=(8, 0))
        any_res = False
        for ch in self.engine.state.channels.values():
            if ch.link_id != link_id:
                continue
            for r in ch.reservations:
                from_label = self.engine.state.nodes[ch.from_id].label
                tk.Label(
                    res_frame,
                    text=f"{from_label} → {r.circuit_id}: {fmt_bps(r.bandwidth_bps)}",
                    bg=CARD, fg=FG, font=("Consolas", 9), anchor="w",
                ).pack(fill="x")
                any_res = True
        if not any_res:
            tk.Label(res_frame, text="Nenhuma reserva ativa.", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")

    def _labeled_entry(
        self,
        parent: tk.Frame,
        label: str,
        initial: str,
        on_change,
        *,
        numeric: bool = False,
        help_text: str | None = None,
    ) -> None:
        f = tk.Frame(parent, bg=CARD)
        f.pack(fill="x", pady=4)
        tk.Label(f, text=label, bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(anchor="w")
        var = tk.StringVar(value=initial)
        ent = ttk.Entry(f, textvariable=var, font=("Consolas", 10) if numeric else ("Segoe UI", 10))
        ent.pack(fill="x")
        if help_text:
            tk.Label(f, text=help_text, bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w")

        def _commit(*_):
            on_change(var.get())

        ent.bind("<FocusOut>", _commit)
        ent.bind("<Return>", _commit)

    def _labeled_combo(
        self,
        parent: tk.Frame,
        label: str,
        initial: str,
        values: list[str],
        on_change,
        *,
        fmt: dict[str, str] | None = None,
    ) -> None:
        f = tk.Frame(parent, bg=CARD)
        f.pack(fill="x", pady=4)
        tk.Label(f, text=label, bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(anchor="w")
        display_values = [fmt[v] if fmt else v for v in values]
        var = tk.StringVar(value=fmt[initial] if fmt else initial)
        cb = ttk.Combobox(f, textvariable=var, state="readonly", values=display_values)
        cb.pack(fill="x")

        def _commit(*_):
            sel = cb.get()
            for raw in values:
                if (fmt[raw] if fmt else raw) == sel:
                    on_change(raw)
                    return

        cb.bind("<<ComboboxSelected>>", _commit)

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------
    def _render_stats(self) -> None:
        for w in self.stats_container.winfo_children():
            w.destroy()
        wrap = tk.Frame(self.stats_container, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=10, pady=10)
        s = self.engine.state.stats
        avg_lat = s.total_latency_ms / s.packets_delivered if s.packets_delivered else 0.0

        # KPI grid
        grid = tk.Frame(wrap, bg=CARD)
        grid.pack(fill="x")
        kpis = [
            ("Pacotes enviados", s.packets_sent, FG),
            ("Pacotes entregues", s.packets_delivered, GOOD),
            ("Pacotes descartados", s.packets_dropped, BAD if s.packets_dropped else FG),
            ("Bits úteis entregues", _fmt_bits(s.bits_delivered), FG),
            ("Latência média", f"{avg_lat:.2f} ms", FG),
            ("Fluxos", f"{s.flows_active} ativos · {s.flows_completed} prontos", FG),
        ]
        for i, (label, val, color) in enumerate(kpis):
            cell = tk.Frame(grid, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            cell.grid(row=i // 2, column=i % 2, sticky="nsew", padx=2, pady=2)
            tk.Label(cell, text=label, bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=6, pady=(4, 0))
            tk.Label(cell, text=str(val), bg=CARD, fg=color, font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=6, pady=(0, 4))
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        # Flows
        tk.Label(wrap, text="FLUXOS", bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(10, 4))
        flows_box = tk.Frame(wrap, bg=CARD)
        flows_box.pack(fill="x")
        flows = list(self.engine.state.flows.values())
        if not flows:
            tk.Label(flows_box, text="Nenhum fluxo ainda. Use a aba Injetar.", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        for f in sorted(flows, key=lambda x: -x.born_at)[:10]:
            row = tk.Frame(flows_box, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            row.pack(fill="x", pady=2)
            tk.Frame(row, bg=f.color, width=6).pack(side="left", fill="y")
            inner = tk.Frame(row, bg=CARD)
            inner.pack(side="left", fill="both", expand=True, padx=6, pady=4)
            src = self.engine.state.nodes.get(f.src_id)
            dst = self.engine.state.nodes.get(f.dst_id)
            head = tk.Frame(inner, bg=CARD)
            head.pack(fill="x")
            tk.Label(
                head,
                text=f"{src.label if src else '?'} → {dst.label if dst else '?'}",
                bg=CARD, fg=FG, font=("Consolas", 9, "bold"),
            ).pack(side="left")
            badge_text = f.mode.upper()
            if f.mode == "circuit" and f.circuit_state:
                badge_text += f" · {f.circuit_state.upper()}"
            tk.Label(head, text=f"  {badge_text}", bg=CARD, fg=ACCENT, font=("Segoe UI", 8, "bold")).pack(side="left")
            tk.Label(
                head, text=f"  {f.packets_delivered}/{f.packets_sent}",
                bg=CARD, fg=MUTED, font=("Consolas", 9),
            ).pack(side="right")

        # Links state
        tk.Label(wrap, text="ESTADO DOS ENLACES", bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(10, 4))
        links_box = tk.Frame(wrap, bg=CARD)
        links_box.pack(fill="x")
        for link in self.engine.state.links.values():
            chs = [c for c in self.engine.state.channels.values() if c.link_id == link.id]
            reserved = sum(r.bandwidth_bps for c in chs for r in c.reservations) / 2
            queue_depth = sum(len(c.queue) for c in chs)
            tx = sum(1 for c in chs if c.transmitting)
            a = self.engine.state.nodes.get(link.a)
            b = self.engine.state.nodes.get(link.b)
            row = tk.Frame(links_box, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            row.pack(fill="x", pady=2)
            top = tk.Frame(row, bg=CARD)
            top.pack(fill="x", padx=6, pady=(4, 0))
            tk.Label(
                top, text=f"{a.label if a else '?'} ↔ {b.label if b else '?'}",
                bg=CARD, fg=FG, font=("Consolas", 9),
            ).pack(side="left")
            tk.Label(top, text=fmt_bps(link.bandwidth_bps), bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="right")
            bot = tk.Frame(row, bg=CARD)
            bot.pack(fill="x", padx=6, pady=(0, 4))
            tk.Label(bot, text=f"Reservado: {reserved/link.bandwidth_bps*100:.0f}%", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 8))
            tk.Label(bot, text=f"TX: {tx}", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 8))
            tk.Label(bot, text=f"Fila: {queue_depth}", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left")

    # ------------------------------------------------------------------
    # Render loop
    # ------------------------------------------------------------------
    def _tick(self) -> None:
        # advance simulation time based on wall clock and speed
        now = time.perf_counter()
        if self.running:
            dt_wall = (now - self.last_wall_time) * 1000.0
            dt_sim = dt_wall * self.speed
            if dt_sim > 0:
                self.engine.advance(dt_sim)
        self.last_wall_time = now

        self._draw_canvas()
        self._update_clock()
        self._update_event_log()
        self._render_stats()

        self.root.after(33, self._tick)

    def _update_clock(self) -> None:
        self.clock_label.configure(text=fmt_ms(self.engine.state.time))

    def _draw_canvas(self) -> None:
        c = self.canvas
        c.delete("all")
        # background grid
        w = c.winfo_width()
        h = c.winfo_height()
        for x in range(0, w, 40):
            c.create_line(x, 0, x, h, fill="#eef2f7")
        for y in range(0, h, 40):
            c.create_line(0, y, w, y, fill="#eef2f7")

        state = self.engine.state
        nodes = state.nodes
        # Links
        for link in state.links.values():
            a = nodes.get(link.a)
            b = nodes.get(link.b)
            if not a or not b:
                continue
            ch_ab = state.channels.get(channel_key(link.id, a.id))
            ch_ba = state.channels.get(channel_key(link.id, b.id))
            reserved_ab = sum(r.bandwidth_bps for r in ch_ab.reservations) if ch_ab else 0
            reserved_ba = sum(r.bandwidth_bps for r in ch_ba.reservations) if ch_ba else 0
            utilization = max(
                reserved_ab / link.bandwidth_bps if link.bandwidth_bps else 0,
                reserved_ba / link.bandwidth_bps if link.bandwidth_bps else 0,
                1 if (ch_ab and ch_ab.transmitting) else 0,
                1 if (ch_ba and ch_ba.transmitting) else 0,
            )
            selected = self.selected and self.selected[0] == "link" and self.selected[1] == link.id
            color = PRIMARY if selected else (WARN if utilization > 0.5 else "#94a3b8")
            width = 4 if selected else max(2, int(2 + math.log10(max(link.bandwidth_bps / 1000, 1))))
            c.create_line(a.x, a.y, b.x, b.y, fill=color, width=width, capstyle="round")

            # bw label at midpoint
            mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
            dx, dy = b.x - a.x, b.y - a.y
            ln = math.hypot(dx, dy) or 1
            nx, ny = -dy / ln, dx / ln
            lx, ly = mx + nx * 14, my + ny * 14
            text = _fmt_bw_short(link.bandwidth_bps)
            tw = max(36, len(text) * 7 + 8)
            c.create_rectangle(lx - tw / 2, ly - 9, lx + tw / 2, ly + 9, fill=CARD, outline=BORDER)
            c.create_text(lx, ly, text=text, fill=MUTED, font=("Consolas", 8))

            # queue indicators
            q_ab = (len(ch_ab.queue) + (1 if ch_ab.transmitting else 0)) if ch_ab else 0
            q_ba = (len(ch_ba.queue) + (1 if ch_ba.transmitting else 0)) if ch_ba else 0
            if q_ab:
                qx, qy = a.x + dx * 0.18, a.y + dy * 0.18
                self._draw_count_badge(qx, qy, q_ab, WARN)
            if q_ba:
                qx, qy = b.x - dx * 0.18, b.y - dy * 0.18
                self._draw_count_badge(qx, qy, q_ba, WARN)

        # Packets in flight
        for pkt in list(state.packets.values()):
            self._draw_packet(pkt)

        # Nodes
        for n in nodes.values():
            self._draw_node(n)

        # Temp link being created
        if self._link_from_id and self._temp_link_xy:
            n = nodes.get(self._link_from_id)
            if n:
                tx, ty = self._temp_link_xy
                c.create_line(n.x, n.y, tx, ty, fill=PRIMARY, width=2, dash=(5, 4))

        # Empty hint
        if not nodes:
            c.create_text(
                w / 2, h / 2,
                text="Use a barra superior para adicionar hosts e comutadores\nou escolha uma topologia pronta.",
                fill=MUTED, font=("Segoe UI", 11), justify="center",
            )

    def _draw_count_badge(self, x: float, y: float, count: int, color: str) -> None:
        c = self.canvas
        c.create_oval(x - 9, y - 9, x + 9, y + 9, fill=color, outline=CARD, width=1.5)
        c.create_text(x, y, text=str(count), fill=CARD, font=("Segoe UI", 8, "bold"))

    def _draw_node(self, n: SimNode) -> None:
        c = self.canvas
        is_host = n.kind == "host"
        selected = self.selected and self.selected[0] == "node" and self.selected[1] == n.id
        if is_host:
            r = self.NODE_RADIUS_HOST
            fill, stroke = CARD, FG
            if selected:
                c.create_rectangle(
                    n.x - r - 6, n.y - r - 6, n.x + r + 6, n.y + r + 6,
                    outline=PRIMARY, width=2, dash=(4, 3),
                )
            c.create_rectangle(n.x - r, n.y - r, n.x + r, n.y + r, fill=fill, outline=stroke, width=2)
            c.create_text(n.x, n.y, text="🖥", font=("Segoe UI", 14))
        else:
            r = self.NODE_RADIUS_SWITCH
            fill, stroke = SWITCH_TIER_COLORS.get(n.tier, SWITCH_TIER_COLORS[1])
            if selected:
                c.create_oval(n.x - r - 6, n.y - r - 6, n.x + r + 6, n.y + r + 6, outline=PRIMARY, width=2, dash=(4, 3))
            c.create_oval(n.x - r, n.y - r, n.x + r, n.y + r, fill=fill, outline=stroke, width=3 if n.tier > 1 else 2)
            sym = {1: "●", 2: "◆", 3: "▲"}[n.tier]
            c.create_text(n.x, n.y, text=sym, fill=stroke, font=("Segoe UI", 14, "bold"))

        # label
        c.create_text(n.x, n.y + (r + 14), text=n.label, fill=FG, font=("Segoe UI", 10, "bold"))
        if not is_host and n.tier > 1:
            c.create_text(
                n.x, n.y + (r + 28),
                text=f"T{n.tier} · buf {n.buffer_bits//1000}kb",
                fill=MUTED, font=("Segoe UI", 8),
            )

        # queue depth badge on switch
        if not is_host:
            qd = 0
            for ch in self.engine.state.channels.values():
                if ch.from_id == n.id:
                    qd += len(ch.queue) + (1 if ch.transmitting else 0)
            if qd:
                self._draw_count_badge(n.x + r - 4, n.y - r + 4, qd, "#ec4899")

    def _draw_packet(self, pkt: Packet) -> None:
        c = self.canvas
        state = self.engine.state
        pos = None
        phase = "queue"

        # transmitting?
        for ch in state.channels.values():
            if ch.transmitting is pkt:
                from_n = state.nodes.get(ch.from_id)
                to_n = state.nodes.get(ch.to_id)
                if not from_n or not to_n:
                    continue
                tot = ch.transmit_end - ch.transmit_start
                prog = min(1.0, max(0.0, (state.time - ch.transmit_start) / tot)) if tot > 0 else 1.0
                lerp = 0.05 + prog * 0.05
                pos = (
                    from_n.x + (to_n.x - from_n.x) * lerp,
                    from_n.y + (to_n.y - from_n.y) * lerp,
                )
                phase = "tx"
                break

        # propagating?
        if pos is None and pkt.prop_from_id and pkt.prop_to_id:
            from_n = state.nodes.get(pkt.prop_from_id)
            to_n = state.nodes.get(pkt.prop_to_id)
            tot = pkt.prop_end - pkt.prop_start
            prog = min(1.0, max(0.0, (state.time - pkt.prop_start) / tot)) if tot > 0 else 1.0
            if from_n and to_n:
                lerp = 0.10 + prog * 0.80
                pos = (
                    from_n.x + (to_n.x - from_n.x) * lerp,
                    from_n.y + (to_n.y - from_n.y) * lerp,
                )
                phase = "prop"

        # queued?
        if pos is None:
            for ch in state.channels.values():
                if pkt in ch.queue:
                    idx = ch.queue.index(pkt)
                    from_n = state.nodes.get(ch.from_id)
                    to_n = state.nodes.get(ch.to_id)
                    if from_n and to_n:
                        offset = 0.04 + idx * 0.018
                        dx, dy = to_n.x - from_n.x, to_n.y - from_n.y
                        ln = math.hypot(dx, dy) or 1
                        nx, ny = -dy / ln, dx / ln
                        pos = (
                            from_n.x + dx * offset + nx * 12,
                            from_n.y + dy * offset + ny * 12,
                        )
                        phase = "queue"
                    break

        if pos is None:
            return
        x, y = pos
        is_control = pkt.kind != "data"
        radius = 4 if is_control else 6
        glow = radius + 4
        # glow
        c.create_oval(x - glow, y - glow, x + glow, y + glow, fill=pkt.color, outline="", stipple="gray25" if phase != "tx" else "")
        # core
        c.create_oval(
            x - radius, y - radius, x + radius, y + radius,
            fill=pkt.color, outline=CARD, width=1.5,
        )
        if is_control:
            label = "SETUP" if pkt.kind == "circuit_setup" else "TEAR"
            c.create_text(x, y - 12, text=label, fill=pkt.color, font=("Segoe UI", 7, "bold"))

    # ------------------------------------------------------------------
    # Event log update
    # ------------------------------------------------------------------
    def _update_event_log(self) -> None:
        events = self.engine.state.events
        n = len(events)
        if n == self._last_log_count:
            return
        self.event_text.configure(state="normal")
        if n < self._last_log_count:
            # cleared or rotated; redraw fully
            self.event_text.delete("1.0", "end")
            start = 0
        else:
            start = self._last_log_count
        for ev in events[start:]:
            self.event_text.insert("end", f"{ev.time:>9.2f}  ", "time")
            self.event_text.insert("end", f"{ev.kind:<22}", ev.kind)
            self.event_text.insert("end", f"  {ev.message}\n")
        self.event_text.see("end")
        self.event_text.configure(state="disabled")
        self._last_log_count = len(events)
        self.log_title.configure(text=f"EVENTOS DISCRETOS · {len(events)}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_int(v: str, default: int) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _safe_float(v: str, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _fmt_bits(b: int) -> str:
    if b >= 1e6:
        return f"{b/1e6:.2f} Mb"
    if b >= 1e3:
        return f"{b/1e3:.1f} kb"
    return f"{b} b"


def _fmt_bw_short(bps: int) -> str:
    if bps >= 1e9:
        return f"{bps/1e9:.1f}G"
    if bps >= 1e6:
        return f"{bps/1e6:.1f}M"
    if bps >= 1e3:
        return f"{bps/1e3:.0f}k"
    return f"{bps}"


def _dist_point_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    qx, qy = x1 + t * dx, y1 + t * dy
    return math.hypot(px - qx, py - qy)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    root = tk.Tk()
    NetSimApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
