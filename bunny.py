#!/usr/bin/env python3
"""
Laptop Pal — Bunny Desktop Pet
A tiny bunny that roams your desktop, hops around, eats carrots, and takes naps.
No user interaction needed — just enjoy the company!

Usage:
    python3 bunny.py          # run in foreground
    python3 bunny.py &        # run in background
    nohup python3 bunny.py &  # run detached

Stop:
    Ctrl+C  (foreground)  or  kill <pid>
"""

import os
import sys
import math
import random
import ctypes
import ctypes.util

# ── ARGB visual detection (must happen before pygame import) ──────────────────
def _find_argb_visual():
    """
    Look for a 32-bit ARGB X11 visual.
    When found, SDL2 will use it so the compositor honours per-pixel alpha
    and the window background becomes truly transparent.
    """
    try:
        path = ctypes.util.find_library("X11")
        if not path:
            return None
        xlib = ctypes.CDLL(path)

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

        xlib.XOpenDisplay.restype       = ctypes.c_void_p
        xlib.XMatchVisualInfo.restype   = ctypes.c_int
        xlib.XDefaultScreen.restype     = ctypes.c_int
        xlib.XCloseDisplay.restype      = ctypes.c_int

        dpy = xlib.XOpenDisplay(None)
        if not dpy:
            return None

        scr   = xlib.XDefaultScreen(ctypes.c_void_p(dpy))
        vinfo = XVisualInfo()
        # depth=32, class=TrueColor(4)
        found = xlib.XMatchVisualInfo(
            ctypes.c_void_p(dpy), scr, 32, 4, ctypes.byref(vinfo)
        )
        xlib.XCloseDisplay(ctypes.c_void_p(dpy))
        return int(vinfo.visualid) if found else None
    except Exception:
        return None


_ARGB_VIS = _find_argb_visual()
if _ARGB_VIS:
    os.environ["SDL_VIDEO_X11_VISUALID"] = str(_ARGB_VIS)

# ── pygame ────────────────────────────────────────────────────────────────────
import pygame
from pygame._sdl2 import video as _sdl2

# ── Tunables ──────────────────────────────────────────────────────────────────
W, H      = 100, 106      # window / canvas size (pixels)
FPS       = 20
TASKBAR   = 52            # reserved pixels at screen bottom for taskbar

# ── Palette (RGBA) ────────────────────────────────────────────────────────────
TRANSP      = (  0,   0,   0,   0)
BODY        = (248, 244, 232, 255)
SHADE       = (218, 210, 190, 255)
OUTLINE     = (178, 160, 126, 255)
EAR_PINK    = (238, 166, 176, 255)
EYE_COL     = ( 38,  22,  12, 255)
SHINE       = (255, 255, 255, 255)
NOSE_COL    = (218, 116, 130, 255)
CHEEK_COL   = (244, 188, 188, 150)
TAIL_COL    = (255, 252, 252, 255)
CARROT_O    = (255, 138,  30, 255)
CARROT_D    = (210,  92,  10, 255)
LEAF_G      = ( 78, 185,  78, 255)
LEAF_D      = ( 52, 148,  52, 255)
Z_COL       = (120, 190, 228, 255)

# Fallback background (no compositor transparency)
SKY_HI  = (170, 215, 250, 235)
SKY_LO  = (140, 195, 240, 235)
GRASS_T = (108, 172,  68, 245)
GRASS_B = ( 88, 150,  55, 245)


# ── Drawing helpers ───────────────────────────────────────────────────────────
def _ov(surf, col, cx, cy, rx, ry, w=0):
    """Filled or outlined ellipse centred at (cx, cy) with radii (rx, ry)."""
    pygame.draw.ellipse(
        surf, col,
        (round(cx - rx), round(cy - ry), round(rx * 2), round(ry * 2)),
        w,
    )


def _circ(surf, col, cx, cy, r, w=0):
    pygame.draw.circle(surf, col, (round(cx), round(cy)), max(1, round(r)), w)


# ── BunnyPal ──────────────────────────────────────────────────────────────────
class BunnyPal:

    # ── init ─────────────────────────────────────────────────────────────────
    def __init__(self):
        pygame.init()
        pygame.font.init()

        # Screen size
        info     = pygame.display.Info()
        self.sw  = info.current_w
        self.sh  = info.current_h

        # Starting position (lower part of screen, random x)
        self.px       = float(random.randint(80, max(80, self.sw - W - 80)))
        self.py       = float(self.sh - H - TASKBAR)
        self.ground_y = self.py

        # SDL2 window (borderless, always on top)
        self.win = _sdl2.Window(
            "Bunny Pal", (W, H),
            borderless=True,
            always_on_top=True,
            skip_taskbar=True,
        )
        self.win.position = (round(self.px), round(self.py))
        self.ren          = _sdl2.Renderer(self.win)

        # True if compositor will honour per-pixel alpha
        self.transparent = (_ARGB_VIS is not None)

        # Cached Z-float fonts  {size: Font}
        self._zfonts: dict = {}

        # ── Kinematics ────────────────────────────────────────────────────────
        self.facing   = random.choice((-1, 1))   # −1 = left, +1 = right
        self.vy       = 0.0                       # vertical velocity
        self.hopping  = False

        # ── Finite-state machine ──────────────────────────────────────────────
        # states: idle | walk | hop | eat | sleep
        self.state = "idle"
        self.sf    = 50    # frames remaining in current state
        self.frame = 0     # global tick counter

        # ── Per-state data ────────────────────────────────────────────────────
        self.blink_cd  = random.randint(80, 160)
        self.blinking  = False
        self.sniff_cd  = random.randint(40, 100)
        self.sniffing  = False
        self.eat_t     = 0      # frames in eat state
        self.zs        = []     # sleep Z-floats: list[dict]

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
            self._tick_timers()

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

        # Clamp to screen horizontally
        lo, hi = 0.0, float(self.sw - W)
        if self.px < lo:
            self.px = lo
            self.facing = 1
        elif self.px > hi:
            self.px = hi
            self.facing = -1

        # Hop arc
        if self.hopping:
            self.vy += 1.2
            self.py  = min(self.py + self.vy, self.ground_y)
            if self.py >= self.ground_y:
                self.py      = self.ground_y
                self.vy      = 0.0
                self.hopping = False

    # ── Per-frame timers ──────────────────────────────────────────────────────
    def _tick_timers(self):
        # Blink
        self.blink_cd -= 1
        if self.blink_cd == 0:
            self.blinking = True
        elif self.blink_cd < -5:
            self.blinking = False
            self.blink_cd = random.randint(80, 220)

        # Nose twitch / sniff
        self.sniff_cd -= 1
        if self.sniff_cd == 0:
            self.sniffing = True
        elif self.sniff_cd < -8:
            self.sniffing = False
            self.sniff_cd = random.randint(40, 130)

        # Sleep Z-floats
        if self.state == "sleep" and self.frame % 40 == 0:
            self.zs.append({
                "x":    72.0,
                "y":    22.0,
                "life": 55,
                "max":  55,
                "sz":   random.choice([9, 10, 11]),
                "ch":   random.choice(["z", "z", "Z"]),
            })
        self.zs = [z for z in self.zs if z["life"] > 0]
        for z in self.zs:
            z["y"]    -= 0.55
            z["life"] -= 1

    # ── State machine ─────────────────────────────────────────────────────────
    def _pick_state(self):
        pool = (
            ("idle",  3,  50, 140),
            ("walk",  5,  80, 220),
            ("hop",   2,   1,   1),
            ("eat",   3,  90, 200),
            ("sleep", 1, 300, 620),
        )
        names   = [p[0] for p in pool]
        weights = [p[1] for p in pool]
        choice  = random.choices(names, weights=weights)[0]
        dur     = {p[0]: (p[2], p[3]) for p in pool}

        self.state = choice
        self.sf    = random.randint(*dur[choice])

        if choice == "walk":
            if random.random() < 0.45:
                self.facing *= -1       # randomly turn around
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
        self.sf       = 4   # hop drives itself; pick_state called after landing

    # ── Rendering ─────────────────────────────────────────────────────────────
    def _render(self):
        # Draw everything onto a per-pixel-alpha surface
        surf = pygame.Surface((W, H), pygame.SRCALPHA)
        surf.fill(TRANSP)

        if not self.transparent:
            self._draw_bg(surf)

        if self.state == "sleep":
            self._draw_sleep(surf)
        else:
            self._draw_awake(surf)

        self._draw_zfloats(surf)

        # Upload to GPU and present
        tex = _sdl2.Texture.from_surface(self.ren, surf)
        self.ren.draw_color = (0, 0, 0, 0)
        self.ren.clear()
        self.ren.blit(tex)
        del tex
        self.ren.present()

    # ── Fallback background (sky + grass) ─────────────────────────────────────
    def _draw_bg(self, surf):
        pygame.draw.rect(surf, SKY_HI, (0,  0, W, 55))
        pygame.draw.rect(surf, SKY_LO, (0, 28, W, 27))
        pygame.draw.rect(surf, GRASS_T, (0, 55, W, H - 55))
        pygame.draw.rect(surf, GRASS_B, (0, 64, W,  6))
        # tiny clouds
        for cx, cy, rw in [(16, 13, 9), (58, 8, 11), (80, 16, 8)]:
            _ov(surf, (255, 255, 255, 155), cx,      cy,     rw,    5)
            _ov(surf, (255, 255, 255, 140), cx + 8,  cy - 3, rw - 2, 4)

    # ── Awake bunny ───────────────────────────────────────────────────────────
    def _draw_awake(self, surf):
        t = self.frame
        f = self.facing

        # Vertical bob
        bob = 0.0
        if self.state == "walk":
            bob = math.sin(t * 0.55) * 2.5
        elif self.state == "eat":
            self.eat_t += 1
            bob = abs(math.sin(self.eat_t * 0.28)) * 2.8

        # Slight forward lean when hopping
        lean = (f * 4) if self.hopping else 0.0

        foot = 96 + bob       # y of feet in canvas coords
        bx   = 50 - f * 2    # body centre-x (shifts slightly by direction)

        # ── Tail ──────────────────────────────────────────────────────────────
        _ov(surf, TAIL_COL, 50 - f * 17, foot - 21, 7,   5.5)
        _ov(surf, OUTLINE,  50 - f * 17, foot - 21, 7,   5.5, 1)

        # ── Body ──────────────────────────────────────────────────────────────
        by = foot - 19
        _ov(surf, BODY,    bx,        by, 18, 14)
        _ov(surf, OUTLINE, bx,        by, 18, 14, 1)

        # ── Back haunch ───────────────────────────────────────────────────────
        _ov(surf, SHADE,   bx - f*12, foot -  9, 8, 8)
        _ov(surf, OUTLINE, bx - f*12, foot -  9, 8, 8, 1)

        # ── Head ──────────────────────────────────────────────────────────────
        hx = bx + f * 14 + lean
        hy = foot - 46
        _ov(surf, BODY,    hx, hy, 13, 12)
        _ov(surf, OUTLINE, hx, hy, 13, 12, 1)

        # ── Ears ──────────────────────────────────────────────────────────────
        # Gentle sway when idle/eating; swept back when hopping
        if self.hopping:
            ear_wig = -3.0
        elif self.state in ("idle", "eat"):
            ear_wig = math.sin(t * 0.18) * 2.2
        else:
            ear_wig = 0.0

        for i, (ox, ws) in enumerate([(-4, 1.0), (5, -0.6)]):
            ex = hx + f * ox + ear_wig * ws
            ey = hy - 19
            _ov(surf, BODY,     ex, ey,  4.5, 10)
            _ov(surf, OUTLINE,  ex, ey,  4.5, 10, 1)
            _ov(surf, EAR_PINK, ex, ey,  2.3,  7)

        # ── Cheek blush ───────────────────────────────────────────────────────
        ck = pygame.Surface((12, 8), pygame.SRCALPHA)
        pygame.draw.ellipse(ck, CHEEK_COL, (0, 0, 12, 8))
        surf.blit(ck, (round(hx + f * 4 - 6), round(hy + 2)))

        # ── Eye ───────────────────────────────────────────────────────────────
        ex_c = hx + f * 7
        ey_c = hy - 2
        if self.blinking:
            pygame.draw.arc(
                surf, EYE_COL,
                (round(ex_c - 4), round(ey_c - 3), 8, 6),
                0, math.pi, 2,
            )
        else:
            _circ(surf, EYE_COL, ex_c,       ey_c,       4.0)
            _circ(surf, SHINE,   ex_c + 1.5, ey_c - 1.5, 1.5)

        # ── Nose (twitches up on sniff) ───────────────────────────────────────
        ny = hy + 4 + (1.8 if self.sniffing else 0)
        _ov(surf, NOSE_COL, hx + f * 10, ny, 3, 2)

        # ── Front leg ─────────────────────────────────────────────────────────
        leg_sw = math.sin(t * 0.55) * 3.5 if self.state == "walk" else 0.0
        if self.hopping:
            leg_sw = 4.0 * f   # extend forward
        lfx = hx - f * 5
        _ov(surf, BODY,    lfx, foot - 8 + leg_sw, 5.5, 9)
        _ov(surf, OUTLINE, lfx, foot - 8 + leg_sw, 5.5, 9, 1)

        # ── Carrot (eat state) ────────────────────────────────────────────────
        if self.state == "eat":
            self._draw_carrot(surf, hx + f * 21, foot - 3, f)

    # ── Carrot ────────────────────────────────────────────────────────────────
    def _draw_carrot(self, surf, cx, cy, f):
        """Animated carrot being chomped bite by bite."""
        chew   = abs(math.sin(self.eat_t * 0.30)) * 3.5
        eaten  = min(self.eat_t // 14, 17)       # increases as bunny eats
        length = max(5, 22 - eaten)              # carrot shrinks over time

        # Carrot body – tapered orange cylinder drawn with circles
        for i in range(length):
            frac  = i / max(length - 1, 1)
            r     = max(1, round(4 - frac * 2.8))
            red   = round(255 - 35 * frac)
            grn   = round(138 - 68 * frac)
            col   = (red, grn, 20, 255)
            _circ(surf, col, cx + f * i, cy + chew * 0.25, r)

        # Pointy tip
        _circ(surf, CARROT_D, cx + f * (length - 1), cy + chew * 0.25, 1.5)

        # Leafy green tops (at the bunny's mouth end)
        for ang in [22, 48, 72, 98]:
            a    = math.radians(ang * (-1 if f > 0 else 1))
            gx0  = cx - f * 4
            gx1  = gx0 + math.cos(a) * 9
            gy1  = cy  - abs(math.sin(a)) * 8
            col  = LEAF_G if ang % 48 < 24 else LEAF_D
            pygame.draw.line(
                surf, col,
                (round(gx0), round(cy)),
                (round(gx1), round(gy1)),
                2,
            )

    # ── Sleeping bunny ────────────────────────────────────────────────────────
    def _draw_sleep(self, surf):
        cx, by = 46, 86

        # Tail peeking out
        _ov(surf, TAIL_COL, cx - 22, by - 2, 7,  5)
        _ov(surf, OUTLINE,  cx - 22, by - 2, 7,  5, 1)

        # Curled-up body
        _ov(surf, BODY,    cx, by, 21, 12)
        _ov(surf, OUTLINE, cx, by, 21, 12, 1)

        # Head resting to the right
        hx, hy = cx + 15, by - 25
        _ov(surf, BODY,    hx, hy, 12, 11)
        _ov(surf, OUTLINE, hx, hy, 12, 11, 1)

        # Drooped ears
        for dx in (-3, 6):
            ex = hx + dx
            _ov(surf, BODY,     ex, hy - 14, 4.5, 9)
            _ov(surf, OUTLINE,  ex, hy - 14, 4.5, 9, 1)
            _ov(surf, EAR_PINK, ex, hy - 14, 2.2, 6.5)

        # Closed eyes (arc)
        pygame.draw.arc(
            surf, EYE_COL,
            (round(hx - 2), round(hy - 7), 10, 7),
            0, math.pi, 2,
        )

        # Tiny content smile
        pygame.draw.arc(
            surf, OUTLINE,
            (round(hx + 1), round(hy + 1), 8, 5),
            math.pi + 0.35, 2 * math.pi - 0.35, 1,
        )

    # ── Sleep Z-floats ────────────────────────────────────────────────────────
    def _draw_zfloats(self, surf):
        for z in self.zs:
            ratio = z["life"] / z["max"]
            alpha = round(255 * ratio)

            sz = z["sz"]
            if sz not in self._zfonts:
                self._zfonts[sz] = pygame.font.SysFont(
                    "serif", sz, italic=True, bold=True
                )
            font = self._zfonts[sz]

            txt = font.render(z["ch"], True, Z_COL)
            txt.set_alpha(alpha)
            surf.blit(
                txt,
                (round(z["x"] - txt.get_width() / 2),
                 round(z["y"] - txt.get_height() / 2)),
            )


# ── Entry point ───────────────────────────────────────────────────────────────
def main():
    try:
        BunnyPal().run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
