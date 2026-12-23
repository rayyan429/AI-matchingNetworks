# AI-matchingNetworks

**A team of AI agents that designs, simulates and stress-tests antenna matching networks.** Give it an antenna and a frequency band. It searches every combination of standard part sizes, checks the winner in two independent simulators, tests it with imperfect parts, and writes a report that explains the result.

In the example below, a bare antenna reflects up to 46% of the radio's power. The agents' tools tried 174,240 circuits, found 11 that worked, and cut the reflection to 1.3% with three small parts.

![Reflection before and after matching](examples/example_915MHz_results/s_params.png)

*Red: the antenna alone. Blue: with the matching network. Lower means less power bounces back.*

## The problem: an antenna rarely matches its radio

When you shine a torch at a window, some of the light bounces back. Radio signals do the same when they pass between two things that are electrically different. Most radios are built to drive **50 Ω**. A small antenna on a real circuit board might be 10 Ω, and it changes with frequency, board size, casing and nearby metal. Whatever bounces back never gets transmitted, which means shorter range, weaker links and wasted battery.

The fix is a **matching network**: two or three tiny capacitors and inductors between the radio and the antenna. It looks like a small job, and a textbook gives you the values in a few lines. Then the real world gets involved:

- **You can't buy the textbook value.** Parts come in standard sizes, so 7.0 pF becomes 6.8 or 8.2.
- **The parts aren't pure.** In this project's model, a 10 pF capacitor at 915 MHz acts like about 13 pF, because its own metal and its path to ground add 0.7 nH of inductance.
- **It has to work across a band.** A perfect match at one frequency can fail at the band edge.
- **Every part is slightly wrong.** With ±5% parts, a design that works on paper can fail on the production line.
- **It's never finished.** Change the board, the casing or the supplier, and you do it again.

So engineers end up in a loop: pick values, simulate, adjust, check the tolerance, repeat. Each step is simple but the process itself exhausts a lot of time.

## Why I built this

In Fall '26, I took a course called ECEN 322: Electric and Magnetic Fields, and the first few months didn't grab me, because much of it was a repeat of Gauss's law and magnetism. However, once we began to cover transmission line theory, I became much more interested in the class due to the new topics and the challenge it presented. It was becoming clear how EM waves affect our daily lives, and I wish I had more exposure to that before the class ended.

That's why I decided to pursue this curiosity further on my own. I applied concepts from another class called CSCE 289: GenAI for Engineers to create this AI matching network project.

## Why this is a good job for AI

Electronics already leans on AI for exactly this kind of work: **checking designs and exploring huge numbers of options**. In a [2022 industry study](https://blogs.sw.siemens.com/verificationhorizons/2022/12/12/part-8-the-2022-wilson-research-group-functional-verification-study/), chip design engineers reported spending 49% of their time on verification, nearly as much as on design itself. The big tool makers have responded:

- **Verification:** [Cadence Verisium](https://www.cadence.com/en_US/home/tools/system-design-and-verification/ai-driven-verification.html) uses AI to speed up large batches of simulations, sort the failures and trace their causes.
- **Mass exploration:** [Synopsys DSO.ai](https://news.synopsys.com/2023-02-07-AI-designed-Chips-Reach-Scale-with-First-100-Commercial-Tape-Outs-Using-Synopsys-Technology) searches chip design options automatically. Synopsys reported its first 100 commercial chip designs using it by early 2023.

This project brings the same idea to a board-level RF problem, with one firm rule: **the AI never guesses a number.**

| Who | Does what |
|---|---|
| **Python and LTspice** | All the calculations: the search, the simulations and the statistics |
| **AI agents** | Load the data, look up part facts, run each tool, compare results, catch mistakes, redo failed steps and explain the outcome |
| **You** | Set the band and the targets, and judge whether the answer makes sense |

A plain script could do the search alone. The agents add everything around it: handling a new antenna file, finding the right row in a datasheet, noticing that two simulators disagree, and refusing to continue when a check fails.

## The ideas you need

**Impedance (Ω).** How something responds to a changing signal. It has two parts: *resistance*, which takes in energy, and *reactance*, which stores energy and hands it back. It's written like `10 + j1 Ω`, where the `j` part is reactance: positive acts like an inductor, negative like a capacitor. The goal is `50 + j0`.

**S11, in decibels (dB).** How much of the signal bounces back. **Lower is better**, and every 10 dB lower means ten times less power is reflected.

| S11 | Power that bounces back |
|---|---|
| 0 dB | 100% |
| −5 dB | about 32% |
| −10 dB | 10% |
| **−15 dB** | **about 3% (the target here)** |
| −20 dB | 1% |

<details>
<summary>The formula behind it</summary>

The reflection coefficient is Γ = (Z − 50) / (Z + 50), where Z is the impedance the radio sees. Reflected power is |Γ|², and S11 in dB is 20·log₁₀|Γ|. For the example antenna, Z = 10.4 + j1.3 Ω at 915 MHz gives |Γ| = 0.66, so 43% of the power is reflected.
</details>

**Series and shunt.** A *series* part sits in the signal's path. A *shunt* part connects the signal to ground. Each moves the impedance in a different direction, so the right combination steers it to 50 Ω.

**L, Pi and T.** The layouts, named after their shape on paper. L uses two parts. Pi and T use three, which costs more but gives more ways to land on the target.

**Loss.** Real parts turn some power into heat. This is checked separately, because a wasteful circuit can *look* well matched by absorbing the signal instead of delivering it.

**Yield.** The share of built circuits that still work when every part is slightly off.

## The AI framework

You talk to one agent, **rf-engineer**, in [Hermes Agent](https://github.com/NousResearch/hermes-agent). It plans the job and starts [Claude Code](https://code.claude.com) for each stage, where five specialists do the work:

| Stage | Agent | What it does | It passes when |
|---|---|---|---|
| 1. Antenna | **rf-modeler** | Loads the antenna, checks the data is physically possible, prepares the list of real part sizes | The data is valid and covers the band |
| 2. Design | **matching-optimizer** | Tries every L, Pi and T combination and picks the simplest that meets the targets | S11 and loss meet their limits across the whole band |
| 3. Second opinion | **spice-verifier** | Simulates the same circuit in LTspice and draws the schematic | LTspice meets the limits and agrees with Python within 0.5 dB |
| 4. Production test | **yield-analyst** | Simulates 500 circuits with imperfect parts and finds the most sensitive one | At least 90% still work |
| 5. Report | rf-engineer, through Claude Code | Builds the report from the saved results | Every number matches its source file |
| After each stage | **design-reviewer** | Recalculates the results independently | It answers PASS, or sends back a list of fixes |

**Why separate agents?** The agent that made a design shouldn't be the one that approves it. The reviewer starts fresh and works from the saved files, much like a design review between engineers.

**MCP: how agents use engineering tools.** The Model Context Protocol is a standard way to give an AI agent tools. This project has two small MCP servers that run on your PC. `ltspice` runs simulations and draws schematics. `rf-knowledge` searches the reference library.

**RAG: how agents look things up.** Retrieval-augmented generation means finding the facts before answering instead of relying on memory. Drop a manufacturer's datasheet into `knowledge/datasheets`, and the agents can search it, use its real numbers and record where they came from.

## Worked example: a 915 MHz antenna

This is one example. A different antenna gets different parts and its own report. The antenna here is made up so that its data can be shared freely.

**What you type:**

> Match the antenna in examples/example_915MHz_antenna.s1p for 0.902 to 0.928 GHz.

**What you get:** a report, five pictures and a schematic that opens in LTspice. Here is the report, section by section. To see the original, download [report.html](examples/example_915MHz_results/report.html) and open it in a browser. These files came from the same scripts and LTspice tools that the agents run.

### 174,240 circuits tried, 11 worked

There were 44 usable part sizes: 23 capacitors and 21 inductors. Trying every one in every position gives 174,240 circuits, each checked at 101 frequencies and judged by its **worst** one.

| Layout | Parts | Tried | Met the targets | Best version | Worst S11 | Worst loss |
|---|---|---|---|---|---|---|
| L | 2 | 3,872 | 0 | 5.6 pF, 2.7 nH | −13.6 dB | −0.29 dB |
| **Pi** | 3 | 85,184 | 9 | **3.3 nH, 8.2 pF, 10 pF** | **−18.8 dB** | −0.63 dB |
| T | 3 | 85,184 | 2 | 1.8 nH, 5.6 pF, 3.3 nH | −15.3 dB | −0.39 dB |

The rule is to use the fewest parts that work, then pick the least reflection. No 2-part circuit reached −15 dB, so the best 3-part one won.

### The circuit: three parts between radio and antenna

![Schematic of the matching network](examples/example_915MHz_results/matching_network_schematic.png)

Read it from left (the radio, V1) to right (the antenna, X_ant). **You only buy the three orange parts.** Everything else is there to keep the simulation honest: `Rser`, `Resr`, `Lesl` and `Cpar` are the imperfections of real parts, `Lvia` is the path down to ground, and `T1` and `T2` are the 1.5 mm copper tracks between parts.

### The Smith chart: steering the antenna to 50 Ω

![Smith chart before and after matching](examples/example_915MHz_results/smith_chart.png)

A Smith chart is a map of every possible impedance. The center is a perfect 50 Ω match, and the further out you go, the more bounces back. Red is the antenna alone, stuck near 10 Ω. Blue is the same antenna through the network, now wrapped around the center. A short blue line means the match holds across the whole band.

### Less signal bounces back

This is the graph at the top of the page. The antenna alone (red) reflects 41–46% of the power. With the network (blue), the worst point in the band is −18.8 dB, or 1.3%, safely below the −15 dB limit.

The green line is the exception to "lower is better". It shows how much power gets through the parts, so closer to 0 is better. At worst it's −0.63 dB, meaning about 14% turns to heat. Altogether, **at least 85% of the power reaches the antenna, compared with as little as 54% without the network.**

### 500 imperfect circuits, 500 passes

![Histogram of simulated circuits against the pass limit](examples/example_915MHz_results/yield_histogram.png)

This is a **Monte Carlo test**, an imitation production run. The computer "builds" the circuit 500 times, with every part randomly up to 5% off. Further left is better, and anything right of the red line fails. The limit here is −12 dB, looser than the design target, to allow for imperfect parts. Even the worst circuit reached −15.4 dB. A separate run of 500 in LTspice also passed 100%.

### Which part deserves the extra money

![How much each part's error affects the match](examples/example_915MHz_results/sensitivity.png)

Each bar shows how much worse the match gets when that one part is 5% off. The 8.2 pF capacitor matters most, at 2.9 dB. If you pay for one tighter-tolerance part, choose that one.

### Results at a glance

| Check | Target | Result | |
|---|---|---|---|
| Worst S11, Python | −15 dB or lower | −18.83 dB | Pass |
| Worst S11, LTspice | −15 dB or lower | −18.73 dB | Pass |
| Power lost in the parts | −0.8 dB or closer to 0 | −0.63 dB | Pass |
| Python and LTspice agree | within 0.5 dB | 0.19 dB apart | Pass |
| Yield with ±5% parts | at least 90% | 100% | Pass |

**It has also run on real data.** Given a manufacturer's measured file for an 868 MHz chip antenna and a real inductor datasheet, the agents found a 2-part network that cut the reflection from about 75% to 1.4%, with a 99.8% yield. That data belongs to the manufacturers, so it isn't included here.

Everything on this page is simulated. Measure a real board before you rely on a result.

## Try it yourself

**You need** Windows, Python 3.12, [LTspice](https://www.analog.com/en/resources/design-tools-and-calculators/ltspice-simulator.html), [Claude Code](https://code.claude.com) signed in to your own account, and Hermes Agent for the chat interface.

1. Download this project and open a terminal in its folder.
2. Install the Python packages: `python -m pip install -r requirements.txt`
3. In Hermes, create a profile named `rf-engineer`.
4. Copy `hermes/SOUL.md` into that profile's folder, and replace `<PROJECT_FOLDER>` with this folder's full path.
5. Copy `hermes/skills/rf-impedance-matching` into that profile's `skills` folder.
6. Start a new `rf-engineer` chat and paste the worked example's message.

**To run just the search, without any AI:**

```
python scripts/load_antenna.py --s1p examples/example_915MHz_antenna.s1p --band 0.902 0.928 --name example
python scripts/evaluate_network.py
```

### Use your own antenna

You need the **frequency band** and the antenna's **impedance**, in any of these forms:

- a Touchstone file (`.s1p`) from the maker or a network analyzer, saved in `inbox`
- a `.csv` in `inbox` with frequency (GHz), resistance (Ω) and reactance (Ω)
- one impedance typed in the chat, such as 22 − j38 Ω at 2.45 GHz (the rest of the band is then an estimate)

To find a file online, search the antenna's part number plus "s1p" or "S-parameters". Check the notes at the top of the file: some are measured with a matching network already fitted.

The report is saved as `results/report.html`, and the schematic as `results/ltspice/matching_network.asc`. When you start another antenna, the finished job moves to `projects`.

### Use real part data

Parts use typical imperfections by default. Save a maker's PDF in `knowledge/datasheets` and ask rf-engineer to use it. The numbers go into `knowledge/part_data.json` with their source. This can change which design wins.

### Manual or hands-off

Hermes starts in **manual mode**: it stops after each stage, and you reply `continue`. In **semi-automatic mode**, it runs all five stages from one message. To switch, open `SOUL.md` in your `rf-engineer` profile folder and replace the line that starts with `Automation mode:` with:

```
Automation mode: SEMI-AUTO. Continue to the next stage automatically while design-reviewer returns PASS; stop and wait for the user on any failure, reviewer fix list, max-turns hit, or usage limit.
```

Then start a new chat. It still stops to ask you if a check fails, no design meets the targets, or you reach a usage limit. A full run can take an hour or more, and can use up a Claude plan's limit faster. Hermes may still ask for permission to run commands; that is a separate setting.

## Limits

- 50 Ω radios, one antenna port, and L, Pi or T networks of 2 or 3 parts
- Bands between 0.05 and 12 GHz; the part and board models are most realistic from about 0.4 to 6 GHz
- The board model is fixed: 0.8 mm FR-4 with 1.5 mm tracks between parts

## Before you share your copy

Git ignores the current job, earlier jobs, `inbox`, datasheets and `knowledge/part_data.json`, because they can hold private or third-party data. This only works with Git: uploading the folder through the GitHub website ignores those rules.

## License

[MIT](LICENSE). Manufacturers' datasheets and antenna files are not included and keep their own terms.
