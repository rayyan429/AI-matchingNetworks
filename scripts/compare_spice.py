"""Stage 3 check: LTspice against the Python calculation.

Run after the ltspice MCP calls run_sparams("@design", "design") and
run_sparams("@design_2port", "design_2port", two_port=True).
Writes results/spice_vs_skrf.csv and results/spice_check.json.
"""
import csv
import json

import numpy as np

from rfcore import RESULTS, TOPOLOGIES, Z0, antenna_z, band, load_design, load_job, microstrip, part_z, s11_db, solve


def read(name):
    p = RESULTS / "ltspice" / f"{name}_sparams.csv"
    if not p.exists():
        raise SystemExit(f"missing {p}; run the ltspice MCP simulation first")
    if p.stat().st_mtime < (RESULTS / "design.json").stat().st_mtime:
        raise SystemExit(f"{p.name} is older than results/design.json; simulate the current design again")
    rows = list(csv.DictReader(open(p)))
    return lambda k: np.array([float(r[k + "_re"]) + 1j * float(r[k + "_im"]) for r in rows])


def main():
    job, d = load_job(), load_design()
    f, za = band(job), antenna_z(band(job))
    z, loss = solve(TOPOLOGIES[d["topology"]], [part_z(p, f) for p in d["parts_full"]], microstrip(f), za, f)
    py = s11_db(z)
    gin, two = read("design")("s11"), read("design_2port")
    s11, s21, gl = two("s11"), two("s21"), (za - Z0) / (za + Z0)
    # reciprocal network: gin - s11 = s21^2 * gl / den, and den = 1 - s22*gl
    den = s21**2 * gl / (gin - s11)
    sp_loss = 10 * np.log10(np.abs(s21 / den) ** 2 * (1 - abs(gl) ** 2) / (1 - abs(gin) ** 2))
    sp = 20 * np.log10(np.abs(gin))
    use = py > -25
    delta = float(np.max(np.abs(sp - py)[use])) if use.any() else 0.0
    out = {"python_worst_s11_db": float(py.max()), "ltspice_worst_s11_db": float(sp.max()),
           "python_worst_loss_db": float(loss.min()), "ltspice_worst_loss_db": float(sp_loss.min()),
           "max_s11_difference_db": delta, "points_compared": int(use.sum()),
           "compared_where": "Python S11 above -25 dB (deeper values are numerically over-sensitive)"}
    out["max_s11_difference_full_band_db"] = float(np.max(np.abs(sp - py)))
    out["known_simplification"] = "LTspice tracks are lossless; the Python microstrip includes its small loss"
    chk = RESULTS / "ltspice" / "matching_network_check.json"
    if chk.exists() and chk.stat().st_mtime >= (RESULTS / "design.json").stat().st_mtime:
        out["schematic"] = json.loads(chk.read_text(encoding="utf-8"))
    out["agrees"] = bool(delta <= 0.5)
    out["ltspice_meets_limits"] = bool(sp.max() <= job["s11_limit_db"] and sp_loss.min() >= job["loss_limit_db"])
    with open(RESULTS / "spice_vs_skrf.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["f_hz", "s11_python_db", "s11_ltspice_db", "difference_db", "loss_python_db", "loss_ltspice_db"])
        w.writerows([f"{a:.0f}", *(f"{v:.4f}" for v in r)] for a, *r in zip(f, py, sp, sp - py, loss, sp_loss))
    (RESULTS / "spice_check.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
