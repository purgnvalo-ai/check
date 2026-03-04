"""
screen_detector.py
------------------
High-performance screen region capture and HSV outline detection.
Exposes a thread-safe get_target() and get_preview() interface.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Optional, Tuple

import cv2
import numpy as np
import mss


@dataclass
class DetectorConfig:
    region: Tuple[int, int, int, int] = (0, 0, 1920, 1080)
    hsv_lower: Tuple[int, int, int]   = (40, 100, 100)
    hsv_upper: Tuple[int, int, int]   = (80, 255, 255)
    min_contour_area: float           = 50.0
    min_aspect_ratio: float           = 0.1
    max_aspect_ratio: float           = 10.0
    morph_kernel_size: int            = 3
    morph_iterations: int             = 1
    use_canny: bool                   = True
    canny_threshold1: int             = 50
    canny_threshold2: int             = 150
    target_fps: int                   = 60
    max_contour_thickness: int        = 0
    preview_enabled: bool             = True
    preview_scale: float              = 0.25


class ScreenDetector:
    def __init__(self, config: Optional[DetectorConfig] = None) -> None:
        self._cfg = config or DetectorConfig()
        self._lock = threading.Lock()
        self._target: Optional[Tuple[int, int]] = None
        self._preview: Optional[np.ndarray] = None
        self._fps: float = 0.0
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._rebuild_internals()

    def _rebuild_internals(self) -> None:
        ks = max(1, self._cfg.morph_kernel_size | 1)
        self._kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ks, ks))
        self._hsv_lower = np.array(self._cfg.hsv_lower, dtype=np.uint8)
        self._hsv_upper = np.array(self._cfg.hsv_upper, dtype=np.uint8)
        self._frame_interval = (
            1.0 / self._cfg.target_fps if self._cfg.target_fps > 0 else 0.0
        )

    def update_config(self, config: DetectorConfig) -> None:
        self._cfg = config
        self._rebuild_internals()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="ScreenDetector"
        )
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def get_target(self) -> Optional[Tuple[int, int]]:
        with self._lock:
            return self._target

    def get_preview(self) -> Optional[np.ndarray]:
        with self._lock:
            return self._preview.copy() if self._preview is not None else None

    def get_fps(self) -> float:
        with self._lock:
            return self._fps

    def _loop(self) -> None:
        cfg = self._cfg
        mss_region = {
            "left": cfg.region[0], "top": cfg.region[1],
            "width": cfg.region[2], "height": cfg.region[3],
        }
        offset_x, offset_y = cfg.region[0], cfg.region[1]
        fps_alpha = 0.1
        smoothed_fps = 0.0

        with mss.mss() as sct:
            while self._running:
                t_start = time.perf_counter()

                cfg = self._cfg  # re-read in case update_config was called
                mss_region = {
                    "left": cfg.region[0], "top": cfg.region[1],
                    "width": cfg.region[2], "height": cfg.region[3],
                }
                offset_x, offset_y = cfg.region[0], cfg.region[1]

                raw = sct.grab(mss_region)
                frame_bgra = np.frombuffer(raw.raw, dtype=np.uint8).reshape(
                    raw.height, raw.width, 4
                )
                frame_bgr = frame_bgra[:, :, :3]

                target, mask = self._detect(frame_bgr, offset_x, offset_y)

                preview = None
                if cfg.preview_enabled and mask is not None:
                    s = cfg.preview_scale
                    small = cv2.resize(
                        mask,
                        (int(frame_bgr.shape[1] * s), int(frame_bgr.shape[0] * s)),
                        interpolation=cv2.INTER_NEAREST,
                    )
                    preview = cv2.cvtColor(small, cv2.COLOR_GRAY2RGB)

                elapsed = time.perf_counter() - t_start
                inst_fps = 1.0 / elapsed if elapsed > 0 else 0.0
                smoothed_fps = fps_alpha * inst_fps + (1 - fps_alpha) * smoothed_fps

                with self._lock:
                    self._target = target
                    self._preview = preview
                    self._fps = smoothed_fps

                if self._frame_interval > 0:
                    sleep_time = self._frame_interval - elapsed
                    if sleep_time > 0:
                        time.sleep(sleep_time)

    def _detect(
        self,
        frame_bgr: np.ndarray,
        offset_x: int,
        offset_y: int,
    ) -> Tuple[Optional[Tuple[int, int]], Optional[np.ndarray]]:
        cfg = self._cfg

        hsv  = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, self._hsv_lower, self._hsv_upper)

        if cfg.morph_iterations > 0:
            mask = cv2.morphologyEx(
                mask, cv2.MORPH_OPEN, self._kernel, iterations=cfg.morph_iterations
            )
            mask = cv2.dilate(mask, self._kernel, iterations=cfg.morph_iterations)

        if cfg.use_canny:
            edges = cv2.Canny(mask, cfg.canny_threshold1, cfg.canny_threshold2)
            mask  = cv2.bitwise_and(mask, edges)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None, mask

        best_contour = None
        best_area    = -1.0

        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < cfg.min_contour_area:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            if h == 0:
                continue
            aspect = w / h
            if not (cfg.min_aspect_ratio <= aspect <= cfg.max_aspect_ratio):
                continue
            if cfg.max_contour_thickness > 0:
                bbox_area = w * h
                if bbox_area > 0:
                    thickness_est = min(w, h) * (area / bbox_area)
                    if thickness_est > cfg.max_contour_thickness:
                        continue
            if area > best_area:
                best_area    = area
                best_contour = cnt

        if best_contour is None:
            return None, mask

        M = cv2.moments(best_contour)
        if M["m00"] == 0:
            return None, mask

        cx = int(M["m10"] / M["m00"]) + offset_x
        cy = int(M["m01"] / M["m00"]) + offset_y
        return (cx, cy), mask
