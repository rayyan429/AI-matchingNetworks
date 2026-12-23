---
name: rf-impedance-matching
description: "Design a matching network for any antenna, with report."
version: 1.0.0
author: rf_matcher
license: MIT
platforms: [windows]
metadata:
  hermes:
    tags: [RF, Antenna, Impedance-Matching, LTspice, Claude-Code]
    related_skills: [claude-code]
---

# RF impedance matching

Finds a 2 or 3 part matching network, made of real part sizes, that connects a 50-ohm radio to an antenna. Checks it in Python and LTspice, tests it with imperfect parts, and writes an illustrated report.

Use it when the user gives an antenna file or impedance, or asks to match, tune or "try" an antenna. Do not use it for PCB layout, antenna design or amplifier matching.

## 1. Ask for what is missing

Two things are required. Ask for both in one short message, and never guess them:

1. **The antenna**, in one of these forms:
   - a Touchstone file (`.s1p`, or `.s2p` and larger plus the antenna's port number) in the project's `inbox` folder
   - a `.csv` in `inbox` with three columns: frequency in GHz, resistance in ohm, reactance in ohm
   - one impedance and its frequency, such as `22-38j ohm at 2.45 GHz`. Ask for the antenna's resonant frequency too, if they know it. Tell them the rest of the band is then an estimate.
2. **The frequency band**, low and high in GHz, such as `2.40 to 2.50`.

A photo, a schematic, or an S11 graph without phase is not enough: matching needs both resistance and reactance.

Optional, with defaults: S11 limit -15 dB, loss limit -0.8 dB, production-test limit -12 dB, part tolerance 5%. Repeat the inputs back in one line before you start.

## 2. Run five stages, one at a time

Delegate each stage to Claude Code with the `claude-code` skill, using the project folder, flags and waiting rules in your SOUL.md. Never run RF code yourself. In each prompt, name the subagent, the commands, the files and the pass condition below, and end with: "Then run design-reviewer in the foreground. If it lists fixes, fix them and review again."

| Stage | Subagent | Work | Files it must produce | Pass condition |
|---|---|---|---|---|
| 1 Antenna | rf-modeler | `python scripts/load_antenna.py` with `--check`, then for real | `data/job.json`, `data/antenna.s1p`, `data/antenna_model.json`, `data/antenna.lib`, `data/components.json` | loader accepts it; impedance matches what the user gave |
| 2 Design | matching-optimizer | `python scripts/evaluate_network.py` | `results/design.json`, `results/topology_comparison.md` and `.csv`, `results/smith_chart.png`, `results/s_params.png` | `"pass": true` in `design.json` |
| 3 LTspice | spice-verifier | ltspice MCP: `@design`, `@design_2port`, `make_schematic`; then `python scripts/compare_spice.py` | `results/spice_check.json`, `results/spice_vs_skrf.csv`, `results/matching_network_schematic.png`, `results/ltspice/matching_network.asc` | `agrees` and `ltspice_meets_limits` both true |
| 4 Yield | yield-analyst | ltspice MCP: `@design_mc` and one sweep per part; then `python scripts/yield_analysis.py` | `results/yield.json`, `results/yield_histogram.png`, `results/sensitivity.csv` and `.png` | `meets_target` true |
| 5 Report | the lead, no owner subagent | `python scripts/build_report.py` | `results/report.html` | script reports all targets met |

Stage 1 loader options, by input:

```
--s1p inbox/FILE.s1p [--port N]
--csv inbox/FILE.csv
--z 22-38j --at 2.45 [--resonance 2.10]
always: --band LOW HIGH --name SHORT-NAME
optional: --s11-limit --loss-limit --mc-s11-limit --tolerance
```

Loading a new antenna copies the previous job to `projects/` first, so nothing is lost.

A stage is done only when its files are newer than the previous stage's, its pass condition holds, and design-reviewer answered PASS. Then report: subagents used, key numbers in plain words, and the reviewer's verdict. In MANUAL mode, wait for the user's OK before the next stage.

After Stage 5, tell the user the report is `results/report.html`, that it opens in any browser, and that `results/ltspice/matching_network.asc` opens in LTspice.

## 3. When it does not pass

- **Loader refuses the file:** give its exact message. Common causes: the file does not cover the band, or the measurement was badly calibrated.
- **No network passes in Stage 2:** show the closest result and stop. Offer choices: a narrower band, a looser limit, or a different antenna. Never change a limit unless the user says so.
- **The antenna already passes alone:** say a matching network may not be needed, and ask whether to continue.
- **Yield too low:** name the most sensitive part and suggest a tighter-tolerance version.
- **LTspice not found, usage limit, or max turns:** stop and tell the user. Never download software.

## 4. Datasheets (optional, more realistic)

Parts use typical imperfections until real numbers are supplied. If the user puts a manufacturer's PDF in `knowledge/datasheets`, ask rf-modeler to reindex the library, search it, put the numbers it finds in `knowledge/part_data.json` with file and page, and run `python scripts/build_components.py`. Then repeat stages 2 to 5. Have design-reviewer confirm each number is in the cited file.

## Rules learned the hard way

- Loss is power into the antenna divided by power into the network. |S21| between 50-ohm ports also counts reflection and wrongly fails good designs.
- Report the worst value across the whole band, not the value at one edge.
- The reviewer must calculate in Python, including the 1.5 mm tracks and vias, never by hand.
- Subagents run in the foreground, or their work is lost when Claude Code exits.
- Always say the result is simulated, and whether the antenna data was measured or estimated.
