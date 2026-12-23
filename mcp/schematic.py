"""Draw an LTspice schematic (.asc) of source + matching ladder + antenna, and a PNG of it.

Layout is deterministic: parts are placed left to right on one signal rail, so the drawing
always matches the element list. Used by the make_schematic tool in ltspice_server.py.

Elements are listed from the 50-ohm input to the antenna. Each is a dict:
  {"type": "series_L" | "shunt_L", "value": <nH>, optional "rser_ohm", "cpar_pF"}
  {"type": "series_C" | "shunt_C", "value": <pF>, optional "esr_ohm", "esl_nH"}
  {"type": "line", "z0_ohm": <ohm>, "td_ps": <one-way delay in ps>}
Shunt parts also accept "via_nH" (default 0.3).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

TYPES = ("series_L", "shunt_L", "series_C", "shunt_C", "line")
RAIL = 160


def normalise(elements: list[dict], f0: float = 2.45e9) -> list[dict]:
    """Validate the elements and fill in library-default parasitics."""
    if not elements:
        raise ValueError("elements is empty")
    out, n = [], {"L": 0, "C": 0, "T": 0}
    for i, e in enumerate(elements, 1):
        t = e.get("type")
        if t not in TYPES:
            raise ValueError(f"element {i}: type must be one of {TYPES}, got {t!r}")
        d = {"type": t}
        if t == "line":
            d.update(z0_ohm=float(e["z0_ohm"]), td_ps=float(e["td_ps"]))
            check, k = (d["z0_ohm"], d["td_ps"]), "T"
        else:
            v, k = float(e["value"]), t[-1]
            d["value"] = v
            check = (v,)
            if k == "L":
                # Q = 45 at 2.4 GHz with sqrt(f) loss, evaluated at band centre f0
                rs = 2 * math.pi * 2.4e9 * v * 1e-9 / 45 * math.sqrt(f0 / 2.4e9)
                d["rser_ohm"] = float(e.get("rser_ohm", rs))
                d["cpar_pF"] = float(e.get("cpar_pF", 0.15))
            else:
                d["esr_ohm"] = float(e.get("esr_ohm", 0.15))
                d["esl_nH"] = float(e.get("esl_nH", 0.4))
            if t.startswith("shunt"):
                d["via_nH"] = float(e.get("via_nH", 0.3))
        if not all(math.isfinite(c) and c > 0 for c in check):
            raise ValueError(f"element {i}: values must be positive numbers")
        n[k] += 1
        d["name"] = f"{k}{n[k]}"
        out.append(d)
    return out


def expected_s11(els: list[dict], ant, f: np.ndarray) -> np.ndarray:
    """S11 of the same circuit from circuit theory, independent of the drawing.

    `ant` is (R, L, C) for a parallel R-L-C antenna, or an array of its impedance at each f."""
    w = 2 * np.pi * f
    if isinstance(ant, tuple):
        r, l, c = ant
        z = 1 / (1 / r + 1 / (1j * w * l) + 1j * w * c)
    else:
        z = ant
    for e in reversed(els):
        t = e["type"]
        if t == "line":
            z0, tan = e["z0_ohm"], np.tan(w * e["td_ps"] * 1e-12)
            z = z0 * (z + 1j * z0 * tan) / (z0 + 1j * z * tan)
            continue
        if t.endswith("L"):
            zs = e["rser_ohm"] + 1j * w * e["value"] * 1e-9
            zp = 1 / (1 / zs + 1j * w * e["cpar_pF"] * 1e-12)
        else:
            zp = e["esr_ohm"] + 1j * w * e["esl_nH"] * 1e-9 + 1 / (1j * w * e["value"] * 1e-12)
        if t.startswith("series"):
            z = z + zp
        else:
            z = 1 / (1 / z + 1 / (zp + 1j * w * e["via_nH"] * 1e-9))
    return (z - 50) / (z + 50)


def _g(v: float) -> str:
    return f"{v:.6g}"


def build_asc(els: list[dict], ant, title: str,
              f_start: float, f_stop: float, points: int) -> str:
    body: list[str] = []
    wires: list[str] = []
    flags: list[str] = []

    def wire(x1, y1, x2, y2):
        if (x1, y1) != (x2, y2):
            wires.append(f"WIRE {x1} {y1} {x2} {y2}")

    def sym(kind, x, y, rot, name, value, spice="", windows=(), value2="", prefix=""):
        body.append(f"SYMBOL {kind} {x} {y} {rot}")
        body.extend(windows)
        body.append(f"SYMATTR InstName {name}")
        if prefix:
            body.append(f"SYMATTR Prefix {prefix}")
        body.append(f'SYMATTR Value {value or chr(34) * 2}')
        if value2:
            body.append(f"SYMATTR Value2 {value2}")
        if spice:
            body.append(f"SYMATTR SpiceLine {spice}")

    def part_attrs(e):
        if e["type"].endswith("L"):
            return "ind", f"{_g(e['value'])}n", f"Rser={_g(e['rser_ohm'])} Cpar={_g(e['cpar_pF'])}p"
        return "cap", f"{_g(e['value'])}p", f"Rser={_g(e['esr_ohm'])} Lser={_g(e['esl_nH'])}n"

    # span (in the pin-to-pin direction) of a 2-terminal part placed with sym(): res/ind pins are
    # 80 apart, cap pins are 64 apart (from the library .asy files) regardless of rotation.
    def span(kind):
        return 64 if kind == "cap" else 80

    def place_rail(entry_x, kind, name, val, sp="", windows=(), y=RAIL):
        """Place a 2-terminal part horizontally (R90) on a horizontal rail at height y, with its
        far pin at entry_x. Returns the near-pin x (where the next part/wire continues)."""
        anchor_x = entry_x + (96 if kind != "cap" else 64)
        sym(kind, anchor_x, y - 16, "R90", name, val, sp, windows)
        return entry_x + span(kind)

    def place_vert(x, kind, name, val, sp, y):
        """Place a 2-terminal part vertically (R0) on column x with its top pin at y.
        Returns the y of the bottom pin (where the next part/ground continues)."""
        anchor_y = y if kind == "cap" else y - 16
        sym(kind, x - 16, anchor_y, "R0", name, val, sp)
        return y + span(kind)

    max_y = [RAIL + 160]  # tracks the deepest ground return, for sheet/text sizing

    # source
    x = 96
    wire(x, RAIL, x, RAIL + 32)
    sym("voltage", x, RAIL + 16, "R0", "V1", "", "Rser=50", value2="AC 1")
    flags.append(f"FLAG {x} {RAIL + 112} 0")
    flags.append(f"FLAG {x + 64} {RAIL} in")
    last = x                    # rail is drawn up to here
    x += 160

    for e in els:
        t = e["type"]
        if t == "line":
            cx = x + 48
            wire(last, RAIL, x, RAIL)
            sym("tline", cx, RAIL + 16, "R0", e["name"], f"Td={_g(e['td_ps'])}p Z0={_g(e['z0_ohm'])}",
                windows=("WINDOW 3 0 72 Top 2",))
            for gx in (x, x + 96):
                wire(gx, RAIL + 32, gx, RAIL + 64)
                flags.append(f"FLAG {gx} {RAIL + 64} 0")
            last, x = x + 96, x + 224
        elif t == "series_L":
            # explicit decomposition (matches stage3_full_chain_v3.net): ideal L (Rser=0) in
            # series with an explicit loss resistor, with an explicit Cpar across the L+R pair.
            entry = x
            wire(last, RAIL, entry, RAIL)
            exit1 = place_rail(entry, "ind", e["name"], f"{_g(e['value'])}n", "Rser=0",
                                ("WINDOW 0 0 56 VBottom 2", "WINDOW 3 32 56 VTop 2"))
            wire(exit1, RAIL, exit1 + 48, RAIL)
            exit2 = place_rail(exit1 + 48, "res", f"Rser_{e['name']}", _g(e["rser_ohm"]), "",
                               ("WINDOW 0 0 56 VBottom 2", "WINDOW 3 32 56 VTop 2"))
            bridge_y = RAIL - 96
            wire(entry, RAIL, entry, bridge_y)
            wire(exit2, RAIL, exit2, bridge_y)
            wire(entry, bridge_y, entry + 72, bridge_y)
            cexit = place_rail(entry + 72, "cap", f"Cpar_{e['name']}", f"{_g(e['cpar_pF'])}p", "",
                               ("WINDOW 0 0 32 VBottom 2", "WINDOW 3 32 32 VTop 2"), y=bridge_y)
            wire(cexit, bridge_y, exit2, bridge_y)
            last, x = exit2, exit2 + 112
        elif t == "series_C":
            # explicit decomposition (matches stage3_full_chain_v3.net): ideal C (Rser=0) in
            # series with an explicit ESR resistor and an explicit ESL inductor.
            entry = x
            wire(last, RAIL, entry, RAIL)
            exit1 = place_rail(entry, "cap", e["name"], f"{_g(e['value'])}p", "Rser=0",
                                ("WINDOW 0 0 32 VBottom 2", "WINDOW 3 32 32 VTop 2"))
            wire(exit1, RAIL, exit1 + 48, RAIL)
            exit2 = place_rail(exit1 + 48, "res", f"Resr_{e['name']}", _g(e["esr_ohm"]), "",
                                ("WINDOW 0 0 56 VBottom 2", "WINDOW 3 32 56 VTop 2"))
            wire(exit2, RAIL, exit2 + 48, RAIL)
            exit3 = place_rail(exit2 + 48, "ind", f"Lesl_{e['name']}", f"{_g(e['esl_nH'])}n", "Rser=0",
                                ("WINDOW 0 0 56 VBottom 2", "WINDOW 3 32 56 VTop 2"))
            last, x = exit3, exit3 + 112
        elif t == "shunt_C":
            # explicit decomposition (matches stage3_full_chain_v3.net): ideal C (Rser=0) ->
            # explicit ESR resistor -> explicit ESL inductor -> explicit via inductor -> ground.
            wire(last, RAIL, x, RAIL)
            y = RAIL + 48
            wire(x, RAIL, x, y)
            chain = [("cap", e["name"], f"{_g(e['value'])}p", "Rser=0"),
                     ("res", f"Resr_{e['name']}", _g(e["esr_ohm"]), ""),
                     ("ind", f"Lesl_{e['name']}", f"{_g(e['esl_nH'])}n", "Rser=0"),
                     ("ind", f"Lvia_{e['name']}", f"{_g(e['via_nH'])}n", "Rser=0")]
            for kind, name, val, sp in chain:
                y = place_vert(x, kind, name, val, sp, y)
            flags.append(f"FLAG {x} {y} 0")
            max_y[0] = max(max_y[0], y)
            last, x = x, x + 208
        else:  # shunt_L
            # explicit decomposition, mirroring series_L (ideal L + explicit loss resistor with
            # an explicit Cpar bridging both) followed by the explicit via inductor to ground.
            wire(last, RAIL, x, RAIL)
            wire(x, RAIL, x, RAIL + 48)
            entry = RAIL + 48
            exit1 = place_vert(x, "ind", e["name"], f"{_g(e['value'])}n", "Rser=0", entry)
            exit2 = place_vert(x, "res", f"Rser_{e['name']}", _g(e["rser_ohm"]), "", exit1)
            bridge_x = x + 96
            wire(x, entry, bridge_x, entry)
            cexit = place_vert(bridge_x, "cap", f"Cpar_{e['name']}", f"{_g(e['cpar_pF'])}p", "", entry)
            wire(bridge_x, cexit, bridge_x, exit2)
            wire(bridge_x, exit2, x, exit2)
            via_bottom = place_vert(x, "ind", f"Lvia_{e['name']}", f"{_g(e['via_nH'])}n", "Rser=0", exit2)
            flags.append(f"FLAG {x} {via_bottom} 0")
            max_y[0] = max(max_y[0], via_bottom)
            last, x = x, x + 208

    # antenna: R || L || C to ground
    x += 32
    wire(last, RAIL, x - 48, RAIL)
    flags.append(f"FLAG {x - 48} {RAIL} ant")
    last = x - 48
    ax0 = x
    if isinstance(ant, tuple):
        r, l, c = ant
        shown = (("res", "R_ant", _g(r), ""), ("ind", "L_ant", f"{_g(l * 1e9)}n", "Rser=0"),
                 ("cap", "C_ant", f"{_g(c * 1e12)}p", ""))
    else:                       # impedance table: subcircuit ANTENNA in data/antenna.lib
        shown = (("res", "X_ant", "ANTENNA", ""),)
    for kind, name, val, sp in shown:
        wire(last, RAIL, x, RAIL)
        wire(x, RAIL, x, RAIL + 48)
        top = RAIL + 48
        sym(kind, x - 16, top if kind == "cap" else top - 16, "R0", name, val, sp,
            prefix="X" if name == "X_ant" else "")
        wire(x, top + (64 if kind == "cap" else 80), x, RAIL + 160)
        flags.append(f"FLAG {x} {RAIL + 160} 0")
        last, x = x, x + 160

    y = max(RAIL + 320, max_y[0] + 64)
    text = [f"TEXT 48 48 Left 2 ;{title}",
            f"TEXT {ax0} 96 Left 2 ;Antenna model",
            f"TEXT 48 {y} Left 2 !.ac lin {int(points)} {f_start:.9g} {f_stop:.9g}",
            f"TEXT 48 {y + 32} Left 2 !.net V1",
            f"TEXT 48 {y + 64} Left 2 ;Plot S11(V1) after running"]
    if not isinstance(ant, tuple):
        text.insert(4, f'TEXT 48 {y + 96} Left 2 !.inc "../../data/antenna.lib"')
    ty = y
    for e in els:
        if e["type"] == "line":
            s = f"{e['name']}: microstrip, Z0 {_g(e['z0_ohm'])} ohm, delay {_g(e['td_ps'])} ps"
        elif e["type"] == "series_L":
            s = (f"{e['name']}: ideal {_g(e['value'])} nH (Rser=0) + explicit Rser_{e['name']} "
                 f"{e['rser_ohm']:.3g} ohm, with explicit Cpar_{e['name']} {_g(e['cpar_pF'])} pF across both")
        elif e["type"] == "shunt_C":
            s = (f"{e['name']}: ideal {_g(e['value'])} pF (Rser=0) + explicit Resr_{e['name']} "
                 f"{_g(e['esr_ohm'])} ohm + explicit Lesl_{e['name']} {_g(e['esl_nH'])} nH + "
                 f"explicit Lvia_{e['name']} {_g(e['via_nH'])} nH, all in series to ground")
        elif e["type"] == "series_C":
            s = (f"{e['name']}: ideal {_g(e['value'])} pF (Rser=0) + explicit Resr_{e['name']} "
                 f"{_g(e['esr_ohm'])} ohm + explicit Lesl_{e['name']} {_g(e['esl_nH'])} nH, all in series")
        elif e["type"] == "shunt_L":
            s = (f"{e['name']}: ideal {_g(e['value'])} nH (Rser=0) + explicit Rser_{e['name']} "
                 f"{e['rser_ohm']:.3g} ohm, with explicit Cpar_{e['name']} {_g(e['cpar_pF'])} pF across both, "
                 f"+ explicit Lvia_{e['name']} {_g(e['via_nH'])} nH to ground")
        elif e["type"].endswith("L"):
            s = f"{e['name']}: {_g(e['value'])} nH, series loss {e['rser_ohm']:.3g} ohm, Cpar {_g(e['cpar_pF'])} pF"
        else:
            s = f"{e['name']}: {_g(e['value'])} pF, ESR {_g(e['esr_ohm'])} ohm, ESL {_g(e['esl_nH'])} nH"
        text.append(f"TEXT 480 {ty} Left 2 ;{s}")
        ty += 32
    head = ["Version 4", f"SHEET 1 {max(x + 160, 1200)} {max(ty, y + 128) + 64}"]
    return "\n".join(head + wires + flags + body + text) + "\n"


def _rot(px, py, rot):
    return (px, py) if rot == "R0" else (-py, px)       # R90, y down


def render_png(asc: str, sym_dir: Path, png: Path) -> None:
    """Render the circuit in the .asc using LTspice's own symbol files.

    Simulation commands and notes stay in the .asc but are left out of the picture. The parts to
    buy (C1, L1, ...) are drawn in orange; everything else is blue-grey."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    import re

    nums = [list(map(int, ln.split()[1:])) for ln in asc.splitlines() if ln.startswith("WIRE")]
    flags = [list(map(int, ln.split()[1:3])) for ln in asc.splitlines() if ln.startswith("FLAG")]
    xs = [v for n in nums for v in n[::2]] + [f[0] for f in flags]
    ys = [v for n in nums for v in n[1::2]] + [f[1] for f in flags]
    x0, x1, y0, y1 = min(xs) - 60, max(xs) + 130, min(ys) - 95, max(ys) + 40
    fig = plt.figure(figsize=((x1 - x0) / 90, (y1 - y0) / 90))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(x0, x1)
    ax.set_ylim(y1, y0)
    ax.axis("off")
    col, buy = "#4a6078", "#c2410c"
    part = re.compile(r"^[LC]\d+$")
    names, idx = [], -1
    for ln in asc.splitlines():
        if ln.startswith("SYMATTR InstName"):
            names.append(ln.split()[2])
    ends: dict[tuple, int] = {}
    cur = None

    def label(sx, sy, rot, win, s):
        px, py, just = win
        X, Y = _rot(px, py, rot)
        vert = just.startswith("V")
        own = part.match(names[idx])
        gap = 0 if vert or just in ("Top", "Bottom") else 6
        ax.text(sx + X + gap, sy + Y, s, fontsize=15 if own else 12.5, color=buy if own else "black",
                weight="bold" if own else "normal", ha="center" if vert or just in ("Top", "Bottom") else "left",
                va={"VBottom": "bottom", "VTop": "top", "Bottom": "bottom", "Top": "top"}.get(just, "center"))

    def draw_symbol(kind, sx, sy, rot):
        wins = {}
        col = buy if part.match(names[idx]) else "#4a6078"
        for ln in (sym_dir / f"{kind}.asy").read_text(errors="ignore").splitlines():
            p = ln.split()
            if not p:
                continue
            if p[0] == "LINE":
                a, b = _rot(int(p[2]), int(p[3]), rot), _rot(int(p[4]), int(p[5]), rot)
                ax.plot([sx + a[0], sx + b[0]], [sy + a[1], sy + b[1]], color=col, lw=2)
            elif p[0] in ("CIRCLE", "ARC"):
                x1, y1, x2, y2 = map(int, p[2:6])
                cx, cy, rx, ry = (x1 + x2) / 2, (y1 + y2) / 2, abs(x2 - x1) / 2, abs(y2 - y1) / 2
                a1, a2 = 0.0, 2 * math.pi
                if p[0] == "ARC":
                    xs, ys, xe, ye = map(int, p[6:10])
                    a1 = math.atan2(-(ys - cy) / ry, (xs - cx) / rx)
                    a2 = math.atan2(-(ye - cy) / ry, (xe - cx) / rx)
                    if a2 <= a1:
                        a2 += 2 * math.pi
                pts = [_rot(cx + rx * math.cos(a), cy - ry * math.sin(a), rot) for a in np.linspace(a1, a2, 40)]
                ax.plot([sx + q[0] for q in pts], [sy + q[1] for q in pts], color=col, lw=2)
            elif p[0] == "WINDOW":
                wins[p[1]] = (int(p[2]), int(p[3]), p[4])
            elif p[0] == "PIN":
                q = _rot(int(p[1]), int(p[2]), rot)
                k = (sx + q[0], sy + q[1])
                ends[k] = ends.get(k, 0) + 1
        return wins

    def flush():
        if cur:
            label(cur["x"], cur["y"], cur["rot"], cur["w"]["0"], cur.get("InstName", ""))
            v = cur.get("Value", "").replace('""', "") or cur.get("Value2", "")
            if cur["kind"] == "voltage":
                v += "  50 ohm"
            if cur.get("Value") == "ANTENNA":
                v = "(from file)"
            label(cur["x"], cur["y"], cur["rot"], cur["w"]["3"], v)

    for ln in asc.splitlines()[2:]:
        p = ln.split()
        if p[0] in ("SYMBOL", "TEXT"):
            flush()
            cur = None
        if p[0] == "WIRE":
            a = list(map(int, p[1:5]))
            ax.plot(a[::2], a[1::2], color=col, lw=2)
            for k in ((a[0], a[1]), (a[2], a[3])):
                ends[k] = ends.get(k, 0) + 1
        elif p[0] == "FLAG":
            fx, fy = int(p[1]), int(p[2])
            if p[3] == "0":
                for i, hw in enumerate((16, 10, 4)):
                    ax.plot([fx - hw, fx + hw], [fy + 6 * i] * 2, color=col, lw=2)
            else:
                ax.plot(fx, fy, "s", color=col, ms=4)
                ax.text(fx, fy - 8, p[3], fontsize=12.5, ha="center", va="bottom", color="#475569")
        elif p[0] == "SYMBOL":
            idx += 1
            cur = {"kind": p[1], "x": int(p[2]), "y": int(p[3]), "rot": p[4]}
            cur["w"] = draw_symbol(p[1], cur["x"], cur["y"], p[4])
        elif p[0] == "WINDOW" and cur:
            cur["w"][p[1]] = (int(p[2]), int(p[3]), p[4])
        elif p[0] == "SYMATTR" and cur:
            cur[p[1]] = ln.split(None, 2)[2] if len(p) > 2 else ""
        elif p[0] == "TEXT":
            t = ln.split(None, 5)[5]
            if t == ";Antenna model":
                ax.text(int(p[1]) - 20, int(p[2]), "Antenna", fontsize=15, va="center", weight="bold")
    flush()
    for (jx, jy), cnt in ends.items():
        if cnt >= 3:
            ax.plot(jx, jy, "o", color=col, ms=5)
    fig.savefig(png, dpi=150, facecolor="white")
    plt.close(fig)
