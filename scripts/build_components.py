"""Build data/components.json: E12 capacitors and inductors, with parasitics, for the job's band.

The value range grows at lower frequencies, where bigger parts are needed. Parasitics are the
typical 0402 values in knowledge/notes/rf_design_rules.md. Unusable parts stay listed as excluded:
capacitors with self-resonance below 1.1x the top of the band, inductors below 1.5x.

Real datasheet numbers replace the typical ones for any part listed in knowledge/part_data.json:
  [{"kind": "L", "value": 3.3, "part_number": "...", "q": 40, "q_at_ghz": 2.4, "srf_ghz": 6.0,
    "source": "knowledge/datasheets/file.pdf, page 5"},
   {"kind": "C", "value": 1.0, "part_number": "...", "esr_ohm": 0.2, "srf_ghz": 7.0, "source": "..."}]
Values are in nH / pF. Leave out any number the datasheet does not give.
"""
import json
import math

from rfcore import DATA, ROOT, load_job

E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]
ESR, ESL, Q, CP, F_REF = 0.15, 0.4e-9, 45.0, 0.15e-12, 2.4e9


def datasheet() -> dict:
    p = ROOT / "knowledge" / "part_data.json"
    out = {}
    for r in json.loads(p.read_text(encoding="utf-8")) if p.exists() else []:
        nums = [r[k] for k in ("q", "q_at_ghz", "srf_ghz", "esr_ohm") if k in r]
        if r.get("kind") not in ("L", "C") or not r.get("source") or any(v <= 0 for v in nums) or \
                ("q" in r) != ("q_at_ghz" in r):
            raise SystemExit(f"part_data.json: needs kind L or C, a source, positive numbers, and q with q_at_ghz: {r}")
        out[(r["kind"], float(r["value"]))] = r
    return out


def values(top: float, high_band: bool) -> list[float]:
    small = [0.2, 0.3, 0.5] if high_band else [0.5]
    return small + [round(m * d, 6) for d in (1, 10, 100) for m in E12 if m * d <= top + 1e-9]


def build(f_stop_hz: float) -> dict:
    grow = max(1.0, 2.5e9 / f_stop_hz)
    hi = f_stop_hz > 3.5e9
    caps, inds, real = [], [], datasheet()
    for v in values(22 * grow, hi):
        r = real.get(("C", v), {})
        srf = r["srf_ghz"] * 1e9 if "srf_ghz" in r else 1 / (2 * math.pi * math.sqrt(ESL * v * 1e-12))
        esr, esl = r.get("esr_ohm", ESR), 1 / ((2 * math.pi * srf) ** 2 * v * 1e-12)
        bad = srf < 1.1 * f_stop_hz
        caps.append({"type": "capacitor", "value_pF": v, "value_F": v * 1e-12, "ESR_ohm": esr, "ESL_H": esl,
                     "ESL_nH": esl * 1e9, "part_number": r.get("part_number"), "source": r.get("source", "typical 0402 values"), "equivalent_circuit": "series: C -- ESR -- ESL",
                     "self_resonant_freq_Hz": srf, "self_resonant_freq_GHz": srf / 1e9, "excluded": bad,
                     "exclude_reason": f"self-resonance {srf/1e9:.3f} GHz is below 1.1x the band top" if bad else None})
    for v in values(15 * grow, hi):
        r = real.get(("L", v), {})
        srf = r["srf_ghz"] * 1e9 if "srf_ghz" in r else 1 / (2 * math.pi * math.sqrt(v * 1e-9 * CP))
        cp = 1 / ((2 * math.pi * srf) ** 2 * v * 1e-9)
        f_q = r.get("q_at_ghz", F_REF / 1e9) * 1e9          # loss at 2.4 GHz from Q at the datasheet frequency
        rs = 2 * math.pi * f_q * v * 1e-9 / r.get("q", Q) * math.sqrt(F_REF / f_q)
        bad = srf < 1.5 * f_stop_hz
        inds.append({"type": "inductor", "value_nH": v, "value_H": v * 1e-9,
                     "ESR_at_2p4GHz_ohm": rs, "Q_at_2p4GHz": 2 * math.pi * F_REF * v * 1e-9 / rs,
                     "part_number": r.get("part_number"), "source": r.get("source", "typical 0402 values"),
                     "ESR_model": "Rs(f) = Rs(2.4GHz) * sqrt(f / 2.4GHz)",
                     "parallel_parasitic_C_F": cp, "parallel_parasitic_C_pF": cp * 1e12,
                     "equivalent_circuit": "parallel: Cp || (series Rs(f) -- L)",
                     "self_resonant_freq_Hz": srf, "self_resonant_freq_GHz": srf / 1e9, "excluded": bad,
                     "exclude_reason": f"self-resonance {srf/1e9:.3f} GHz is below 1.5x the band top" if bad else None})
    return {"description": f"E12 parts with typical 0402 parasitics, usable up to {f_stop_hz/1e9:g} GHz",
            "source": "knowledge/notes/rf_design_rules.md",
            "capacitors": {"count": len(caps), "values": caps}, "inductors": {"count": len(inds), "values": inds}}


def main():
    lib = build(load_job()["f_stop_ghz"] * 1e9)
    (DATA / "components.json").write_text(json.dumps(lib, indent=2), encoding="utf-8")
    n = {k: sum(not r["excluded"] for r in lib[k]["values"]) for k in ("capacitors", "inductors")}
    print(f"Wrote data/components.json: {n['capacitors']} usable capacitors, {n['inductors']} usable inductors, "
          f"{sum(bool(r['part_number']) for k in ('capacitors', 'inductors') for r in lib[k]['values'])} with datasheet numbers")


if __name__ == "__main__":
    main()
