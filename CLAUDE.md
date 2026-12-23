# rf_matcher: rules for Claude Code

This project designs antenna matching networks. It is run non-interactively (`claude -p`) by the rf-engineer Hermes agent. These rules apply to every run.

## Subagents
- Delegate work to the subagents in `.claude/agents/`: rf-modeler, matching-optimizer, spice-verifier, yield-analyst, design-reviewer.
- ALWAYS run subagents in the foreground: call the Agent tool with `run_in_background: false` and wait for each result.
- Run subagents one at a time, in the order the stage asks for.
- NEVER end your turn while a subagent is still running. In print mode the process exits when you finish, which kills any background subagent and loses its work.
- If fixes are needed after a review, start the subagent again in the foreground. Do not use SendMessage to resume it.
- Finish a stage only after design-reviewer has checked the final state of the files (after any fixes).

## Commands and calculations
- Only `python ...` and `pip install ...` shell commands are permitted. Do not try `awk`, `where`, `powershell`, `node`, `rm`, `ls`, `cat` or other shell commands; they are blocked and waste turns.
- Do all calculations in Python. Use the Read/Glob/Grep tools to inspect files.

## Stage scripts
Use these. Do not rewrite them or create alternatives; if one is wrong, report the evidence.
1. `scripts/load_antenna.py`: loads the antenna and writes `data/`
2. `scripts/evaluate_network.py`: finds the design and writes `results/design.json`
3. `scripts/compare_spice.py`: compares the LTspice runs with Python
4. `scripts/yield_analysis.py`: yield and sensitivity
5. `scripts/build_report.py`: builds `results/report.html`

## Files
- `data/job.json` holds the current job's band and limits. Never change a limit to get a pass.
- `inbox/` holds the user's antenna files. Never edit them.
- `projects/` holds earlier jobs. Never edit them.
- `knowledge/` is reference material; use the rf-knowledge MCP tools to search it.
- Put temporary scripts in `scripts/scratch/`, never in the project root.
- Make only the five pictures the scripts create.

## Simulation
- Use LTspice only through the ltspice MCP tools. Never run LTspice directly and never download software.

## Final message
End every run with a short summary: subagents used (in order), files created or changed, key numbers, and the final design-reviewer verdict (PASS or the list of open fixes).
