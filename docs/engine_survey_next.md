# Engine survey: where to pick up (written 18.12.2026)

A start file for the next session. The full survey is
[engine_survey.md](engine_survey.md); its section 1 has a status table of
every survey item that was measured on main.

## Where things stand

- First pass (12.2026): 22 engines read, backlog ranked.
- Second pass (18.12.2026): seven more engines read (Triumviratus, Gaia,
  Coda, Cinder, pawnocchio, Hobbes, JustBot). The Elo numbers in sections 4
  and 5 were checked against their sources, and 15 wrong or misattributed
  ones were fixed. Matrix rows 2, 8-13, 16, 19, 20, 33, 35 and 39 were rechecked
  in the source for all 22 engines.
- Third pass (18.12.2026): why correction history lost
  ([engine_survey_corr.md](engine_survey_corr.md)), port specs for four small
  items ([engine_survey_ports.md](engine_survey_ports.md)), the remaining Elo
  numbers checked (all matched), CCRL CPU counts, net sizes, and 11 more
  appendix engines with source.
- Main has shipped five survey items (QS_NNUE in v69; SINGULAR_EXT,
  CONT_HIST, LMR_CHIST and IMPROVING in v68). Nine more read NULL or
  REJECTED. Nine arms are built and queued for box run 4.

## 1. Built, screen pending (box time only)

Nine arms are built, each with a shim in `NNUE/shims/` and a line in
`NNUE/campaigns/box_queue_run4.txt`, which holds the instrument for each.
The survey's section 1 lists them in its "Built 18.12.2026" table:
QS_LAZY_NNUE, NNUE_FINNY, TT_WAYS, CONT_HIST_46, THREAT_HIST, singular
bundle 2, TT_CUT_BONUS, KILLER_CLEAR and MALUS_SHRINK. Run 4 is the next box
job; nothing in this file needs to be added to it. THREAT_HIST already
screened on the Mac (ACCEPT, +24.57 ±7.5, stopped early), so its run-4 line
is the timed 50+0.5 confirm.

## 2. Not built yet, ranked

Each is one toggle and one screen, per the house rule. Ranks 4 and 9 touch
the history tables: the PRIOR_CM comment in `cengine.py` says the history
vein stays closed apart from the CONT_HIST + LMR_CHIST pair, so those two
need a go-ahead first. Specs for ranks 1, 4, 5 and 6 are in
[engine_survey_ports.md](engine_survey_ports.md); rank 2 is in
[engine_survey_corr.md](engine_survey_corr.md). Build times are estimates.

| Rank | Idea | Evidence | Instrument | Build |
|---|---|---|---|---|
| 1 | `TT_EVAL_EARLY`: write the static eval to the TT as soon as it is computed | Hobbes +12.17 ±5.46; JustBot +4.66 STC, +5.30 LTC. Today the eval is lost at RFP, ProbCut and multicut exits. Qsearch already caches it. | timed (saves net calls) | 3 to 4 h |
| 2 | `CORR_FULL = 3`: correction history, minimal consensus port | Pygin's two losses trace to three code differences from all nine engines read (see the corr file). Run the counting build first. | `--nodes 1.75M` | about a day with the counting build |
| 3 | Check extension off (`CHECK_EXT_BUDGET = 0` in a shim) | JustBot +9.96 and Cinder +5.60 for removing it; P-01 was +6.81 in the hand-crafted era | `--nodes 1.75M` | none |
| 4 | `EVAL_SWING_HIST`: previous move's quiet history from the eval swing | JustBot +8.44 at 40+0.4, Hobbes +1.63. PRIOR_CM on the same entry was −5.42; the scale is the main risk. | `--nodes 1.75M` | 2 h |
| 5 | `FUT_BEST`: raise the best score to the futility value when futility prunes | JustBot +7.85 / +2.18. Pygin's futility is depth 1 only, so pair it with deeper futility (4.10). | `--nodes 1.75M` | 2 to 3 h |
| 6 | `LMP_CHECK`: exempt direct checks from LMP | JustBot +2.18, early engine. Pygin's futility and LMR already spare checks. | `--nodes 1.75M` | 4 to 5 h |
| 7 | Pawn-pair net inputs (N8) | pawnocchio +30.32 at 40+0.4 on a 768-wide net; Hobbes +21.06; Alexandria, Integral, Coda and Cinder all positive | timed | 2 to 4 days + 1 training run |
| 8 | 16 king buckets (N5) | Alexandria 16 -> 32 +10.58 LTC; JustBot to 16 +8.01 LTC; Cinder 32 +6.04 | timed | 1 day + 1 training run |
| 9 | History pruning of quiets (4.8) | sign open: Coda lost 7 to 9 three times, JustBot and Hobbes gained | `--nodes 1.75M` | 4 h |
| 10 | Extra time when the opponent does not play the expected reply (4.17) | Triumviratus +6.23 ±6.75 at 40+0.4, neutral at 16+0.16 | timed, long TC | 2 h |

N5 and N8 each need their own training run; one net change at a time. More
measured candidates (re-search depth after a reduced fail-high, singular
score in multicut, a TT store on a ProbCut cut) are in the 4.17 table.

## 3. Positive NULLs: candidates for `docs/null_bundle.md`

These read positive but inside the error bar on the v67 core. By the
one-screen-per-idea rule they are not rescreened alone; they belong in the
next null bundle if they are not there already.

| Toggle | Read |
|---|---|
| FH_BLEND | confirm +1.53 ±4.1 at 50+0.5 (screen +9.26, bound-stopped) |
| HINDSIGHT | +1.29 ±4.3 |
| NODE_TM at scale 1.35 | +3.58 ±4.6 at 10+0.1 |
| SE_DOUBLE | +1.63 ±3.9 |

## 4. Do not retry without a new idea

- Correction history in its old forms (CORR_FULL modes 1 and 2, CORR_HIST):
  −99.90 and −66.63. The third pass found the new idea this note asked for
  (rank 2 above); do not re-screen the old modes.
- NMP at cut nodes only (NMP_CUT): −4.99, and the added engines are split on it.
- Prior-countermove bonus (PRIOR_CM): −5.42, although three added engines gain from it.
- A single-layer net (old N6): two engines measured the opposite move as a gain.

## 5. Loose ends in the survey itself

- 42 of the 90 unclassified appendix engines stay unknown; about 30 names
  were never searched. The appendix table still lists only the first 240.
- The survey's per-idea sections (4.x) describe the ideas as of the first
  pass. The status table in section 1 is current; most section texts are not
  rewritten with the main results.
- Line links in the survey point at `89e4fa6`; the companion files use
  `c2636ef`. Line numbers moved by 60 to 700 between the two.
