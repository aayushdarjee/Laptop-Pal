#!/usr/bin/env python3
"""
Laptop Pal — Bunny Desktop Pet
Pixel-art bunny that roams your desktop, hops, eats carrots, and naps.
No background — the bunny floats freely on your screen.

Usage:
    python3 bunny.py &        # run in background
    nohup python3 bunny.py &  # run detached (survives terminal close)

Stop:  kill <pid>  or  Ctrl+C in terminal
"""

import os
import math
import random
import ctypes
import ctypes.util

# ── ARGB visual (must be set before pygame import) ────────────────────────────
def _find_argb_visual():
    """Find a 32-bit ARGB X11 visual for per-pixel compositor transparency."""
    try:
        xlib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")

        class XVisualInfo(ctypes.Structure):
            _fields_ = [
                ("visual",        ctypes.c_void_p),
                ("visualid",      ctypes.c_ulong),
                ("screen",        ctypes.c_int),
                ("depth",         ctypes.c_int),
                ("class_",        ctypes.c_int),
                ("red_mask",      ctypes.c_ulong),
                ("green_mask",    ctypes.c_ulong),
                ("blue_mask",     ctypes.c_ulong),
                ("colormap_size", ctypes.c_int),
                ("bits_per_rgb",  ctypes.c_int),
            ]

        xlib.XOpenDisplay.restype     = ctypes.c_void_p
        xlib.XMatchVisualInfo.restype = ctypes.c_int
        xlib.XDefaultScreen.restype   = ctypes.c_int
        xlib.XCloseDisplay.restype    = ctypes.c_int

        dpy = xlib.XOpenDisplay(None)
        if not dpy:
            return None
        scr   = xlib.XDefaultScreen(ctypes.c_void_p(dpy))
        vi    = XVisualInfo()
        found = xlib.XMatchVisualInfo(ctypes.c_void_p(dpy), scr, 32, 4,
                                      ctypes.byref(vi))
        xlib.XCloseDisplay(ctypes.c_void_p(dpy))
        return int(vi.visualid) if found else None
    except Exception:
        return None


_ARGB_VIS = _find_argb_visual()
if _ARGB_VIS:
    os.environ["SDL_VIDEO_X11_VISUALID"] = str(_ARGB_VIS)

import pygame
from pygame._sdl2 import video as _sdl2

# ── Pixel-art constants ───────────────────────────────────────────────────────
P   = 4      # screen pixels per art pixel
GW  = 14     # sprite grid width  (art pixels)
GH  = 22     # sprite grid height (art pixels)

# Canvas is just big enough for the bunny + a small carrot to the right
CW = GW * P + 24   # 80
CH = GH * P + 4    # 92

FPS     = 20
TASKBAR = 52       # reserved pixels at screen bottom

# ── Palette ───────────────────────────────────────────────────────────────────
BLK  = ( 10,  10,  10, 255)   # outline / eyes
WHT  = (255, 255, 255, 255)   # body fill
PNK  = (255, 148, 195, 255)   # ear inner / nose

ORG  = (255, 140,  30, 255)   # carrot body
DRK  = (195,  85,   8, 255)   # carrot shading
GRN  = ( 65, 175,  65, 255)   # carrot leaf
GRN2 = ( 45, 140,  45, 255)   # carrot leaf dark

ZCL  = ( 90, 170, 215, 255)   # sleep Z colour
NONE = (  0,   0,   0,   0)   # transparent

# Symbol → (colour, height_fraction_of_P)
# '_' draws a thin horizontal bar → closed eye
PIX = {
    'B': (BLK, 1.0), 'W': (WHT, 1.0), 'P': (PNK, 1.0),
    '.': (NONE,1.0), '_': (BLK, 0.3),
    'O': (ORG, 1.0), 'D': (DRK, 1.0),
    'G': (GRN, 1.0), 'H': (GRN2,1.0),
}


# ── Sprite renderer ───────────────────────────────────────────────────────────
def _blit_sprite(surf, rows, ox, oy):
    """Draw pixel-art rows onto surf at canvas offset (ox, oy)."""
    for ri, row in enumerate(rows):
        for ci, ch in enumerate(row):
            if ch == '.':
                continue
            col, frac = PIX.get(ch, (BLK, 1.0))
            h    = max(1, round(P * frac))
            vpad = (P - h) // 2
            pygame.draw.rect(surf, col,
                             (ox + ci * P, oy + ri * P + vpad, P, h))


# ── Sprite definitions (14 chars × 22 rows) ───────────────────────────────────
#  B = black  W = white  P = pink  . = transparent
#  _ = thin black bar (closed eye)

IDLE = [
    "..BBB..BBB....",   # R0   ear tips
    ".BWWB..BWWB...",   # R1
    ".BWPB..BWPB...",   # R2   pink inner ear
    ".BWPB..BWPB...",   # R3
    ".BWWB..BWWB...",   # R4   ear base
    ".BBBBBBBBBBB..",   # R5   head top
    ".BWWWWWWWWWB..",   # R6
    ".BWWBWWWBWWB..",   # R7   eyes (solid black columns)
    ".BWWBWWWBWWB..",   # R8
    ".BWWWWWWWWWB..",   # R9
    ".BWWWWPWWWWB..",   # R10  pink nose
    ".BWWWWWWWWWB..",   # R11
    ".BBBBBBBBBBB..",   # R12  head bottom
    "...BWWWWWB....",   # R13  neck
    "..BWWWWWWWB...",   # R14  body
    "..BWWWWWWWB...",   # R15
    "..BWWWWWWWB...",   # R16
    "..BBBWWWBBB...",   # R17  body bottom
    ".B..BWWWB..B..",   # R18  legs / arms
    ".B..BWWWB..B..",   # R19
    ".BBB.....BBB..",   # R20  feet
    "..............",   # R21
]

# ── Sleep: closed eyes ────────────────────────────────────────────────────────
_SLP       = list(IDLE)
_SLP[7]    = ".BWWWWWWWWWB.."   # no eye dots — white row
_SLP[8]    = ".BWW_WWW_WWB.."   # thin closed-eye bars
SLEEP_SPR  = _SLP

# ── Walk A / B: alternating feet ─────────────────────────────────────────────
_WA     = list(IDLE)
_WA[20] = ".B.BB...BB.B.."     # feet shifted inward
WALK_A  = _WA

_WB     = list(IDLE)
_WB[20] = ".BBB.....BBB.."     # feet normal (same as IDLE)
WALK_B  = _WB

# ── Hop: legs tucked ─────────────────────────────────────────────────────────
_HOP     = list(IDLE)
_HOP[18] = "..B.BWWWB.B..."
_HOP[19] = "..B.BWWWB.B..."
_HOP[20] = "..BBB...BBB..."
HOP_SPR  = _HOP

# ── Carrot (6 wide × 11 tall) ─────────────────────────────────────────────────
# Green leaves at top, orange body, dark tip at bottom.
# During eat the bottom rows disappear first (tip gets chomped).
CARROT = [
    ".GHGH.",   # R0   leafy top
    "BHHGHB",   # R1
    "BGGHGB",   # R2
    "BOOODB",   # R3   orange body starts
    "BOODOB",   # R4
    "BOODOB",   # R5
    ".BOOB.",   # R6
    ".BDOB.",   # R7
    ".BOOB.",   # R8
    "..ODB.",   # R9
    "..BB..",   # R10  tip
]


# ── Main class ────────────────────────────────────────────────────────────────
class BunnyPal:

    def __init__(self):
        pygame.init()
        pygame.font.init()

        info      = pygame.display.Info()
        self.sw   = info.current_w
        self.sh   = info.current_h

        self.px       = float(random.randint(80, max(80, self.sw - CW - 80)))
        self.py       = float(self.sh - CH - TASKBAR)
        self.ground_y = self.py

        self.win = _sdl2.Window(
            "Bunny Pal", (CW, CH),
            borderless=True, always_on_top=True, skip_taskbar=True,
        )
        self.win.position = (round(self.px), round(self.py))
        self.ren = _sdl2.Renderer(self.win)

        # Physics
        self.facing  = random.choice((-1, 1))
        self.vy      = 0.0
        self.hopping = False

        # FSM
        self.state = "idle"
        self.sf    = 50
        self.frame = 0

        # Blink timer
        self.blink_cd = random.randint(80, 160)
        self.blinking = False

        # Eat state
        self.eat_t = 0

        # Sleep Z floats
        self.zs: list = []
        self._zfonts: dict = {}

        self.clock = pygame.time.Clock()

    # ── Main loop ─────────────────────────────────────────────────────────────
    def run(self):
        running = True
        while running:
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    running = False

            self.frame += 1
            self.sf    -= 1
            self._physics()
            self._timers()

            if self.sf <= 0 and not self.hopping:
                self._pick_state()

            self._render()
            self.win.position = (round(self.px), round(self.py))
            self.clock.tick(FPS)

        pygame.quit()

    # ── Physics ───────────────────────────────────────────────────────────────
    def _physics(self):
        if self.state == "walk":
            self.px += self.facing * 1.8
        if self.hopping:
            self.px += self.facing * 4.5

        lo, hi = 0.0, float(self.sw - CW)
        if self.px < lo:
            self.px = lo
            self.facing = 1
        elif self.px > hi:
            self.px = hi
            self.facing = -1

        if self.hopping:
            self.vy += 1.2
            self.py  = min(self.py + self.vy, self.ground_y)
            if self.py >= self.ground_y:
                self.py      = self.ground_y
                self.vy      = 0.0
                self.hopping = False

    # ── Per-frame timers ──────────────────────────────────────────────────────
    def _timers(self):
        # Blink
        self.blink_cd -= 1
        if self.blink_cd == 0:
            self.blinking = True
        elif self.blink_cd < -5:
            self.blinking = False
            self.blink_cd = random.randint(80, 210)

        # Sleep Z floats
        if self.state == "sleep" and self.frame % 40 == 0:
            self.zs.append({
                "x": 60.0, "y": 14.0,
                "life": 55, "max": 55,
                "sz": random.choice([9, 10, 11]),
                "ch": random.choice(["z", "z", "Z"]),
            })
        self.zs = [z for z in self.zs if z["life"] > 0]
        for z in self.zs:
            z["y"]    -= 0.55
            z["life"] -= 1

    # ── State machine ─────────────────────────────────────────────────────────
    def _pick_state(self):
        pool = [
            ("idle",  3,  50, 140),
            ("walk",  5,  80, 220),
            ("hop",   2,   1,   1),
            ("eat",   3,  90, 200),
            ("sleep", 1, 300, 620),
        ]
        names   = [p[0] for p in pool]
        weights = [p[1] for p in pool]
        dur     = {p[0]: (p[2], p[3]) for p in pool}

        choice    = random.choices(names, weights=weights)[0]
        self.state = choice
        self.sf    = random.randint(*dur[choice])

        if choice == "walk":
            if random.random() < 0.45:
                self.facing *= -1
        elif choice == "hop":
            self._launch_hop()
        elif choice == "eat":
            self.eat_t = 0
        elif choice == "sleep":
            self.zs.clear()

    def _launch_hop(self):
        if self.hopping:
            return
        self.ground_y = self.py
        self.vy       = -13.5
        self.hopping  = True
        self.sf       = 4

    # ── Rendering ─────────────────────────────────────────────────────────────
    def _render(self):
        surf = pygame.Surface((CW, CH), pygame.SRCALPHA)
        surf.fill((0, 0, 0, 0))

        t  = self.frame

        # ── Choose base sprite ────────────────────────────────────────────────
        if self.state == "sleep":
            spr = SLEEP_SPR
        elif self.hopping:
            spr = HOP_SPR
        elif self.state == "walk":
            spr = WALK_A if (t // 5) % 2 == 0 else WALK_B
        else:
            spr = IDLE

        # ── Blink overlay (skip during sleep — already closed) ────────────────
        if self.blinking and self.state != "sleep":
            spr = list(spr)
            spr[7] = ".BWWWWWWWWWB.."
            spr[8] = ".BWW_WWW_WWB.."

        # ── Walk / eat bob (±1 art pixel = ±P screen pixels) ─────────────────
        bob = 0
        if self.state == "walk":
            bob = round(math.sin(t * 0.55) * 0.8) * P
        elif self.state == "eat":
            self.eat_t += 1
            bob = round(abs(math.sin(self.eat_t * 0.28)) * 0.6) * P

        # ── Draw bunny ────────────────────────────────────────────────────────
        _blit_sprite(surf, spr, ox=0, oy=2 + bob)

        # ── Carrot (eat state) ────────────────────────────────────────────────
        if self.state == "eat":
            # Carrot shrinks from bottom (tip disappears first)
            rows_left = max(3, len(CARROT) - self.eat_t // 14)
            cx = GW * P + 2           # just right of bunny
            cy = 4 * P + 2 + bob      # roughly head/body junction height
            _blit_sprite(surf, CARROT[:rows_left], ox=cx, oy=cy)

        # ── Sleep Z floats ────────────────────────────────────────────────────
        for z in self.zs:
            ratio = z["life"] / z["max"]
            alpha = round(255 * ratio)
            sz    = z["sz"]
            if sz not in self._zfonts:
                self._zfonts[sz] = pygame.font.SysFont(
                    "serif", sz, italic=True, bold=True
                )
            txt = self._zfonts[sz].render(z["ch"], True, ZCL)
            txt.set_alpha(alpha)
            surf.blit(txt, (round(z["x"]), round(z["y"])))

        # ── Upload + present ──────────────────────────────────────────────────
        tex = _sdl2.Texture.from_surface(self.ren, surf)
        self.ren.draw_color = (0, 0, 0, 0)
        self.ren.clear()
        self.ren.blit(tex)
        del tex
        self.ren.present()


# ── Entry point ───────────────────────────────────────────────────────────────
def main():
    try:
        BunnyPal().run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
