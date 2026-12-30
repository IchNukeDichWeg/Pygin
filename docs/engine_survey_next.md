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
  CONT_HIST, LMR_CHIST and IMPROVING in v68). Ten more read NULL or
  REJECTED. Sixteen arms are built; CONT_HIST_46 screened NULL on the Mac and
  the other fifteen are queued for box run 4.

## 1. Built, screen pending (box time only)

Sixteen arms are built, each with a shim in `NNUE/shims/` and a line in
`NNUE/campaigns/box_queue_run4.txt` (box A) or `box_queue_run4_b.txt` (box B).
The survey's section 1 lists them in its "Built 18.12.2026" table:
QS_LAZY_NNUE, NNUE_FINNY, TT_WAYS, CONT_HIST_46, THREAT_HIST, singular
bundle 2, TT_CUT_BONUS, KILLER_CLEAR, MALUS_SHRINK, and (added later on
18.12) TT_EVAL_EARLY, FUT_BEST and CHECK_EXT_BUDGET 0, and (20.12)
RESEARCH_ADJ, MULTICUT_SCORE, PROBCUT_STORE and EVAL_SWING_HIST. Run 4 is
the next box
job; nothing in this file needs to be added to it. THREAT_HIST
screened on the Mac (ACCEPT, +24.57 ±7.5, stopped early) and was CONFIRMED on
box A at 50+0.5 (+22.48 ±3.9); it ships after run 4. CONT_HIST_46 ran its full screen on the Mac
(NULL, +2.75 ±4.0 over 9,999 games) and went to the null bundle, so run 4
has no line for it.

## 2. Not built yet, ranked

Each is one toggle and one screen, per the house rule. Rank 5 touches
the history tables: the PRIOR_CM comment in `cengine.py` says the history
vein stays closed apart from the CONT_HIST + LMR_CHIST pair, so it
needs a go-ahead first. The spec for rank 2 is in
[engine_survey_ports.md](engine_survey_ports.md); rank 1 is in
[engine_survey_corr.md](engine_survey_corr.md). Build times are estimates.
TT_EVAL_EARLY, check extension off and FUT_BEST were ranks 1, 3 and 5 on
this list; they are built now (section 1).

| Rank | Idea | Evidence | Instrument | Build |
|---|---|---|---|---|
| 1 | `CORR_FULL = 3`: correction history, minimal consensus port | Pygin's two losses trace to three code differences from all nine engines read (see the corr file). Run the counting build first. | `--nodes 1.75M` | SHIPPED in v72; screen 30.12.2026: +41.46 ±6.8 over 3,014 games, stopped early |
| 2 | `LMP_CHECK`: exempt direct checks from LMP | JustBot +2.18, early engine. Pygin's futility and LMR already spare checks. | `--nodes 1.75M` | built and REJECTED 23.12.2026 (−5.69 ±4.6 over 7,997 games) |
| 3 | Pawn-pair net inputs (N8) | pawnocchio +30.32 at 40+0.4 on a 768-wide net; Hobbes +21.06; Alexandria, Integral, Coda and Cinder all positive | timed | 2 to 4 days + 1 training run |
| 4 | 16 king buckets (N5) | Alexandria 16 -> 32 +10.58 LTC; JustBot to 16 +8.01 LTC; Cinder 32 +6.04 | timed | 1 day + 1 training run |
| 5 | History pruning of quiets (4.8) | sign open: Coda lost 7 to 9 three times, JustBot and Hobbes gained | `--nodes 1.75M` | 4 h |
| 6 | Extra time when the opponent does not play the expected reply (4.17) | Triumviratus +6.23 ±6.75 at 40+0.4, neutral at 16+0.16 | timed, long TC | 2 h |

N5 and N8 each need their own training run; one net change at a time. More
measured candidates are in the 4.17 table.

Also built on 23.12.2026, from survey item 4.10: `FUT_LMR` (futility on the
reduced depth; screen ACCEPT, but the 50+0.5
confirm read −0.63 ±3.8, closed) and `LMP_DEEP` (late move pruning at
depth 4 to 8; screen ACCEPT 24.12.2026; CONFIRMED at 50+0.5,
+5.49 ±3.8 over 10,000 games, on in v71). The screen of
`RFP_DEPTH` 8 (reverse futility pruning to depth 8, now 6) is in box run 5.

Built on 30.12.2026, PENDING at 10+0.1 on top of the v72 package unless noted:

- `LMR_TTCAP`: one ply more reduction for late quiets when the table move is a
  capture. NULL 30.12.2026, +1.60 ±3.8 over 10,000 games.
- `LMR_FAILHIGH`: one ply more when the child ply already had three cutoffs.
  NULL 30.12.2026, −1.91 ±3.8 over 10,000 games.
- `LMR_CHECK`: late quiet checks are reduced too, by one ply less. NULL
  30.12.2026, -1.77 ±3.9 over 10,000 games.
- `CONT_LMR`: a reduced move that is searched again at full depth updates the
  continuation history. NULL 30.12.2026, +1.02 ±2.7 over 20,000 games.
- `QUIET_HIST_PRUNE` (rank 5 above): skip quiets with a very bad history at
  depth 1 to 4. NULL 30.12.2026 with K 3000, -2.47 ±3.8 over 10,000 games.
- `CUTNODE_LMR = 2`: the cut-node reduction with correct cut and all labels.
  The first test ran with labels that marked 96% of the zero-window nodes as cut
  nodes. NULL 30.12.2026, +0.24 ±3.9 over 10,000 games.

Built on 25.12.2026 from the v70 audit:

- `LMP_FORMULA` (I-04): one late move pruning limit of 3 + depth^2 quiets for
  depth 1 to 10, halved when the node is not improving. It replaces the depth
  1 to 3 table and the limits of `LMP_DEEP`. CONFIRMED 27.12.2026: +10.57 ±3.7
  over 10,000 games at 50+0.5. Shipped in v71.
- `HIST_BONUS` (I-08): the bonus of a quiet cutoff is min(170 * depth, 1500)
  instead of depth^2, for main, continuation and pawn history. The `LMR_CHIST`
  divisor is `HIST_BONUS_CHIST_DIV` (4096) instead of 256, and `TT_CUT_BONUS`
  credits the new bonus. Arm: `NNUE/shims/engine_histbonus.py`. The
  screen against v71 passed on 30.12.2026: +23.35 ±6.6 over 3,010 games at 1.75M
  nodes, stopped early. Shipped in v72, measured there together with the other
  changes.

## 3. Positive NULLs: candidates for `docs/null_bundle.md`

These read positive but inside the error bar on the v67 core. By the
one-screen-per-idea rule they are not rescreened alone; they belong in the
next null bundle if they are not there already.

| Toggle | Read |
|---|---|
| FH_BLEND | confirm +1.53 ±4.1 at 50+0.5 (screen +9.26, bound-stopped) |
| HINDSIGHT | +1.29 ±4.3; its eval sum ignores the net's side-to-move offset, so this may not be a fair test. `HINDSIGHT = 2` removes the offset: screen ACCEPT 23.12.2026, but the 50+0.5 confirm read −1.60 ±3.8. Closed |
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
