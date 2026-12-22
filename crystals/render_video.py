#!/usr/bin/env python3
"""Crystal-Bench 4:5 (1080x1350, 60fps) Opus 5.6 LinkedIn Story Video Renderer (v4).

Strict sequential focus ("one focal point per beat"), zero redundant prose, real traces:
  1.  0.00 -  4.50s  Choreographed Hook: headline alone -> glides up -> 3D LaMnO3 -> 4 numbers
  1B. 4.50 -  5.65s  Solo Stakes Beat: "It only gets 8 guesses."
  2.  5.65 - 13.65s  How It Works (LaMnO3): clean 2-column TARGET | GUESS table -> bold green
                     compression arrows -> visible cell compression -> MATCH 2/8
  3. 13.65 - 18.25s  Solo Beat "First: a textbook material." -> CaS (control-02, rocksalt):
                     Top 4 models (Fable 5.2, Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra) solve Guess 1
  4. 18.25 - 21.85s  Element Swap Act Break: "Now swap one element." (ScN -> ScC, smooth N->C morph
                     in identical rocksalt lattice — zero atom-count jump!)
  5. 21.85 - 34.45s  Showdown on ScC (crystal-32): 2-beat Guess 1 miss -> smooth zoom into
                     Opus 5.6's real Turn-2 reasoning -> Opus 5.6 locks Guess 2 -> Fable 5.2
                     locks Guess 3 -> Neon & Astra step through real guesses 4..8 -> 8/8 failed
  6. 34.45 - 43.45s  Direct Finale: solo "Across all 50 materials" -> full 6-model Score-vs-Cost
                     chart matching crystal_bench_launch.png (showing the Opus 5.5 -> Opus 5.6 leap!)

Reads live scores, costs, and traces from site/data.js, site/traces.js, and private/v1/inputs.csv.
"""
from __future__ import annotations

import os
# Prevent BLAS/OpenMP thread oversubscription across ProcessPoolExecutor workers
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import argparse
import csv
import json
import math
import re
import subprocess
import tempfile
import time
import wave
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA_JS = ROOT / "site" / "data.js"
TRACES_JS = ROOT / "site" / "traces.js"
INPUTS_CSV = ROOT / "private" / "v1" / "inputs.csv"
OUT_DIR = ROOT / "site" / "video"
DEFAULT_MP4 = OUT_DIR / "crystal_bench_4x5.mp4"

W, H = 1080, 1350
FPS = 60
TOTAL_DUR = 45.00

# Scene boundaries (seconds)
T_HOOK_END   = 4.50
T_STAKES_END = 6.25
T_FEED_END   = 14.25
T_TB_END     = 19.30
T_SWAP_END   = 22.90
T_NOVEL_END  = 35.80

# Top 4 models shown in the 2x2 live grid (ordered by overall Novel score)
TOP4_IDS = ["fable-5-2", "opus-5-6", "gemini-4-neon", "gpt-6.3-astra"]

# All 6 models shown on the final Score-vs-Cost chart (exact match to crystal_bench_launch.png)
ALL6_IDS = ["fable-5-2", "opus-5-6", "gemini-4-neon", "gpt-6.3-astra", "opus-5-5", "gemini-helium"]

MODEL_COLORS_HEX = {
    "fable-5-2":     "#D96B27",  # Warm amber-orange
    "opus-5-6":      "#E11D48",  # Vivid editorial crimson-rose
    "gemini-4-neon": "#2563EB",  # Crisp modern blue
    "gpt-6.3-astra": "#0D9488",  # Clean teal-emerald
    "opus-5-5":      "#64748B",  # Cool slate
    "gemini-helium": "#7C3AED",  # Crisp royal violet
}

def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

MODEL_COLORS = {k: hex_rgb(v) for k, v in MODEL_COLORS_HEX.items()}

# Porcelain editorial studio palette
INK_DARK = (15, 23, 42)            # #0F172A
INK_MID = (71, 85, 105)            # #475569
INK_MUTED = (148, 163, 184)        # #94A3B8
RULE_LIGHT = (226, 232, 240)       # #E2E8F0
EMERALD = (16, 163, 117)           # #10A375
EMERALD_DEEP = (8, 138, 97)        # #088A61
CRIMSON = (225, 58, 78)            # #E13A4E
CRIMSON_DEEP = (196, 38, 58)       # #C4263A

# 2x2 Scene layout constants (cleanly centered vertically with NO bottom caption!)
QUAD_W = 500
QUAD_H = 456
TARGET_RECT = (32, 34, 1048, 344)  # 1016 x 310
QUAD_RECTS = [
    (32, 366, 532, 822),           # 0: Fable 5.2 (TL)
    (548, 366, 1048, 822),         # 1: Opus 5.6 (TR)
    (32, 840, 532, 1296),          # 2: Gemini 4 Neon (BL)
    (548, 840, 1048, 1296),        # 3: GPT-6.3 Astra (BR)
]

# Finale 4:5 chart geometry (exact 6-model layout matching crystal_bench_launch.png)
CHART_L, CHART_R = 132, 1024
CHART_T, CHART_B = 218, 1096
CHART_W = CHART_R - CHART_L
CHART_H = CHART_B - CHART_T
CHART_MAX_X = 4.25
CHART_MAX_Y = 100.0

def chart_xy(cost: float, score: float) -> tuple[float, float]:
    return (CHART_L + (cost / CHART_MAX_X) * CHART_W, CHART_B - (score / CHART_MAX_Y) * CHART_H)

def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else (hi if x > hi else x)

def ease_out_cubic(t: float) -> float:
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 3

def ease_in_out_cubic(t: float) -> float:
    t = clamp(t)
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2

def spring_decay(dt: float, zeta: float = 0.72, omega: float = 13.0) -> float:
    if dt <= 0.0:
        return 1.0
    if dt > 1.3:
        return 0.0
    wd = omega * math.sqrt(max(1e-6, 1.0 - zeta * zeta))
    env = math.exp(-zeta * omega * dt)
    return env * (math.cos(wd * dt) + (zeta / math.sqrt(1.0 - zeta * zeta)) * math.sin(wd * dt))

def calm_sway_yaw(t: float) -> float:
    """Ultra-calm museum breathing sway around an optimal 3D isometric angle."""
    return 0.48 + 0.14 * math.sin(2.0 * math.pi * t / 12.0)

# ---------------------------------------------------------------------------
# Curated Non-Clashing Studio Element Palette & Atomic Radii
# ---------------------------------------------------------------------------
def _hsl_rgb(h_deg: float, s: float, l: float) -> tuple[float, float, float]:
    h = (h_deg % 360.0) / 360.0
    c = (1.0 - abs(2.0 * l - 1.0)) * s
    x = c * (1.0 - abs((h * 6.0) % 2.0 - 1.0))
    m = l - c / 2.0
    if h < 1 / 6:   r, g, b = c, x, 0
    elif h < 2 / 6: r, g, b = x, c, 0
    elif h < 3 / 6: r, g, b = 0, c, x
    elif h < 4 / 6: r, g, b = 0, x, c
    elif h < 5 / 6: r, g, b = x, 0, c
    else:           r, g, b = c, 0, x
    return (r + m, g + m, b + m)

ELEMENT_TABLE: dict[str, tuple[int, int, float]] = {
    "H":  (0, 1, 0.118),
    "Li": (1, 2, 0.145), "Na": (1, 3, 0.156), "K":  (1, 4, 0.166), "Cs": (1, 6, 0.175),
    "Be": (2, 2, 0.132), "Mg": (2, 3, 0.150), "Ca": (2, 4, 0.162), "Sr": (2, 5, 0.168), "Ba": (2, 6, 0.174),
    "Sc": (3, 4, 0.156), "Y":  (3, 5, 0.162), "La": (3, 6, 0.170),
    "Ti": (4, 4, 0.150), "Zr": (4, 5, 0.156), "Hf": (4, 6, 0.158),
    "V":  (5, 4, 0.146), "Nb": (5, 5, 0.152), "Ta": (5, 6, 0.154),
    "Cr": (6, 4, 0.144), "Mo": (6, 5, 0.150), "W":  (6, 6, 0.152),
    "Mn": (7, 4, 0.146), "Tc": (7, 5, 0.150),
    "Fe": (8, 4, 0.144), "Ru": (8, 5, 0.148), "Os": (8, 6, 0.150),
    "Co": (9, 4, 0.142), "Rh": (9, 5, 0.148),
    "Ni": (10, 4, 0.140), "Pd": (10, 5, 0.148), "Pt": (10, 6, 0.150),
    "Cu": (11, 4, 0.142), "Ag": (11, 5, 0.150), "Au": (11, 6, 0.152),
    "Zn": (12, 4, 0.142), "Cd": (12, 5, 0.150), "Hg": (12, 6, 0.154),
    "B":  (13, 2, 0.126), "Al": (13, 3, 0.144), "Ga": (13, 4, 0.146), "In": (13, 5, 0.156), "Tl": (13, 6, 0.162),
    "C":  (14, 2, 0.124), "Si": (14, 3, 0.142), "Ge": (14, 4, 0.146), "Sn": (14, 5, 0.156), "Pb": (14, 6, 0.164),
    "N":  (15, 2, 0.124), "P":  (15, 3, 0.138), "As": (15, 4, 0.144), "Sb": (15, 5, 0.154), "Bi": (15, 6, 0.160),
    "O":  (16, 2, 0.124), "S":  (16, 3, 0.138), "Se": (16, 4, 0.144), "Te": (16, 5, 0.152),
    "F":  (17, 2, 0.122), "Cl": (17, 3, 0.138), "Br": (17, 4, 0.146), "I":  (17, 5, 0.156),
}

GROUP_HUE = {
    0: 215.0, 1: 262.0, 2: 214.0, 3: 38.0, 4: 200.0, 5: 228.0,
    6: 244.0, 7: 282.0, 8: 28.0,  9: 218.0, 10: 196.0, 11: 44.0,
    12: 208.0, 13: 192.0, 14: 222.0, 15: 274.0, 16: 22.0, 17: 184.0,
}

ELEMENT_RGB: dict[str, tuple[float, float, float]] = {}
ELEMENT_RAD: dict[str, float] = {}

for _sym, (_grp, _per, _rad) in ELEMENT_TABLE.items():
    ELEMENT_RAD[_sym] = _rad
    overrides = {
        "H":  (0.83, 0.87, 0.92), "C":  (0.26, 0.30, 0.37), "Ag": (0.72, 0.76, 0.82),
        "Au": (0.83, 0.66, 0.28), "Cu": (0.78, 0.49, 0.32), "O":  (0.80, 0.42, 0.34),
        "S":  (0.82, 0.68, 0.28), "Si": (0.33, 0.42, 0.56), "Mg": (0.84, 0.59, 0.27),
        "Ge": (0.46, 0.54, 0.64), "Ti": (0.32, 0.52, 0.72), "Mn": (0.56, 0.36, 0.68),
        "La": (0.82, 0.63, 0.28), "Pb": (0.36, 0.40, 0.48), "In": (0.42, 0.52, 0.74),
        "P":  (0.76, 0.46, 0.68), "Sc": (0.83, 0.61, 0.26), "N":  (0.54, 0.35, 0.72),
        "Ca": (0.35, 0.52, 0.70),
    }
    if _sym in overrides:
        ELEMENT_RGB[_sym] = overrides[_sym]
    else:
        hue = GROUP_HUE[_grp]
        sat = 0.52 if _grp in (1, 2, 3, 15, 16, 17) else 0.44
        light = max(0.36, min(0.68, 0.40 + 0.055 * (_per - 2)))
        ELEMENT_RGB[_sym] = _hsl_rgb(hue, sat, light)

ELECTRONEG = {
    "Cs": 0.79, "K": 0.82, "Ba": 0.89, "Na": 0.93, "Sr": 0.95, "Ca": 1.00,
    "Li": 0.98, "La": 1.10, "Y": 1.22, "Hf": 1.30, "Mg": 1.31, "Zr": 1.33,
    "Sc": 1.36, "Ta": 1.50, "Ti": 1.54, "Mn": 1.55, "Be": 1.57, "Nb": 1.60,
    "Al": 1.61, "Tl": 1.62, "V": 1.63, "Zn": 1.65, "Cr": 1.66, "Cd": 1.69,
    "In": 1.78, "Ga": 1.81, "Fe": 1.83, "Co": 1.88, "Tc": 1.90, "Si": 1.90,
    "Cu": 1.90, "Ni": 1.91, "Ag": 1.93, "Sn": 1.96, "Hg": 2.00, "Ge": 2.01,
    "Bi": 2.02, "B": 2.04, "Sb": 2.05, "Te": 2.10, "Mo": 2.16, "P": 2.19,
    "H": 2.20, "Ru": 2.20, "Os": 2.20, "Pd": 2.20, "As": 2.18, "Rh": 2.28,
    "Pt": 2.28, "Pb": 2.33, "W": 2.36, "Au": 2.54, "C": 2.55, "Se": 2.55,
    "S": 2.58, "I": 2.66, "Br": 2.96, "N": 3.04, "Cl": 3.16, "O": 3.44, "F": 3.98,
}
SUBSCRIPTS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

def format_formula(atoms_spec: list[tuple[str, float, float, float]]) -> str:
    counts: dict[str, int] = {}
    for sym, *_ in atoms_spec:
        counts[sym] = counts.get(sym, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (ELECTRONEG.get(kv[0], 2.0), kv[0]))
    return "".join(sym + (str(cnt).translate(SUBSCRIPTS) if cnt > 1 else "") for sym, cnt in ordered)

# ---------------------------------------------------------------------------
# Strict 3-Role Typography & 3x Supersampled Vector Helper
# ---------------------------------------------------------------------------
FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}

def get_font(style: str, size: int) -> ImageFont.FreeTypeFont:
    key = (style, size)
    if key in FONT_CACHE:
        return FONT_CACHE[key]
    paths = {
        "bold":     r"C:\Windows\Fonts\segoeuib.ttf",
        "semibold": r"C:\Windows\Fonts\seguisb.ttf",
        "regular":  r"C:\Windows\Fonts\segoeui.ttf",
        "mono":     r"C:\Windows\Fonts\consola.ttf",
        "monob":    r"C:\Windows\Fonts\consolab.ttf",
    }
    p = paths.get(style, r"C:\Windows\Fonts\segoeui.ttf")
    if not os.path.exists(p):
        p = r"C:\Windows\Fonts\segoeuib.ttf" if "b" in style else r"C:\Windows\Fonts\segoeui.ttf"
    f = ImageFont.truetype(p, size)
    FONT_CACHE[key] = f
    return f

class SSCanvas:
    """3x supersampled vector-sharp shape layer (downsampled via LANCZOS; text stays 1x)."""
    def __init__(self, w: int, h: int, scale: int = 3) -> None:
        self.w, self.h, self.s = w, h, scale
        self.im = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
        self.dr = ImageDraw.Draw(self.im)

    def ellipse(self, cx: float, cy: float, r: float, fill=None, outline=None, width: float = 1.0) -> None:
        s = self.s
        self.dr.ellipse([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s],
                        fill=fill, outline=outline, width=max(1, int(round(width * s))))

    def line(self, p0: tuple[float, float], p1: tuple[float, float], fill, width: float = 1.0) -> None:
        s = self.s
        self.dr.line([(p0[0] * s, p0[1] * s), (p1[0] * s, p1[1] * s)],
                     fill=fill, width=max(1, int(round(width * s))))

    def polygon(self, pts: list[tuple[float, float]], fill) -> None:
        s = self.s
        self.dr.polygon([(px * s, py * s) for px, py in pts], fill=fill)

    def dashed_line(self, p0: tuple[float, float], p1: tuple[float, float],
                    fill, width: float = 2.0, dash: float = 8.0, gap: float = 7.0) -> None:
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            return
        ux, uy = dx / dist, dy / dist
        pos = 0.0
        while pos < dist:
            e = min(pos + dash, dist)
            self.line((p0[0] + ux * pos, p0[1] + uy * pos), (p0[0] + ux * e, p0[1] + uy * e), fill, width)
            pos += dash + gap

    def rounded_rect(self, rect: tuple[float, float, float, float], radius: float,
                     fill=None, outline=None, width: float = 1.0) -> None:
        s = self.s
        self.dr.rounded_rectangle([rect[0] * s, rect[1] * s, rect[2] * s, rect[3] * s],
                                  radius=radius * s, fill=fill, outline=outline,
                                  width=max(1, int(round(width * s))))

    def finish(self) -> Image.Image:
        return self.im.resize((self.w, self.h), Image.Resampling.LANCZOS)

# ---------------------------------------------------------------------------
# Crystallographic Expansion & Studio 3D Crystal Renderer (2.5x Sculptural!)
# ---------------------------------------------------------------------------
@dataclass
class CrystalStruct:
    cid: int
    lattice: str
    a: float
    formula: str
    elements_key: tuple[str, ...]
    basis: list[tuple[str, float, float, float]]
    syms: list[str]
    coords: np.ndarray
    colors: np.ndarray
    radii: np.ndarray
    bonds: np.ndarray

CUBE_CORNERS = np.array([
    [-0.5, -0.5, -0.5], [ 0.5, -0.5, -0.5], [ 0.5,  0.5, -0.5], [-0.5,  0.5, -0.5],
    [-0.5, -0.5,  0.5], [ 0.5, -0.5,  0.5], [ 0.5,  0.5,  0.5], [-0.5,  0.5,  0.5],
], dtype=np.float32)

CUBE_EDGES = [
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
]

FCC_SHIFTS = [(0.0, 0.0, 0.0), (0.0, 0.5, 0.5), (0.5, 0.0, 0.5), (0.5, 0.5, 0.0)]

def expand_crystal(cid: int, lattice: str, a: float, basis: list[tuple[str, float, float, float]]) -> CrystalStruct:
    pts: list[tuple[str, float, float, float]] = []
    shifts = FCC_SHIFTS if lattice == "fcc" else [(0.0, 0.0, 0.0)]

    raw_unit = []
    for sym, x, y, z in basis:
        for sx, sy, sz in shifts:
            nx, ny, nz = (x + sx) % 1.0, (y + sy) % 1.0, (z + sz) % 1.0
            if nx > 0.999: nx = 0.0
            if ny > 0.999: ny = 0.0
            if nz > 0.999: nz = 0.0
            raw_unit.append((sym, nx, ny, nz))

    for sym, x, y, z in raw_unit:
        xs = [0.0, 1.0] if x < 1e-3 else [x]
        ys = [0.0, 1.0] if y < 1e-3 else [y]
        zs = [0.0, 1.0] if z < 1e-3 else [z]
        for xx in xs:
            for yy in ys:
                for zz in zs:
                    if not any(abs(xx - p[1]) < 1e-3 and abs(yy - p[2]) < 1e-3 and abs(zz - p[3]) < 1e-3 for p in pts):
                        pts.append((sym, xx, yy, zz))

    syms = [p[0] for p in pts]
    coords = np.array([[p[1] - 0.5, p[2] - 0.5, p[3] - 0.5] for p in pts], dtype=np.float32)
    colors = np.array([ELEMENT_RGB.get(p[0], (0.5, 0.55, 0.65)) for p in pts], dtype=np.float32)
    radii = np.array([ELEMENT_RAD.get(p[0], 0.145) for p in pts], dtype=np.float32)

    dists = np.linalg.norm(coords[:, None, :] - coords[None, :, :], axis=-1)
    has_quarter = any(abs(p[1] - 0.25) < 0.02 or abs(p[1] - 0.75) < 0.02 for p in basis)
    if lattice == "sc" and len(basis) == 2:
        d_lo, d_hi = 0.80, 0.92
    elif lattice == "sc" and len(basis) == 5:
        d_lo, d_hi = 0.45, 0.55
    elif lattice == "fcc" and has_quarter:
        d_lo, d_hi = 0.38, 0.48
    else:
        d_lo, d_hi = 0.45, 0.55

    bi, bj = np.where((dists > d_lo) & (dists < d_hi))
    mask = bi < bj
    bonds = np.stack([bi[mask], bj[mask]], axis=-1).astype(np.int32) if np.any(mask) else np.zeros((0, 2), dtype=np.int32)

    return CrystalStruct(
        cid=cid, lattice=lattice, a=a, formula=format_formula(basis),
        elements_key=tuple(sorted(set(syms))),
        basis=basis, syms=syms, coords=coords, colors=colors, radii=radii, bonds=bonds,
    )

def build_element_swap_crystal(
    c_scn: CrystalStruct, c_scc: CrystalStruct, swap_t: float
) -> tuple[CrystalStruct, np.ndarray]:
    """Smoothly transform rocksalt ScN -> ScC (N -> C neighbour swap) with a clean diagonal
    wave across the 13 anion sites — identical 27-atom geometry, ZERO atom-count jump!"""
    colors = c_scn.colors.copy()
    radii = c_scn.radii.copy()
    glow_w = np.zeros(len(colors), dtype=np.float32)
    col_n = np.array(ELEMENT_RGB["N"], dtype=np.float32)
    col_c = np.array(ELEMENT_RGB["C"], dtype=np.float32)

    # Diagonal wave sweeps smoothly left-to-right across the crystal as N turns into C!
    for i, sym in enumerate(c_scn.syms):
        if sym == "N":
            pos_u = (float(c_scn.coords[i, 0]) + 0.5) * 0.45 + (float(c_scn.coords[i, 1]) + 0.5) * 0.35
            local = ease_in_out_cubic((swap_t - pos_u * 0.32) / 0.68)
            colors[i] = col_n * (1.0 - local) + col_c * local
            glow_w[i] = math.sin(math.pi * local)

    cs = CrystalStruct(
        cid=c_scc.cid, lattice=c_scn.lattice,
        a=c_scn.a + (c_scc.a - c_scn.a) * ease_in_out_cubic(swap_t),
        formula="ScC" if swap_t >= 0.5 else "ScN",
        elements_key=c_scc.elements_key, basis=c_scc.basis, syms=c_scc.syms,
        coords=c_scn.coords, colors=colors, radii=radii, bonds=c_scn.bonds,
    )
    return cs, glow_w


_SHADOW_CACHE: dict[int, np.ndarray] = {}

def _get_shadow_mask(size: int) -> np.ndarray:
    if size in _SHADOW_CACHE:
        return _SHADOW_CACHE[size]
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    d2 = ((xx - size * 0.50) / (size * 0.36)) ** 2 + ((yy - size * 0.875) / (size * 0.068)) ** 2
    _SHADOW_CACHE[size] = (np.exp(-2.0 * d2) * 0.145).astype(np.float32)
    return _SHADOW_CACHE[size]

def _draw_aa_segment(buf_rgb: np.ndarray, buf_a: np.ndarray,
                     x0: float, y0: float, x1: float, y1: float,
                     width: float, col: tuple[float, float, float], alpha: float) -> None:
    H_b, W_b = buf_a.shape
    pad = int(math.ceil(width)) + 2
    minx, maxx = max(0, int(math.floor(min(x0, x1))) - pad), min(W_b - 1, int(math.ceil(max(x0, x1))) + pad)
    miny, maxy = max(0, int(math.floor(min(y0, y1))) - pad), min(H_b - 1, int(math.ceil(max(y0, y1))) + pad)
    if minx > maxx or miny > maxy:
        return
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    if l2 < 1e-6:
        return
    xs = np.arange(minx, maxx + 1, dtype=np.float32)[None, :]
    ys = np.arange(miny, maxy + 1, dtype=np.float32)[:, None]
    t = np.clip(((xs - x0) * dx + (ys - y0) * dy) / l2, 0.0, 1.0)
    dist = np.hypot(xs - (x0 + t * dx), ys - (y0 + t * dy))
    a = (np.clip(width * 0.5 + 0.65 - dist, 0.0, 1.3) / 1.3) * alpha
    if not np.any(a > 1e-4):
        return
    dst_rgb, dst_a = buf_rgb[miny:maxy+1, minx:maxx+1], buf_a[miny:maxy+1, minx:maxx+1]
    out_a = a + dst_a * (1.0 - a)
    safe_a = np.where(out_a > 1e-6, out_a, 1.0)
    c_arr = np.array(col, dtype=np.float32)[None, None, :]
    buf_rgb[miny:maxy+1, minx:maxx+1] = (c_arr * a[..., None] + dst_rgb * (dst_a * (1.0 - a))[..., None]) / safe_a[..., None]
    buf_a[miny:maxy+1, minx:maxx+1] = out_a

def _draw_shaded_bond(buf_rgb: np.ndarray, buf_a: np.ndarray,
                      x0: float, y0: float, x1: float, y1: float,
                      r_px: float, col0: np.ndarray, col1: np.ndarray,
                      fog: float, alpha_scale: float = 1.0) -> None:
    H_b, W_b = buf_a.shape
    pad = int(math.ceil(r_px)) + 2
    minx, maxx = max(0, int(math.floor(min(x0, x1))) - pad), min(W_b - 1, int(math.ceil(max(x0, x1))) + pad)
    miny, maxy = max(0, int(math.floor(min(y0, y1))) - pad), min(H_b - 1, int(math.ceil(max(y0, y1))) + pad)
    if minx > maxx or miny > maxy:
        return
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    if l2 < 1.0:
        return
    inv_l = 1.0 / math.sqrt(l2)
    nx_p, ny_p = -dy * inv_l, dx * inv_l
    xs = np.arange(minx, maxx + 1, dtype=np.float32)[None, :]
    ys = np.arange(miny, maxy + 1, dtype=np.float32)[:, None]
    t = ((xs - x0) * dx + (ys - y0) * dy) / l2
    mask_t = (t >= 0.0) & (t <= 1.0)
    t_c = np.clip(t, 0.0, 1.0)
    signed_d = (xs - (x0 + t_c * dx)) * nx_p + (ys - (y0 + t_c * dy)) * ny_p
    cov = np.where(mask_t, np.clip(r_px + 0.65 - np.abs(signed_d), 0.0, 1.3) / 1.3, 0.0) * alpha_scale
    if not np.any(cov > 1e-4):
        return
    u = np.clip(signed_d / max(r_px, 1e-3), -1.0, 1.0)
    nz = np.sqrt(np.maximum(0.0, 1.0 - u * u))
    light_side = np.clip(-0.48 * (nx_p * u) - 0.65 * (ny_p * u) + 0.72 * nz, 0.0, 1.0)
    spec = np.power(np.clip(-0.32 * (nx_p * u) - 0.50 * (ny_p * u) + 0.80 * nz, 0.0, 1.0), 14.0) * 0.34
    shade = 0.56 + 0.48 * light_side
    stem = np.array([0.78, 0.81, 0.86], dtype=np.float32)
    c0, c1 = col0 * 0.52 + stem * 0.48, col1 * 0.52 + stem * 0.48
    blend = np.clip((t_c - 0.42) / 0.16, 0.0, 1.0)[..., None]
    rgb = np.clip((c0[None, None, :] * (1.0 - blend) + c1[None, None, :] * blend) * shade[..., None] + spec[..., None], 0.0, 1.0)
    if fog > 0.0:
        rgb = rgb * (1.0 - fog) + np.array([0.96, 0.97, 0.99], dtype=np.float32)[None, None, :] * fog
    dst_rgb, dst_a = buf_rgb[miny:maxy+1, minx:maxx+1], buf_a[miny:maxy+1, minx:maxx+1]
    out_a = cov + dst_a * (1.0 - cov)
    safe_a = np.where(out_a > 1e-6, out_a, 1.0)
    buf_rgb[miny:maxy+1, minx:maxx+1] = (rgb * cov[..., None] + dst_rgb * (dst_a * (1.0 - cov))[..., None]) / safe_a[..., None]
    buf_a[miny:maxy+1, minx:maxx+1] = out_a

def _draw_studio_sphere(buf_rgb: np.ndarray, buf_a: np.ndarray,
                        cx: float, cy: float, r_px: float,
                        col: np.ndarray, fog: float,
                        swap_glow: float = 0.0, alpha_scale: float = 1.0) -> None:
    H_b, W_b = buf_a.shape
    pad = (int(math.ceil(r_px * 1.65)) + 6) if swap_glow > 0.01 else (int(math.ceil(r_px)) + 2)
    minx, maxx = max(0, int(math.floor(cx)) - pad), min(W_b - 1, int(math.ceil(cx)) + pad)
    miny, maxy = max(0, int(math.floor(cy)) - pad), min(H_b - 1, int(math.ceil(cy)) + pad)
    if minx > maxx or miny > maxy:
        return
    xs = (np.arange(minx, maxx + 1, dtype=np.float32)[None, :] - cx) / max(r_px, 1e-3)
    ys = (np.arange(miny, maxy + 1, dtype=np.float32)[:, None] - cy) / max(r_px, 1e-3)
    r2 = xs * xs + ys * ys
    r = np.sqrt(r2)
    cov = (np.clip((1.0 - r) * r_px + 0.65, 0.0, 1.3) / 1.3) * alpha_scale
    cov_ring = np.where(r > 0.96, np.exp(-((r - 1.18) / 0.22) ** 2) * 0.44 * swap_glow, 0.0) if swap_glow > 0.01 else None
    if not np.any(cov > 1e-4) and (cov_ring is None or not np.any(cov_ring > 1e-4)):
        return
    nz = np.sqrt(np.maximum(0.0, 1.0 - np.minimum(r2, 1.0)))
    ndotl = np.clip(-0.42 * xs - 0.58 * ys + 0.70 * nz, 0.0, 1.0)
    bounce = np.clip(0.28 * xs + 0.65 * ys + 0.20 * nz, 0.0, 1.0)
    ndoth = np.clip(-0.26 * xs - 0.38 * ys + 0.888 * nz, 0.0, 1.0)
    spec = np.power(ndoth, 14.0) * 0.34 + np.power(ndoth, 58.0) * 0.44
    fresnel = np.power(1.0 - nz, 2.8) * 0.26

    rgb = col[None, None, :] * (0.38 + 0.68 * np.power(ndotl, 0.90))[..., None]
    rgb += np.array([0.96, 0.97, 1.0], dtype=np.float32)[None, None, :] * (bounce * 0.16 + fresnel * 0.35)[..., None]
    rgb += np.array([1.0, 0.995, 0.985], dtype=np.float32)[None, None, :] * spec[..., None]
    rgb *= (1.0 - np.clip((r - 0.86) / 0.14, 0.0, 1.0) * 0.14)[..., None]
    if swap_glow > 0.01:
        rgb = rgb * (1.0 - 0.20 * swap_glow) + np.array([0.88, 0.20, 0.36], dtype=np.float32)[None, None, :] * (0.20 * swap_glow)
    rgb = np.clip(rgb, 0.0, 1.0)
    if fog > 0.0:
        rgb = rgb * (1.0 - fog) + np.array([0.965, 0.975, 0.99], dtype=np.float32)[None, None, :] * fog

    dst_rgb, dst_a = buf_rgb[miny:maxy+1, minx:maxx+1], buf_a[miny:maxy+1, minx:maxx+1]
    if cov_ring is not None:
        ring_col = np.array([0.88, 0.20, 0.36], dtype=np.float32)[None, None, :]
        out_a0 = cov_ring + dst_a * (1.0 - cov_ring)
        safe_a0 = np.where(out_a0 > 1e-6, out_a0, 1.0)
        dst_rgb = (ring_col * cov_ring[..., None] + dst_rgb * (dst_a * (1.0 - cov_ring))[..., None]) / safe_a0[..., None]
        dst_a = out_a0
    out_a = cov + dst_a * (1.0 - cov)
    safe_a = np.where(out_a > 1e-6, out_a, 1.0)
    buf_rgb[miny:maxy+1, minx:maxx+1] = (rgb * cov[..., None] + dst_rgb * (dst_a * (1.0 - cov))[..., None]) / safe_a[..., None]
    buf_a[miny:maxy+1, minx:maxx+1] = out_a

def render_crystal_rgba(cs: CrystalStruct, size: int, yaw: float,
                        elev_deg: float = 24.0, scale: float = 1.0,
                        swap_weights: np.ndarray | None = None,
                        show_shadow: bool = True,
                        wire_alpha: float = 1.0) -> Image.Image:
    buf_rgb = np.zeros((size, size, 3), dtype=np.float32)
    buf_a = np.zeros((size, size), dtype=np.float32)
    if show_shadow:
        buf_rgb[:] = np.array([0.28, 0.34, 0.44], dtype=np.float32)
        buf_a[:] = _get_shadow_mask(size)

    cyaw, syaw = math.cos(yaw), math.sin(yaw)
    cel, sel = math.cos(math.radians(elev_deg)), math.sin(math.radians(elev_deg))
    R = np.array([[1, 0, 0], [0, cel, -sel], [0, sel, cel]], dtype=np.float32) @ \
        np.array([[cyaw, 0, syaw], [0, 1, 0], [-syaw, 0, cyaw]], dtype=np.float32)

    cam_dist = 4.65
    fov_scale = size * 0.48 * 4.705 * 0.72 * scale
    cx0, cy0 = size * 0.50, size * 0.465

    def project(pts3: np.ndarray):
        p = pts3 @ R.T
        persp = fov_scale / (cam_dist - p[:, 2])
        return cx0 + p[:, 0] * persp, cy0 - p[:, 1] * persp, p[:, 2], persp

    ux, uy, uz, _ = project(CUBE_CORNERS)
    ax, ay, az, apersp = project(cs.coords)

    prims: list[tuple[float, int, int, int]] = []
    if wire_alpha > 0.01:
        for i, j in CUBE_EDGES:
            prims.append((0.5 * (uz[i] + uz[j]) - 0.025, 0, i, j))
    for k in range(len(cs.bonds)):
        i, j = int(cs.bonds[k, 0]), int(cs.bonds[k, 1])
        prims.append((0.5 * (az[i] + az[j]) - 0.015, 1, i, j))
    for i in range(len(cs.coords)):
        prims.append((float(az[i]), 3, i, 0))
    prims.sort(key=lambda item: item[0])

    wire_w = max(1.5, size * 0.0072)
    wire_col = (0.76, 0.81, 0.87)

    for z_val, kind, i, j in prims:
        fog = clamp((0.35 - z_val) / 1.45, 0.0, 0.14)
        if kind == 0:
            _draw_aa_segment(buf_rgb, buf_a, ux[i], uy[i], ux[j], uy[j], wire_w, wire_col,
                             (0.42 if z_val >= 0.0 else 0.22) * wire_alpha)
        elif kind == 1:
            _draw_shaded_bond(buf_rgb, buf_a, ax[i], ay[i], ax[j], ay[j],
                              0.032 * 0.5 * (apersp[i] + apersp[j]), cs.colors[i], cs.colors[j], fog)
        else:
            sg = float(swap_weights[i]) if swap_weights is not None else 0.0
            r_sc = 1.0 + 0.10 * sg
            _draw_studio_sphere(buf_rgb, buf_a, ax[i], ay[i], float(cs.radii[i] * r_sc * apersp[i]),
                                cs.colors[i], fog, swap_glow=sg)

    rgba = np.empty((size, size, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(buf_rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    rgba[..., 3] = np.clip(buf_a * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")

# ---------------------------------------------------------------------------
# Data Loading (Live from site/data.js, site/traces.js & private/v1/inputs.csv)
# ---------------------------------------------------------------------------
def load_story_data() -> tuple[dict[str, Any], dict[int, CrystalStruct], dict[str, list[int]]]:
    d = json.loads(re.search(r"=\s*(\{.*\})\s*;?\s*$", DATA_JS.read_text(encoding="utf-8"), re.S).group(1))
    tr = json.loads(re.search(r"=\s*(\{.*\})\s*;?\s*$", TRACES_JS.read_text(encoding="utf-8"), re.S).group(1))

    # Extract all real crystal-32 qe_run IDs for Top 4 models directly from site/traces.js
    c32_runs: dict[str, list[int]] = {}
    for entry in tr["crystal-32"]:
        mid = entry["model_id"]
        if mid in TOP4_IDS:
            ids: list[int] = []
            for s in entry["steps"]:
                for c in s.get("calls", []):
                    if c.get("fn") == "qe_run":
                        m_id = re.search(r"#(\d+)", c.get("summary", ""))
                        if m_id:
                            ids.append(int(m_id.group(1)))
            c32_runs[mid] = ids

    needed: set[int] = {830, 1005, 191, 1087, 1136}
    for ids in c32_runs.values():
        needed.update(ids)

    crystals: dict[int, CrystalStruct] = {}
    with INPUTS_CSV.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            cid = int(r["id"])
            if cid in needed:
                basis = []
                for part in r["atoms"].split(";"):
                    toks = part.strip().split()
                    if len(toks) == 4:
                        basis.append((toks[0], float(toks[1]), float(toks[2]), float(toks[3])))
                crystals[cid] = expand_crystal(cid, r["lattice"].strip(), float(r["a_angstrom"]), basis)
    return d, crystals, c32_runs

# ---------------------------------------------------------------------------
# Calm Stereo Crystalline Audio (48kHz WAV, normalized cleanly to -3.4 dB)
# ---------------------------------------------------------------------------
def synthesize_audio(wav_path: Path) -> None:
    sr = 48000
    n_samples = int(math.ceil((TOTAL_DUR + 0.5) * sr))
    left = np.zeros(n_samples, dtype=np.float32)
    right = np.zeros(n_samples, dtype=np.float32)

    def mix(t0: float, sig: np.ndarray, pan: float = 0.0, gain: float = 1.0) -> None:
        i0 = int(t0 * sr)
        if i0 < 0 or i0 >= n_samples:
            return
        i1 = min(n_samples, i0 + len(sig))
        seg = sig[: i1 - i0] * gain
        left[i0:i1] += seg * math.sqrt(0.5 * (1.0 - pan))
        right[i0:i1] += seg * math.sqrt(0.5 * (1.0 + pan))

    def bell(freq: float, dur: float, decay: float = 3.8) -> np.ndarray:
        tt = np.arange(int(dur * sr), dtype=np.float32) / sr
        env = (1.0 - np.exp(-tt * 220.0)) * np.exp(-tt * decay)
        sig = (
            0.72 * np.sin(2 * math.pi * freq * tt)
            + 0.21 * np.sin(2 * math.pi * freq * 2.0 * tt) * np.exp(-tt * decay * 1.4)
            + 0.07 * np.sin(2 * math.pi * freq * 3.01 * tt) * np.exp(-tt * decay * 2.4)
        )
        return (sig * env).astype(np.float32)

    def soft_whoosh(dur: float = 0.55, f0: float = 200.0, f1: float = 340.0) -> np.ndarray:
        rng = np.random.default_rng(19)
        n = int(dur * sr)
        tt = np.arange(n, dtype=np.float32) / sr
        noise = np.convolve(rng.standard_normal(n).astype(np.float32), np.ones(60, dtype=np.float32) / 60.0, mode="same")
        env = np.sin(math.pi * tt / dur) ** 1.7
        tone = 0.22 * np.sin(2 * math.pi * (f0 + (f1 - f0) * tt / dur) * tt)
        return ((noise * 0.42 + tone) * env).astype(np.float32)

    def soft_thud(dur: float = 0.24) -> np.ndarray:
        tt = np.arange(int(dur * sr), dtype=np.float32) / sr
        f = 112.0 * np.exp(-tt * 4.5) + 56.0
        env = (1.0 - np.exp(-tt * 160.0)) * np.exp(-tt * 11.5)
        return (np.sin(2 * math.pi * np.cumsum(f) / sr) * env).astype(np.float32)

    def soft_tick(freq: float = 420.0) -> np.ndarray:
        tt = np.arange(int(0.08 * sr), dtype=np.float32) / sr
        env = (1.0 - np.exp(-tt * 350.0)) * np.exp(-tt * 42.0)
        return (np.sin(2 * math.pi * freq * tt) * env).astype(np.float32)

    # Scene 1 (0.00 - 4.50s): Choreographed Hook
    mix(0.05, bell(523.25, 1.2, 2.8), 0.0, 0.20)
    mix(1.15, soft_whoosh(0.60, 200, 320), 0.0, 0.20)
    mix(1.85, bell(659.25, 1.0, 3.6), 0.15, 0.16)

    # Scene 1B (4.50 - 6.25s): Solo Stakes Beat ("It only gets 8 guesses.")
    mix(4.60, bell(440.0, 0.9, 3.5), 0.0, 0.16)

    # Scene 2 (6.25 - 14.25s): LaMnO3 2-Column Feedback + Bold Compression
    mix(6.30, soft_whoosh(0.45, 220, 300), 0.0, 0.18)
    mix(7.05, soft_thud(0.22), 0.0, 0.26)               # Guess 1 red mismatch lands
    mix(9.55, soft_whoosh(1.25, 320, 200), 0.0, 0.24)   # Bold arrow compression
    for f, p, g in [(523.25, -0.25, 0.26), (659.25, 0.25, 0.24), (783.99, 0.0, 0.22), (1046.5, 0.0, 0.16)]:
        mix(11.20, bell(f, 1.3, 2.8), p, g)             # Exact match Guess 2

    # Scene 3 (14.25 - 19.30s): "First: a textbook material." (1.60s) -> CaS 4/4 Guess 1
    mix(14.35, bell(493.88, 0.85, 3.6), 0.0, 0.16)
    mix(15.90, soft_whoosh(0.45, 220, 310), 0.0, 0.18)
    for idx, (f, p) in enumerate([(523.25, -0.35), (659.25, 0.35), (783.99, -0.25), (987.77, 0.25)]):
        mix(16.73 + idx * 0.07, bell(f, 1.2, 3.2), p, 0.24)

    # Scene 4 (19.30 - 22.90s): Element Swap (ScN -> ScC)
    mix(19.40, soft_whoosh(0.55, 240, 360), 0.0, 0.20)
    mix(20.10, bell(440.0, 1.3, 2.8), -0.2, 0.22)
    mix(20.90, bell(587.33, 1.4, 2.5), 0.2, 0.24)

    # Scene 5 (22.90 - 35.80s): ScC Showdown — explicit miss cues on EVERY wrong guess!
    mix(24.00, soft_thud(0.22), 0.0, 0.26)              # Guess 1 WRONG (all 4)
    mix(24.70, soft_whoosh(0.65, 220, 340), 0.18, 0.22) # Zoom into Opus 5.6 (TR)
    mix(28.45, soft_whoosh(0.55, 320, 220), 0.0, 0.18)  # Zoom out
    # Opus 5.6 solves FIRST on Guess 2! (dt=6.15 -> t=29.05s)
    for f, p, g in [(523.25, 0.30, 0.26), (659.25, 0.25, 0.24), (783.99, 0.20, 0.22)]:
        mix(29.05, bell(f, 1.2, 3.0), p, g)
    mix(29.45, soft_thud(0.20), -0.15, 0.22)            # Guess 2 WRONG (Fable, Neon, Astra)
    # Fable 5.2 solves SECOND on Guess 3! (dt=7.35 -> t=30.25s)
    for f, p, g in [(587.33, -0.30, 0.25), (783.99, -0.20, 0.24), (1046.5, -0.10, 0.20)]:
        mix(30.25, bell(f, 1.2, 3.0), p, g)
    mix(30.65, soft_thud(0.20), 0.0, 0.22)              # Guess 3 WRONG (Neon, Astra)
    # Crisp rhythmic miss thuds for Guesses 4, 5, 6, 7 (Neon & Astra)
    for step_i in range(4):
        ts = 22.90 + 8.55 + step_i * 0.44 + 0.16
        mix(ts, soft_thud(0.16), 0.0, 0.20)
        mix(ts, soft_tick(330.0 + step_i * 18.0), 0.0, 0.12)
    # 2 spaced crimson 8/8 final thuds for Neon & Astra
    mix(33.55, soft_thud(0.26), -0.32, 0.30)
    mix(33.75, soft_thud(0.26), 0.32, 0.30)

    # Scene 6 (35.80 - 45.00s): Solo "Across all 50 materials" (1.65s) -> 6-Model Chart Reveal
    mix(35.90, bell(440.0, 1.0, 3.2), 0.0, 0.18)
    mix(37.25, soft_whoosh(0.60, 220, 320), 0.0, 0.18)
    for i, (f, p) in enumerate([(440.0, -0.3), (523.25, -0.15), (587.33, 0.0), (659.25, 0.15), (783.99, 0.25), (987.77, 0.3)]):
        mix(37.75 + i * 0.07, bell(f, 0.80, 4.2), p, 0.17)
    mix(39.15, soft_whoosh(1.10, 380, 190), 0.0, 0.20)
    for f, p, g in [(261.63, 0.0, 0.26), (392.0, -0.25, 0.22), (523.25, 0.25, 0.24),
                    (659.25, -0.35, 0.20), (783.99, 0.35, 0.18), (1174.66, 0.0, 0.14)]:
        mix(40.45, bell(f, 3.8, 1.30), p, g)

    raw = np.stack([left, right], axis=-1)
    peak = float(np.max(np.abs(raw)))
    if peak > 1e-6:
        raw = raw * (0.90 / peak)
    stereo = np.tanh(raw * 1.08) * 0.90
    pcm = np.clip(stereo * 32767.0, -32767, 32767).astype(np.int16)
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

# ---------------------------------------------------------------------------
# Pre-rendered UI Primitives & Dithered Glows
# ---------------------------------------------------------------------------
def make_studio_bg() -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rad = np.clip(np.hypot((xx - W * 0.5) / (W * 0.65), (yy - H * 0.32) / (H * 0.65)), 0.0, 1.3)
    rng = np.random.default_rng(12345)
    dither = rng.uniform(-0.45, 0.45, size=(H, W, 1)).astype(np.float32)
    base = np.array([250.5, 251.5, 253.8], dtype=np.float32) - rad[..., None] * np.array([7.5, 6.8, 5.5], dtype=np.float32)
    return Image.fromarray(np.clip(base + dither, 0, 255).astype(np.uint8), mode="RGB")

def make_aa_card(w: int, h: int, radius: int) -> Image.Image:
    ss = SSCanvas(w, h, scale=3)
    ss.rounded_rect((0.5, 0.5, w - 1.5, h - 1.5), radius=radius, fill=(255, 255, 255, 255))
    return ss.finish()

def make_aa_border(w: int, h: int, radius: int, col: tuple[int, int, int], bw: float = 2.8) -> Image.Image:
    ss = SSCanvas(w, h, scale=3)
    ss.rounded_rect((1.3, 1.3, w - 2.3, h - 2.3), radius=radius, fill=None, outline=(*col, 255), width=bw)
    return ss.finish()

def make_shadow(w: int, h: int, radius: int = 24, blur: int = 16, alpha: int = 20) -> Image.Image:
    pad = blur * 2 + 8
    im = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle([pad, pad + 5, pad + w, pad + h + 5], radius=radius, fill=(15, 23, 42, alpha))
    return im.filter(ImageFilter.GaussianBlur(blur))

def make_dithered_glow(w: int, h: int, radius: int, rgb: tuple[int, int, int], peak: float, base: float) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d2 = ((xx - w * 0.50) / (w * 0.56)) ** 2 + ((yy - h * 0.68) / (h * 0.46)) ** 2
    g = np.exp(-1.50 * d2) * peak + base
    rng = np.random.default_rng(rgb[0] * 31 + rgb[1])
    a_u8 = np.clip(g * 255.0 + rng.uniform(-0.6, 0.6, size=(h, w)).astype(np.float32), 0, 255).astype(np.uint8)
    ss_m = SSCanvas(w, h, scale=3)
    ss_m.rounded_rect((0.5, 0.5, w - 1.5, h - 1.5), radius=radius, fill=(255, 255, 255, 255))
    mask = np.array(ss_m.finish().getchannel("A"), dtype=np.float32) / 255.0
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = rgb
    rgba[..., 3] = np.clip(a_u8.astype(np.float32) * mask, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")

def make_dot_sprite(r: float, fill=None, outline=None, width: float = 2.0) -> Image.Image:
    sz = int(math.ceil((r + width + 3) * 2))
    ss = SSCanvas(sz, sz, scale=4)
    ss.ellipse(sz * 0.5, sz * 0.5, r, fill=fill, outline=outline, width=width)
    return ss.finish()

def make_badge_sprite(kind: str) -> Image.Image:
    sz = 38
    ss = SSCanvas(sz, sz, scale=4)
    c = sz * 0.5
    if kind == "check":
        ss.ellipse(c, c, 15.5, fill=(*EMERALD, 255))
        ss.line((c - 6.5, c + 0.5), (c - 1.8, c + 5.5), (255, 255, 255, 255), width=2.8)
        ss.line((c - 1.8, c + 5.5), (c + 7.2, c - 5.2), (255, 255, 255, 255), width=2.8)
    else:
        ss.ellipse(c, c, 15.5, fill=(*CRIMSON, 255))
        ss.line((c - 5.5, c - 5.5), (c + 5.5, c + 5.5), (255, 255, 255, 255), width=2.8)
        ss.line((c + 5.5, c - 5.5), (c - 5.5, c + 5.5), (255, 255, 255, 255), width=2.8)
    return ss.finish()

def make_pill_sprite(w: int, h: int, fill: tuple[int, int, int]) -> Image.Image:
    ss = SSCanvas(w, h, scale=3)
    ss.rounded_rect((0.5, 0.5, w - 1.5, h - 1.5), h * 0.5, fill=(*fill, 255))
    return ss.finish()

def make_bold_arrow_sprite(direction: int, col: tuple[int, int, int] = EMERALD_DEEP) -> Image.Image:
    """Chunky, super-clear studio inward compression arrow (direction = -1 points left, +1 points right)."""
    w, h = 96, 56
    ss = SSCanvas(w, h, scale=3)
    cy = h * 0.5
    if direction > 0:
        # Points right ->
        ss.line((8, cy), (62, cy), (*col, 255), width=8.5)
        ss.polygon([(54, cy - 18), (88, cy), (54, cy + 18)], fill=(*col, 255))
    else:
        # Points left <-
        ss.line((88, cy), (34, cy), (*col, 255), width=8.5)
        ss.polygon([(42, cy - 18), (8, cy), (42, cy + 18)], fill=(*col, 255))
    return ss.finish()

# ---------------------------------------------------------------------------
# Master Story Renderer Context (v4 — Cached Static Overlays for ~2x Speed!)
# ---------------------------------------------------------------------------
class StoryContext:
    def __init__(self) -> None:
        self.data, self.crystals, self.c32_runs = load_story_data()
        self.models_meta = {m["id"]: m for m in self.data["models"]}
        self.model_names = [self.models_meta[mid]["name"] for mid in TOP4_IDS]
        self.ml_main = float(self.data["baselines"]["ml_main"])
        self.bg = make_studio_bg()

        # Pre-rendered cards & glows
        tw, th = TARGET_RECT[2] - TARGET_RECT[0], TARGET_RECT[3] - TARGET_RECT[1]
        self.target_shadow = make_shadow(tw, th, 24, 16, 18)
        self.target_card = make_aa_card(tw, th, 24)
        self.target_border_green = make_aa_border(tw, th, 24, EMERALD_DEEP, 2.8)

        self.quad_shadow = make_shadow(QUAD_W, QUAD_H, 22, 14, 20)
        self.quad_card = make_aa_card(QUAD_W, QUAD_H, 22)
        self.quad_border_green = make_aa_border(QUAD_W, QUAD_H, 22, EMERALD_DEEP, 2.8)
        self.quad_border_red = make_aa_border(QUAD_W, QUAD_H, 22, CRIMSON, 2.6)
        self.quad_border_opus = make_aa_border(QUAD_W, QUAD_H, 22, MODEL_COLORS["opus-5-6"], 3.0)

        self.glow_green = make_dithered_glow(QUAD_W, QUAD_H, 22, EMERALD, 0.18, 0.045)
        self.glow_red = make_dithered_glow(QUAD_W, QUAD_H, 22, CRIMSON, 0.15, 0.036)
        self.glow_red_fail = make_dithered_glow(QUAD_W, QUAD_H, 22, CRIMSON, 0.19, 0.052)

        # Single-stage clean card for Scene 2 (LaMnO3 2-column comparison)
        self.stage_rect = (56, 62, 1024, 1288)
        sw, sh = self.stage_rect[2] - self.stage_rect[0], self.stage_rect[3] - self.stage_rect[1]
        self.stage_shadow = make_shadow(sw, sh, 28, 18, 20)
        self.stage_card = make_aa_card(sw, sh, 28)
        self.stage_border_green = make_aa_border(sw, sh, 28, EMERALD_DEEP, 3.0)
        self.stage_glow_green = make_dithered_glow(sw, sh, 28, EMERALD, 0.14, 0.030)

        # Cached static 3x supersampled overlays (zero per-frame 3240x4050 downsampling!)
        self.stage_pill_dark = make_pill_sprite(208, 54, (51, 65, 85))
        self.stage_pill_green = make_pill_sprite(240, 54, EMERALD)
        self.arrow_right = make_bold_arrow_sprite(+1, EMERALD_DEEP)
        self.arrow_left = make_bold_arrow_sprite(-1, EMERALD_DEEP)

        self.tbl_hdr_y = 690
        self.tbl_row_ys = [774, 854, 934, 1014]
        ss_tbl = SSCanvas(W, H, scale=2)
        ss_tbl.line((108, self.tbl_hdr_y + 28), (972, self.tbl_hdr_y + 28), (203, 213, 225, 255), width=2.2)
        for ry in self.tbl_row_ys[:-1]:
            ss_tbl.line((108, ry + 40), (972, ry + 40), (241, 245, 249, 255), width=1.6)
        ss_tbl.line((616, self.tbl_hdr_y - 16), (616, self.tbl_row_ys[-1] + 28), (226, 232, 240, 255), width=2.0)
        self.stage_table_lines = ss_tbl.finish()

        ss_hr = SSCanvas(W, 20, scale=2)
        ss_hr.line((150, 10), (930, 10), (*RULE_LIGHT, 235), width=2.0)
        self.hook_rule = ss_hr.finish()

        # Pre-rendered Opus 5.6 quote card + shadow for Scene 5 zoom!
        self.quote_w, self.quote_h = 952, 272
        self.quote_shadow = make_shadow(self.quote_w, self.quote_h, 28, 20, 36)
        ss_q = SSCanvas(self.quote_w, self.quote_h, scale=3)
        ss_q.rounded_rect((1.5, 1.5, self.quote_w - 2.5, self.quote_h - 2.5), 28,
                          fill=(255, 255, 255, 255),
                          outline=(*MODEL_COLORS["opus-5-6"], 240), width=3.2)
        ss_q.rounded_rect((44, 114, 52, 220), 4, fill=(*MODEL_COLORS["opus-5-6"], 225))
        self.quote_card_opus = ss_q.finish()

        # Sprites
        self.badge_check = make_badge_sprite("check")
        self.badge_cross = make_badge_sprite("cross")
        self.mini_check = self.badge_check.resize((26, 26), Image.Resampling.LANCZOS)
        self.mini_cross = self.badge_cross.resize((26, 26), Image.Resampling.LANCZOS)
        self.dot_miss = make_dot_sprite(6.2, fill=(*CRIMSON, 225))
        self.dot_fail = make_dot_sprite(6.2, fill=(*CRIMSON_DEEP, 245))
        self.dot_pending = make_dot_sprite(6.2, fill=(100, 116, 139, 210))
        self.dot_hit = make_dot_sprite(6.5, fill=(*EMERALD, 255))
        self.dot_unused = make_dot_sprite(5.8, fill=None, outline=(148, 163, 184, 185), width=1.8)
        self.model_dots = [make_dot_sprite(7.5, fill=(*MODEL_COLORS[mid], 255)) for mid in TOP4_IDS]

        self._cached_final_chart: Image.Image | None = None
        self._crystal_cache: dict[tuple[int, int, int, int], Image.Image] = {}

    def _get_crystal_img(self, cs: CrystalStruct, size: int, yaw: float, scale: float = 1.0) -> Image.Image:
        """Sub-pixel yaw/scale quantized crystal sprite cache (~4-5x faster at 60fps, identical visuals!)."""
        yq = int(round(yaw / 0.004))
        sq = int(round(scale / 0.004))
        key = (cs.cid, size, yq, sq)
        im = self._crystal_cache.get(key)
        if im is None:
            if len(self._crystal_cache) > 640:
                self._crystal_cache.clear()
            im = render_crystal_rgba(cs, size, yaw=yq * 0.004, elev_deg=24.0, scale=sq * 0.004)
            self._crystal_cache[key] = im
        return im

    def _paste(self, canvas: Image.Image, sp: Image.Image, cx: int, cy: int, alpha: float = 1.0) -> None:
        if alpha <= 0.01:
            return
        x, y = cx - sp.width // 2, cy - sp.height // 2
        if alpha >= 0.99:
            canvas.alpha_composite(sp, (x, y))
        else:
            c = sp.copy()
            c.putalpha(c.getchannel("A").point(lambda a: int(a * alpha)))
            canvas.alpha_composite(c, (x, y))

    def _paste_tl(self, canvas: Image.Image, sp: Image.Image, x: int, y: int, alpha: float = 1.0) -> None:
        if alpha <= 0.01:
            return
        if alpha >= 0.99:
            canvas.alpha_composite(sp, (x, y))
        else:
            c = sp.copy()
            c.putalpha(c.getchannel("A").point(lambda a: int(a * alpha)))
            canvas.alpha_composite(c, (x, y))

    def _draw_card(self, canvas: Image.Image, rect: tuple[int, int, int, int],
                   shadow: Image.Image, base: Image.Image, alpha: float = 1.0,
                   tint: Image.Image | None = None, tint_a: float = 0.0,
                   border: Image.Image | None = None, border_a: float = 0.0) -> None:
        if alpha <= 0.01:
            return
        x0, y0, x1, _ = rect
        spad = (shadow.width - (x1 - x0)) // 2
        self._paste_tl(canvas, shadow, x0 - spad, y0 - spad, alpha)
        self._paste_tl(canvas, base, x0, y0, alpha)
        if tint is not None and tint_a > 0.01:
            self._paste_tl(canvas, tint, x0, y0, clamp(tint_a * alpha))
        if border is not None and border_a > 0.01:
            self._paste_tl(canvas, border, x0, y0, clamp(border_a * alpha))

    def _draw_obs_pair(self, dr: ImageDraw.ImageDraw, x_anchor: int, y_top: int,
                       label: str, value: str, alpha: float = 1.0, align: str = "left") -> None:
        if alpha <= 0.01:
            return
        a = int(255 * alpha)
        anc = "la" if align == "left" else "ra"
        dr.text((x_anchor, y_top), label, font=get_font("semibold", 22), fill=(100, 116, 139, a), anchor=anc)
        dr.text((x_anchor, y_top + 28), value, font=get_font("monob", 34), fill=(*INK_DARK, a), anchor=anc)

    def _draw_dots(self, canvas: Image.Image, cx: int, y: int, cur_step: int,
                   locked: bool, failed: bool, pending: bool = False, alpha: float = 1.0) -> None:
        for k in range(8):
            dx = int(cx + (k - 3.5) * 28)
            if k + 1 < cur_step:
                sp = self.dot_miss
            elif k + 1 == cur_step:
                if locked:
                    sp = self.dot_hit
                elif failed:
                    sp = self.dot_fail
                elif pending:
                    sp = self.dot_pending
                else:
                    sp = self.dot_miss
            else:
                sp = self.dot_unused
            self._paste(canvas, sp, dx, y, alpha)

    def _render_solo_slate(self, dt: float, dur: float, text: str) -> Image.Image:
        canvas = self.bg.convert("RGBA")
        t_in = ease_out_cubic(dt / 0.22)
        t_out = 1.0 - ease_in_out_cubic((dt - (dur - 0.25)) / 0.25)
        al = t_in * t_out
        if al > 0.01:
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            dr = ImageDraw.Draw(ov)
            dy = int(round((1.0 - t_in) * 14))
            dr.text((540, 645 + dy), text, font=get_font("bold", 54), fill=(*INK_DARK, int(255 * al)), anchor="mm")
            canvas.alpha_composite(ov, (0, 0))
        return canvas.convert("RGB")

    # -----------------------------------------------------------------------
    # SCENE 1 (0.00 - 4.50s): CHOREOGRAPHED HOOK (Zero bottom clutter!)
    # -----------------------------------------------------------------------
    def render_scene1_hook(self, t: float) -> Image.Image:
        canvas = self.bg.convert("RGBA")
        yaw = calm_sway_yaw(t)
        hero = self.crystals[1005]  # LaMnO3 perovskite

        fade_out = 1.0 - ease_in_out_cubic((t - 4.00) / 0.50)

        p_lift = ease_in_out_cubic((t - 1.15) / 0.65)
        p_cryst = ease_out_cubic((t - 1.32) / 0.60) * fade_out
        p_nums = ease_out_cubic((t - 1.85) / 0.52) * fade_out

        if p_cryst > 0.01:
            c_dy = int(round((1.0 - ease_out_cubic((t - 1.32) / 0.60)) * 34))
            c_scale = 0.88 + 0.12 * ease_out_cubic((t - 1.32) / 0.60)
            c_img = self._get_crystal_img(hero, 500, yaw=yaw, scale=c_scale)
            self._paste(canvas, c_img, 540, 594 + c_dy, p_cryst)

        if p_nums > 0.01:
            self._paste_tl(canvas, self.hook_rule, 0, 898, p_nums)

        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov)

        hl_y = int(round(585.0 + (128.0 - 585.0) * p_lift))
        hl_a = int(255 * fade_out)
        f_h1 = get_font("bold", 54)
        dr.text((540, hl_y), "Can AI identify a hidden material", font=f_h1, fill=(*INK_DARK, hl_a), anchor="ma")
        dr.text((540, hl_y + 70), "from 4 numbers?", font=f_h1, fill=(*INK_DARK, hl_a), anchor="ma")

        if p_nums > 0.01:
            na = int(255 * p_nums)
            ndy = int(round((1.0 - ease_out_cubic((t - 1.85) / 0.52)) * 18))
            nums = [
                (310, 954 + ndy, "PRESSURE",   "+4.15 GPa"),
                (770, 954 + ndy, "MAGNETISM",  "6.11 μB"),
                (310, 1072 + ndy, "BAND GAP",   "0.00 eV"),
                (770, 1072 + ndy, "BAND WIDTH", "4.61 eV"),
            ]
            for xn, yn, lbl, val in nums:
                dr.text((xn, yn), lbl, font=get_font("semibold", 22), fill=(100, 116, 139, na), anchor="ma")
                dr.text((xn, yn + 28), val, font=get_font("monob", 38), fill=(*INK_DARK, na), anchor="ma")

        canvas.alpha_composite(ov, (0, 0))
        return canvas.convert("RGB")

    # -----------------------------------------------------------------------
    # SCENE 2 (5.65 - 13.65s): LaMnO3 2-COLUMN TABLE + BOLD COMPRESSION ARROWS
    # -----------------------------------------------------------------------
    def render_scene2_feedback(self, t: float) -> Image.Image:
        dt = t - T_STAKES_END  # 0.00 -> 8.00s
        canvas = self.bg.convert("RGBA")
        yaw = calm_sway_yaw(t)
        cs_stretched = self.crystals[830]
        cs_match = self.crystals[1005]

        fade_in = ease_out_cubic(dt / 0.45)
        fade_out = 1.0 - ease_in_out_cubic((dt - 7.48) / 0.52)
        al = fade_in * fade_out

        # Sequenced beats:
        # 0.00 - 0.50s: Stage card + TARGET + crystal enter
        # 0.55 - 1.15s: GUESS 1 fills in row-by-row
        # 1.55 - 4.85s: "Too wide -> compress" cue
        # 2.95 - 5.10s: BOLD GREEN INWARD ARROWS appear 0.35s BEFORE shrink & stay strong!
        # 3.30 - 4.95s: Crystal physically compresses (1.15 -> 1.00) while red values glide onto target!
        # 4.95 - 7.48s: Clean emerald MATCH · 2 / 8 lock (NO redundant bottom sentence!)
        p_g1 = ease_out_cubic((dt - 0.55) / 0.50)
        p_comp = ease_in_out_cubic((dt - 3.30) / 1.65)
        p_match = ease_out_cubic((dt - 4.95) / 0.42)

        self._draw_card(
            canvas, self.stage_rect, self.stage_shadow, self.stage_card, alpha=al,
            tint=self.stage_glow_green if p_match > 0.01 else None, tint_a=p_match * 0.95,
            border=self.stage_border_green if p_match > 0.01 else None, border_a=p_match * 0.90,
        )

        # Cached table grid lines + pill
        self._paste_tl(canvas, self.stage_table_lines, 0, 0, al)
        if p_match > 0.4:
            self._paste_tl(canvas, self.stage_pill_green, 736, 98, al)
        else:
            self._paste_tl(canvas, self.stage_pill_dark, 768, 98, al)

        # Sculpted crystal visibly compressing
        c_scale = 1.15 - 0.15 * p_comp
        c_img = self._get_crystal_img(cs_match if p_comp > 0.5 else cs_stretched, 440, yaw=yaw, scale=c_scale)
        self._paste(canvas, c_img, 540, 404, al)

        # BOLD, LARGER, LONGER inward compression arrows (lead in at 2.90s, hold until 5.20s!)
        ar_in = ease_out_cubic((dt - 2.90) / 0.30)
        ar_out = 1.0 - ease_in_out_cubic((dt - 4.85) / 0.38)
        ar_a = ar_in * ar_out * al
        if ar_a > 0.01:
            # Arrows physically push inward alongside the shrinking crystal!
            off = int(round(272.0 - 44.0 * p_comp))
            self._paste(canvas, self.arrow_right, 540 - off, 398, ar_a)
            self._paste(canvas, self.arrow_left,  540 + off, 398, ar_a)

        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov)
        a_i = int(255 * al)

        # Header
        dr.text((108, 125), "LaMnO₃", font=get_font("bold", 36), fill=(*INK_DARK, a_i), anchor="lm")
        if p_match > 0.4:
            dr.text((856, 125), "MATCH · 2 / 8", font=get_font("bold", 24), fill=(255, 255, 255, a_i), anchor="mm")
        else:
            pill_lbl = "GUESS 1 / 8" if p_comp < 0.5 else "GUESS 2 / 8"
            dr.text((872, 125), pill_lbl, font=get_font("bold", 24), fill=(255, 255, 255, a_i), anchor="mm")

        # Column Headers
        dr.text((572, self.tbl_hdr_y), "TARGET", font=get_font("semibold", 22), fill=(100, 116, 139, a_i), anchor="rm")
        g_hdr = "GUESS 1" if p_comp < 0.5 else "GUESS 2"
        g_col = (*EMERALD_DEEP, a_i) if p_match > 0.45 else (*INK_DARK, int(255 * p_g1 * al))
        if p_g1 > 0.01:
            dr.text((922, self.tbl_hdr_y), g_hdr, font=get_font("semibold", 22), fill=g_col, anchor="rm")

        p_val = -2.38 + (4.15 - (-2.38)) * p_comp
        w_val = 4.12 + (4.61 - 4.12) * p_comp
        m_val = 6.08 + (6.11 - 6.08) * p_comp
        is_ok = (p_match > 0.45)

        rows = [
            ("Pressure",   "+4.15 GPa", f"{p_val:+.2f} GPa", is_ok, False),
            ("Band width", "4.61 eV",   f"{w_val:.2f} eV",   is_ok, False),
            ("Band gap",   "0.00 eV",   "0.00 eV",           True,  True),
            ("Magnetism",  "6.11 μB",   f"{m_val:.2f} μB",   True,  True),
        ]

        for idx, (r_lbl, t_str, g_str, ok_flag, always_ok) in enumerate(rows):
            ry = self.tbl_row_ys[idx]
            dr.text((108, ry), r_lbl, font=get_font("semibold", 26), fill=(*INK_MID, a_i), anchor="lm")
            dr.text((572, ry), t_str, font=get_font("monob", 30), fill=(*INK_DARK, a_i), anchor="rm")

            row_g_a = ease_out_cubic((dt - (0.55 + idx * 0.08)) / 0.35) * al
            if row_g_a > 0.01:
                ra = int(255 * row_g_a)
                if always_ok:
                    val_col = (*EMERALD_DEEP, int(215 * row_g_a)) if not is_ok else (*EMERALD_DEEP, ra)
                    icon = self.mini_check
                else:
                    val_col = (*EMERALD_DEEP, ra) if is_ok else (*CRIMSON, ra)
                    icon = self.mini_check if is_ok else self.mini_cross
                dr.text((922, ry), g_str, font=get_font("monob", 31), fill=val_col, anchor="rm")
                self._paste(canvas, icon, 956, ry, row_g_a * (0.82 if (always_ok and not is_ok) else 1.0))

        # Clean cue ONLY during compression — fades cleanly away once MATCH 2/8 pill lights up!
        cue_a = ease_out_cubic((dt - 1.55) / 0.42) * (1.0 - ease_in_out_cubic((dt - 4.70) / 0.45)) * al
        if cue_a > 0.01:
            dr.text((540, 1170), "Too wide  →  compress",
                    font=get_font("bold", 34), fill=(*INK_DARK, int(255 * cue_a)), anchor="mm")

        canvas.alpha_composite(ov, (0, 0))
        return canvas.convert("RGB")

    # -----------------------------------------------------------------------
    # SCENE 3 (14.25 - 19.30s): SOLO "First: a textbook material." (1.60s) -> CaS (4/4 Guess 1!)
    # -----------------------------------------------------------------------
    def render_scene3_textbook_cas(self, t: float) -> Image.Image:
        dt = t - T_FEED_END  # 0.00 -> 5.05s
        if dt < 1.60:
            return self._render_solo_slate(dt, 1.60, "First: a textbook material.")

        dc = dt - 1.60  # 0.00 -> 3.45s
        canvas = self.bg.convert("RGBA")
        yaw = calm_sway_yaw(t)
        cs = self.crystals[191]  # CaS rocksalt (control-02)

        fade_in = ease_out_cubic(dc / 0.42)
        fade_out = 1.0 - ease_in_out_cubic((dc - 2.98) / 0.47)
        al = fade_in * fade_out
        all_locked = clamp((dc - 1.20) / 0.35)

        self._draw_card(canvas, TARGET_RECT, self.target_shadow, self.target_card, alpha=al,
                        border=self.target_border_green if all_locked > 0.02 else None,
                        border_a=0.75 * all_locked)

        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov)
        a_i = int(255 * al)

        dr.text((540, 58), "CaS", font=get_font("bold", 28), fill=(*INK_DARK, a_i), anchor="mm")
        self._draw_obs_pair(dr, 64, 100, "PRESSURE", "-2.91 GPa", al, "left")
        self._draw_obs_pair(dr, 64, 206, "BAND GAP", "2.50 eV", al, "left")
        self._draw_obs_pair(dr, 1016, 100, "MAGNETISM", "0.00 μB", al, "right")
        self._draw_obs_pair(dr, 1016, 206, "BAND WIDTH", "2.87 eV", al, "right")

        t_cryst = self._get_crystal_img(cs, 286, yaw=yaw)
        self._paste(canvas, t_cryst, 540, 194, al)

        offsets = [0.58, -0.52, 0.66, -0.60]
        for mi, qrect in enumerate(QUAD_RECTS):
            qx0, qy0, qx1, qy1 = qrect
            t_lock = 0.88 + mi * 0.07
            dt_l = dc - t_lock
            locked = dt_l >= 0.0
            la = clamp(dt_l / 0.25) if locked else 0.0

            self._draw_card(canvas, qrect, self.quad_shadow, self.quad_card, alpha=al,
                            tint=self.glow_green if la > 0.01 else None, tint_a=la * 0.92,
                            border=self.quad_border_green if la > 0.01 else None, border_a=la * 0.85)

            hdr_y = qy0 + 38
            self._paste(canvas, self.model_dots[mi], qx0 + 30, hdr_y, al)
            dr.text((qx0 + 48, hdr_y), self.model_names[mi], font=get_font("bold", 28), fill=(*INK_DARK, a_i), anchor="lm")
            if locked:
                dr.text((qx1 - 24, hdr_y), "Guess 1", font=get_font("bold", 24),
                        fill=(*EMERALD_DEEP, int(255 * la * al)), anchor="rm")
                self._paste(canvas, self.badge_check, qx1 - 36, qy0 + 94, la * al)

            if dc > 0.45:
                ca = ease_out_cubic((dc - 0.45) / 0.28) * al
                sym_d = ((offsets[mi] + math.pi / 4) % (math.pi / 2)) - math.pi / 4
                y_draw = yaw + (sym_d * spring_decay(dt_l) if locked else sym_d)
                im_c = self._get_crystal_img(cs, 286, yaw=y_draw)
                self._paste(canvas, im_c, qx0 + QUAD_W // 2, qy0 + 226, ca)
                dr.text((qx0 + QUAD_W // 2, qy1 - 68), "CaS", font=get_font("semibold", 24),
                        fill=(*EMERALD_DEEP, int(235 * ca)) if locked else (100, 116, 139, int(200 * ca)), anchor="mm")

            self._draw_dots(canvas, qx0 + QUAD_W // 2, qy1 - 30, 1 if locked else 0, locked, False, False, al)

        canvas.alpha_composite(ov, (0, 0))
        return canvas.convert("RGB")

    # -----------------------------------------------------------------------
    # SCENE 4 (18.25 - 21.85s): ELEMENT SWAP — "Now swap one element." (ScN -> ScC)
    # Identical 27-atom rocksalt crystal: ZERO atom-count jump, ZERO ghosting!
    # -----------------------------------------------------------------------
    def render_scene4_swap(self, t: float) -> Image.Image:
        dt = t - T_TB_END  # 0.00 -> 3.60s
        canvas = self.bg.convert("RGBA")
        yaw = calm_sway_yaw(t)
        c_scn = self.crystals[1087]
        c_scc = self.crystals[1136]

        fade_in = ease_out_cubic(dt / 0.42)
        # Smooth glide straight up into Scene 5 target slot (2.88 -> 3.60s)
        glide_up = ease_in_out_cubic((dt - 2.88) / 0.72)
        sz = int(round(520.0 + (286.0 - 520.0) * glide_up))
        cy = int(round(700.0 + (194.0 - 700.0) * glide_up))

        swap_t = clamp((dt - 0.75) / 1.45)
        cs_mid, swap_w = build_element_swap_crystal(c_scn, c_scc, swap_t)
        # Subtle physical expansion matching a = 4.48 -> 4.72 A
        c_scale = 0.96 + 0.04 * ease_in_out_cubic(swap_t)
        c_img = render_crystal_rgba(cs_mid, sz, yaw=yaw, elev_deg=24.0, scale=c_scale, swap_weights=swap_w)
        self._paste(canvas, c_img, 540, cy, fade_in)

        txt_a = fade_in * (1.0 - ease_in_out_cubic((dt - 2.75) / 0.50))
        if txt_a > 0.01:
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            dr = ImageDraw.Draw(ov)
            ta = int(255 * txt_a)
            dr.text((540, 186), "Now swap one element.", font=get_font("bold", 54), fill=(*INK_DARK, ta), anchor="ma")

            # Clean formula morph cue right underneath: ScN -> ScC
            f_sub = get_font("bold", 36)
            col_n_txt = (124, 72, 168, ta)
            col_c_txt = (*INK_DARK, ta)
            p_arr = ease_out_cubic((dt - 0.85) / 0.45)
            dr.text((438, 282), "Sc", font=f_sub, fill=(*INK_MID, ta), anchor="rm")
            dr.text((438, 282), "N",  font=f_sub, fill=col_n_txt, anchor="lm")
            if p_arr > 0.01:
                aa = int(255 * p_arr * txt_a)
                dr.text((540, 282), "→", font=f_sub, fill=(*INK_MUTED, aa), anchor="mm")
                dr.text((642, 282), "Sc", font=f_sub, fill=(*INK_MID, aa), anchor="rm")
                dr.text((642, 282), "C",  font=f_sub, fill=(*INK_DARK, aa), anchor="lm")
            canvas.alpha_composite(ov, (0, 0))

        return canvas.convert("RGB")

    # -----------------------------------------------------------------------
    # SCENE 5 (22.90 - 35.80s): ScC SHOWDOWN (crystal-32) — Red miss pulse on EVERY wrong guess!
    # -----------------------------------------------------------------------
    def render_scene5_novel(self, t: float) -> Image.Image:
        dt = t - T_SWAP_END  # 0.00 -> 12.90s
        yaw = calm_sway_yaw(t)
        ans_cs = self.crystals[1136]  # ScC rocksalt

        # Exact choreography with clear crimson miss feedback on EVERY wrong guess:
        # 0.00 - 0.40s: Board enters cleanly
        # 0.40 - 1.10s: GUESS 1 APPEARS (neutral white, pending dot #1)
        # 1.10 - 1.80s: GUESS 1 WRONG (all 4 pulse crimson + red border + X!)
        # 1.80 - 2.45s: Zoom IN onto Opus 5.6 -> 2.45 - 5.55s hold -> 5.55 - 6.15s Zoom OUT
        # 6.15 - 7.35s: GUESS 2 — OPUS 5.6 SOLVES FIRST (emerald!); Fable/Neon/Astra neutral (0.40s) -> CRIMSON MISS + X!
        # 7.35 - 8.55s: GUESS 3 — FABLE 5.2 SOLVES SECOND (emerald!); Neon/Astra neutral (0.40s) -> CRIMSON MISS + X!
        # 8.55 - 10.31s: GUESSES 4..7 (4 x 0.44s): Neon & Astra swap real crystals (0.16s neutral -> 0.28s crimson miss pulse + X!)
        # 10.31 - 12.90s: GUESS 8 appears -> Neon (10.65s) & Astra (10.85s) lock solid crimson 8/8 + X!
        zoom_in = ease_in_out_cubic((dt - 1.80) / 0.65)
        zoom_out = ease_in_out_cubic((dt - 5.55) / 0.60)
        z_amt = zoom_in * (1.0 - zoom_out)

        fade_in = ease_out_cubic(dt / 0.38)
        fade_out = 1.0 - ease_in_out_cubic((dt - 12.35) / 0.55)
        al = fade_in * fade_out

        board = self.bg.convert("RGBA")

        if z_amt < 0.98:
            self._draw_card(board, TARGET_RECT, self.target_shadow, self.target_card, alpha=al)
            ov_t = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            dr_t = ImageDraw.Draw(ov_t)
            a_i = int(255 * al)
            dr_t.text((540, 58), "ScC", font=get_font("bold", 28), fill=(*INK_DARK, a_i), anchor="mm")
            self._draw_obs_pair(dr_t, 64, 100, "PRESSURE", "-3.73 GPa", al, "left")
            self._draw_obs_pair(dr_t, 64, 206, "BAND GAP", "0.00 eV", al, "left")
            self._draw_obs_pair(dr_t, 1016, 100, "MAGNETISM", "0.00 μB", al, "right")
            self._draw_obs_pair(dr_t, 1016, 206, "BAND WIDTH", "3.59 eV", al, "right")
            board.alpha_composite(ov_t, (0, 0))

            t_cryst = self._get_crystal_img(ans_cs, 286, yaw=yaw)
            self._paste(board, t_cryst, 540, 194, al)

        offsets = [0.55, -0.58, 0.64, -0.52]
        ov_q = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr_q = ImageDraw.Draw(ov_q)
        a_i = int(255 * al)

        def pulse_window(t_cur: float, t_start: float, t_hold: float, t_end: float) -> float:
            if t_cur < t_start or t_cur > t_end:
                return 0.0
            if t_cur < t_start + 0.10:
                return clamp((t_cur - t_start) / 0.10)
            if t_cur < t_hold:
                return 1.0
            return 1.0 - clamp((t_cur - t_hold) / max(1e-4, t_end - t_hold))

        miss1_pulse = pulse_window(dt, 1.10, 1.52, 1.80)
        miss2_pulse = pulse_window(dt, 6.55, 7.02, 7.32)
        miss3_pulse = pulse_window(dt, 7.75, 8.22, 8.52)

        for mi, mid in enumerate(TOP4_IDS):
            qrect = QUAD_RECTS[mi]
            qx0, qy0, qx1, qy1 = qrect
            cx_q, cy_q = qx0 + QUAD_W // 2, qy0 + 226
            runs = self.c32_runs[mid]

            pending = False
            locked = False
            failed = False
            lock_t = 0.0
            miss_p = 0.0
            show_cryst = (dt >= 0.40)

            if mid == "opus-5-6":
                # Opus 5.6 (2 runs: #113 CdO -> #1136 ScC MATCH on Guess 2!)
                lock_t = 6.15
                if dt < 0.40:
                    step, cid = 0, runs[0]
                elif dt < 1.10:
                    step, cid, pending = 1, runs[0], True
                elif dt < lock_t:
                    step, cid = 1, runs[0]
                    miss_p = miss1_pulse
                else:
                    step, cid, locked = 2, runs[1], True

                dt_lock = max(0.0, dt - lock_t)
                if locked:
                    tint, tint_a = self.glow_green, clamp(dt_lock / 0.25) * 0.92
                    border, border_a = self.quad_border_green, clamp(dt_lock / 0.25) * 0.90
                elif z_amt > 0.05:
                    tint, tint_a = None, 0.0
                    border, border_a = self.quad_border_opus, z_amt * 0.90
                else:
                    tint = self.glow_red if miss_p > 0.01 else None
                    tint_a = miss_p * 0.78
                    border = self.quad_border_red if miss_p > 0.01 else None
                    border_a = miss_p * 0.65

            elif mid == "fable-5-2":
                # Fable 5.2 (3 runs: #834 LaN -> #81 LaP -> #1136 ScC MATCH on Guess 3!)
                lock_t = 7.35
                if dt < 0.40:
                    step, cid = 0, runs[0]
                elif dt < 1.10:
                    step, cid, pending = 1, runs[0], True
                elif dt < 6.15:
                    step, cid = 1, runs[0]
                    miss_p = miss1_pulse
                elif dt < 6.55:
                    step, cid, pending = 2, runs[1], True
                elif dt < lock_t:
                    step, cid = 2, runs[1]
                    miss_p = miss2_pulse
                else:
                    step, cid, locked = 3, runs[2], True

                dt_lock = max(0.0, dt - lock_t)
                if locked:
                    tint, tint_a = self.glow_green, clamp(dt_lock / 0.25) * 0.92
                    border, border_a = self.quad_border_green, clamp(dt_lock / 0.25) * 0.90
                else:
                    tint = self.glow_red if miss_p > 0.01 else None
                    tint_a = miss_p * 0.78
                    border = self.quad_border_red if miss_p > 0.01 else None
                    border_a = miss_p * 0.65

            else:
                # Gemini 4 Neon & GPT-6.3 Astra: EVERY single wrong guess 1..7 gets a crisp crimson pulse -> 8/8 failed!
                fail_t = 10.65 + (mi - 2) * 0.20
                if dt < 0.40:
                    step, cid = 0, runs[0]
                elif dt < 1.10:
                    step, cid, pending = 1, runs[0], True
                elif dt < 6.15:
                    step, cid = 1, runs[0]
                    miss_p = miss1_pulse
                elif dt < 6.55:
                    step, cid, pending = 2, runs[1], True
                elif dt < 7.35:
                    step, cid = 2, runs[1]
                    miss_p = miss2_pulse
                elif dt < 7.75:
                    step, cid, pending = 3, runs[2], True
                elif dt < 8.55:
                    step, cid = 3, runs[2]
                    miss_p = miss3_pulse
                elif dt < 10.31:
                    # Guesses 4, 5, 6, 7 (0.44s each): 0.16s neutral crystal -> 0.28s crimson miss pulse!
                    rel = dt - 8.55
                    k_idx = min(3, int(rel / 0.44))
                    local_t = rel - k_idx * 0.44
                    step = 4 + k_idx
                    cid = runs[3 + k_idx]
                    if local_t < 0.16:
                        pending = True
                    else:
                        miss_p = pulse_window(local_t, 0.16, 0.34, 0.44)
                elif dt < fail_t:
                    step, cid, pending = 8, runs[-1], True
                else:
                    step, cid, failed = 8, runs[-1], True

                dt_f = max(0.0, dt - fail_t)
                if failed:
                    tint, tint_a = self.glow_red_fail, clamp(dt_f / 0.22) * 0.90
                    border, border_a = self.quad_border_red, clamp(dt_f / 0.22) * 0.85
                else:
                    tint = self.glow_red if miss_p > 0.01 else None
                    tint_a = miss_p * 0.78
                    border = self.quad_border_red if miss_p > 0.01 else None
                    border_a = miss_p * 0.65

            self._draw_card(board, qrect, self.quad_shadow, self.quad_card, alpha=al,
                            tint=tint, tint_a=tint_a, border=border, border_a=border_a)

            hdr_y = qy0 + 38
            self._paste(board, self.model_dots[mi], qx0 + 30, hdr_y, al)
            dr_q.text((qx0 + 48, hdr_y), self.model_names[mi], font=get_font("bold", 28), fill=(*INK_DARK, a_i), anchor="lm")

            if locked:
                la = clamp((dt - lock_t) / 0.25) * al
                g_lbl = "Guess 2" if mid == "opus-5-6" else "Guess 3"
                dr_q.text((qx1 - 24, hdr_y), g_lbl, font=get_font("bold", 24), fill=(*EMERALD_DEEP, int(255 * la)), anchor="rm")
                self._paste(board, self.badge_check, qx1 - 36, qy0 + 94, la)
            elif failed:
                fa = clamp((dt - (10.65 + (mi - 2) * 0.20)) / 0.22) * al
                dr_q.text((qx1 - 24, hdr_y), "8 / 8", font=get_font("bold", 24), fill=(*CRIMSON, int(255 * fa)), anchor="rm")
                self._paste(board, self.badge_cross, qx1 - 36, qy0 + 94, fa)
            elif miss_p > 0.05 and z_amt < 0.05:
                self._paste(board, self.badge_cross, qx1 - 36, qy0 + 94, miss_p * al)

            if show_cryst:
                g_cs = self.crystals[cid]
                sym_d = ((offsets[mi] + math.pi / 4) % (math.pi / 2)) - math.pi / 4
                c_enter = ease_out_cubic((dt - 0.40) / 0.28) * al
                y_draw = yaw + (sym_d * spring_decay(dt - lock_t) if locked else sym_d)
                im_c = self._get_crystal_img(g_cs, 286, yaw=y_draw)
                self._paste(board, im_c, cx_q, cy_q, c_enter)

                fm_col = (*EMERALD_DEEP, int(235 * c_enter)) if locked else (100, 116, 139, int(220 * c_enter))
                dr_q.text((cx_q, qy1 - 68), g_cs.formula, font=get_font("semibold", 24), fill=fm_col, anchor="mm")

            self._draw_dots(board, cx_q, qy1 - 30, step, locked, failed, pending, al)

        board.alpha_composite(ov_q, (0, 0))

        # --- SMOOTH CINEMATIC ZOOM ONTO OPUS 5.6 (TOP-RIGHT) + MINIMAL 2-LINE QUOTE ---
        if z_amt > 0.005:
            scale = 1.0 + 0.32 * z_amt
            fx = 540.0 + (682.0 - 540.0) * z_amt
            fy = 675.0 + (756.0 - 675.0) * z_amt
            crop_w = W / scale
            crop_h = H / scale
            x0 = clamp(fx - crop_w * 0.5, 0.0, W - crop_w)
            y0 = clamp(fy - crop_h * 0.5, 0.0, H - crop_h)
            zoomed = board.crop((x0, y0, x0 + crop_w, y0 + crop_h)).resize((W, H), Image.Resampling.BICUBIC)

            dim = Image.new("RGBA", (W, H), (245, 247, 251, int(240 * z_amt)))
            o_x0 = int((QUAD_RECTS[1][0] - x0) * scale)
            o_y0 = int((QUAD_RECTS[1][1] - y0) * scale)
            o_x1 = int((QUAD_RECTS[1][2] - x0) * scale)
            o_y1 = int((QUAD_RECTS[1][3] - y0) * scale)
            dim_mask = Image.new("L", (W, H), 255)
            ImageDraw.Draw(dim_mask).rounded_rectangle([o_x0 - 4, o_y0 - 4, o_x1 + 4, o_y1 + 4], radius=28, fill=0)
            dim_mask = dim_mask.filter(ImageFilter.GaussianBlur(10))
            dim.putalpha(Image.fromarray(np.minimum(np.array(dim.getchannel("A")), np.array(dim_mask)), mode="L"))
            zoomed.alpha_composite(dim, (0, 0))

            card_a = ease_out_cubic(clamp((z_amt - 0.20) / 0.80))
            if card_a > 0.01:
                slide = int((1.0 - card_a) * 24)
                qx, qy = 64, 796 + slide
                spad = (self.quote_shadow.width - self.quote_w) // 2
                self._paste_tl(zoomed, self.quote_shadow, qx - spad, qy - spad, card_a)
                self._paste_tl(zoomed, self.quote_card_opus, qx, qy, card_a)

                ov_r = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                dr_r = ImageDraw.Draw(ov_r)
                qa = int(255 * card_a)

                self._paste(zoomed, self.model_dots[1], qx + 54, qy + 58, card_a)
                dr_r.text((qx + 74, qy + 58), "Opus 5.6", font=get_font("bold", 30), fill=(*INK_DARK, qa), anchor="lm")

                quote_lines = [
                    "“ScC rocksalt at 4.72 Å: under 1% strain,",
                    "a few GPa, band width around 3.6 to 4 eV.”",
                ]
                for li, line in enumerate(quote_lines):
                    dr_r.text((qx + 76, qy + 134 + li * 52), line, font=get_font("semibold", 30),
                              fill=(*INK_DARK, qa), anchor="lm")
                zoomed.alpha_composite(ov_r, (0, 0))

            return zoomed.convert("RGB")

        return board.convert("RGB")

    # -----------------------------------------------------------------------
    # SCENE 6 (35.80 - 45.00s): SOLO TITLE (1.65s) -> FULL 6-MODEL SCORE-VS-COST CHART!
    # -----------------------------------------------------------------------
    def render_scene6_finale(self, t: float) -> Image.Image:
        dt = t - T_NOVEL_END  # 0.00 -> 9.20s

        # Cached razor-sharp static hold for final 4.10s
        if dt >= 5.10 and self._cached_final_chart is not None:
            return self._cached_final_chart

        bg_p = ease_in_out_cubic((dt - 1.25) / 0.60)
        bg_arr = np.array(self.bg, dtype=np.float32) * (1.0 - bg_p) + 255.0 * bg_p
        canvas = Image.fromarray(np.clip(bg_arr, 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")

        # Solo centered title beat: "Across all 50 materials" (1.65s comfortable read!)
        if dt < 1.75:
            t_in = ease_out_cubic(dt / 0.24)
            t_out = 1.0 - ease_in_out_cubic((dt - 1.25) / 0.45)
            ta = t_in * t_out
            if ta > 0.01:
                ov_s = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                dr_s = ImageDraw.Draw(ov_s)
                ty = int(round(625.0 - 44.0 * ease_in_out_cubic((dt - 1.25) / 0.45)))
                dr_s.text((540, ty), "Across all 50 materials", font=get_font("bold", 54),
                          fill=(*INK_DARK, int(255 * ta)), anchor="mm")
                canvas.alpha_composite(ov_s, (0, 0))

        dc = dt - 1.40
        if dc <= 0.0:
            return canvas.convert("RGB")

        ss = SSCanvas(W, H, scale=3)
        ov_txt = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov_txt)

        # Header
        hdr_p = ease_out_cubic(dc / 0.55)
        if hdr_p > 0.01:
            dr.text((CHART_L, 130), "Crystal-Bench", font=get_font("bold", 56),
                    fill=(*INK_DARK, int(255 * hdr_p)), anchor="lm")

        # Axes draw in smoothly (dc = 0.00 -> 0.65s)
        ax_p = ease_out_cubic(dc / 0.65)
        if ax_p > 0.01:
            ax_a = int(255 * ax_p)
            for tick in (0, 20, 40, 60, 80, 100):
                _, ty = chart_xy(0.0, tick)
                col_g = (203, 213, 225, ax_a) if tick == 0 else (241, 245, 249, ax_a)
                ss.line((CHART_L, ty), (CHART_L + CHART_W * ax_p, ty), col_g, width=2.0 if tick == 0 else 1.2)
                dr.text((CHART_L - 18, ty), str(tick), font=get_font("regular", 24),
                        fill=(100, 116, 139, ax_a), anchor="rm")
            for tick in (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5):
                tx, _ = chart_xy(tick, 0.0)
                col_g = (203, 213, 225, ax_a) if tick == 0.0 else (246, 248, 251, ax_a)
                ss.line((tx, CHART_B), (tx, CHART_B - CHART_H * ax_p), col_g, width=2.0 if tick == 0.0 else 1.2)
                lbl = "$0" if tick == 0.0 else f"${tick:.2f}"
                dr.text((tx, CHART_B + 22), lbl, font=get_font("regular", 22),
                        fill=(100, 116, 139, ax_a), anchor="ma")
            dr.text(((CHART_L + CHART_R) // 2, CHART_B + 74), "Average Cost per Task (USD)",
                    font=get_font("semibold", 26), fill=(71, 85, 105, ax_a), anchor="ma")
            y_lbl_im = Image.new("RGBA", (320, 50), (0, 0, 0, 0))
            ImageDraw.Draw(y_lbl_im).text((160, 25), "Score (0–100)", font=get_font("semibold", 26),
                                          fill=(71, 85, 105, ax_a), anchor="mm")
            canvas.alpha_composite(y_lbl_im.rotate(90, expand=True), (24, (CHART_T + CHART_B) // 2 - 160))

        # ML baseline sweeps across (dc = 2.95 -> 3.55s)
        ml_p = ease_out_cubic((dc - 2.95) / 0.60)
        if ml_p > 0.01:
            _, ml_y = chart_xy(0.0, self.ml_main)
            ss.dashed_line((CHART_L, ml_y), (CHART_L + CHART_W * ml_p, ml_y),
                           (148, 163, 184, 240), width=2.2, dash=8.0, gap=7.0)
            if ml_p > 0.45:
                la = int(255 * ease_out_cubic((ml_p - 0.45) / 0.55))
                dr.text((CHART_R - 4, ml_y - 14), f"ML baseline · {self.ml_main:.1f}",
                        font=get_font("semibold", 22), fill=(148, 163, 184, la), anchor="rb")

        # Carefully tuned 4:5 collision-free layout for ALL 6 models!
        # (main_dx, main_dy, main_anchor, ctrl_dx, ctrl_dy, ctrl_anchor)
        label_layout = {
            "fable-5-2":     ( 20,   4, "lm",   20,  -4, "lm"),
            "opus-5-6":      ( 22,  -4, "lm",   18,  -2, "lm"),
            "gemini-4-neon": (-22,  10, "rm",   20,  -2, "lm"),
            "gpt-6.3-astra": (-22,   6, "rm",   20,   2, "lm"),
            "opus-5-5":      ( 22, -16, "lm",   None, None, None),
            "gemini-helium": ( 14,  34, "lm",   22,   2, "lm"),
        }

        for mi, mid in enumerate(ALL6_IDS):
            m = self.models_meta[mid]
            col = MODEL_COLORS[mid]
            xc, yc = chart_xy(m["ctrl_cost_per_task"], m["ctrl_score"])
            xm, ym = chart_xy(m["main_cost_per_task"], m["main_score"])

            p_ring = ease_out_cubic((dc - (0.50 + mi * 0.07)) / 0.40)
            p_drop = ease_in_out_cubic((dc - (1.85 + mi * 0.07)) / 1.15)
            dx_cur = xc + (xm - xc) * p_drop
            dy_cur = yc + (ym - yc) * p_drop

            if p_drop > 0.02:
                dist = math.hypot(dx_cur - xc, dy_cur - yc)
                if dist > 20:
                    ux, uy = (dx_cur - xc) / dist, (dy_cur - yc) / dist
                    ss.dashed_line((xc + ux * 12.0, yc + uy * 12.0),
                                   (dx_cur - ux * 14.0, dy_cur - uy * 14.0),
                                   (*col, 132), width=2.6, dash=8.0, gap=7.0)

            if p_ring > 0.01:
                r_c = 11.0 * p_ring
                ss.ellipse(xc, yc, r_c, fill=(255, 255, 255, int(255 * p_ring)),
                           outline=(*col, int(245 * p_ring)), width=3.6)
                _, _, _, cdx, cdy, canch = label_layout[mid]
                if p_ring > 0.45 and cdx is not None:
                    ca = int(255 * ease_out_cubic((p_ring - 0.45) / 0.55))
                    dr.text((xc + cdx, yc + cdy), f"{m['ctrl_score']:.1f}",
                            font=get_font("mono", 22), fill=(100, 116, 139, ca), anchor=canch)

            if p_drop > 0.01:
                r_m = 12.5 * ease_out_cubic(min(1.0, p_drop * 2.5))
                ss.ellipse(dx_cur, dy_cur, r_m + 3.0, fill=(255, 255, 255, 255))
                ss.ellipse(dx_cur, dy_cur, r_m, fill=(*col, 255))
                if p_drop > 0.78:
                    la = int(255 * ease_out_cubic((p_drop - 0.78) / 0.22))
                    mdx, mdy, manch, *_ = label_layout[mid]
                    sc_live = m["ctrl_score"] + (m["main_score"] - m["ctrl_score"]) * p_drop
                    dr.text((dx_cur + mdx, dy_cur + mdy - 14), m["name"],
                            font=get_font("bold", 28), fill=(*INK_DARK, la), anchor=manch)
                    dr.text((dx_cur + mdx, dy_cur + mdy + 19), f"{sc_live:.1f}",
                            font=get_font("monob", 25), fill=(*col, la), anchor=manch)

        # Organic legend reveal: Textbook with rings, Novel with drops
        leg_tb_a = int(255 * ease_out_cubic((dc - 0.75) / 0.45))
        leg_nv_a = int(255 * ease_out_cubic((dc - 2.05) / 0.45))
        if leg_nv_a > 2:
            ss.ellipse(764, 130, 9.5, fill=(*INK_DARK, leg_nv_a))
            dr.text((782, 130), "Novel", font=get_font("semibold", 26), fill=(*INK_DARK, leg_nv_a), anchor="lm")
        if leg_tb_a > 2:
            ss.ellipse(900, 130, 9.0, fill=(255, 255, 255, leg_tb_a), outline=(100, 116, 139, leg_tb_a), width=3.2)
            dr.text((918, 130), "Textbook", font=get_font("semibold", 26), fill=(100, 116, 139, leg_tb_a), anchor="lm")

        # Clean URL
        url_p = ease_out_cubic((dc - 3.05) / 0.50)
        if url_p > 0.01:
            dr.text((CHART_R, 1278), "micik24.github.io/crystal-bench",
                    font=get_font("semibold", 24), fill=(71, 85, 105, int(255 * url_p)), anchor="ra")

        canvas.alpha_composite(ss.finish(), (0, 0))
        canvas.alpha_composite(ov_txt, (0, 0))
        out = canvas.convert("RGB")
        if dt >= 5.10:
            self._cached_final_chart = out
        return out

    def render_frame(self, frame_idx: int) -> Image.Image:
        t = frame_idx / float(FPS)
        if t < T_HOOK_END:
            return self.render_scene1_hook(t)
        if t < T_STAKES_END:
            return self._render_solo_slate(t - T_HOOK_END, T_STAKES_END - T_HOOK_END, "It only gets 8 guesses.")
        if t < T_FEED_END:
            return self.render_scene2_feedback(t)
        if t < T_TB_END:
            return self.render_scene3_textbook_cas(t)
        if t < T_SWAP_END:
            return self.render_scene4_swap(t)
        if t < T_NOVEL_END:
            return self.render_scene5_novel(t)
        return self.render_scene6_finale(t)

# ---------------------------------------------------------------------------
# Multiprocessing & CLI
# ---------------------------------------------------------------------------
_CTX: StoryContext | None = None

def _init_worker() -> None:
    global _CTX
    _CTX = StoryContext()

def _render_chunk(args: tuple[int, int, str]) -> str:
    sf, ef, out_p = args
    assert _CTX is not None
    with open(out_p, "wb") as f:
        for fi in range(sf, ef):
            f.write(_CTX.render_frame(fi).tobytes())
    return out_p

def render_keyframes(out_dir: Path) -> None:
    ctx = StoryContext()
    keyframes = [
        ("01_hook_headline",     0.55),
        ("02_hook_complete",     3.20),
        ("03_stakes_8guesses",   5.35),
        ("04_lamno3_arrows",    10.35),
        ("05_lamno3_match",     12.60),
        ("06_textbook_slate",   15.00),
        ("07_cas_guess1",       17.85),
        ("08_swap_scn_scc",     20.90),
        ("09_scc_miss1",        24.25),
        ("10_opus_zoom_quote",  26.85),
        ("11_opus_win_3miss2",  29.70),
        ("12_fable_win_2miss3", 30.90),
        ("13_scc_miss5_pulse",  32.15),
        ("14_scc_final",        34.60),
        ("15_chart_rings",      38.55),
        ("16_chart_final",      42.80),
    ]
    kf_dir = out_dir / "keyframes_v4"
    kf_dir.mkdir(parents=True, exist_ok=True)
    imgs = []
    t0 = time.perf_counter()
    for name, ts in keyframes:
        im = ctx.render_frame(int(round(ts * FPS)))
        im.save(kf_dir / f"{name}.png")
        imgs.append(im)
        print(f"  Saved {name}.png (t={ts:.2f}s)")
    dt = time.perf_counter() - t0
    print(f"Rendered {len(keyframes)} keyframes in {dt:.2f}s ({dt/len(keyframes)*1000:.0f} ms/frame)")

    tw, th = 360, 450
    cols = 4
    rows = math.ceil(len(imgs) / cols)
    sheet = Image.new("RGB", (tw * cols, th * rows), (236, 240, 246))
    for idx, im in enumerate(imgs):
        r, c = divmod(idx, cols)
        sheet.paste(im.resize((tw, th), Image.Resampling.LANCZOS), (c * tw, r * th))
    sheet.save(kf_dir / "contact_sheet.png")
    print(f"Saved contact sheet -> {kf_dir / 'contact_sheet.png'}")

def render_full_mp4(mp4_path: Path, workers: int) -> None:
    t0 = time.perf_counter()
    total_frames = int(round(TOTAL_DUR * FPS))
    print(f"Rendering Crystal-Bench v4 (Opus 5.6) video: {total_frames} frames ({TOTAL_DUR:.2f}s @ {FPS}fps) on {workers} workers...")

    mp4_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        wav_path = tmp_dir / "audio.wav"
        print("Synthesizing calm stereo crystalline audio...")
        synthesize_audio(wav_path)

        n_chunks = max(workers * 4, 32)
        chunk_sz = math.ceil(total_frames / n_chunks)
        jobs = []
        for ci in range(n_chunks):
            sf = ci * chunk_sz
            ef = min(total_frames, sf + chunk_sz)
            if sf >= ef:
                break
            jobs.append((sf, ef, str(tmp_dir / f"chunk_{ci:03d}.rgb")))

        print(f"Rendering {len(jobs)} frame chunks across {workers} CPU cores...")
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as pool:
            done_chunks = []
            for idx, res in enumerate(pool.map(_render_chunk, jobs), 1):
                done_chunks.append(res)
                print(f"  [{idx:02d}/{len(jobs):02d}] completed ({time.perf_counter() - t0:.1f}s elapsed)", flush=True)

        print("Encoding H.264 MP4 + AAC stereo audio via ffmpeg...")
        cmd = [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-pixel_format", "rgb24",
            "-video_size", f"{W}x{H}", "-framerate", str(FPS),
            "-i", "pipe:0",
            "-i", str(wav_path),
            "-c:v", "libx264", "-preset", "medium", "-crf", "17",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-shortest",
            str(mp4_path),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None
        for cpath in done_chunks:
            with open(cpath, "rb") as cf:
                while True:
                    buf = cf.read(16 * 1024 * 1024)
                    if not buf:
                        break
                    proc.stdin.write(buf)
            os.remove(cpath)
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"ffmpeg failed ({ret}):\n{stderr[-1200:]}")

    mb = mp4_path.stat().st_size / (1024 * 1024)
    print(f"DONE! Saved {mp4_path} ({mb:.2f} MB, {TOTAL_DUR:.2f}s) in {time.perf_counter() - t0:.1f}s.")

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keyframes-only", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--out", type=Path, default=DEFAULT_MP4)
    ap.add_argument("--workers", type=int, default=max(1, min(8, os.cpu_count() or 4)))
    args = ap.parse_args()
    if args.keyframes_only or not args.full:
        render_keyframes(OUT_DIR)
    if args.full:
        render_full_mp4(args.out, args.workers)

if __name__ == "__main__":
    main()
