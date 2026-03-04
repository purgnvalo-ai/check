"""
main.py
-------
Entry point. Wires together ScreenDetector, MouseController, and the GUI.
Structured for PyInstaller: no __file__ references in hot paths.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from screen_detector  import ScreenDetector,  DetectorConfig
from mouse_controller import MouseController, MouseConfig
from gui              import App


# ---------------------------------------------------------------------------
# Config persistence
# ---------------------------------------------------------------------------

def _config_path() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    return base / "config.json"


DEFAULT_CFG: dict = {
    "hsv_h_low":   40,  "hsv_s_low":  100, "hsv_v_low":  100,
    "hsv_h_high":  80,  "hsv_s_high": 255, "hsv_v_high": 255,
    "min_area":    50,
    "smoothing":   20,
    "click_delay": 50,
    "trigger_only": False,
    "region_left": 0,   "region_top":    0,
    "region_w":    1920, "region_h":    1080,
}


def load_config() -> dict:
    try:
        with open(_config_path(), "r") as f:
            data = json.load(f)
        return {**DEFAULT_CFG, **data}
    except Exception:
        return dict(DEFAULT_CFG)


def save_config(cfg: dict) -> None:
    try:
        with open(_config_path(), "w") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Config → dataclass helpers
# ---------------------------------------------------------------------------

def _build_detector_cfg(cfg: dict) -> DetectorConfig:
    return DetectorConfig(
        region=(
            cfg.get("region_left", 0),
            cfg.get("region_top",  0),
            cfg.get("region_w",    1920),
            cfg.get("region_h",    1080),
        ),
        hsv_lower=(cfg["hsv_h_low"],  cfg["hsv_s_low"],  cfg["hsv_v_low"]),
        hsv_upper=(cfg["hsv_h_high"], cfg["hsv_s_high"], cfg["hsv_v_high"]),
        min_contour_area=float(cfg["min_area"]),
        preview_enabled=True,
    )


def _build_mouse_cfg(cfg: dict) -> MouseConfig:
    return MouseConfig(
        click_delay_ms=cfg["click_delay"],
        trigger_only=cfg["trigger_only"],
        default_steps=cfg["smoothing"],
    )


# ---------------------------------------------------------------------------
# Application controller
# ---------------------------------------------------------------------------

class Controller:
    def __init__(self) -> None:
        self._cfg      = load_config()
        self._detector = ScreenDetector(_build_detector_cfg(self._cfg))
        self._mouse    = MouseController(_build_mouse_cfg(self._cfg))
        self._shoot_thread: Optional[threading.Thread] = None
        self._shoot_running = False
        self._app: Optional[App] = None

    # ------------------------------------------------------------------
    # GUI callbacks
    # ------------------------------------------------------------------

    def on_start(self) -> None:
        self._detector.start()
        self._shoot_running = True
        self._shoot_thread = threading.Thread(
            target=self._shoot_loop, daemon=True, name="ShootLoop"
        )
        self._shoot_thread.start()

    def on_stop(self) -> None:
        self._shoot_running = False
        self._detector.stop()
        if self._shoot_thread is not None:
            self._shoot_thread.join(timeout=2.0)
            self._shoot_thread = None

    def on_config(self, cfg: dict) -> None:
        # Preserve region fields which are not exposed in the GUI sliders
        for key in ("region_left", "region_top", "region_w", "region_h"):
            cfg.setdefault(key, self._cfg.get(key, DEFAULT_CFG[key]))
        self._cfg = cfg
        self._detector.update_config(_build_detector_cfg(cfg))
        self._mouse.update_config(_build_mouse_cfg(cfg))

    # ------------------------------------------------------------------
    # Shoot loop (daemon thread)
    # ------------------------------------------------------------------

    def _shoot_loop(self) -> None:
        while self._shoot_running:
            try:
                target = self._detector.get_target()
                if target:
                    self._mouse.shoot(target[0], target[1])
                else:
                    time.sleep(0.005)
            except Exception:
                time.sleep(0.01)

    # ------------------------------------------------------------------
    # GUI refresh tick
    # ------------------------------------------------------------------

    def _tick(self) -> None:
        if self._app is None:
            return
        try:
            fps     = self._detector.get_fps()
            target  = self._detector.get_target()
            preview = self._detector.get_preview()
            self._app.update_stats(fps, target, preview)
        except Exception:
            pass
        self._app.after(50, self._tick)   # ~20 GUI refreshes/sec

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------

    def run(self) -> None:
        self._app = App(
            on_start  = self.on_start,
            on_stop   = self.on_stop,
            on_config = self.on_config,
            initial_cfg = self._cfg,
        )
        self._app.after(50, self._tick)

        try:
            self._app.mainloop()
        finally:
            self.on_stop()
            save_config({**self._cfg, **self._app.get_config()})


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    ctrl = Controller()
    ctrl.run()


if __name__ == "__main__":
    main()
