# RF matching design rules (project starter notes)

Source: project starter notes written for rf_matcher. These are general engineering
rules of thumb, NOT vendor data. Replace with real datasheets / .s2p files in
knowledge/datasheets and knowledge/parts when available; prefer those over this file.

The band and limits below are the project defaults. The current job's own values are in
data/job.json and take precedence.

## Band and reference
- Target band: 2.40 to 2.50 GHz, 101 points, reference impedance Z0 = 50 ohm.
- Return loss target: |S11| <= -15 dB at every point in band (not just centre).
- Monte Carlo pass threshold: |S11| <= -12 dB at every point in band.
- Matching network dissipative loss must be >= -0.8 dB (no "attenuator" matches).

## E12 preferred values
E12 multipliers: 1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2.
- Capacitors in range 0.5 pF to 22 pF: 0.5 (common sub-pF value, not strictly E12),
  1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2, 10, 12, 15, 18, 22 pF.
- Inductors in range 0.5 nH to 15 nH: 0.5 (not strictly E12), 1.0, 1.2, 1.5, 1.8,
  2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2, 10, 12, 15 nH.

## Capacitor parasitics (assumed 0402 C0G/NP0, typical)
- Model: ideal C in series with ESR and ESL.
- ESR approx 0.15 ohm at 2.4 GHz.
- ESL approx 0.4 nH (0402 package plus pad).
- Series self-resonance: f_SRF = 1 / (2*pi*sqrt(ESL*C)).
  Example: 22 pF with 0.4 nH resonates near 1.7 GHz, so above that it behaves
  inductively. Large capacitors are rarely useful as capacitors at 2.4 GHz.
- Rule: reject any capacitor whose SRF is below 1.1 x the highest operating frequency.
- C0G/NP0 dielectric is preferred for RF matching (stable with temperature and
  voltage); X7R is not suitable for precise RF matching.

## Inductor parasitics (assumed 0402 multilayer/wirewound, typical)
- Model: ideal L in series with a loss resistance, all in parallel with a
  parasitic capacitance Cp.
- Quality factor Q approx 45 at 2.4 GHz -> series loss R = 2*pi*f*L / Q.
  (Real parts: Q rises with frequency up to near SRF, then collapses.)
- Self-resonant frequency: f_SRF = 1 / (2*pi*sqrt(L*Cp)).
- Rule: reject any inductor whose SRF < 1.5 x highest operating frequency,
  i.e. SRF < 3.75 GHz for a band ending at 2.5 GHz.
- Larger inductance values have lower SRF; check high-nH parts carefully.

## PCB parasitics
- Series connections between components: microstrip on FR-4,
  er = 4.4, substrate height h = 0.8 mm, trace width w = 1.4 mm, length 1.5 mm.
  This geometry is close to 50 ohm on 0.8 mm FR-4.
- Every shunt branch to ground includes 0.3 nH of via inductance.

## Topologies
- L-network: 2 parts (one series, one shunt). Lowest part count and loss; bandwidth
  is set by the load, not adjustable.
- Pi-network: 3 parts (shunt, series, shunt). Adjustable loaded Q; extra harmonic
  filtering.
- T-network: 3 parts (series, shunt, series). Adjustable loaded Q; suits low impedances.
- Prefer the fewest parts that pass, then the best worst-case |S11|, then the lower loaded Q
  (less sensitive to tolerance, better yield).

## Tolerance and yield
- Treat "+/-5% tolerance" as the 3-sigma limit: sigma = 5% / 3 = 1.667%.
- Use a fixed random seed so Monte Carlo results are reproducible.
- Yield = percentage of runs meeting |S11| <= -12 dB at every band point.
- Target yield >= 90%; if lower, re-optimize for a lower-Q, less sensitive design.

## Antenna model sanity
- A parallel RLC above its resonant frequency is capacitive (negative reactance);
  a series RLC above resonance is inductive. Choose the model so the reactance sign
  at 2.45 GHz matches the target (about 22 - j38 ohm).
- Any load model must be passive: |S11| <= 1 at every frequency.
