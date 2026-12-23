"""ltspice MCP server: run LTspice (batch mode) S-parameter simulations for rf_matcher.

The caller supplies only the circuit body. This server adds the 50-ohm port source,
the .ac sweep, the .net (S-parameter) directive, any .step directive, and .end.

Conventions for the circuit body:
- Port 1 (input) node is named `in`. Do NOT add a source; `V1 in 0 AC 1 Rser=50` is added.
- For a 2-port run, port 2 is node `out` and the body must contain `Rload out 0 50`.
- Do not include .ac, .net, .step or .end lines (the server owns those).

Instead of a circuit body, tools accept the Stage 2 winner saved in results/design.json:
"@design" (network + antenna), "@design_2port" (network alone) or "@design_mc" (with tolerances).
The band and limits default to data/job.json.

Runs over stdio. Never print to stdout (it is the MCP channel).
"""
from __future__ import annotations

import csv
import json
import logging
import os
import re
import subprocess
from pathlib import Path

import numpy as np
from mcp.server.mcpserver import MCPServer
from spicelib import RawRead

logging.getLogger("spicelib").setLevel(logging.WARNING)

PROJECT = Path(__file__).resolve().parent.parent
OUT_DIR = PROJECT / "results" / "ltspice"
_CANDIDATES = [
    os.environ.get("LTSPICE_EXE", ""),
    str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "ADI" / "LTspice" / "LTspice.exe"),
    r"C:\Program Files\ADI\LTspice\LTspice.exe",
    r"C:\Program Files\LTC\LTspiceXVII\XVIIx64.exe",
]
_FORBIDDEN = re.compile(r"^\s*\.(ac|net|step|end|tran|dc|op|noise|tf|four|backanno|lib\s+.*http)\b", re.I | re.M)
_SOURCE = re.compile(r"^\s*V1\s", re.I | re.M)

server = MCPServer(
    "ltspice",
    instructions=(
        "Runs LTspice S-parameter simulations for rf_matcher. Give only the circuit body: input node "
        "'in', and for 2-port runs output node 'out' with 'Rload out 0 50'. The server adds the 50-ohm "
        "source V1, .ac, .net, .step and .end. Results (netlist, raw, log, CSV) go to results/ltspice/."
    ),
)


def _job(f_start_hz, f_stop_hz, points):
    """Fill in the band from data/job.json where the caller gave none."""
    job = {"f_start_ghz": 2.4, "f_stop_ghz": 2.5, "points": 101}
    p = PROJECT / "data" / "job.json"
    if p.exists():
        job.update(json.loads(p.read_text(encoding="utf-8")))
    return (job, f_start_hz or job["f_start_ghz"] * 1e9, f_stop_hz or job["f_stop_ghz"] * 1e9,
            points or job["points"])


def _circuit(circuit: str) -> str:
    """Replace @design, @design_2port or @design_mc with the saved Stage 2 circuit."""
    keys = {"@design": "nominal", "@design_2port": "2port", "@design_mc": "mc"}
    if circuit.strip() not in keys:
        return circuit
    d = json.loads((PROJECT / "results" / "design.json").read_text(encoding="utf-8"))
    return d["ltspice"][keys[circuit.strip()]]


def _ltspice() -> str | None:
    for c in _CANDIDATES:
        if c and Path(c).is_file():
            return c
    return None


def _safe_name(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_\-]", "_", name).strip("_")
    return s[:60] or "run"


def _validate(circuit: str, two_port: bool) -> str | None:
    if _FORBIDDEN.search(circuit):
        return "circuit body must not contain .ac/.net/.step/.end or other analysis directives; the server adds them"
    if _SOURCE.search(circuit):
        return "circuit body must not define V1; the server adds 'V1 in 0 AC 1 Rser=50'"
    if not re.search(r"\bin\b", circuit):
        return "circuit body must use node 'in' as port 1"
    if two_port and not re.search(r"^\s*Rload\s+out\s+0\s+50\s*$", circuit, re.I | re.M):
        return "two_port=True requires the line 'Rload out 0 50' (port 2 termination)"
    return None


def _run(name: str, circuit: str, f_start_hz: float, f_stop_hz: float, points: int, two_port: bool, step: str | None):
    exe = _ltspice()
    if not exe:
        raise RuntimeError("LTspice not found; set LTSPICE_EXE or install LTspice")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    base = OUT_DIR / _safe_name(name)
    lines = [f"* rf_matcher {base.name}", "V1 in 0 AC 1 Rser=50", circuit.strip()]
    if step:
        lines.append(step)
    lines.append(f".ac lin {int(points)} {f_start_hz:.9g} {f_stop_hz:.9g}")
    lines.append(".net I(Rload) V1" if two_port else ".net V1")
    lines.append(".end")
    net = base.with_suffix(".net")
    net.write_text("\n".join(lines) + "\n", encoding="ascii", errors="replace")
    for ext in (".raw", ".log", ".op.raw"):
        p = Path(str(base) + ext)
        if p.exists():
            p.unlink()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run([exe, "-b", str(net)], timeout=900, check=False, creationflags=flags,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    raw = base.with_suffix(".raw")
    log = base.with_suffix(".log")
    log_text = log.read_text(errors="ignore") if log.exists() else ""
    if not raw.exists():
        raise RuntimeError(f"LTspice produced no .raw file. Log:\n{log_text[-2000:]}")
    return base, RawRead(str(raw)), log_text


def _drop_raw(base: Path) -> None:
    """Stepped runs leave raw files of 20 MB or more; the CSV holds the results."""
    for ext in (".raw", ".op.raw"):
        try:
            Path(str(base) + ext).unlink(missing_ok=True)
        except OSError:
            pass


def _db(x):
    return 20 * np.log10(np.maximum(np.abs(x), 1e-15))


def _series(rr: RawRead, step=None):
    f = np.real(rr.get_wave("frequency", step) if step is not None else rr.get_wave("frequency"))
    s11 = rr.get_wave("S11(V1)", step) if step is not None else rr.get_wave("S11(V1)")
    names = rr.get_trace_names()
    s21 = None
    if "S21(V1)" in names:
        s21 = rr.get_wave("S21(V1)", step) if step is not None else rr.get_wave("S21(V1)")
    return f, np.asarray(s11), (np.asarray(s21) if s21 is not None else None)


def _rel(p: Path) -> str:
    return p.relative_to(PROJECT).as_posix()


@server.tool()
def check_ltspice() -> dict:
    """Report whether LTspice is available and where results are written."""
    exe = _ltspice()
    return {"ltspice_found": bool(exe), "ltspice_path": exe, "results_dir": _rel(OUT_DIR)}


@server.tool()
def run_sparams(circuit: str, name: str, f_start_hz: float | None = None, f_stop_hz: float | None = None,
                points: int | None = None, two_port: bool = False, s11_limit_db: float | None = None) -> dict:
    """Run one LTspice S-parameter sweep and return in-band worst-case results.

    Writes results/ltspice/<name>.net/.raw/.log and <name>_sparams.csv
    (columns: f_hz, s11_re, s11_im, s11_db[, s21_re, s21_im, s21_db]).
    """
    job, f_start_hz, f_stop_hz, points = _job(f_start_hz, f_stop_hz, points)
    circuit = _circuit(circuit)
    s11_limit_db = job.get("s11_limit_db", -15.0) if s11_limit_db is None else s11_limit_db
    err = _validate(circuit, two_port)
    if err:
        return {"error": err}
    base, rr, log_text = _run(name, circuit, f_start_hz, f_stop_hz, points, two_port, None)
    f, s11, s21 = _series(rr)
    s11db = _db(s11)
    csv_path = Path(str(base) + "_sparams.csv")
    with csv_path.open("w", newline="") as fh:
        w = csv.writer(fh)
        head = ["f_hz", "s11_re", "s11_im", "s11_db"] + (["s21_re", "s21_im", "s21_db"] if s21 is not None else [])
        w.writerow(head)
        for i in range(len(f)):
            row = [f"{f[i]:.6g}", f"{s11[i].real:.6g}", f"{s11[i].imag:.6g}", f"{s11db[i]:.4f}"]
            if s21 is not None:
                row += [f"{s21[i].real:.6g}", f"{s21[i].imag:.6g}", f"{_db(s21[i]):.4f}"]
            w.writerow(row)
    i = int(np.argmax(s11db))
    out = {
        "points": len(f),
        "worst_s11_db": round(float(s11db[i]), 3),
        "worst_s11_freq_hz": float(f[i]),
        "best_s11_db": round(float(s11db.min()), 3),
        "s11_pass": bool(s11db.max() <= s11_limit_db),
        "s11_limit_db": s11_limit_db,
        "csv": _rel(csv_path),
        "netlist": _rel(base.with_suffix(".net")),
    }
    if s21 is not None:
        s21db = _db(s21)
        j = int(np.argmin(s21db))
        out.update({"worst_s21_db": round(float(s21db[j]), 3), "worst_s21_freq_hz": float(f[j])})
    if "error" in log_text.lower():
        out["log_warning"] = log_text[-1500:]
    return out


@server.tool()
def run_monte_carlo(circuit: str, name: str, runs: int | None = None, f_start_hz: float | None = None, f_stop_hz: float | None = None,
                    points: int | None = None, s11_limit_db: float | None = None) -> dict:
    """Monte Carlo yield in one stepped LTspice run.

    The circuit body must already express tolerances with LTspice functions, e.g. a 2.7 nH
    inductor with +/-5% as 3-sigma: `L1 in n1 {2.7n*(1+gauss(0.016667))}`. The server adds
    `.step param run 1 <runs> 1`. Yield = % of runs with |S11| <= s11_limit_db at every point.
    Writes results/ltspice/<name>_mc.csv (run, worst_s11_db, pass).
    """
    job, f_start_hz, f_stop_hz, points = _job(f_start_hz, f_stop_hz, points)
    circuit = _circuit(circuit)
    s11_limit_db = job.get("mc_s11_limit_db", -12.0) if s11_limit_db is None else s11_limit_db
    runs = runs or job.get("mc_runs", 500)
    err = _validate(circuit, False)
    if err:
        return {"error": err}
    if "gauss(" not in circuit.lower() and "mc(" not in circuit.lower() and "flat(" not in circuit.lower():
        return {"error": "no gauss()/mc()/flat() tolerance expressions found in the circuit body"}
    runs = max(1, min(int(runs), 5000))
    base, rr, log_text = _run(name, circuit, f_start_hz, f_stop_hz, points, False, f".step param run 1 {runs} 1")
    worst = []
    for s in rr.get_steps():
        _, s11, _ = _series(rr, s)
        worst.append(float(_db(s11).max()))
    worst = np.array(worst)
    passed = worst <= s11_limit_db
    _drop_raw(base)
    csv_path = Path(str(base) + "_mc.csv")
    with csv_path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run", "worst_s11_db", "pass"])
        for k, (v, p) in enumerate(zip(worst, passed), start=1):
            w.writerow([k, f"{v:.4f}", int(p)])
    return {
        "runs": int(len(worst)),
        "yield_pct": round(100.0 * passed.mean(), 2),
        "s11_limit_db": s11_limit_db,
        "worst_case_s11_db": round(float(worst.max()), 3),
        "median_worst_s11_db": round(float(np.median(worst)), 3),
        "p95_worst_s11_db": round(float(np.percentile(worst, 95)), 3),
        "csv": _rel(csv_path),
        "netlist": _rel(base.with_suffix(".net")),
        "note": "LTspice random seed varies between runs unless fixed; record this in the report",
    }


@server.tool()
def run_sweep(circuit: str, name: str, param: str, values: list[float], f_start_hz: float | None = None,
              f_stop_hz: float | None = None, points: int | None = None, two_port: bool = False) -> dict:
    """Step one parameter through a list of values (for sensitivity analysis).

    The circuit body must define the parameter, e.g. `.param L1v=2.7n` and use `{L1v}`.
    The server adds `.step param <param> list <values>`. Returns worst in-band |S11| (and |S21|)
    for each value and writes results/ltspice/<name>_sweep.csv.
    """
    job, f_start_hz, f_stop_hz, points = _job(f_start_hz, f_stop_hz, points)
    circuit = _circuit(circuit)
    err = _validate(circuit, two_port)
    if err:
        return {"error": err}
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", param):
        return {"error": "param must be a simple identifier"}
    if not re.search(rf"^\s*\.param\s+.*\b{re.escape(param)}\s*=", circuit, re.I | re.M):
        return {"error": f"circuit body must define '.param {param}=<default>'"}
    vals = " ".join(f"{float(v):.9g}" for v in values)
    base, rr, log_text = _run(name, circuit, f_start_hz, f_stop_hz, points, two_port, f".step param {param} list {vals}")
    rows = []
    for s, v in zip(rr.get_steps(), values):
        _, s11, s21 = _series(rr, s)
        row = {"value": float(v), "worst_s11_db": round(float(_db(s11).max()), 3)}
        if s21 is not None:
            row["worst_s21_db"] = round(float(_db(s21).min()), 3)
        rows.append(row)
    _drop_raw(base)
    csv_path = Path(str(base) + "_sweep.csv")
    with csv_path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["value"])
        w.writeheader()
        w.writerows(rows)
    return {"param": param, "results": rows, "csv": _rel(csv_path), "netlist": _rel(base.with_suffix(".net"))}


@server.tool()
def make_schematic(elements: list[dict] | None = None, name: str = "matching_network", title: str = "Matching network",
                   antenna_r_ohm: float | None = None, antenna_l_nh: float | None = None,
                   antenna_c_pf: float | None = None, f_start_hz: float | None = None, f_stop_hz: float | None = None,
                   points: int | None = None, s11_limit_db: float | None = None) -> dict:
    """Draw the complete LTspice schematic (source, matching network, antenna) and simulate the drawing.

    Leave `elements` out to draw the Stage 2 winner in results/design.json with the job's antenna.
    `elements` runs from the 50-ohm input to the antenna. Types:
      {"type":"series_L"|"shunt_L","value":<nH>}, {"type":"series_C"|"shunt_C","value":<pF>},
      {"type":"line","z0_ohm":<ohm>,"td_ps":<one-way delay ps>} for each microstrip section.
    Library parasitics and 0.3 nH shunt vias are added automatically; override with rser_ohm, cpar_pF,
    esr_ohm, esl_nH, via_nH. The antenna is read from data/ unless R, L and C
    are given: a parallel R-L-C is drawn as three parts, any other antenna as one block (data/antenna.lib).
    Writes results/ltspice/<name>.asc (opens and runs in LTspice) and results/<name>_schematic.png.
    The .asc itself is simulated and compared with circuit theory; accept it only if matches_theory is true.
    """
    import importlib

    import schematic as sch
    importlib.reload(sch)  # this server process is long-lived; always pick up on-disk edits

    job, f_start_hz, f_stop_hz, points = _job(f_start_hz, f_stop_hz, points)
    s11_limit_db = job.get("s11_limit_db", -15.0) if s11_limit_db is None else s11_limit_db
    try:
        if not elements:
            elements = json.loads((PROJECT / "results" / "design.json").read_text(encoding="utf-8"))["elements"]
        els = sch.normalise(elements, (f_start_hz + f_stop_hz) / 2)
        m = json.loads((PROJECT / "data" / "antenna_model.json").read_text(encoding="utf-8")).get("antenna_rlc")
        if None not in (antenna_r_ohm, antenna_l_nh, antenna_c_pf):
            ant = (antenna_r_ohm, antenna_l_nh * 1e-9, antenna_c_pf * 1e-12)
        elif m:
            ant = (float(m["R_rad_ohm"]), float(m["L_ant_H"]), float(m["C_ant_F"]))
        else:
            t = np.loadtxt(PROJECT / "data" / "antenna.s1p", comments=("!", "#"))
            grid = np.linspace(f_start_hz, f_stop_hz, points)
            g = np.interp(grid, t[:, 0], t[:, 1]) + 1j * np.interp(grid, t[:, 0], t[:, 2])
            ant = 50 * (1 + g) / (1 - g)
    except (KeyError, TypeError, ValueError, OSError) as e:
        return {"error": f"bad input: {type(e).__name__}: {e}"}
    exe = _ltspice()
    if not exe:
        return {"error": "LTspice not found; set LTSPICE_EXE or install LTspice"}
    title = re.sub(r"[^\x20-\x7e]", "-", title)[:100]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    base = OUT_DIR / _safe_name(name)
    asc = base.with_suffix(".asc")
    text = sch.build_asc(els, ant, title, f_start_hz, f_stop_hz, points)
    asc.write_text(text, encoding="ascii")
    for ext in (".net", ".raw", ".log", ".op.raw"):
        Path(str(base) + ext).unlink(missing_ok=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for args in (["-netlist", str(asc)], ["-b", str(base.with_suffix(".net"))]):
        subprocess.run([exe, *args], timeout=120, check=False, creationflags=flags, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    raw = base.with_suffix(".raw")
    if not raw.exists():
        log = base.with_suffix(".log")
        return {"error": "LTspice could not simulate the schematic", "schematic": _rel(asc),
                "log": log.read_text(errors="ignore")[-1500:] if log.exists() else ""}
    f, s11, _ = _series(RawRead(str(raw)))
    err = float(np.max(np.abs(s11 - sch.expected_s11(els, ant, f))))
    db = _db(s11)
    out = {"schematic": _rel(asc), "netlist": _rel(base.with_suffix(".net")), "points": len(f),
           "worst_s11_db": round(float(db.max()), 3), "s11_pass": bool(db.max() <= s11_limit_db),
           "s11_limit_db": s11_limit_db, "max_s11_error_vs_theory": round(err, 6), "matches_theory": err < 0.005}
    Path(str(base) + "_check.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    try:
        png = PROJECT / "results" / f"{base.name}_schematic.png"
        sch.render_png(text, Path(os.environ.get("LOCALAPPDATA", "")) / "LTspice" / "lib" / "sym", png)
        out["image"] = _rel(png)
    except Exception as e:  # the .asc is the deliverable; report a picture failure without losing it
        out["image_error"] = f"{type(e).__name__}: {e}"
    return out


if __name__ == "__main__":
    server.run("stdio")
