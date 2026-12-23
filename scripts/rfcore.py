"""Shared calculations for rf_matcher: job settings, part models and the ladder solver.

A design is a list of parts ordered from the 50-ohm input to the antenna. Each part is series or
shunt; a 1.5 mm FR-4 microstrip joins neighbouring parts and every shunt part has a 0.3 nH via.
Voltage and current are carried from the antenna back to the input, which gives both the input
impedance and the true network loss (power into the antenna / power into the network).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import skrf as rf
from skrf.media import MLine

ROOT = Path(__file__).resolve().parent.parent
DATA, RESULTS = ROOT / "data", ROOT / "results"
Z0 = 50.0
VIA_H = 0.3e-9
LINE_M = 1.5e-3
TOPOLOGIES = {
    "L (series-then-shunt)": ("series", "shunt"),
    "L (shunt-then-series)": ("shunt", "series"),
    "Pi (shunt-series-shunt)": ("shunt", "series", "shunt"),
    "T (series-shunt-series)": ("series", "shunt", "series"),
}
DEFAULTS = {"points": 101, "s11_limit_db": -15.0, "loss_limit_db": -0.8, "mc_s11_limit_db": -12.0,
            "mc_runs": 500, "tolerance_pct": 5.0, "yield_target_pct": 90.0}


def load_job() -> dict:
    return {**DEFAULTS, **json.loads((DATA / "job.json").read_text(encoding="utf-8"))}


def band(job: dict) -> np.ndarray:
    return np.linspace(job["f_start_ghz"], job["f_stop_ghz"], job["points"]) * 1e9


def antenna_z(f: np.ndarray) -> np.ndarray:
    n = rf.Network(str(DATA / "antenna.s1p"))
    if n.f[0] > f[0] + 1 or n.f[-1] < f[-1] - 1:
        raise SystemExit("data/antenna.s1p does not cover the band in data/job.json")
    s = np.interp(f, n.f, n.s[:, 0, 0].real) + 1j * np.interp(f, n.f, n.s[:, 0, 0].imag)
    return Z0 * (1 + s) / (1 - s)


def load_parts() -> list[dict]:
    lib = json.loads((DATA / "components.json").read_text(encoding="utf-8"))
    out = [{"kind": "C", "value": r["value_pF"], "label": f"{r['value_pF']:g} pF", "rec": r}
           for r in lib["capacitors"]["values"] if not r["excluded"]]
    return out + [{"kind": "L", "value": r["value_nH"], "label": f"{r['value_nH']:g} nH", "rec": r}
                  for r in lib["inductors"]["values"] if not r["excluded"]]


def rser(part: dict, f):
    return part["rec"]["ESR_at_2p4GHz_ohm"] * np.sqrt(f / 2.4e9)


def part_z(part: dict, f: np.ndarray, scale: float = 1.0) -> np.ndarray:
    """Impedance with parasitics. `scale` moves the value and its parasitics together (tolerance)."""
    w, r = 2 * np.pi * f, part["rec"]
    if part["kind"] == "C":
        return r["ESR_ohm"] * scale + 1j * w * r["ESL_H"] * scale + 1 / (1j * w * r["value_F"] * scale)
    zs = rser(part, f) * scale + 1j * w * r["value_H"] * scale
    return 1 / (1 / zs + 1j * w * r["parallel_parasitic_C_F"] * scale)


def microstrip(f: np.ndarray) -> dict:
    fr = rf.Frequency.from_f(f, unit="hz")
    n = MLine(frequency=fr, w=1.4e-3, h=0.8e-3, ep_r=4.4, t=35e-6, rho=1.68e-8, tand=0.02).line(LINE_M, unit="m")
    m = len(f) // 2
    a = n.a[m]                                          # cosh(gl), Z0 sinh(gl); sinh(gl)/Z0, cosh(gl)
    return {"abcd": n.a, "z0_ohm": float(np.sqrt(a[0, 1] / a[1, 0]).real),
            "td_ps": float(abs(np.arccosh(a[0, 0]).imag) / (2 * np.pi * f[m]) * 1e12)}


def solve(slots, zs, line, za, f):
    """slots: 'series'/'shunt' from input to antenna; zs: matching impedances (broadcastable).
    Returns input impedance and network loss in dB (always <= 0)."""
    w = 2 * np.pi * f
    a, b, c, d = (line["abcd"][:, i, j] for i, j in ((0, 0), (0, 1), (1, 0), (1, 1)))
    v, i = za, np.ones_like(za)
    for k in range(len(slots) - 1, -1, -1):
        if slots[k] == "series":
            v = v + zs[k] * i
        else:
            i = i + v / (zs[k] + 1j * w * VIA_H)
        if k:
            v, i = a * v + b * i, c * v + d * i
    return v / i, 10 * np.log10(za.real / (v * np.conj(i)).real)


def s11_db(z):
    return 20 * np.log10(np.maximum(np.abs((z - Z0) / (z + Z0)), 1e-12))


def loaded_q(z, f):
    m = len(f) // 2
    dx = (z[m + 1].imag - z[m - 1].imag) / (2 * np.pi * (f[m + 1] - f[m - 1]))
    return float(abs(2 * np.pi * f[m] / (2 * z[m].real) * dx))


def load_design() -> dict:
    d = json.loads((RESULTS / "design.json").read_text(encoding="utf-8"))
    lib = {(p["kind"], p["value"]): p for p in load_parts()}
    d["parts_full"] = [lib[(p["kind"], p["value"])] for p in d["parts"]]
    return d
