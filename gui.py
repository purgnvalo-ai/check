"""
gui.py
------
tkinter GUI for the screen detector / mouse controller integration.
All heavy work runs in background threads; the GUI thread only updates widgets.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional
from PIL import Image, ImageTk
import numpy as np


# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
BG       = "#1a1a2e"
PANEL    = "#16213e"
ACCENT   = "#0f3460"
HIGHLIGHT= "#e94560"
FG       = "#eaeaea"
FG_DIM   = "#888899"
BTN_RUN  = "#1b6b3a"
BTN_STOP = "#7a1e2e"


class App(tk.Tk):
    def __init__(
        self,
        on_start:  Callable[[], None],
        on_stop:   Callable[[], None],
        on_config: Callable[[dict], None],
        initial_cfg: dict,
    ) -> None:
        super().__init__()
        self._on_start  = on_start
        self._on_stop   = on_stop
        self._on_config = on_config
        self._running   = False
        self._photo_ref: Optional[ImageTk.PhotoImage] = None

        self.title("Outline Detector")
        self.configure(bg=BG)
        self.resizable(False, False)

        self._build_ui(initial_cfg)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self, cfg: dict) -> None:
        root_pad = dict(padx=12, pady=8)

        # ── Header ──────────────────────────────────────────────────────
        hdr = tk.Frame(self, bg=ACCENT)
        hdr.pack(fill="x")
        tk.Label(
            hdr, text="⬡  Outline Detector", font=("Segoe UI", 13, "bold"),
            bg=ACCENT, fg=FG, pady=10
        ).pack()

        # ── Status bar ──────────────────────────────────────────────────
        bar = tk.Frame(self, bg=PANEL)
        bar.pack(fill="x", padx=0, pady=0)

        self._status_var = tk.StringVar(value="● Stopped")
        tk.Label(
            bar, textvariable=self._status_var, font=("Segoe UI", 9),
            bg=PANEL, fg=HIGHLIGHT, anchor="w", padx=10
        ).pack(side="left", fill="x", expand=True)

        self._fps_var = tk.StringVar(value="FPS: —")
        tk.Label(
            bar, textvariable=self._fps_var, font=("Consolas", 9),
            bg=PANEL, fg=FG_DIM, anchor="e", padx=10
        ).pack(side="right")

        # ── Main body ───────────────────────────────────────────────────
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", **root_pad)

        left  = tk.Frame(body, bg=BG)
        right = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="y", padx=(0, 10))
        right.pack(side="left", fill="both", expand=True)

        # ── Sliders (left column) ────────────────────────────────────────
        self._vars: dict[str, tk.Variable] = {}

        sections = [
            ("HSV Lower", [
                ("H min", "hsv_h_low",  0, 179, cfg.get("hsv_h_low", 40)),
                ("S min", "hsv_s_low",  0, 255, cfg.get("hsv_s_low", 100)),
                ("V min", "hsv_v_low",  0, 255, cfg.get("hsv_v_low", 100)),
            ]),
            ("HSV Upper", [
                ("H max", "hsv_h_high", 0, 179, cfg.get("hsv_h_high", 80)),
                ("S max", "hsv_s_high", 0, 255, cfg.get("hsv_s_high", 255)),
                ("V max", "hsv_v_high", 0, 255, cfg.get("hsv_v_high", 255)),
            ]),
            ("Detection", [
                ("Min Area",   "min_area",    1,  2000, cfg.get("min_area",    50)),
                ("Smoothing",  "smoothing",   1,   100, cfg.get("smoothing",   20)),
                ("Click Delay","click_delay", 0,   500, cfg.get("click_delay", 50)),
            ]),
        ]

        for section_name, sliders in sections:
            self._section(left, section_name, sliders)

        # Trigger-only checkbox
        self._trigger_only = tk.BooleanVar(value=cfg.get("trigger_only", False))
        chk_frame = tk.Frame(left, bg=BG)
        chk_frame.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(
            chk_frame, text="Trigger-only (no click)",
            variable=self._trigger_only, command=self._push_config,
            bg=BG, fg=FG, selectcolor=ACCENT,
            activebackground=BG, activeforeground=FG,
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        # Apply button
        tk.Button(
            left, text="Apply Settings", command=self._push_config,
            bg=ACCENT, fg=FG, relief="flat", font=("Segoe UI", 9),
            activebackground=HIGHLIGHT, activeforeground=FG, cursor="hand2",
            padx=8, pady=4,
        ).pack(fill="x", pady=(10, 0))

        # ── Preview canvas (right column) ────────────────────────────────
        preview_lbl = tk.Label(right, text="Preview", bg=BG, fg=FG_DIM,
                               font=("Segoe UI", 8))
        preview_lbl.pack(anchor="w")

        self._canvas = tk.Canvas(right, width=320, height=200, bg="#0a0a0a",
                                 highlightthickness=1, highlightbackground=ACCENT)
        self._canvas.pack()
        self._canvas_img = self._canvas.create_image(0, 0, anchor="nw")

        # Target coords display
        self._coord_var = tk.StringVar(value="Target: —")
        tk.Label(
            right, textvariable=self._coord_var, font=("Consolas", 9),
            bg=BG, fg=FG_DIM
        ).pack(anchor="w", pady=(4, 0))

        # ── Start / Stop button ──────────────────────────────────────────
        self._btn = tk.Button(
            self, text="▶  Start",
            command=self._toggle,
            font=("Segoe UI", 11, "bold"),
            bg=BTN_RUN, fg=FG, relief="flat",
            activebackground=HIGHLIGHT, activeforeground=FG,
            cursor="hand2", pady=10,
        )
        self._btn.pack(fill="x", padx=12, pady=(0, 12))

    def _section(self, parent: tk.Frame, title: str, sliders: list) -> None:
        tk.Label(
            parent, text=title, font=("Segoe UI", 8, "bold"),
            bg=BG, fg=FG_DIM
        ).pack(anchor="w", pady=(8, 0))

        frame = tk.Frame(parent, bg=PANEL, padx=8, pady=6)
        frame.pack(fill="x")

        for label, key, lo, hi, default in sliders:
            row = tk.Frame(frame, bg=PANEL)
            row.pack(fill="x", pady=2)

            tk.Label(row, text=label, width=11, anchor="w",
                     bg=PANEL, fg=FG, font=("Segoe UI", 8)
                     ).pack(side="left")

            var = tk.IntVar(value=default)
            self._vars[key] = var

            val_lbl = tk.Label(row, textvariable=var, width=4, anchor="e",
                               bg=PANEL, fg=HIGHLIGHT, font=("Consolas", 8))
            val_lbl.pack(side="right")

            tk.Scale(
                row, from_=lo, to=hi, orient="horizontal",
                variable=var, showvalue=False,
                bg=PANEL, fg=FG, troughcolor=ACCENT,
                highlightthickness=0, bd=0,
                command=lambda _: None,
            ).pack(side="left", fill="x", expand=True)

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def _toggle(self) -> None:
        if not self._running:
            self._push_config()
            self._running = True
            self._btn.configure(text="■  Stop", bg=BTN_STOP)
            self._status_var.set("● Running")
            self._on_start()
        else:
            self._running = False
            self._btn.configure(text="▶  Start", bg=BTN_RUN)
            self._status_var.set("● Stopped")
            self._fps_var.set("FPS: —")
            self._coord_var.set("Target: —")
            self._on_stop()

    def _push_config(self) -> None:
        cfg = {k: v.get() for k, v in self._vars.items()}
        cfg["trigger_only"] = self._trigger_only.get()
        self._on_config(cfg)

    def _on_close(self) -> None:
        if self._running:
            self._on_stop()
        self._push_config()
        self.destroy()

    # ------------------------------------------------------------------
    # Live update (called from main loop via after())
    # ------------------------------------------------------------------

    def update_stats(
        self,
        fps: float,
        target: Optional[tuple],
        preview: Optional[np.ndarray],
    ) -> None:
        self._fps_var.set(f"FPS: {fps:.1f}")

        if target:
            self._coord_var.set(f"Target: ({target[0]}, {target[1]})")
        else:
            self._coord_var.set("Target: —")

        if preview is not None:
            try:
                h, w = preview.shape[:2]
                img = Image.fromarray(preview, mode="RGB")
                img = img.resize((320, 200), Image.NEAREST)
                self._photo_ref = ImageTk.PhotoImage(img)
                self._canvas.itemconfig(self._canvas_img, image=self._photo_ref)
            except Exception:
                pass

    def get_config(self) -> dict:
        cfg = {k: v.get() for k, v in self._vars.items()}
        cfg["trigger_only"] = self._trigger_only.get()
        return cfg
