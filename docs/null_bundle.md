# The NULL bundle

Settings that screened POSITIVE but did not cross a bound at the 10,000-game
cap. House rule (owner call 2026-09-12): **one screen per idea, plus at most
one extension when the bound is close.** At the cap, read match.py's own
"approx. N more games to accept/reject" line: if N <= 4,000 (about 14,000 games
total), run ONE extension tranche and let it decide. If N is larger, match.py's
`CAP RULE` line decides (added 21.12.2026): LLR +1.30 or more at 5,000 pairs
goes to the timed 50+0.5 run, anything lower is a NULL. A NULL is not swept
across more points and never gets a second extension -- it lands here instead.
When the list is long enough, every independent entry is armed together as ONE
arm and measured in a single run that goes all the way.

Why +1.30: with a true gain of +3.6 Elo, a screen crosses the +2.944 bound inside
the cap only 11.5% of the time. With the cap rule it moves on 50.5% of the time,
and a change worth nothing moves on 4.4% of the time. Both numbers are
simulated from the pentanomial shape of recent screens and count an extension as
moving on. The `CAP RULE` line also says when an extension is due (EXTEND). A
promoted change gets a confirm run. It is not accepted yet, and its screen Elo
stays out of the ledger. The rule is not applied to lists 1 and 2, which are
older.

Why a bundle at all: each of these is inside its own error bar, so no single
one can be resolved without spending a full campaign on a sub-1-Elo effect.
Several independent ones together are a larger target that one run can resolve.

## The list

**EMPTY -- all four entries below were spent in v64.** Armed together as
`bundle1`, the bundle accepted at both clocks: +6.03 +/- 4.1 at 10+0.1 (13,370
games, LLR +2.949) and +6.19 +/- 4.1 at 50+0.5 (11,896 games, LLR +2.969). The
first 50+0.5 tranche ran its full budget at +5.94 +/- 4.4, and that unbiased
figure is what the ledger banked. They are now the shipped defaults; the table
is kept as the record of what the bundle contained. New positive NULLs start a
fresh list.

### List 2 (from 15.12.2026)

Measured at 1.75M nodes on the AWS box (2x c5a.24xlarge, run 2), full
10,000-game budget, no bound crossed, against the tree named in Base.

| Setting | HEAD | Candidate | Base | Elo | LLR | State file |
|---|---|---|---|---|---|---|
| ~~`SINGEXT_MARGIN`~~ | 2 | 1 | SINGULAR_EXT | +3.65 +/- 4.0 | +1.382 | `NNUE/campaigns/box_2026-12-14/sprt_engine_semargin1_vs_engine_singext_n1750000.json` |
| ~~`SINGEXT_MIN_DEPTH`~~ | 7 | 6 | SINGULAR_EXT | +3.61 +/- 4.1 | +1.310 | `NNUE/campaigns/box_2026-12-14/sprt_engine_semind6_vs_engine_singext_n1750000.json` |
| `CONT_HIST_46` | False | True | v69 | +2.75 +/- 4.0 | +0.872 | `NNUE/campaigns/mac_2026-12-18/sprt_engine_cont46_vs_cengine_n1750000.json` |
| `NNUE_FINNY` | False | True | v69, 10+0.1 | +1.11 +/- 4.3 | -0.084 | `NNUE/campaigns/box_2026-12-20/sprt_engine_finny_vs_cengine_tc10+0.1.json` |
| `RESEARCH_ADJ` | False | True | v69 | +3.09 +/- 4.1 | +1.058 | `NNUE/campaigns/box_2026-12-20/sprt_engine_researchadj_vs_cengine_n1750000.json` |
| `FUT_IMPROVING` | 0 | 1 | v70 | +0.49 +/- 4.0 | -0.424 | `NNUE/campaigns/box_2026-12-22/sprt_fut_improving_v70.json` |
| `ALPHA_RAISE` | False | True | v70 | +0.90 +/- 4.0 | -0.155 | `NNUE/campaigns/box_2026-12-22/sprt_engine_alpharaise_vs_cengine_n1750000.json` |
| `QS_LAZY_BOUND` | False | True | v70 | +1.32 +/- 3.9 | +0.100 | `NNUE/campaigns/box_2026-12-22/sprt_engine_qslazybound_vs_cengine_n1750000.json` |
| `THREAT_HIST_QS` | False | True | v70 | +1.60 +/- 4.1 | +0.221 | `NNUE/campaigns/box_2026-12-22/sprt_engine_threathistqs_vs_cengine_n1750000.json` |
| `PROBCUT_STORE` | False | True | v70 | +3.40 +/- 4.0 | +1.238 | `NNUE/campaigns/box_2026-12-22/sprt_engine_probcutstore_vs_cengine_n1750000.json` |

SINGEXT_MARGIN 1 estimated about 11,300 more games to accept at the cap and
SINGEXT_MIN_DEPTH 6 about 9,600, so neither got an extension.

CONT_HIST_46 ran on the development Mac instead (same 1.75M-node instrument,
17 workers) in two tranches, 8,923 and 1,076 games, 9,999 in all. Its
estimate at the cap was over 13,000 more games, so it got no extension.
NNUE_FINNY ran timed at 10+0.1 instead of 1.75M nodes, because it changes
speed only (the trees are identical). A timed bundle is the only one it can
join. The estimate at the cap was far past the extension limit.
The two SINGEXT entries were measured together as `bundle2` in box run 4
(21.12.2026): +1.04 +/- 4.1 over 10,000 games at 1.75M nodes vs v69, LLR
-0.08. That NULL closes both (struck through above); they leave the list.
RESEARCH_ADJ (box run 4) estimated about 17,800 more games at the cap, so it
got no extension.
FUT_IMPROVING (box runs 4 and 5) played 9,958 games in two tranches. Its LLR is
below the +1.30 of the cap rule, so it is a NULL. The same holds for
ALPHA_RAISE, QS_LAZY_BOUND and THREAT_HIST_QS (box run 5, 10,000 games each).
The seven search entries that are left run together as `bundle3` in box run 5
(23.12.2026): +4.90 +/- 4.0 over 10,000 games at 1.75M nodes vs v70, LLR
+2.126. Its one extension added 4,000 games at +3.56 +/- 6.3. Pooled that is
+4.52 +/- 3.4 over 14,000 games, LLR +2.666, short of the +2.944 accept bound:
NULL. The seven entries stay on the list, because a pooled gain of this size is
worth an owner call on a 50+0.5 run. NNUE_FINNY stays on the list, since a node screen cannot see speed.
PROBCUT_STORE (same run) missed the rule by 0.06 and estimated about 13,800 more
games to accept, so it got neither the confirm nor an extension.

Every entry measured at 10+0.1, 48 workers, 2x EPYC 7443, against the v63 tree,
full 10,000-game budget, no bound crossed.

| Setting | HEAD | Candidate | Elo | LLR | State file |
|---|---|---|---|---|---|
| `SEE_SCALED_K` | 50 | 75 | +2.74 +/- 4.7 | +0.656 | `NNUE/campaigns/sprt_see75_tc10+0.1.json` |
| `SOFT_STOP_STABLE_FRAC` | 0.40 | 0.45 | +2.54 +/- 4.7 | +0.547 | `NNUE/campaigns/sprt_ss045_tc10+0.1.json` |
| `SOFT_STOP_STABLE_ITERS` | 2 | 3 | +1.01 +/- 4.7 | -0.180 | `NNUE/campaigns/sprt_ssi3_tc10+0.1.json` |
| `LMR_DIV` | 200 | 170 | +4.66 +/- 4.7 | +1.573 | `NNUE/campaigns/sprt_lmr170_tc10+0.1.json` |

None qualified for the extension: LMR 170 was the closest and still estimated
8,721 more games to accept at the cap, and the other three were estimating tens
of thousands. LMR 170 is the strongest entry here and the only one with a
mechanism behind it -- its opposite direction (230, less reduction) was REJECTED
at -7.94 +/- 5.8, so the sign is corroborated rather than a lone positive draw.

## Excluded, and why

- `SEE_SCALED_K` 100 (+0.63 +/- 4.8): contradicts the K=75 entry. One K per
  bundle, and 75 is the stronger reading.
- `SOFT_STOP_UNSTABLE_FRAC` 0.70 (+1.22 +/- 4.6): the same knob screened
  positive at 0.90 in the other direction, so 0.70 is settled as the wrong side.
- `SOFT_STOP_UNSTABLE_FRAC` 0.90: NOT a bundle candidate. It screened +6.95 +/-
  4.7 at 10+0.1 (near-bound accept) and then read +2.15 +/- 4.3 over a full
  10,000 games at the SHIPPING instrument, LLR +0.47. It already had its run at
  50+0.5 and the shipping instrument decided; a screen gain that does not
  survive the longer clock is not evidence to re-bundle, it is the answer.

## The other bundle: several screens accept at once

Owner call 2026-09-12. A 50+0.5 confirm costs 6-10 box-hours, so confirming
four winners one at a time is a day and a half of billing. When more than one
screen accepts in the same batch:

1. **Cut anything mutually exclusive.** Two points of the SAME knob (LMR 230 vs
   LMR 170) cannot both ride; only the stronger one continues, and two opposite
   directions both "accepting" is evidence the screen is noisy, not that both
   help.
2. **Arm every survivor in ONE shim and run a single 50+0.5 confirm.** The
   shipping instrument decides, once.
3. **Bundle confirms -> it ships as one version, one ledger line**, and the
   notes say the bundle was measured rather than implying each member was.
4. **Bundle fails -> spend ONE confirm on the strongest single member**, and the
   rest join the NULL list above. A gain at 10+0.1 that dies at 50+0.5 usually
   means the change buys shallow-search speed that a deeper search does not
   need, which is worth writing down when it happens.

Members that are not independent (ProbCut margin and the lazy-NNUE margin both
change how far the static eval is trusted) are reported as ONE policy change,
not as several.

## The bundled run, when it happens

The three entries above are independent knobs -- one prunes captures, two shape
the clock -- so they can be armed in a single shim without confounding each
other. Their point estimates sum to about +6.3, which a 10,000-game screen can
resolve if the effect is additive.

A bundle verdict does NOT price its members. FI-24 set the precedent: a batch
that measures positive says the batch pays, not which rider paid. If a bundle
accepts, the members are only separable by spending a screen each, which is
exactly what this list exists to avoid -- so an accepted bundle ships as a
bundle and stays one line in the ledger.
