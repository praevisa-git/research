# Praevisa beta engine: what it does, how well, and what it rests on

Built 15 Dec 2026 for the Orgalim beta-partner letter (`Orgalim_LOI_Praevisa_beta_partner_simple_Jan2027.docx`).
Code: `praevisa/beta/`. Every number below is reproduced by a command and saved under `results/beta_*`.

**Data.** The only vote data is the HowTheyVote.eu CSV export (release assets at
`github.com/HowTheyVote/data/releases/latest`, export timestamp in `data/htv_export/last_updated.txt`,
2026-12-12 for these results): plenary roll calls of the 10th term (6,685 votes from 16 Jul 2024),
with each MEP's vote, group, country and national party. The second source is the repo's own
committee roll-call corpus (`committee_corpus_*.json`, parsed from EP committee RCV PDFs whose URLs are in
each record). Nothing else feeds the new engine: no CHES scores, no hand-entered seats, cohesion or
government data.

## The letter's five deliverables

| # | Deliverable | What the engine does | Type it really is |
|---|---|---|---|
| 1 | File and compromise-amendment tracker | `dossier`: every plenary roll call on the procedure, each group's For/Against/Abstain split, and national delegations that broke from their group. Merges the analyst's positions CSV. | Factual (roll calls). Committee compromise amendments are **not** in any roll-call feed: an analyst takes them from the committee voting lists, and the mapping to Orgalim's position is judgement. |
| 2 | Swing-MEP map | `swing`: each MEP's rate of leaving the group line, overall and on votes from the file's committees, shrunk towards the group rate; delegation bloc-defection rates; a per-group shortlist. | Factual (rates) plus model output (score, validated below). The final shortlist is judgement. |
| 3 | Three text scenarios | Unchanged: `praevisa.flip`. | Illustrative only. Not validated (see audit). |
| 4 | Key-vote forecasts | `outcome`: group stances in, P(adopted) out, by simulating every named MEP's turnout and defection, with delegation blocs defecting together. | Judgement on the group stances, model output from there on. |
| 5 | Scorecard | `scorecard`: Brier and log loss against "always adopted" and 0.5, from roll calls, with a check that each call predates its vote. | Factual. Votes taken without a roll call are scored only on the result you enter. |

## Results (fit before 1 Mar 2026, scored from 1 Mar to 12 Dec 2026)

**Earlier per-MEP LLM forecasts (Sep/Oct 2026 repos), now graded for the first time.** 18 final votes
(one Sep vote could not be matched to a roll call). Per-MEP accuracy was **80.7%**. "Every MEP votes For"
scores **79.6%**. The model beat that baseline on 8 of 18 votes. All 18 outcome calls were "Pass", and all
18 passed. Result: **no skill.** (`results/beta_llm_grading_sep_oct_2026.csv`)

**Swing map: does it find the MEPs who actually defect?** Yes, partly. Across 2,748 test votes, it
ranks a vote's actual defectors above its loyalists with a within-vote AUC of **0.73**. Using only the
group's defection rate gives 0.62, and 0.5 is chance. The top 10% of scores catch **31%** of
defectors, compared with 16% from group rates alone. Most of the signal is the MEP's own record; the
policy-area rate adds a little. (`results/beta_swing_validation.json`)

**Contested votes only** (decided by less than 60–40, or a major group below 80% cohesion: 1,673 test
votes). (`results/beta_contested_eval.json`)

*If the group lines are known* (the best case for voting lists and whips):

| Vote outcome, P(adopted) | log loss | Brier | accuracy |
|---|---|---|---|
| base rate | 0.693 | 0.250 | 49.9% |
| always adopted | 1.763 | 0.470 | 50.1% |
| seat count from lines | 0.215 | 0.051 | 94.7% |
| simulator, MEP swing rates | 0.138 | 0.037 | 95.3% |
| simulator, swing + ideal points | **0.122** | **0.032** | **95.6%** |

At MEP level (3-way log loss), the scores are: base rate 0.896, group line 0.392, swing 0.380, swing plus ideal points **0.378**.
Ideal points help modestly at MEP level and clearly at vote level.

*If the group lines are NOT known*, the only ex-ante source tested is the committee's final vote on the same
file. That covers 28 final plenary votes. Using it, the simulator scores log loss **0.41** and 89.3% accuracy,
against 0.65 and 82.1% for "always adopted". That beats the baseline, but 28 votes is too few to rely on.

**What this means.** The engine's arithmetic is sound. Once you know where the groups stand, it beats
seat counting by a wide margin. But nearly all the forecasting risk sits in the group stances, and on
those the engine has only the committee signal (28 votes) and the analyst. On a single contested vote,
the 4.4% residual error, even with perfect stance knowledge, is real: close votes (<10% margin) are called
right **71%** of the time with known lines, against 68% for a seat count (`results/beta_outcome_backtest.json`).

## Ex-ante prediction: no analyst input (`exante.py`, `cli predict`)

Uses only what is public before the vote. From the voting list: the kind of vote (amendment, part of the
committee text, final vote), identical amendments tabled together, split votes, amendment number. From
earlier records: procedure type, committee, and the file's own earlier-date roll calls. And **who tabled
the amendment**, which is printed on the amendment documents before the vote and available from the
HowTheyVote API (`/api/votes/<id>`, field `amendment_authors`; not in the bulk export; cached in
`data/htv_export/amendment_authors.json`, 6,300 votes). Each group's likely position on an
amendment comes from a coalition matrix: how often group g voted FOR amendments tabled by group a,
measured on training votes only (`results/beta_coalition_matrix.csv`).

Fit before 1 Mar 2026, scored from 1 Mar to 12 Dec 2026 (`results/beta_exante_eval.json`):

| P(adopted) | All 2,805 votes: log loss / accuracy | 1,673 contested votes | 973 contested amendments |
|---|---|---|---|
| always adopted | 2.02 / 42.9% | 1.76 / 50.1% | 2.74 / 22.0% |
| base rate | 0.68 / 57.1% | 0.70 / 49.9% | 0.64 / 78.0% |
| vote kind only | 0.38 / 86.9% | 0.43 / 83.6% | 0.53 / 78.0% |
| ex-ante, no tabling group | 0.36 / 87.3% | 0.43 / 83.9% | 0.49 / 80.6% |
| **ex-ante + tabling group** | **0.27 / 90.7%** | **0.34 / 87.2%** | **0.37 / 85.5%** |

"Vote kind only" is the honest baseline: anyone who knows that group amendments usually fail and
committee text usually passes gets 84% on contested votes. The tabling group adds about 4 points of
accuracy on contested votes, and 5 on contested amendments, with a 20% lower log loss. On contested
text parts (447 votes, 94% adopted) the model is slightly *worse* than "vote kind only". Use the kind rate there.

Group positions on contested amendments (6,536 group-votes): the coalition matrix gets 86.9% right,
against 59% for "the group's usual line on amendments". The gain is largest for the fringe groups:
the Left 96% vs 40%, and ESN 86% vs 45%. It is smallest for EPP, 90% vs 86%.

Calibration on contested votes is reasonable, but under-confident in the 0.7–0.9 band (mean 0.83,
observed 0.92).

**Limits.** This forecasts the roll calls that happen. It does not say which amendments will be tabled,
and it has no view on how a specific amendment's text shifts positions. Rapporteur and shadow
voting-list recommendations would be the next signal. They are not in any open dataset.

## Assumption register (new engine)

Every constant that is a modelling choice rather than a measured fact:

| Constant | Value | Status |
|---|---|---|
| Group line | plurality of the group's cast votes | Definition |
| Shrinkage strengths `PRIOR_GROUP/AREA/DELEG` | 40 / 15 / 40 pseudo-votes | Chosen, not tuned |
| `DISPERSION` (vote-level rebellion shock) | 0.3 | Tuned on Sep 2025–Feb 2026, before the test window |
| `P_FLOOR` (no call beyond 97/3) | 0.03 | **Set after seeing the test-window calibration** (0.99 calls came true 95% of the time). Treat the reported tail calibration as in-sample. |
| Contested threshold | margin < 20% of cast, or cohesion < 80% | Chosen |
| `ABS_MAJORITY` | 361 | Fact: absolute majority of 720 seats |
| Non-attached MEPs' deviation | measured (38% differ from NI plurality) | Measured from roll calls |
| MEPs with no history | group's measured rate; median turnout and abstention share | Measured |
| Coalition-matrix shrinkage | 10 pseudo-votes towards the group's overall rate; 0.3 if no author data | Chosen |
| Name matching for committee votes | accent-stripped full name | 99.3% of committee votes matched to an MEP id |

The committee corpus holds 535 records. Only 205 can be used, because 221 carry no procedure
reference and some lack a parseable date.

## Audit of the existing engine (synthetic-MEP model, Council layer, flip)

Checked against the HowTheyVote export of 12 Dec 2026. These are not invented results, but they are
inputs with no cited source, or with sources that are out of date:

- **Seats (`data.py`) are stale.** Static vs actual roster on 12 Dec 2026: EPP 188 vs 185, S&D 136 vs 135, PfE 84 vs 86,
  ECR 78 vs 84, Renew 77 vs 78, Left 46 vs 45, ESN 25 vs 27, NI 33 vs 27. Greens 53 matches.
- **Group cohesion priors (`data.py`) cite no table.** The comment refers to "Hix/Noury/Roland and successor
  work". Measured loyalty in this term is EPP 0.93 (prior 0.91), S&D 0.95 (0.93), PfE 0.85 (0.78),
  ECR 0.87 (0.85), Renew 0.94 (0.88), Greens 0.96 (0.95), Left 0.92 (0.88), ESN 0.90 (0.72).
  The NI value of 0.30 has no source at all.
- **Member-state populations (`data.py`)** have no source or reference date. QMV must use the Council's
  official population table for the year.
- **Government coalitions (`ches.GOVERNMENT_PARTIES`)** are labelled "early 2026" with no source. The weights
  (1.5 / 1.0 / 0.7 / 0.5) are hand-chosen. At least two entries look stale and need checking against an
  official source: NL (labelled "Schoof", a cabinet that fell in 2025) and RO (lists PSD as the leading
  party).
- **Luxembourg's position (`ches.FALLBACK_MS_POSITION`)** is hand-coded, because CHES has no LU data. It is an invented value.
- **Synthetic MEPs (`model.py`)** are group CHES centre plus Gaussian noise (`group_dispersion`). They are not
  real MEPs. The new engine does not use them. They survive only inside `flip` scenarios.
- **`flip.py` thresholds** (0.10 / 0.25 / 0.40 resistance, 5 movable seats) and `policy.py` temperature 4.0
  are heuristics, not estimates.
- **Sep/Oct prediction repos**: "Avg. Confidence" is the LLM's self-reported number, not a calibrated
  probability. The per-MEP "explanation" text is LLM-generated description of real people and has not been
  checked. The READMEs still say no results are available.

## Reproduce

```sh
python -m praevisa.beta.cli fetch
python -m praevisa.beta.cli validate                       # swing + outcome backtests
python -c "from praevisa.beta import evaluate as E; print(E.run())"   # contested evaluation (~3 min)
python -m praevisa.beta.cli grade-llm --repo ../Octobre2026-Predictions
python -c "from praevisa.beta import exante as X; X.fetch_authors(); print(X.run_with_authors())"
python -m praevisa.beta.cli predict --votes voting_list.csv
python -m praevisa.beta.cli swing --committees ITRE IMCO INTA --out swing.csv
python -m pytest tests/test_beta.py
```
