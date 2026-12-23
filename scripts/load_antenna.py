"""Stage 1: load any antenna into the project.

  python scripts/load_antenna.py --s1p inbox/my_antenna.s1p --band 2.40 2.50 --name my-antenna
  python scripts/load_antenna.py --csv inbox/my_antenna.csv --band 0.863 0.870 --name lora
        (CSV columns: frequency in GHz, resistance in ohm, reactance in ohm)
  python scripts/load_antenna.py --z 22-38j --at 2.45 --resonance 2.10 --band 2.40 2.50 --name chip
        (one impedance only; the rest of the band is then an estimate)

Add --check to test the input without changing anything. The previous job is copied to
projects/<name>/ before its results are cleared. Optional limits: --s11-limit --loss-limit
--mc-s11-limit --tolerance.
"""
import argparse
import json
import re
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import skrf as rf

from rfcore import DATA, DEFAULTS, RESULTS, ROOT, Z0

FMT = "{:.9g}"


def from_file(path: Path, port: int | None):
    n = rf.Network(str(path))
    if n.nports > 1 and port is None:
        raise SystemExit(f"{path.name} has {n.nports} ports. Add --port N to choose the antenna's port "
                         "(the other ports must have been terminated in 50 ohm).")
    p = (port or 1) - 1
    if not 0 <= p < n.nports:
        raise SystemExit(f"{path.name} has only {n.nports} port(s)")
    s, z = n.s[:, p, p], n.z0[:, p]
    zz = z * (1 + s) / (1 - s)
    return n.f, (zz - Z0) / (zz + Z0)


def from_csv(path: Path):
    rows = []
    for ln in path.read_text(encoding="utf-8-sig").splitlines():
        try:
            rows.append([float(x) for x in re.split(r"[,;\t]", ln.strip())[:3]])
        except ValueError:
            continue
    d = np.array([r for r in rows if len(r) == 3])
    if len(d) < 2:
        raise SystemExit("CSV needs at least two rows of: frequency_GHz, resistance_ohm, reactance_ohm")
    d = d[np.argsort(d[:, 0])]
    if d[-1, 0] > 300:
        raise SystemExit("CSV frequencies must be in GHz (for example 2.45), not MHz or Hz")
    z = d[:, 1] + 1j * d[:, 2]
    return d[:, 0] * 1e9, (z - Z0) / (z + Z0)


def from_point(z: complex, at: float, res: float | None, lo: float, hi: float):
    """Simplest passive circuit that has impedance z at `at` GHz (and resonates at `res` GHz)."""
    f = np.linspace(lo * 0.7, hi * 1.3, 1201) * 1e9
    w, wt = 2 * np.pi * f, 2 * np.pi * at * 1e9
    if z.real <= 0:
        raise SystemExit("resistance must be positive")
    if res is None:
        x = w * z.imag / wt if z.imag >= 0 else z.imag * wt / w
        return f, z.real + 1j * x, None, "series R with one reactance"
    if abs(res - at) < 1e-6:
        raise SystemExit("--resonance must differ from --at")
    w0 = 2 * np.pi * res * 1e9
    if (z.imag < 0) == (at > res):                      # parallel R-L-C
        y = 1 / z
        c = y.imag * wt / (wt**2 - w0**2)
        l, r = 1 / (w0**2 * c), 1 / y.real
        return f, 1 / (1 / r + 1j * w * c + 1 / (1j * w * l)), (r, l, c), "parallel R-L-C"
    l = z.imag * wt / (wt**2 - w0**2)
    return f, z.real + 1j * (w * l - w0**2 * l / w), None, "series R-L-C"


def archive_previous():
    job = DATA / "job.json"
    if not job.exists() or not (RESULTS / "design.json").exists():
        return None
    base = ROOT / "projects" / json.loads(job.read_text(encoding="utf-8"))["name"]
    dest, k = base, 2
    while dest.exists():
        dest, k = base.with_name(f"{base.name}-{k}"), k + 1
    shutil.copytree(DATA, dest / "data")
    shutil.copytree(RESULTS, dest / "results", ignore=shutil.ignore_patterns("*.raw"))
    for p in list(RESULTS.iterdir()):                  # only generated files, all copied above
        if p.name == ".gitkeep":
            continue
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    return dest


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = a.add_mutually_exclusive_group(required=True)
    src.add_argument("--s1p", type=Path), src.add_argument("--csv", type=Path), src.add_argument("--z")
    a.add_argument("--port", type=int), a.add_argument("--at", type=float), a.add_argument("--resonance", type=float)
    a.add_argument("--band", type=float, nargs=2, required=True, metavar=("LOW_GHZ", "HIGH_GHZ"))
    a.add_argument("--name", required=True), a.add_argument("--check", action="store_true")
    a.add_argument("--s11-limit", type=float, default=DEFAULTS["s11_limit_db"])
    a.add_argument("--loss-limit", type=float, default=DEFAULTS["loss_limit_db"])
    a.add_argument("--mc-s11-limit", type=float, default=DEFAULTS["mc_s11_limit_db"])
    a.add_argument("--tolerance", type=float, default=DEFAULTS["tolerance_pct"])
    o = a.parse_args()
    lo, hi = o.band
    if not 0.05 <= lo < hi <= 12:
        raise SystemExit("--band must be LOW HIGH in GHz, between 0.05 and 12")
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", o.name).strip("-")[:40] or "antenna"

    rlc, measured = None, True
    if o.z:
        if o.at is None:
            raise SystemExit("--z needs --at <GHz>")
        z = complex(o.z.replace(" ", "").replace("i", "j"))
        f, zf, rlc, model = from_point(z, o.at, o.resonance, lo, hi)
        s, measured = (zf - Z0) / (zf + Z0), False
        source = f"Z = {z.real:g} {'-' if z.imag < 0 else '+'} j{abs(z.imag):g} ohm at {o.at:g} GHz"
    else:
        path = o.s1p or o.csv
        if not path.is_file():
            raise SystemExit(f"file not found: {path}")
        f, s = from_file(path, o.port) if o.s1p else from_csv(path)
        model, source = "tabulated impedance", path.name

    if f[0] > lo * 1e9 + 1 or f[-1] < hi * 1e9 - 1:
        raise SystemExit(f"the file covers {f[0]/1e9:.4g}-{f[-1]/1e9:.4g} GHz, which does not include the whole "
                         f"{lo:g}-{hi:g} GHz band")
    n_in = int(np.sum((f >= lo * 1e9 - 1) & (f <= hi * 1e9 + 1)))
    if np.max(np.abs(s)) > 1:
        raise SystemExit(f"not a passive antenna: |S11| reaches {np.max(np.abs(s)):.3f}. Check the calibration or format.")
    grid = np.linspace(lo, hi, DEFAULTS["points"]) * 1e9
    sg = np.interp(grid, f, s.real) + 1j * np.interp(grid, f, s.imag)
    zg = Z0 * (1 + sg) / (1 - sg)
    refl = np.abs(sg) ** 2 * 100
    print(f"Antenna: {source} ({model})\nBand: {lo:g}-{hi:g} GHz, {n_in} source points inside it")
    for k in (0, len(grid) // 2, -1):
        print(f"  {grid[k]/1e9:.4f} GHz: Z = {zg[k].real:.1f} {'-' if zg[k].imag < 0 else '+'} j{abs(zg[k].imag):.1f} ohm, "
              f"{refl[k]:.0f}% reflected")
    if n_in < 5:
        print("WARNING: fewer than 5 points inside the band; the rest is straight-line interpolation")
    if not measured:
        print("NOTE: only one impedance was given, so its change across the band is an estimate")
    if o.check:
        print("Check only: nothing was changed")
        return

    old = archive_previous()
    if old:
        print(f"Previous job saved to {old.relative_to(ROOT).as_posix()}")
    for d in (DATA, RESULTS):
        d.mkdir(exist_ok=True)
    job = {"name": name, "source": source, "measured_file": measured, "f_start_ghz": lo, "f_stop_ghz": hi, **DEFAULTS,
           "s11_limit_db": o.s11_limit, "loss_limit_db": o.loss_limit, "mc_s11_limit_db": o.mc_s11_limit,
           "tolerance_pct": o.tolerance, "created": date.today().isoformat()}
    write_antenna(job, grid, sg, zg, rlc, model)
    import build_components
    build_components.main()


def write_antenna(job, grid, sg, zg, rlc, model):
    (DATA / "job.json").write_text(json.dumps(job, indent=2), encoding="utf-8")
    (DATA / "antenna.s1p").write_text("! rf_matcher antenna: " + job["source"] + "\n# Hz S RI R 50\n" + "".join(
        f"{f:.1f} {s.real:.12g} {s.imag:.12g}\n" for f, s in zip(grid, sg)), encoding="ascii", errors="replace")
    m = {"model": model, "source": job["source"], "z_band_ohm": {
        f"{grid[k]/1e9:.4f}_GHz": [round(zg[k].real, 4), round(zg[k].imag, 4)] for k in (0, len(grid) // 2, -1)},
        "max_abs_s11": float(np.max(np.abs(sg)))}
    if rlc:
        r, l, c = rlc
        m["antenna_rlc"] = {"R_rad_ohm": r, "L_ant_H": l, "C_ant_F": c}
        body = [f"R1 a b {r:.12g}", f"L1 a b {l:.12g} Rser=0", f"C1 a b {c:.12g}"]
    else:
        y = 1 / zg
        ph = np.degrees(np.unwrap(np.angle(y)))
        body = ["R1 a b 1e12", "G1 a b FREQ {V(a,b)}= " + " ".join(
            f"({f:.9g},{20*np.log10(abs(v)):.9g},{p:.9g})" for f, v, p in zip(grid, y, ph))]
    (DATA / "antenna.lib").write_text("\n".join(
        ["* Antenna as a one-port for LTspice, written by scripts/load_antenna.py", ".subckt ANTENNA a b", *body,
         ".ends ANTENNA"]) + "\n", encoding="ascii")
    (DATA / "antenna_model.json").write_text(json.dumps(m, indent=2), encoding="utf-8")
    print("Wrote data/job.json, data/antenna.s1p, data/antenna_model.json, data/antenna.lib")


if __name__ == "__main__":
    main()
