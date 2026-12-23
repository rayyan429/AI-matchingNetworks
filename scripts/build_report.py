"""Stage 5: build results/report.html, one report for beginners and engineers.

Every number comes from the result files of stages 1-4, so the same script works for any antenna.
The five pictures are embedded, so the file can be opened or sent on its own.
"""
import base64
import json
from datetime import date

from rfcore import DATA, RESULTS, ROOT, load_job

def share(db):
    return 100 * 10 ** (db / 10)


def pct(x):
    return f"{x:.0f}%" if x >= 1.5 else f"{x:.1f}%"


def img(name, alt):
    p = RESULTS / name
    if not p.exists():
        raise SystemExit(f"missing results/{name}: finish the earlier stages first")
    if p.stat().st_mtime < (RESULTS / "design.json").stat().st_mtime - 1:
        raise SystemExit(f"results/{name} is older than the current design: rerun its stage")
    return f'<img src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}" alt="{alt}">'


def read(name):
    p = RESULTS / name
    if not p.exists() or p.stat().st_mtime < (RESULTS / "design.json").stat().st_mtime:
        raise SystemExit(f"results/{name} is missing or older than the current design: rerun its stage")
    return json.loads(p.read_text(encoding="utf-8"))


def table(head, rows):
    h = "".join(f"<th>{c}</th>" for c in head)
    return f'<div class="scroll"><table><tr>{h}</tr>' + "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table></div>"


def main():
    job = load_job()
    d = json.loads((RESULTS / "design.json").read_text(encoding="utf-8"))
    sp, y = read("spice_check.json"), read("yield.json")
    model = json.loads((DATA / "antenna_model.json").read_text(encoding="utf-8"))
    band = f"{job['f_start_ghz']:g}–{job['f_stop_ghz']:g} GHz"
    lim, llim, mclim = job["s11_limit_db"], job["loss_limit_db"], job["mc_s11_limit_db"]
    good = d["pass"] and sp["agrees"] and sp["ltspice_meets_limits"] and y["meets_target"]
    word = {"C": "capacitor", "L": "inductor"}
    parts = " and ".join(f"a <strong>{p['label']} {word[p['kind']]}</strong>" for p in d["parts"]) if len(d["parts"]) == 2 \
        else ", ".join(f"a <strong>{p['label']} {word[p['kind']]}</strong>" for p in d["parts"])
    b0, b1 = (share(v) for v in d["bare_s11_db"])
    bare = pct(b1) if abs(b1 - b0) < 2 else f"{b0:.0f}–{b1:.0f}%"
    worst, heat = share(d["worst_s11_db"]), 100 - share(d["worst_loss_db"])
    zmid = list(model["z_band_ohm"].values())[1]
    fmid = f"{(job['f_start_ghz'] + job['f_stop_ghz']) / 2:.4g} GHz"
    z = f"{zmid[0]:.0f} {'−' if zmid[1] < 0 else '+'} j{abs(zmid[1]):.0f} Ω"
    top = y["sensitivity"][0]
    kind, val, unit = top["part"].split()[:3]
    top_name = f"{val} {unit} {kind.lower()}"
    lt = y.get("ltspice")
    sources = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "knowledge").rglob("*")
                     if p.is_file() and p.name.lower() != "readme.md")

    n, part_rows = {"C": 0, "L": 0}, []
    for p in d["parts"]:
        n[p["kind"]] += 1
        where = ("between the signal line and ground (a <em>shunt</em> part)" if p["slot"] == "shunt"
                 else "in the signal's path (a <em>series</em> part)")
        part_rows.append(f"<li><strong>{p['kind']}{n[p['kind']]}</strong> is the {p['label']} {word[p['kind']]}, {where}.</li>")
    count = {2: "two", 3: "three"}[len(d["parts"])]
    shape = d["topology"].split()[0]
    if "antenna_rlc" in model:
        ant = ("<strong>R_ant, L_ant and C_ant</strong> together imitate the antenna in the simulation. "
               "They are not parts you would buy.")
    else:
        ant = "<strong>X_ant</strong> is the antenna, using the impedance data supplied for it."
    layouts = {}
    for r in d["comparison"]:
        k = r["topology"].split()[0]
        a = layouts.setdefault(k, [r["part_count"], 0, 0, None])
        a[1] += r["searched"]
        a[2] += r["passing"]
        if a[3] is None or (r["pass"], -r["worst_s11_db"]) > (a[3]["pass"], -a[3]["worst_s11_db"]):
            a[3] = r
    status = "Every target was met." if good else "<strong>Not every target was met.</strong> See the results table."
    checks = [
        ("Signal reflected, worst S11 (Python)", f"{lim:g} dB or lower", f"{d['worst_s11_db']:.2f} dB", d["worst_s11_db"] <= lim),
        ("Same check in LTspice", f"{lim:g} dB or lower", f"{sp['ltspice_worst_s11_db']:.2f} dB", sp["ltspice_worst_s11_db"] <= lim),
        ("Power lost in the parts", f"{llim:g} dB or closer to 0", f"{d['worst_loss_db']:.2f} dB", d["worst_loss_db"] >= llim),
        ("Python and LTspice agree", "within 0.5 dB", f"{sp['max_s11_difference_db']:.2f} dB apart", sp["agrees"]),
        (f"Yield with ±{y['tolerance_pct']:g}% parts", f"at least {job['yield_target_pct']:g}%", f"{y['yield_pct']:.1f}%", y["meets_target"]),
    ]
    lt_text = (f" A separate LTspice run of {lt['runs']} circuits gave {lt['yield_pct']:.1f}%." if lt else "")

    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Antenna matching report: {job['name']}</title>
<style>
body{{margin:0;background:#fff;color:#1d2530;font:17px/1.6 "Segoe UI",system-ui,sans-serif}}
main{{max-width:860px;margin:0 auto;padding:40px 20px 80px}}
h1{{font-size:2rem;line-height:1.2;margin:0 0 .5em}}
h2{{font-size:1.45rem;line-height:1.3;margin:2.4em 0 .5em;padding-top:1em;border-top:1px solid #d5dbe3}}
h3{{font-size:1.08rem;margin:1.5em 0 .3em}}
img{{width:100%;height:auto;border:1px solid #d5dbe3;margin:1em 0 .2em;box-sizing:border-box}}
img.mid{{display:block;max-width:620px;margin-inline:auto}}
table{{border-collapse:collapse;width:100%;margin:1em 0;font-size:.95em}}
th,td{{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid #d5dbe3}}
.scroll{{overflow-x:auto}} li{{margin:.35em 0}}
.key{{background:#eaf2fb;padding:12px 16px;margin:1.2em 0}}
@media print{{h2,h3{{break-after:avoid}}img,table{{break-inside:avoid}}}}
</style></head><body><main>
<h1>Matching an antenna to its radio</h1>
<p>This is a cumulative report featuring the agents' results. It explains how a small circuit can serve as a matching
network, helping a radio send signals to an antenna.</p>
<p>Project: {job['name']}. Band: {band}. Report date: {date.today().isoformat()}.</p>
<p class="key"><strong>The result:</strong> on its own, the antenna reflects {bare} of the signal. Adding {parts} cuts that
to {pct(worst)} at the worst frequency. {status} All of this is simulated; nothing has been built.</p>

<h2>Let's start with the basics</h2>
<p><strong>Reflection.</strong> When you shine a torch at a window, some of the light reflects. Signals do the same when
passing between two things that are electrically different. Here, those two things are the radio and the antenna, and
whatever bounces back doesn't get transmitted.</p>
<p><strong>Impedance.</strong> This is how something responds to a changing signal, measured in ohms (Ω). It has a
<em>resistance</em> part, which takes in energy, and a <em>reactance</em> part, which stores energy and hands it back.
Reactance is written after a “j”: positive for inductors, negative for capacitors. Most radios expect 50 Ω with no
reactance. This antenna is {z} at {fmid}.</p>
<p><strong>Matching network.</strong> A few small parts between the radio and the antenna that make the pair look like 50 Ω.
A <em>capacitor</em> stores energy in an electric field and is sized in picofarads (pF). An <em>inductor</em> is a tiny
coil that stores energy in a magnetic field and is sized in nanohenries (nH).</p>
<p><strong>Decibels (dB).</strong> A way to compare two amounts of power. Here it mostly answers one question: how much of
the signal bounces back, compared with what was sent? Every 10 dB lower means ten times less power bounces back. The
numbers are negative because the reflection is smaller than the original signal.</p>
{table(["Reflected signal", "Power that bounces back"], [["0 dB", "100%: nothing gets through"], ["−5 dB", "about 32%"], ["−10 dB", "10%"], ["−15 dB", "about 3%"], ["−20 dB", "1%"]])}
<p><strong>Why it matters.</strong> Power that bounces back never leaves the antenna. That means shorter range, a weaker
connection and wasted battery. Engineers use dB instead of percentages because it makes very small amounts easy to compare:
1% and 0.01% look almost the same on an ordinary graph, but in dB they are −20 and −40.</p>

<h2>Our workflow: five AI agents, each with one job</h2>
<p>You talk to one agent, <strong>rf-engineer</strong>, which runs in Hermes. It plans the job, starts Claude Code for each
stage, and waits for your OK before the next one. Inside Claude Code, five specialist agents do the work:</p>
{table(["Stage", "Agent", "What it does", "Tools it uses"], [
 ["1. Antenna", "rf-modeler", "Loads the antenna, checks that the data is physically possible, and prepares the list of real part sizes", "RAG search, Python"],
 ["2. Design", "matching-optimizer", "Tries every combination of parts and picks the simplest one that meets the targets", "Python"],
 ["3. Second opinion", "spice-verifier", "Simulates the same circuit in LTspice and draws the schematic", "LTspice through MCP, Python"],
 ["4. Production test", "yield-analyst", "Checks that the circuit still works when parts are slightly off, and finds the most sensitive part", "LTspice through MCP, Python"],
 ["5. Report", "rf-engineer, through Claude Code", "Builds this report from the saved results", "Python"],
 ["After every stage", "design-reviewer", "Recalculates the numbers independently and answers PASS or a list of fixes", "RAG search, Python"]])}
<p><strong>Why use AI for this?</strong> It is best at repetitive searching and simulation across a vast number of options:
{d['searched']:,} combinations here. Python and LTspice do the actual calculations, and the agents run them, check them and
explain the results. A person still sets the requirements and judges whether the answer makes sense.</p>
<p><strong>MCP</strong> (Model Context Protocol) is a standard way to give an AI agent tools. We run two MCP servers on this
PC. <code>ltspice</code> lets agents run LTspice, a circuit simulator, and draw schematics. <code>rf-knowledge</code> lets
them search our reference library.</p>
<p><strong>RAG</strong> (retrieval-augmented generation) means looking facts up before answering, instead of relying on memory.
Our <code>rf-knowledge</code> server does the looking up: it searches the <code>knowledge</code> folder and returns the
passage with its file name, so the source can be cited. So RAG is the method, and MCP is how the agents reach it. The library
currently holds: {", ".join(f"<code>{s}</code>" for s in sources) or "no files"}.</p>

<h2>{d['searched']:,} combinations tried, {d['passing']:,} worked</h2>
<p>Parts are sold in standard sizes, so the search used only those. It tried {d['searched']:,} combinations in three
layouts, named after the shape they make on paper. Each was checked at {job['points']} frequencies and judged by its worst
one. {d['passing']:,} met both targets.</p>
{table(["Layout", "Parts", "Tried", "Met targets", "Best version", "Worst S11", "Worst loss"], [
 [k, a[0], f"{a[1]:,}", f"{a[2]:,}", a[3]['values'], f"{a[3]['worst_s11_db']:.1f} dB", f"{a[3]['worst_loss_db']:.2f} dB"] for k, a in layouts.items()])}
<p>{f"The {shape} layout with {count} parts won. The rule is to use the fewest parts that work, then pick the least reflection." if d['pass'] else "Nothing met both targets, so this report shows the closest circuit found."}</p>

<h2>The circuit: {count} small parts between radio and antenna</h2>
<p>A schematic is a map of a circuit. Lines are wires, symbols are parts, and three stacked bars mean <em>ground</em>, the
shared return path. Read it from left (radio) to right (antenna).</p>
{img("matching_network_schematic.png", "Schematic of the radio, matching network and antenna")}
<ul>
<li><strong>V1</strong> is the radio.</li>
{chr(10).join(part_rows)}
<li><strong>T parts</strong> are the 1.5 mm copper tracks between components. At these frequencies even a short track matters.</li>
<li>{ant}</li>
<li><strong>Labels such as Resr, Lesl, Lvia, Rser and Cpar</strong> are the small imperfections of real parts and the board, called
<em>parasitics</em>. Including them makes the simulation more honest.</li>
</ul>
<p class="key"><strong>Takeaway:</strong> you add only the {count} orange parts. The same drawing opens and runs in LTspice:
<code>results/ltspice/matching_network.asc</code>.</p>

<h2>The Smith chart: matching moves the antenna toward 50 Ω</h2>
<p>A Smith chart is a map of every possible impedance. You can read it without the curved lines: the center is a perfect
50 Ω match, and the further out you go, the more bounces back. The top half behaves like an inductor and the bottom half
like a capacitor.</p>
{img("smith_chart.png", "Smith chart of the antenna before and after matching").replace("<img ", '<img class="mid" ')}
<p>Each colored line shows the impedance changing across the band, from the circle ({job['f_start_ghz']:g} GHz) to the square
({job['f_stop_ghz']:g} GHz). Red is the antenna alone. Blue is the antenna with the matching network. Each part shifts the
impedance in its own direction, depending on its type, its size and whether it is in series or goes to ground. The right
combination steers the red line toward the center.</p>
<p class="key"><strong>Takeaway:</strong> the closer the blue line sits to the center cross, the better the match. A short blue
line also means the match holds across the whole band.</p>

<h2>Less signal bounces back after matching</h2>
<p><strong>S11</strong> is the engineer's name for how much signal bounces back, in dB. This graph shows it at every frequency in
the band.</p>
<p><strong>Lower is better</strong> because a lower line means less of the signal is wasted. At −5 dB, about a third of the
power bounces back. At −16 dB, only about 2% does. The numbers are negative because they compare the reflection with the
full signal, which counts as 0 dB. The green line is the one exception, explained below.</p>
{img("s_params.png", "S11 and network loss against frequency")}
<ul>
<li><strong>Red</strong> is the antenna alone: {bare} of the power bounces back.</li>
<li><strong>Blue</strong> is with the matching network. Its worst point is {d['worst_s11_db']:.1f} dB, or {pct(worst)}. It has to stay below the
black dotted line at {lim:g} dB. A deep dip marks where the match is nearly perfect.</li>
<li><strong>Green</strong> is the exception. It shows how much power gets through the parts, so closer to 0 is better. At worst it is
{d['worst_loss_db']:.2f} dB, so about {pct(heat)} turns into heat. This is checked separately because a wasteful circuit can
hide reflections by absorbing the signal.</li>
</ul>
<p class="key"><strong>Takeaway:</strong> after reflection and heat, at least {100 * (1 - worst / 100) * (1 - heat / 100):.0f}% of the power
reaches the antenna anywhere in the band. Without the network, it can be as low as {100 - b1:.0f}%.</p>

<h2>{"The design still works with imperfect parts" if y["meets_target"] else "Imperfect parts are a problem for this design"}</h2>
<p>A part's real value is never exactly what the label says. <em>Tolerance</em> is how far off it may be, here ±{y['tolerance_pct']:g}%.
A <strong>Monte Carlo test</strong> imitates a production run: the computer “builds” the circuit {y['runs']} times with slightly
different random values. The share that still works is called the <strong>yield</strong>.</p>
{img("yield_histogram.png", "Histogram of simulated circuits against the pass limit")}
<p>Each bar counts the circuits that landed in that range, so taller means more common. Further left is better, and anything
right of the red line fails. The limit here is {mclim:g} dB, looser than the {lim:g} dB design target, to allow for imperfect parts.
The worst circuit reached {y['worst_run_s11_db']:.1f} dB.</p>
<p class="key"><strong>Takeaway:</strong> {y['passed']} of {y['runs']} simulated circuits passed, a yield of {y['yield_pct']:.1f}%.{lt_text}</p>

<h2>The {top_name} matters most</h2>
<p>A sensitivity test changes one part at a time and measures how much worse the reflection gets. A longer bar means the
circuit is fussier about that part.</p>
{img("sensitivity.png", "Bar chart of how sensitive the circuit is to each part")}
<p>The most sensitive part is the {top_name}. When it is {y['tolerance_pct']:g}% too {top['direction']}, the
worst S11 gets {top['worse_by_db']:.1f} dB worse.</p>
<p class="key"><strong>Takeaway:</strong> if you pay extra for one accurate part, choose this one.</p>

<h2>Results at a glance</h2>
{table(["Check", "Target", "Result", ""], [[a, t, r, "Pass" if ok else "<strong>Fail</strong>"] for a, t, r, ok in checks])}

</main></body></html>
"""
    out = RESULTS / "report.html"
    out.write_text(html, encoding="utf-8")
    print(f"Wrote {out.relative_to(ROOT).as_posix()} ({out.stat().st_size // 1024} KB); all targets met: {good}")


if __name__ == "__main__":
    main()
