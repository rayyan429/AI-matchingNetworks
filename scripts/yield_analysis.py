"""Stage 4: Monte Carlo yield and sensitivity of the Stage 2 winner.

Each part gets one Gaussian draw (tolerance = 3 sigma, numpy seed 42) that scales its value and its
parasitics. The antenna and board stay fixed. If the ltspice MCP run run_monte_carlo("@design_mc",
"design_mc") exists for this design, its yield is recorded next to the Python one.
Writes results/yield.json, yield_histogram.png, sensitivity.csv, sensitivity.png.
"""
import csv
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from rfcore import RESULTS, TOPOLOGIES, antenna_z, band, load_design, load_job, microstrip, part_z, s11_db, solve

STEPS = (-1, -0.6, -0.2, 0, 0.2, 0.6, 1)            # fractions of the tolerance: -5,-3,-1,0,1,3,5 % at 5 %


def main():
    job, d = load_job(), load_design()
    f, slots, parts, lim = band(job), TOPOLOGIES[d["topology"]], d["parts_full"], job["mc_s11_limit_db"]
    za, line, tol, n = antenna_z(f), microstrip(f), job["tolerance_pct"], job["mc_runs"]

    def worst(shift):
        z, _ = solve(slots, [part_z(p, f, 1 + x) for p, x in zip(parts, shift)], line, za, f)
        return float(s11_db(z).max())

    rng = np.random.default_rng(42)
    draws = np.array([rng.normal(0, tol / 300, n) for _ in parts]).T
    runs = np.array([worst(x) for x in draws])
    k, nominal, ok = int(runs.argmax()), worst([0] * len(parts)), int((runs <= lim).sum())
    out = {"runs": n, "tolerance_pct": tol, "limit_db": lim, "passed": ok, "yield_pct": 100 * ok / n,
           "nominal_worst_s11_db": nominal, "worst_run_s11_db": float(runs[k]),
           "worst_run_shift_pct": [round(float(x) * 100, 2) for x in draws[k]],
           "meets_target": bool(100 * ok / n >= job["yield_target_pct"])}
    mc = RESULTS / "ltspice" / "design_mc_mc.csv"
    if mc.exists() and mc.stat().st_mtime > (RESULTS / "design.json").stat().st_mtime:
        v = np.array([float(r["worst_s11_db"]) for r in csv.DictReader(open(mc))])
        out["ltspice"] = {"runs": len(v), "yield_pct": float(100 * (v <= lim).mean()), "worst_run_s11_db": float(v.max())}

    names = [f"{'Capacitor' if p['kind'] == 'C' else 'Inductor'} {p['label']} ({s})" for s, p in zip(slots, parts)]
    rows, rank = [], []
    for i, nm in enumerate(names):
        res = [worst([s * tol / 100 if j == i else 0 for j in range(len(parts))]) for s in STEPS]
        rows += [(nm, round(s * tol, 3), round(r, 4), round(r - nominal, 4)) for s, r in zip(STEPS, res)]
        rank.append({"part": nm, "worse_by_db": max(res[0], res[-1], nominal) - nominal,
                     "direction": "high" if res[-1] >= res[0] else "low"})
    rank.sort(key=lambda r: -r["worse_by_db"])
    out["sensitivity"] = rank
    (RESULTS / "yield.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    with open(RESULTS / "sensitivity.csv", "w", newline="") as fh:
        csv.writer(fh).writerows([("part", "change_pct", "worst_s11_db", "worse_by_db"), *rows])

    fig, ax = plt.subplots(figsize=(9, 5.4))
    ax.hist(runs, bins=35, color="tab:blue", edgecolor="white")
    ax.axvline(lim, color="tab:red", ls="--", lw=2, label=f"Pass limit ({lim:g} dB)")
    ax.set(xlabel="Worst S11 in the band for each simulated circuit (dB; further left is better)",
           ylabel="Number of circuits", title=f"{n} simulated circuits with ±{tol:g}% parts: {ok} passed ({100*ok/n:.1f}%)")
    ax.legend(), ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(RESULTS / "yield_histogram.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 1.6 + 0.9 * len(rank)))
    val = [r["worse_by_db"] for r in rank][::-1]
    ax.barh([r["part"] for r in rank][::-1], val, color="tab:orange", height=0.6)
    for y, v in enumerate(val):
        ax.text(v, y, f"  {v:.2f} dB", va="center")
    ax.set(xlabel=f"How much worse S11 gets when the part is {tol:g}% off (dB)", title="Which part matters most?",
           xlim=(0, max(max(val), 0.1) * 1.18))
    fig.tight_layout()
    fig.savefig(RESULTS / "sensitivity.png", dpi=150)
    plt.close(fig)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
