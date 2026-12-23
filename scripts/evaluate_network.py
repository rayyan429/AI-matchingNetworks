"""Stage 2: try every L, Pi and T network of usable parts, pick the winner, draw two plots.

Pass at every point in the band: |S11| <= s11_limit_db and loss >= loss_limit_db, where
loss = 10*log10(power into the antenna / power into the network). Never |S21| between 50-ohm ports.
Ranking: fewest parts, then best worst-case |S11|, then lowest loaded Q. If nothing passes, the
closest network is saved with "pass": false; limits are never relaxed here.
Writes results/design.json, topology_comparison.md/.csv, smith_chart.png, s_params.png.
"""
import csv
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import skrf as rf

from rfcore import (RESULTS, TOPOLOGIES, Z0, antenna_z, band, load_job, load_parts, loaded_q, microstrip, part_z,
                    rser, s11_db, solve)


def search(slots, parts, zp, line, za, f):
    """Worst S11 and loss for every combination, as arrays shaped (n, n[, n])."""
    n = len(parts)
    s, l = np.empty((n,) * len(slots)), np.empty((n,) * len(slots))
    a, b = zp[:, None, :], zp[None, :, :]
    if len(slots) == 2:
        z, loss = solve(slots, (a, b), line, za, f)
        return s11_db(z).max(-1), loss.min(-1)
    for k in range(n):
        z, loss = solve(slots, (a, b, zp[k]), line, za, f)
        s[:, :, k], l[:, :, k] = s11_db(z).max(-1), loss.min(-1)
    return s, l


def body(slots, parts, line, f0, mode):
    """LTspice circuit for the ltspice MCP server. Parameter p1, p2.. shifts each part's value."""
    ln = [f".param p{i}={{gauss({TOL:.6g})}}" if mode == "mc" else f".param p{i}=0" for i in range(1, len(parts) + 1)]
    node, k = "in", 0
    for i, (slot, p) in enumerate(zip(slots, parts), 1):
        if i > 1:
            ln.append(f"T{i-1} {node} 0 t{i} 0 Z0={line['z0_ohm']:.6g} Td={line['td_ps']:.6g}p")
            node = f"t{i}"
        x, t = f"(1+p{i})", p["rec"]
        end = f"s{i}" if slot == "series" else f"v{i}"
        if p["kind"] == "C":
            ln += [f"C{i} {node} a{i} {{{p['value']:g}p*{x}}} Rser=0", f"Resr{i} a{i} b{i} {{{t['ESR_ohm']:g}*{x}}}",
                   f"Lesl{i} b{i} {end} {{{t['ESL_nH']:g}n*{x}}} Rser=0"]
        else:
            ln += [f"L{i} {node} a{i} {{{p['value']:g}n*{x}}} Rser=0", f"Rser{i} a{i} {end} {{{rser(p, f0):.6g}*{x}}}",
                   f"Cpar{i} {node} {end} {{{t['parallel_parasitic_C_pF']:g}p*{x}}}"]
        if slot == "shunt":
            ln.append(f"Lvia{i} {end} 0 0.3n Rser=0")
        else:
            node = end
    if mode == "2port":
        return "\n".join(ln + [f"Rjoin {node} out 1e-6", "Rload out 0 50"])
    return "\n".join(ln + ['.inc "../../data/antenna.lib"', f"Xant {node} 0 ANTENNA"])


def main():
    global TOL
    job = load_job()
    TOL = job["tolerance_pct"] / 300
    f, lim, llim = band(job), job["s11_limit_db"], job["loss_limit_db"]
    za, parts, line = antenna_z(f), load_parts(), microstrip(f)
    zp = np.array([part_z(p, f) for p in parts])
    bare = s11_db(za)

    rows, cand = [], []
    for name, slots in TOPOLOGIES.items():
        s, l = search(slots, parts, zp, line, za, f)
        ok = (s <= lim) & (l >= llim)
        excess = np.maximum(0, s - lim) + np.maximum(0, llim - l)
        i = np.unravel_index(np.argmin(np.where(ok, s, np.inf) if ok.any() else excess), s.shape)
        z, loss = solve(slots, [zp[k] for k in i], line, za, f)
        rows.append({"topology": name, "part_count": len(slots), "values": ", ".join(parts[k]["label"] for k in i),
                     "worst_s11_db": float(s[i]), "s11_margin_db": lim - float(s[i]), "worst_loss_db": float(l[i]),
                     "loss_margin_db": float(l[i]) - llim, "loaded_q": loaded_q(z, f), "pass": bool(ok[i]),
                     "passing": int(ok.sum()), "searched": int(ok.size)})
        cand.append((not ok[i], 0 if ok.any() else float(excess[i]), len(slots), float(s[i]), rows[-1]["loaded_q"],
                     name, i, z, loss))
    best = min(cand, key=lambda c: c[:5])
    name, idx, z, loss = best[5:]
    slots, chosen, w = TOPOLOGIES[name], [parts[k] for k in idx], next(r for r in rows if r["topology"] == name)

    elements = []
    for k, (slot, p) in enumerate(zip(slots, chosen)):
        if k:
            elements.append({"type": "line", "z0_ohm": round(line["z0_ohm"], 4), "td_ps": round(line["td_ps"], 4)})
        e = {"type": f"{slot}_{p['kind']}", "value": p["value"]}
        if p["kind"] == "L":
            e["rser_ohm"] = round(float(rser(p, f[len(f) // 2])), 4)
            e["cpar_pF"] = round(p["rec"]["parallel_parasitic_C_pF"], 5)
        else:
            e["esr_ohm"], e["esl_nH"] = round(p["rec"]["ESR_ohm"], 4), round(p["rec"]["ESL_nH"], 5)
        elements.append(e)
    f0 = f[len(f) // 2]
    design = {"job": job["name"], "topology": name, "pass": w["pass"], "antenna_alone_passes": bool(bare.max() <= lim),
              "parts": [{"name": f"p{i}", "slot": s, "kind": p["kind"], "value": p["value"], "label": p["label"],
                         "part_number": p["rec"].get("part_number"), "source": p["rec"].get("source")}
                        for i, (s, p) in enumerate(zip(slots, chosen), 1)],
              "worst_s11_db": w["worst_s11_db"], "worst_loss_db": w["worst_loss_db"], "loaded_q": w["loaded_q"],
              "bare_s11_db": [float(bare.min()), float(bare.max())], "searched": sum(r["searched"] for r in rows),
              "passing": sum(r["passing"] for r in rows), "comparison": rows, "elements": elements,
              "ltspice": {m: body(slots, chosen, line, f0, m) for m in ("nominal", "2port", "mc")}}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "design.json").write_text(json.dumps(design, indent=2), encoding="utf-8")
    with open(RESULTS / "topology_comparison.csv", "w", newline="") as fh:
        c = csv.DictWriter(fh, fieldnames=list(rows[0]))
        c.writeheader()
        c.writerows(rows)
    md = [f"# Topology comparison: {job['name']}", "",
          f"{job['f_start_ghz']:g}-{job['f_stop_ghz']:g} GHz, {len(f)} points. Limits at every point: |S11| <= {lim:g} dB, "
          f"loss >= {llim:g} dB.", "", "| Topology | Values | Worst S11 | Worst loss | Loaded Q | Result | Passing / tried |",
          "|---|---|---|---|---|---|---|"]
    md += [f"| {r['topology']} | {r['values']} | {r['worst_s11_db']:.3f} dB | {r['worst_loss_db']:.3f} dB | {r['loaded_q']:.2f} | "
           f"{'PASS' if r['pass'] else 'FAIL (closest)'} | {r['passing']} / {r['searched']} |" for r in rows]
    md += ["", f"Selected: **{name}, {w['values']}** ({'PASS' if w['pass'] else 'FAIL, closest found'})"]
    (RESULTS / "topology_comparison.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    plots(job, f, za, z, loss, w)
    print("\n".join(md))
    if design["antenna_alone_passes"]:
        print("NOTE: the antenna already meets the S11 limit by itself; a matching network may not be needed")


def plots(job, f, za, z, loss, w):
    g, tag = f / 1e9, f"{w['values']} ({'pass' if w['pass'] else 'closest, does not pass'})"
    gamma = [(x - Z0) / (x + Z0) for x in (za, z)]
    fig, ax = plt.subplots(figsize=(7.5, 7.5))
    rf.plotting.smith(ax=ax, draw_labels=True, chart_type="z")
    for s, col, lab in zip(gamma, ("tab:red", "tab:blue"), ("Antenna alone", "With matching network")):
        ax.plot(s.real, s.imag, color=col, lw=2.5, label=lab)
        ax.plot(s[0].real, s[0].imag, "o", color=col, ms=8)
        ax.plot(s[-1].real, s[-1].imag, "s", color=col, ms=8)
    ax.plot([], [], "o", color="0.4", label=f"{g[0]:g} GHz")
    ax.plot([], [], "s", color="0.4", label=f"{g[-1]:g} GHz")
    ax.plot(0, 0, "+", color="black", ms=14, mew=2, label="Perfect match (50 ohm)")
    ax.set_title(f"Smith chart: {tag}", pad=22)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.03), ncol=3, fontsize=10)
    ax.axis("off")
    fig.savefig(RESULTS / "smith_chart.png", dpi=150, bbox_inches="tight")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 5.6))
    ax.plot(g, s11_db(za), color="tab:red", lw=2, label="S11, antenna alone")
    ax.plot(g, s11_db(z), color="tab:blue", lw=2, label="S11, with matching network")
    ax.plot(g, loss, color="tab:green", lw=2, ls="--", label="Power kept by the network")
    ax.axhline(job["s11_limit_db"], color="black", ls=":", label=f"S11 limit ({job['s11_limit_db']:g} dB)")
    ax.axhline(job["loss_limit_db"], color="gray", ls=":", label=f"Loss limit ({job['loss_limit_db']:g} dB)")
    ax.set(xlabel="Frequency (GHz)", ylabel="dB", title=f"Before and after matching: {tag}", xlim=(g[0], g[-1]))
    ax.legend(fontsize=9), ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(RESULTS / "s_params.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
