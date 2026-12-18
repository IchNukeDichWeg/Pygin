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
- Main has shipped five survey items (QS_NNUE in v69; SINGULAR_EXT,
  CONT_HIST, LMR_CHIST and IMPROVING in v68). Nine more read NULL or
  REJECTED. Five are built and waiting for a screen.

## 1. Built, screen pending (box time only)

Shims exist in `NNUE/shims/`. Check `NNUE/campaigns/box_queue*.txt` first:
another session may have queued them already. The instrument for each is in
its toggle comment in `cengine.py`.

| Toggle | Survey item | Shim |
|---|---|---|
| TT_WAYS | 4.9 bucketed TT | `engine_ttways.py` vs `engine_ttways_base.py` |
| NNUE_FINNY | N4 refresh cache | `engine_finny.py` |
| CONT_HIST_46 | 4.2, plies 4 and 6 | `engine_cont46.py` |
| QS_LAZY_NNUE | lazy bound at the qsearch stand-pat | `engine_qslazy.py` |
| THREAT_HIST | 4.13 threat-indexed main history | `engine_threathist.py` |

## 2. Not built yet, ranked by the second-pass evidence

Each is one toggle and one screen, per the house rule. Ranks 2 and 7 touch
the history tables: the PRIOR_CM comment in `cengine.py` says the history
vein stays closed apart from the CONT_HIST + LMR_CHIST pair, so those two
need a go-ahead first.

| Rank | Idea | Evidence | Instrument | Build |
|---|---|---|---|---|
| 1 | Write the static eval to the TT as soon as it is computed (4.17) | Hobbes +12.17 and +4.67, JustBot +4.66. Pays more now that QS_NNUE is on, because every qsearch node runs the net. | timed (saves net calls) | 1 to 2 h |
| 2 | Update the previous move's quiet history from the eval swing (4.17) | JustBot +8.44 at 40+0.4, Hobbes +1.63; also in Gaia and pawnocchio | `--nodes 1.75M` | 2 h |
| 3 | Exempt direct checks from LMP; LMR term for them (4.17) | JustBot: LMP guard +2.18, LMR term +7.33 / +5.51. Pygin's futility already exempts possible checks; LMP does not. | `--nodes 1.75M` | 2 h |
| 4 | Raise the best score to the futility value when futility prunes (4.17) | JustBot +7.85 / +2.18 | `--nodes 1.75M` | 1 h |
| 5 | Pawn-pair net inputs (N8) | pawnocchio +30.32 at 40+0.4 on a 768-wide net; Hobbes +21.06; Alexandria, Integral, Coda and Cinder all positive | timed | 2 to 4 days + 1 training run |
| 6 | 16 king buckets (N5) | Alexandria 16 -> 32 +10.58 LTC; JustBot to 16 +8.01 LTC; Cinder 32 +6.04 | timed | 1 day + 1 training run |
| 7 | History pruning of quiets (4.8) | sign open: Coda lost 7 to 9 three times, JustBot and Hobbes gained | `--nodes 1.75M` | 4 h |
| 8 | Extra time when the opponent does not play the expected reply (4.17) | Triumviratus +6.23 ±6.75 at 40+0.4, neutral at 16+0.16 | timed, long TC | 2 h |

N5 and N8 each need their own training run; one net change at a time.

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

- Correction history (CORR_FULL): −99.90 and −66.63. All seven added
  engines have it, which suggests the loss comes from something specific to
  Pygin's net or pruning.
  A retry needs a hypothesis for that first, for example applying the
  correction only to move ordering or only to LMR, never to the pruning eval.
- NMP at cut nodes only (NMP_CUT): −4.99, and the added engines are split on it.
- Prior-countermove bonus (PRIOR_CM): −5.42, although three added engines gain from it.
- A single-layer net (old N6): two engines measured the opposite move as a gain.

## 5. Loose ends in the survey itself

- The appendix check found public source for 23 of the 90 unclassified
  engines; 58 stay unknown. The appendix table itself still lists only the
  first 240; the 23 are named in a paragraph above it.
- The CPU count of the CCRL entries for the seven added engines was not
  checked.
- The survey's per-idea sections (4.x) describe the ideas as of the first
  pass. The status table in section 1 is current; the section texts are not
  rewritten with the main results.
