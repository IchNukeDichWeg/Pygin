# What strong open-source engines do that Pygin does not

Survey date 10.12.2026. Pygin is read at commit
[`89e4fa6`](https://github.com/IchNukeDichWeg/Pygin/tree/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0)
(v67 plus the dormant QS_NNUE toggle). Every other engine is read at the commit
listed in the engine table, and every source link points at that exact commit,
so line numbers stay valid.

This is a backlog for screening. Each idea says what
the other engines measured, what Pygin has today, what Pygin already tried, and
which instrument should judge it. The engines' Elo numbers come from their own
commit messages and pull requests, and they are self-play numbers on their own
codebases. They show that an idea worked somewhere, but not how much it is
worth in Pygin. Where a number below is my own guess, it says so.

## Contents

1. [The short version](#1-the-short-version)
2. [The engines](#2-the-engines)
3. [Feature matrix](#3-feature-matrix)
   - [3b. Matrix for the seven added engines](#3b-matrix-for-the-seven-added-engines)
4. [Ranked search backlog](#4-ranked-search-backlog)
5. [Net ideas](#5-net-ideas)
6. [Things not worth a slot](#6-things-not-worth-a-slot)
7. [Method and limits](#7-method-and-limits)
8. [Appendix: open-source engines rated 3000+ on CCRL](#8-appendix-open-source-engines-rated-3000-on-ccrl)

Companion files: [engine_survey_corr.md](engine_survey_corr.md) (why
correction history lost) and [engine_survey_ports.md](engine_survey_ports.md)
(port specs for four small items). The start file for the next session is
[engine_survey_next.md](engine_survey_next.md).

## 1. The short version

Pygin's own placement is about 3580 ±25 on the CCRL Blitz scale, measured for
v72 on 30.12.2026 and 31.12.2026 in 1,920 games against four anchors at 2'+1"
(see the README). This is a self-measured, single-thread placement, not a CCRL
listing. v71 had placed at about 3500 ±9 on 28.12.2026, v70 at about 3352 ±11 on 23.12.2026. v68 at about 3258 ±11
on 17.12.2026 and v64 at about 3164 ±15 in September were both on other
machines.

The search is where most of the gap is. Two of these four engines with **no
net at all** were rated above v70, and one was above v71. None is above v72. The ratings below are the single-CPU
entries on the lists of 12.12.2026, the same conditions as our placement.
An earlier version of this table mixed in multi-CPU entries (Weiss 2.0 at
3425 on 8 CPUs, and the 4-CPU 40/15 rows for Sirius, Weiss and Stash):

| Engine | Eval | CCRL Blitz | CCRL 40/15 |
|---|---|---|---|
| Sirius 9.0 | hand-crafted | 3530 | 3442 |
| Stash 37.0 | hand-crafted | 3419 | 3372 |
| Weiss 2.0 | hand-crafted | 3319 | 3263 |
| Simbelmyne 1.10.0 | hand-crafted | 3237 | 3192 |
| Pygin v72 (self-measured placement) | NNUE, 4.7 MB | ~3580 ±25 | n/a |

And at the other end, two engines with nets far smaller than the current
state of the art:

| Engine | Net | CCRL Blitz |
|---|---|---|
| Frozenight 6.0 | 768 -> 384x2 -> 1, SCReLU, 16 material output buckets, ~0.6 MB | 3361 |
| Svart 6.0 | 768 -> 512x2 -> 1, CReLU, no buckets, 0.8 MB | 3255 |

Svart 6 has no singular extensions, no correction history and no capture
history, and still sits at 3255 with a net a quarter the size of Pygin's. The
hand-crafted engines show what a full modern search adds. Sirius's maintainer
ablated the search feature by feature at 8+0.08
([elo_estimates.md](https://github.com/mcthouacbb/Sirius/blob/c2abbc5772ce341a7284d1bf9f72ae8ad9a713fb/elo_estimates.md)),
and the parts Pygin lacks or has switched off are large on that list:
correction history ~104, singular extensions ~81 STC and ~91 LTC, continuation
history ~40, capture history ~19, improving ~31.

So the order of the backlog is mostly search first, net second. Two items are
already built and only need box time (QS_NNUE, the CONT_HIST confirm), so they
come first.

### Top of the backlog

Ranked by expected Elo per hour of build plus box time. Elo ranges are my
guesses for Pygin, informed by the other engines' numbers in each section.

| Rank | Idea | Engines that do it | Added 7 | Expected Elo (guess) | Build | Box | Screen instrument |
|---|---|---|---|---|---|---|---|
| 1 | [Screen QS_NNUE](#41-screen-qs_nnue-the-net-at-qsearch-leaves) | 18 of 18 NNUE engines | 7 of 7 | +5 to +30, could be negative (measured +78.05 ±7.7, shipped in v69) | done | 1 screen | timed 10+0.1 |
| 2 | [Confirm CONT_HIST](#42-confirm-cont_hist) | 20 of 22 | 7 of 7 | +3 to +10 (screen passed) | done | 1 confirm | timed 50+0.5 |
| 3 | [Node-fraction time management](#43-node-fraction-time-management) | 20 of 22 | 7 of 7 | +5 to +12 | 2 to 4 h | 1 screen | timed |
| 4 | [Capture history](#44-capture-history) | 20 of 22 | 6 of 7 | +5 to +15 | 4 to 8 h | 1 screen | `--nodes 1.75M` |
| 5 | [Correction history, full version](#45-correction-history-rebuilt-for-the-net) | 18 of 22 | 7 of 7 | +3 to +15 | 1 to 2 days | 1 screen | `--nodes 1.75M` |
| 6 | [Singular extensions, full package](#46-singular-extensions-rebuilt-as-a-full-package) | 19 of 22 | 7 of 7 | +10 to +30 | 1 to 2 days | 1 to 2 screens | `--nodes 1.75M` |
| 7 | [Keep histories across moves](#47-keep-histories-across-moves) | 22 of 22 | 7 of 7 | +2 to +7 | 1 h | 1 screen | `--nodes 1.75M` |
| 8 | [History in LMR and in pruning](#48-history-in-lmr-and-in-pruning-margins) | 20 of 22 | 7 of 7 | +3 to +10 | 4 to 8 h | 1 to 2 screens | `--nodes 1.75M` |
| 9 | [Bucketed TT with small entries](#49-bucketed-tt-with-small-entries) | 17 of 22 | 7 of 7 | +3 to +10 | 1 day | 1 screen | timed |
| 10 | [Modern pruning margins](#410-modern-pruning-margins-and-the-improving-flag) | 21 of 22 | 7 of 7 | +5 to +15 over several screens | 2 to 4 h each | 3 to 4 screens | `--nodes 1.75M` |

"Added 7" counts the seven engines read in the second pass (18.12.2026); the
other column counts the first 22. The second pass changed three things below
the top 10: fail-high blending (4.15) has more support than first thought,
more correction tables (4.14) have less, and pruning by history (part of 4.8)
has engines on both sides. The net ranking changed more, see section 5.

### Status on main (18.12.2026)

Most of the top of the backlog has been built and measured since the first
pass. The verdicts below come from the toggle comments in `cengine.py` on
main. The sections in 4 still describe the ideas as of the first pass.

| Item | Toggle | Verdict | Measurement |
|---|---|---|---|
| 4.1 Net at qsearch | QS_NNUE | SHIPPED v69 | +78.05 ±7.7, fixed 3,200 games at 50+0.5 vs v68 |
| 4.2 Continuation history | CONT_HIST + LMR_CHIST | SHIPPED v68 | alone +3.79 ±4.2 (NULL); the pair +6.95 ±4.1 |
| 4.6 Singular extensions | SINGULAR_EXT | SHIPPED v68 | alone +39.32 ±4.0 over 10,000 games at 50+0.5 vs v67; the v68 bundle +90.45 ±4.2 |
| 4.8 History in LMR | LMR_CHIST | SHIPPED v68 | see 4.2 |
| 4.10 Improving flag | IMPROVING | SHIPPED v68 | screen ACCEPT H1, confirm inside the v68 bundle |
| 4.10 Futility on the reduced depth | FUT_LMR | screen ACCEPT, not confirmed | +7.66 ±4.4, 8,034 games at 1.75M nodes, stopped early, LLR +2.953; confirm −0.63 ±3.8 over 10,000 games at 50+0.5 |
| 4.3 Node-fraction time | NODE_TM | NULL | −0.17 ±4.6 (scale 1.0), +3.58 ±4.6 (1.35), 10+0.1 |
| 4.4 Capture history | CAPT_HIST | NULL | −1.53 ±4.3, 10,000 games at 1.75M nodes |
| 4.5 Correction history | CORR_FULL | REJECTED twice | −99.90 ±8.2 (undamped), −66.63 ±8.1 (damped); likely causes in [engine_survey_corr.md](engine_survey_corr.md) |
| 4.5 Correction history, the minimal port | CORR_FULL 3 | SHIPPED v72 | 30.12.2026: +41.46 ±6.8 over 3,014 games at 1.75M nodes, stopped early; corrected first, learned against the corrected eval |
| A fail-low store keeps the old TT move | TT_KEEP_MOVE | SHIPPED v72 | +12.10 ±5.8 at 10+0.1, stopped early 30.12.2026. Built 29.12.2026: a fail-low store keeps the entry's move, or stores none |
| Shallower root re-search after a fail-high | ASP_DEPTH_CUT | NULL | −0.87 ±4.0 over 10,000 games at 10+0.1, 30.12.2026 |
| 4.6 Double extension | SE_DOUBLE | NULL | +1.63 ±3.9 over 10,000 games |
| 4.11 NMP at cut nodes | NMP_CUT | REJECTED | −4.99 ±4.5, H0 at 8,912 games |
| 4.12 Hindsight | HINDSIGHT | mode 1 NULL; mode 2 (net offset removed) screen ACCEPT, not confirmed | mode 1 +1.29 ±4.3; mode 2 +8.24 ±4.7, 7,419 games at 1.75M nodes, stopped early, LLR +2.961; confirm −1.60 ±3.8 over 10,000 games at 50+0.5 |
| 4.15 Fail-high blending | FH_BLEND | NULL | screen +9.26 ±5.2 (bound-stopped), confirm +1.53 ±4.1 at 50+0.5 |
| Pawn history | PAWN_HIST | NULL | −1.81 ±4.3 |
| 4.17 Prior-countermove bonus | PRIOR_CM | REJECTED | −5.42 ±4.6, H0 at 8,785 games |
| 4.9 Bucketed TT | TT_WAYS | NULL | −0.87 ±4.3, 10,000 games at 10+0.1 with both arms at 24 MiB, LLR −1.12 |
| N4 Refresh cache | NNUE_FINNY | NULL (null bundle) | +1.11 ±4.3, 10,000 games at 10+0.1, LLR −0.08 |
| Continuation plies 4 and 6 | CONT_HIST_46 | NULL (null bundle) | +2.75 ±4.0, 9,999 games at 1.75M nodes on the Mac, LLR +0.872 |
| Lazy bound at the qsearch stand-pat | QS_LAZY_NNUE | SHIPPED v70 | screen +7.47 ±4.5 (stopped early); bundle confirm +24.60 ±4.0 at 50+0.5; v70 +43.38 ±4.0 |
| 4.13 Threat-indexed main history | THREAT_HIST | SHIPPED v70 | confirm +22.48 ±3.9, 10,000 games at 50+0.5 (screen +24.57 ±7.5 at 1.75M nodes, stopped early) |
| 4.17 TT-move history bonus on a TT cutoff | TT_CUT_BONUS | SHIPPED v71 | +5.56 ±3.7, 12,211 games at 1.75M nodes, LLR +2.947; bundle confirm +4.45 ±3.9 at 50+0.5 with KILLER_CLEAR and the pawn-pair net |
| 4.17 Clear killers on node entry | KILLER_CLEAR | SHIPPED v71 | +3.93 ±4.0, 10,000 games at 1.75M nodes, LLR +1.56; the same bundle confirm |
| 4.17 Quiet malus that shrinks with move index | MALUS_SHRINK | REJECTED | −13.10 ±6.6 (stopped early), H0 at 3,636 games at 1.75M nodes |
| 4.6 Singular margin and depth | bundle 2 (SINGEXT_MARGIN 1 + SINGEXT_MIN_DEPTH 6) | NULL, both closed | +1.04 ±4.1, 10,000 games at 1.75M nodes, LLR −0.08 |
| 4.17 Static eval into the TT on first compute | TT_EVAL_EARLY | SHIPPED v70 | screen +14.68 ±6.6 (stopped early); bundle confirm +24.60 ±4.0 at 50+0.5 with QS_LAZY_NNUE and CHECK_EXT_BUDGET 0 |
| 4.17 Futility raises the fail-soft best | FUT_BEST | NULL | −1.46 ±4.0, 10,000 games at 1.75M nodes, LLR −1.48 |
| Check extension off | CHECK_EXT_BUDGET 0 | SHIPPED v70 | screen +15.71 ±6.7 at 1.75M nodes (stopped early); bundle confirm +24.60 ±4.0 at 50+0.5 |
| 4.17 Re-search depth from the scout's score | RESEARCH_ADJ | NULL (null bundle) | +3.09 ±4.1, 10,000 games at 1.75M nodes, LLR +1.06 |
| 4.17 Singular search score in multicut | MULTICUT_SCORE | REJECTED | −8.22 ±5.3 (stopped early), H0 at 5,879 games at 1.75M nodes |
| 4.17 TT store on a ProbCut cut | PROBCUT_STORE | NULL (null bundle) | +3.40 ±4.0, 10,000 games at 1.75M nodes, LLR +1.24 |
| 4.17 Quiet history from the eval swing | EVAL_SWING_HIST | REJECTED, flawed port | −49.67 ±7.3 (stopped early), H0 at 3,021 games at 1.75M nodes; the side-to-move offset was not removed |

The items that other engines rate highest (singular extensions,
continuation history, improving, the net at qsearch) also paid in Pygin. Many
of the second-tier items read NULL against v67, the core before v68. Several
of those engines measured their gains on a search that already had the
first-tier items, so a retest on the v69 core is not the same experiment.
Correction history lost by large margins twice. The third pass traced that to
three places where Pygin's code differs from every engine read, not to the
idea itself (4.5 and [engine_survey_corr.md](engine_survey_corr.md)).

Ranks 11 to 17 are in [section 4](#4-ranked-search-backlog). The net ideas are
ranked on their own in [section 5](#5-net-ideas).

**Built 18. and 20.12.2026.** Sixteen more arms exist as default-off
toggles on v69, each with a shim in `NNUE/shims/` and a line in
`NNUE/campaigns/box_queue_run4.txt`:

| Toggle | Idea | Instrument |
|---|---|---|
| `QS_LAZY_NNUE` | the lazy bound at the qsearch stand-pat | timed 10+0.1 |
| `NNUE_FINNY` | accumulator refresh cache (N4), node-identical | timed 10+0.1 |
| `TT_WAYS` | 2-way buckets (4.9), 24 MiB on both arms | timed 10+0.1 |
| `CONT_HIST_46` | continuation rows for plies 4 and 6 | `--nodes 1.75M`: NULL +2.75 ±4.0 (9,999 games), in the null bundle |
| `THREAT_HIST` | threat-indexed main history (4.13) | `--nodes 1.75M`: screen ACCEPT +24.57 ±7.5 (3,003 games, stopped early), CONFIRMED +22.48 ±3.9 at 50+0.5 |
| bundle 2 | `SINGEXT_MARGIN` 1 + `SINGEXT_MIN_DEPTH` 6 | `--nodes 1.75M` |
| `TT_CUT_BONUS` | history bonus for a quiet TT move on a TT cutoff | `--nodes 1.75M` |
| `KILLER_CLEAR` | clear the grandchildren's killers on node entry | `--nodes 1.75M`: +3.93 ±4.0 (10,000 games), promoted to the confirm |
| `MALUS_SHRINK` | quiet malus that shrinks with move index | `--nodes 1.75M`: REJECTED −13.10 ±6.6 (3,636 games, stopped early) |
| `TT_EVAL_EARLY` | static eval into the TT as soon as it is computed (4.17) | timed 10+0.1 |
| `FUT_BEST` | futility pruning raises the fail-soft best (4.17) | `--nodes 1.75M` |
| `CHECK_EXT_BUDGET` 0 | no check extension | `--nodes 1.75M` |
| `RESEARCH_ADJ` | the scout's score sets the re-search depth (4.17) | `--nodes 1.75M` |
| `MULTICUT_SCORE` | multicut on the singular search's score (4.17) | `--nodes 1.75M`: REJECTED −8.22 ±5.3 (5,879 games, stopped early) |
| `PROBCUT_STORE` | TT store when ProbCut cuts (4.17) | `--nodes 1.75M`: NULL +3.40 ±4.0 (10,000 games), in the null bundle |
| `EVAL_SWING_HIST` | quiet history from the eval swing (4.17) | `--nodes 1.75M`: REJECTED −49.67 ±7.3 (3,021 games, stopped early), flawed port |

## 2. The engines

22 engines read in depth. Ratings are the CCRL Blitz list dated 05.12.2026 and
the 40/15 list dated 08.12.2026, best open-source version on each list. The
number in brackets is the CPU count of that list entry: many top engines are
rated as 8-CPU builds on Blitz and 4-CPU builds on 40/15, so their numbers are
not single-thread strength. "Read"
is the commit whose code this survey describes. Where the read commit is newer
than the rated build, the matrix marks the cells that differ.

| Engine | Rated version | Blitz (CPUs) | 40/15 (CPUs) | Lang | Read | Net (per perspective, then layers) | Net size | Notable |
|---|---|---|---|---|---|---|---|---|
| [Stockfish](https://github.com/official-stockfish/Stockfish) | 19 | 3804 (8) | 3649 (4) | C++ | `feb944e` | 32 kb, threats + pawn pairs -> 1024, 32-32-1, layer stacks | ~135 (inferred) | 6 correction tables, shared histories |
| [Obsidian](https://github.com/gab8192/Obsidian) | 16.0 | 3775 (8) | 3635 (4) | C++ | `720614a` | 13 kb x 768 -> 1536, 16-32-1, 8 out | ~30.9 | very compact search |
| [PlentyChess](https://github.com/Yoshie2000/PlentyChess) | 8.0.0 (40/15: 7.0.0) | 3772 (1) | 3641 (4) | C++ | `6e2cfc7` | 12 kb + threats + pawn pairs -> 1024, 16-32-1, 8 out | 76.4 | fractional depth everywhere |
| [Reckless](https://github.com/codedeliveryservice/Reckless) | 0.9.0 | 3768 (1) | 3644 (4) | Rust | `8d7d1dd` | 10 kb + threats -> 768, 16-32-1, 8 out | 63.3 | correction size used as "complexity" |
| [Berserk](https://github.com/jhonnold/berserk) | 20250606 (40/15: 14) | 3760 (8) | 3627 (4) | C | `3e3c96b` | 16 kb x 768 (+ threats at HEAD) -> 512, 16-32-1, 8 out | ~45.6 | game-result fine-tune stage |
| [Alexandria](https://github.com/PGG106/Alexandria) | 8.0 (40/15: 9.0) | 3756 (8) | 3634 (4) | C++ | `bae8079` | 32 kb + threats + pawn pairs -> 1024, 16-32-1, 8 out | 182.3 | per-net Elo history in releases |
| [Integral](https://github.com/aronpetko/integral) | 8.0 | 3754 (1) | 3637 (4) | C++ | `f8ad0c4` | 16 kb + threats + pawn pairs -> 1024, 16-32-1, 8 out | 91.3 | no license file |
| [Caissa](https://github.com/Witek902/Caissa) | 2.0 | 3749 (1) | 3631 (4) | C++ | `f5b4b27` | 32 kb (+ threats at HEAD) -> 768, 16-32-1, 16 out subnets | 84.2 | own trainer |
| [Viridithas](https://github.com/cosmobobak/viridithas) | 20.0.0 (40/15: 19.0.1) | 3749 (1) | 3631 (4) | Rust | `976673b` | 16 kb + threats + pawn pairs -> 1024, 32-32-1, 8 out | ~89 raw | detailed net release notes |
| [Stormphrax](https://github.com/Ciekce/Stormphrax) | 8.0.0 | 3746 (1) | 3634 (4) | C++ | `8b52d1a` | 16 kb + threats + pawn pairs -> 1024, dual activation, 8 out | 89.4 | hindsight depth adjust |
| [Starzix](https://github.com/zzzzz151/Starzix) | 6.0 | 3728 (8) | 3605 (4) | C++ | `2a1577f` | 6 queen buckets x 768 -> 1536, single layer | 28.3 | HEAD is a rewrite after 6.0 |
| [Clover](https://github.com/lucametehau/CloverEngine) | 8.2.5 (40/15: 9.0) | 3726 (8) | 3620 (4) | C++ | `e647926` | 7 kb x 768 -> 1280, single layer, 8 out | 13.8 | single layer at 3726 |
| [Ethereal](https://github.com/AndyGrant/Ethereal) | 14.25 | 3723 (8) | 3599 (4) | C | `0e47e9b` | HalfKP 20480 -> 768, 8-32-1 | ~31.5 | trainer (NNTrainer) is public |
| [Halogen](https://github.com/KierenP/Halogen) | 16.0.0 | 3722 (1) | 3625 (4) | C++ | `fe9b4da` | 8 kb x 768 + threats -> 768, 16-32-1, 8 out | 71.0 | 8 king buckets, like Pygin |
| [Seer](https://github.com/connormcmonigle/seer-nnue) | 2.8.0 | 3697 (8) | 3585 (4) | C++ | `8c7c0c9` | HalfKA 49152 -> 1024, dense 8-16-24-1 | 100.7 | six correction tables |
| [Koivisto](https://github.com/Luecx/Koivisto) | 9.0 | 3682 (8) | 3560 (4) | C++ | `6de225a` | 16 kb x 768 -> 512, single layer, ReLU | 12.6 | threat-aware pruning |
| [Sirius](https://github.com/mcthouacbb/Sirius) | 9.0 | 3529 (1) | 3486 (4) | C++ | `c2abbc5` | none (hand-crafted) | n/a | published feature ablation |
| [Weiss](https://github.com/TerjeKir/weiss) | 2.0 | 3425 (8) | 3380 (4) | C | `c735b8f` | none (hand-crafted) | n/a | rated build is from 2021 |
| [Stash](https://github.com/mhouppin/stash-bot) | 37.0 | 3417 (1) | 3436 (4) | C | `0016be8` | none (hand-crafted) | n/a | cut-node-only NMP |
| [Frozenight](https://github.com/MinusKelvin/frozenight) | 6.0.0 | 3361 (1) | 3336 (4) | Rust | tag `1b89891` | 768 -> 384, SCReLU, 16 out | ~0.6 | net in qsearch, tiny search |
| [Svart](https://github.com/1337crisis/svart) | 6.0.0 | 3255 (1) | 3239 (1) | Rust | tag `f7fd183` | 768 -> 512, CReLU | 0.8 | no SE, no corrhist |
| [Simbelmyne](https://github.com/sroelants/simbelmyne) | 1.10.0 | 3239 (1) | 3192 (1) | Rust | tag `025efdb` | none (hand-crafted) | n/a | every search PR has an Elo number |
| **Pygin** | v72 placement | ~3580 | n/a | Python + C | `89e4fa6` (read) | 8 kb x 768 + 16 threat scalars -> 384, 16-32-1, 1 out | 4.7 | the matrix shows `89e4fa6`, before v68; section 4 lists what shipped since |

"kb" is king buckets. "out" is output buckets. Sizes are MB; "~" means
inferred from the net's struct, not stated. Full commit hashes are in
[section 7](#7-method-and-limits).

Weiss and Stash need a caveat. The rated Weiss 2.0 is from 2021 and has no
correction history, no pawn history and no node-fraction time management;
those were all added after. So Weiss 2.0 reached 3319 single-thread (3425 on 8 CPUs)
with a 2021 search and a hand-crafted eval. Stash 37.0 already had pawn and non-pawn correction history.


### Seven more engines (added 18.12.2026)

A second pass read the seven open-source engines rated above 3740 on the Blitz
list that the first pass skipped. Their columns are in a separate matrix
([section 3b](#3b-matrix-for-the-seven-added-engines)), so the counts
elsewhere ("18 of 22") stay over the first 22. The CPU count of their list
entries was not checked.

| Engine | Rated version | Blitz | 40/15 | Lang | Read | Origin | Net | Net size | Notable |
|---|---|---|---|---|---|---|---|---|---|
| [Triumviratus](https://github.com/Tors3/Triumviratus) | 8.0 | 3786 | 3647 | C++ | `36615aa` | started from a small hobby engine; by its own README the rated 8.0 search and net inference were built on Stockfish 19 code, rewritten in 8.1 | 6 material experts x 32 kb + threats + pawn pairs -> 1024, 32-32-1, 32 stacks | ~204 | nearly every search constant SPSA-tuned, Elo noted per constant |
| [Gaia](https://github.com/jromang/gaiachess) | 4.4.3 | 3778 | 3640 | Rust | `a0dcf94` | rewrite of the author's old engine; its time-management constants match Stockfish 18 | 32 kb x 2 + threats + pawn pairs -> 1024, 32-64-32-1 gated, 32 out | ~113 | factorised LMR, child-eval move ordering; no SPRT history (release drops) |
| [Coda](https://github.com/adamtwiss/coda) | 0.9.4 | 3768 | 3638 | Rust | `266fd7a` | rewrite of the author's earlier engine; idea sources and seeded constants listed in its own audit | 16 kb + threats -> 1024 pairwise, 16 (dual activation)-32-1, 8 out; pawn pairs added after 0.9.4 | 93.7 (rated), 95.4 (HEAD) | 2,883 commits, most with an Elo line, including many H0 results |
| [Cinder](https://github.com/brunocodutra/cinder) | 0.6.1 | 3761 | 3636 | Rust | `6c794f8` | original | 32 kb + threats + pawn pairs -> 1024, 32-64-1 gated, 8 out | ~89.3 | almost every margin is a tuned formula over yes/no node facts |
| [pawnocchio](https://github.com/JonathanHallstrom/pawnocchio) | 2.0 (40/15: 2.0.1) | 3757 | 3641 | Zig | `bd86090` | original; credits Stormphrax as its main inspiration | 16 kb + threats + pawn pairs -> 768, 16 (dual activation)-32-1, 8 out | 68.4 | no killers, no countermoves |
| [Hobbes](https://github.com/kelseyde/hobbes-chess-engine) | 4.0 | 3756 | 3636 | Rust | `e413e29` | original; rewrite of the author's earlier engine | 16 kb + threats + pawn pairs -> 1024, 16-32-1, 8 out | 91.2 | factorised LMR, net history file with an Elo per net |
| [JustBot](https://github.com/HasanFakih21/JustBot) | 0.6.0 | 3749 | 3601 | Rust | `81e75bc` | original, first commit 02.05.2026 | 16 kb x 768 -> 1024, 16-32-1, 8 out | 25.3 | no threat or pawn-pair inputs, no multicut, no killers; 3749 within seven months |

All seven Blitz ratings are 1-CPU entries. On 40/15 six of the seven are
4-CPU entries and JustBot's is 1-CPU, so that column does not compare like
with like; on 1-CPU 40/15 entries the order is Triumviratus 3631, Gaia 3621,
Coda 3613, pawnocchio 3612, Hobbes 3610, Cinder 3607, JustBot 3595. Ratings
are from the lists of 05.12 and 08.12; by the 12.12 and 14.12 lists they had
moved by at most 6 points. Triumviratus 8.1, which drops the Stockfish code,
now has its own 1-CPU Blitz entry at 3786 ±9 over 4,913 games.

All seven read commits are newer than the rated builds. Cinder's is four months
newer, and the 3b matrix stars its cells that changed since 0.6.1.

What the seven add:

- None of them is a near-copy of Stockfish at the commit read. Triumviratus's
  rated 8.0 build is the exception by its own account, so its rating says
  little about its HEAD search.
- JustBot is the engine closest to Pygin's situation. It is young, has a
  plain 768-input net and no threat inputs. Its search has the core rows
  Pygin lacked at the first pass (several have shipped since): net at qsearch, singular extensions, correction history,
  capture history, continuation history at plies 1, 2 and 4, kept histories
  and hindsight. It reached 3749 with that.
- Their commit histories add Elo numbers to most backlog items. Those numbers
  are folded into section 4 as "Second pass" paragraphs.

## 3. Feature matrix

`y` yes, `n` no, `off` built in Pygin but switched off by default, `?` the
source notes do not say, `n/a` not applicable (no net). A `*` means the
CCRL-rated build differed from the commit read (see the notes below the table).

| # | Feature | SF | Obs | Bers | Plenty | Reck | Alex | Integ | Caissa | Viri | Storm | Starz | Clover | Eth | Halo | Koiv | Seer | Sirius | Weiss | Stash | Svart | Simb | Froz | **Pygin** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Eval | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | HCE | HCE | HCE | NNUE | HCE | NNUE | NNUE |
| 2 | Net at qsearch stand-pat | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | n | n | y | n | y | **off** |
| 3 | Singular extensions | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | **n** |
| 4 | Double/triple extension | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 3 | 2 | 3 | 2 | 3 | none | 2 | 3 | 2\* | 3 | none | 3 | none | **none** |
| 5 | Negative extension | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | y | y | y\* | y | n | y | n | **n** |
| 6 | Multicut | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y\* | y | n | y | n | **n** |
| 7 | Check extension | n | n | n | n | n | n | n | n | n | n | n | y | y | n | y | n | y | y | y | y | y | y | y |
| 8 | Correction history: pawn | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | y | y | y\* | y | n | y | n | **off** |
| 9 | Correction history: non-pawn per colour | y | y | y\* | y | y | y | y | y | y | y | y | y | n | y | n | y | y | y\* | y | n | y | n | **n** |
| 10 | Correction history: minor/major | y | n | n | y | n | n | y | n | y | y | n | n | n | n | n | n | y | y\* | y\* | n | n | n | **n** |
| 11 | Correction history: continuation plies | 2,4,6 | 2 | 2,3 | 2,4 | 2,4 | 2,4 | 2,3 | 2,4 | 2,4 | 1,2\* | 2 | 2,3,4 | n | 2 | n | 2,3 | 2-7 | 2-7\* | n | n | n | n | **n** |
| 12 | Capture history | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | **n** |
| 13 | Continuation history plies | 1,2,3,4,6 | 1,2,4,6 | 1,2,4,6 | 1,2,4,6 | 1,2,4,6 | 1,2,4,6 | 1,2,4,6 | 1,2,4,6 | 1,2,4 | 1,2,4,6 | 1,2\* | 1,2,4 | 1,2 | 1,2,4 | 1,2 | 1,2 | 1,2,4 | 1,2,4\* | 1,2,4\* | n | 1,2,4 | n | **1,2 off** |
| 14 | Pawn history | y | y | n | y | y | y | y | y | y | n | n | y | n | y | n | y | y | y\* | n | n | n | n | **off** |
| 15 | Threat-indexed main history | n | n | y | y | y | n | y | y | y | y | y | y | y | y | y | y | y | n | n | n | y | n | **n** |
| 16 | Histories across moves | kept+age | kept | kept | aged | kept | kept | kept | aged | kept | aged | kept | kept | kept | kept | kept | kept | kept | kept | kept | aged | kept | aged | **cleared** |
| 17 | Killers | n | y | y | y | n | y | y | y | y | n\* | y | y | y | n | y | y | y | y | y | y | y | y | y |
| 18 | Countermove | n | y | y | y | n | y | n | y | n | n | n | n | y | n | n | n | n | n | y | n | y | n | y |
| 19 | History term in LMR | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | **off** |
| 20 | Cut-node term in LMR | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | proxy | y | y | y | n | n | n | **off** |
| 21 | ttPv term in LMR | y | y | y | y | y | y | y | n | y | y | n | y | n | n | n | y | y | n | n | n | n | n | **off** |
| 22 | Improving flag used | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | **off** |
| 23 | RFP max depth | d<19 | d<=11 | d<=9 | d<=15 | none | d<=9 | d<=11 | d<=6 | d<=8 | d<=12 | d<=7 | d<=13 | d<=8 | d<=8 | d<=7 | d<=6 | d<=8 | d<=6 | d<=7 | d<=8 | d<=9 | d<=8 | d<=6 |
| 24 | Razoring | y | y | y | y | y | y | y | y | y | y | y | y | n | y | y | y | y | n | y\* | n | n | n | **off** |
| 25 | ProbCut | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | n | n | y |
| 26 | NMP verification at high depth | y | n | y | y | y | y | y | n | y | y | n | n | n | y | n | n | y | n | y | n | n | n | **off** |
| 27 | History pruning of quiets | y | y | y | y | y | y | y | y | y | y | n | y | cont | y | y | y | y | y | y | n | n | n | **n** |
| 28 | LMP form | formula | formula | table | formula | formula | table | formula | formula | formula | table | formula | formula | table | formula | table | table | formula | formula | formula | table | formula | none | table, d<=3 |
| 29 | Futility pruning max depth | lmr<12 | l<=10 | l<11 | l<12.2 | d<14 | l<13 | l<=12 | none | l<12 | l<=8 | d<=7 | nd<=10 | l<=8 | d<12 | md<=7 | d<=5 | l<=8 | none | d<=5 | l<6 | l<=4 | none | **d<=1** |
| 30 | SEE pruning of quiets | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | **n** |
| 31 | SEE pruning of captures | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | n | n | y |
| 32 | IIR | y | y | y | y | n | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | y |
| 33 | Hindsight depth adjust | y | n | y | y | y | y | y | n | y | y | n | y | n | y | n | n | n | n | n | n | n | n | **n** |
| 34 | Fail-high score blending | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | y | n | n | n | n | y | n | **n** |
| 35 | TT entries per bucket x bytes | 3x8B | 3x10B | 3x10B | 5x12B | 3x8B | 3x10B | 3x10B | 3x10B | 3x10B | 3x10B | 1x14B | 3x10B | 3x10B | 3x10B | 1x16B | 4x16B | 3x10B | 2x16B | 4x16B | 1x8B | 1x16B | 1x16B | **1x24B** |
| 36 | ttPv flag stored | y | y | y | y | y | y | y | n | y | y | n | y | n | n | n | y | y | n | n | n | n | n | **off** |
| 37 | TT cutoffs at PV nodes | n | n | n | n | n | n | n | n | n | n | n | n | n | n | n | n | n | n | n | n | n | y | n |
| 38 | Aspiration delta uses score | y | y | n | y | y | y | y | y | y | y | n | y | n | n | n | n | y | y | y | n | n | n | y |
| 39 | Time: node fraction | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y | y\* | n | y | y | n | **n** |
| 40 | Time: best-move stability | y | y | y | y | y | y | y | y | y | y | y | y | y | y | n | n | y | y | y | n | y | n | y |
| 41 | Time: score trend | y | y | y | y | y | y | y | n | n | y | n | y | y | y | y | n | n | n | y | n | n | n | **n** |
| 42 | Upcoming repetition (cuckoo) | y | y | y | y | y | y | y | y | y | y | y | y | n | y | n | y | y | y | y | n | n | n | y |
| 43 | King buckets | 32 | 13 | 16 | 12 | 10 | 32\* | 16 | 32 | 16 | 16 | 0 | 7 | 32 | 8 | 16 | 64 | n/a | n/a | n/a | 0 | n/a | 0 | 8 |
| 44 | Threat inputs | y | n | y\* | y | y | y\* | y | y\* | y | y | n | n | n | y | n | n | n/a | n/a | n/a | n | n/a | n | **16 scalars** |
| 45 | Pawn-pair inputs | y | n | y\* | y | n | y\* | y | n | y | y | n | n | n | n | n | n | n/a | n/a | n/a | n | n/a | n | n |
| 46 | Accumulator width | 1024 | 1536 | 512\* | 1024 | 768 | 1024\* | 1024 | 768 | 1024 | 1024\* | 1536\* | 1280 | 768 | 768 | 512 | 1024 | n/a | n/a | n/a | 512 | n/a | 384 | **256** |
| 47 | Layers after accumulator | 32-32-1 | 16-32-1 | 16-32-1\* | 16-32-1 | 16-32-1 | 16-32-1 | 16-32-1 | 16-32-1 | 32-32-1 | 32-64-1 | 1 | 1 | 8-32-1 | 16-32-1 | 1 | dense | n/a | n/a | n/a | 1 | n/a | 1 | 32-32-1 |
| 48 | Output buckets | 192 | 8 | 8 | 8 | 8 | 8 | 8 | 16 | 8 | 8 | 1 | 8 | 1 | 8 | 1 | 1 | n/a | n/a | n/a | 1 | n/a | 16 | **1** |
| 49 | FT activation | pairwise | pairwise | pairwise | pairwise | pairwise | pairwise | pairwise | pairwise | pairwise | pairwise | SCReLU | SCReLU | CReLU | pairwise | ReLU | CReLU | n/a | n/a | n/a | CReLU | n/a | SCReLU | CReLU |
| 50 | Net size (MB) | ~135 | ~30.9 | ~45.6\* | 76.4 | 63.3 | 182.3\* | 91.3 | 84.2\* | 52.4z | 89.4\* | 28.3\* | 13.8 | ~31.5 | 71.0 | 12.6 | 100.7 | n/a | n/a | n/a | 0.8 | n/a | ~0.6 | 3.2 |
| 51 | Training data | mixed | Lc0 | ? | self-play | self-play | Lc0 | self-play | self-play | self-play | self-play | Lc0 | self-play | self-play | self-play | self-play | self-play | n/a | n/a | n/a | mixed | n/a | self-play | - |
| 52 | Trainer | nnue-pytorch | bullet | bullet | bullet | bullet | bullet | bullet | own | bullet | bullet | own | bullet | own | bullet | own | own | n/a | n/a | n/a | ? | n/a | marlin | - |

Reading the bold cells: the Pygin column differs from the large majority on
rows 2-6, 8-16, 19-22, 24, 26, 27, 29, 30, 34-36, 39, 41, 44 and 46-48. The backlog below
works through those rows.

Notes on the matrix:

- Version read. HEAD for SF, Obs, Plenty, Reck, Alex, Integ, Caissa, Viri,
  Storm, Clover, Eth, Halo, Koiv, Seer, Sirius, Stash. The release tag for
  Svart, Simb and Froz, because that is what CCRL rated. HEAD only for Starz
  and Weiss, where the rated build is a very different engine.
- Starred cells. Berserk: threat and pawn-pair inputs, width, layers and size
  are newer than the rated build, and so is non-pawn correction. Alexandria:
  32 king buckets, threats, pawn pairs, width 1024 and size are newer than both
  rated builds. Caissa: the threat net at HEAD has no SPRT yet. Stormphrax: the
  rated 8.0.0 had width 640, killers and a different continuation correction.
  Starzix: the rated 6.0 had 5 input buckets, width 1024, a 15.7 MB net and a
  1/2/4-ply history. Weiss: the rated 2.0 had no double/negative extension, no
  multicut, no correction history, no pawn history, no 4-ply continuation
  history and no node-fraction time management. Stash: the rated 37.0 had no
  razoring, no minor/major correction and no 4-ply ordering.
- Row 16. `kept` means cleared only on `ucinewgame`. `aged` means some tables
  are scaled down each search (PlentyChess quiet x3/4, Caissa x7/8 except
  continuation, Stormphrax x750/1024, Svart halved, Frozenight divided).
  Stockfish keeps all tables and scales the main and low-ply history by
  720/1024 per search. Pygin zeroes main history, killers, counters and
  continuation history at the start of every move
  ([csearch.c#L5322-L5330](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5322-L5330)).
- Row 29. `d<=N` gates on depth, `l<N` on the LMR-reduced depth, `nd` on new
  depth (Clover), `md` on move depth (Koivisto).
- Row 33. `y` where the node's depth changes with the parent's reduction and
  the eval trend. All 22 search functions were read for this row. Halogen's
  is extension only. Koivisto re-adds the parent's reduction after a singular
  search, which is related but not counted.
- Row 35. Stockfish packs three 8-byte entries and the partial keys into a
  32-byte cluster. Pygin stores one 24-byte entry per index.
- Row 44. Pygin's "16 scalars" are 8 aggregate int8 threat counts per side
  fed past the accumulator, not the per-pair threat features the other
  engines use.
- Row 48. Stockfish's 192 is the raw layer-stack count; many are unreachable.
- Row 50. `z` is the zstd release asset (Viridithas, raw about 89 MB).
- Rows 51 and 52 describe the other engines only.


## 3b. Matrix for the seven added engines

Same rows and legend as section 3. Every cell has a `file:line` source in the
second-pass notes; a `*` marks a cell that differs from the rated build.
The Pygin column is repeated from section 3 and shows Pygin at the first
pass (`89e4fa6`); the status table in section 1 lists what has shipped since.

| # | Feature | Triu | Gaia | Coda | Cinder | Pawno | Hobbes | JustBot | **Pygin** |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Eval | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE | NNUE |
| 2 | Net at qsearch stand-pat | y | y | y | y | y | y | y | **off** |
| 3 | Singular extensions | y | y | y | y | y | y | y | **n** |
| 4 | Double/triple extension | 3 | 3 | 2 | continuous | 3 | 3 | 3 | **none** |
| 5 | Negative extension | y | y | y | y | y | y | y | **n** |
| 6 | Multicut | y | y | y | y | y | y\* | n | **n** |
| 7 | Check extension | n | n | n | n | n | evasions | n | y |
| 8 | Correction history: pawn | y | y | y | y | y | y | y | **off** |
| 9 | Correction history: non-pawn per colour | y | y | y | y | y | y | y | **n** |
| 10 | Correction history: minor/major | minor | minor | n | y | y | y | n | **n** |
| 11 | Correction history: continuation plies | 2,4,6 | 2,4 | 2,4 | 2,4 | 1,2 | 1,2 | 2,4 | **n** |
| 12 | Capture history | y | y | y | n | y | y | y | **n** |
| 13 | Continuation history plies | 1,2,3,4,6 | 1,2,4 | 1,2,4,6 | 1,2 | 1,2,4 | 1,2,4 | 1,2,4 | **1,2 off** |
| 14 | Pawn history | y | y | y | n | y | n | y | **off** |
| 15 | Threat-indexed main history | n | y | y | y | y | y | y | **n** |
| 16 | Histories across moves | kept+age | kept | aged | kept | aged | kept | kept | **cleared** |
| 17 | Killers | n | y | n | y | n | y | n | y |
| 18 | Countermove | n | y | n | n | n | n | n | y |
| 19 | History term in LMR | y | y | y | y | y | y | y | **off** |
| 20 | Cut-node term in LMR | y | y | y | y | y | y | y | **off** |
| 21 | ttPv term in LMR | y | y | y | y | y | y | y | **off** |
| 22 | Improving flag used | y | y | y | y | y | y | y | **off** |
| 23 | RFP max depth | d<19 | d<=13 | d<=18 | d<12 | none | d<=10 | none | d<=6 |
| 24 | Razoring | y | y | y | y | y | y | y | **off** |
| 25 | ProbCut | y | y | y | y | y | TT only | y | y |
| 26 | NMP verification at high depth | y | y | y | y\* | y | y | y | **off** |
| 27 | History pruning of quiets | y | y | n | n | y | y | y | **n** |
| 28 | LMP form | formula | formula | formula | formula | formula | formula | formula | table, d<=3 |
| 29 | Futility pruning max depth | l<12 | d<=11 | l<=15 | d<16 | l<=9 | l<8\* | d<14 | **d<=1** |
| 30 | SEE pruning of quiets | y | y | y | y | y | y | y | **n** |
| 31 | SEE pruning of captures | y | y | y | y | y | y | y | y |
| 32 | IIR | y | y | y | y | y | y | y | y |
| 33 | Hindsight depth adjust | y | y | y | n | ext only | y | y | **n** |
| 34 | Fail-high score blending | y | y | y | y | y | y | y | **n** |
| 35 | TT entries per bucket x bytes | 4x16B\* | 3x10B | 5x12B | 4x8B\* | 3x10B | 3x10B | 3x10B | **1x24B** |
| 36 | ttPv flag stored | y | y | y | y | y | y | y | **off** |
| 37 | TT cutoffs at PV nodes | n | n | n | n | n | n | n | n |
| 38 | Aspiration delta uses score | y | y | y | y | y | y | n | y |
| 39 | Time: node fraction | y | y | y | y | y | y | y | **n** |
| 40 | Time: best-move stability | y | y | y | y | y | y | y | y |
| 41 | Time: score trend | y | y | y | y\* | n | y | y | **n** |
| 42 | Upcoming repetition (cuckoo) | y | y | y | y\* | y | y | y | y |
| 43 | King buckets | 32 x 6 experts\* | 32 x 2 | 16 | 32\* | 16 | 16 | 16 | 8 |
| 44 | Threat inputs | y | y | y | y | y | y | n | **16 scalars** |
| 45 | Pawn-pair inputs | y | y | y\* | y | y | y | n | n |
| 46 | Accumulator width | 1024 | 1024 | 1024 | 1024 | 768 | 1024 | 1024 | **256** |
| 47 | Layers after accumulator | 32-32-1 | 32-64-32-1 | 16-32-1 | 32-64-1\* | 16-32-1 | 16-32-1 | 16-32-1 | 32-32-1 |
| 48 | Output buckets | 32 | 32 | 8 | 8 | 8 | 8 | 8 | **1** |
| 49 | FT activation | pairwise | pairwise | pairwise | pairwise | pairwise | pairwise | pairwise | CReLU |
| 50 | Net size (MB) | ~204\* | ~113 | 95.4\* | ~89.3 | 68.4 | 91.2 | 25.3 | 3.2 |
| 51 | Training data | Lc0 + SF data | mixed | Lc0 + self-play | Lc0 | self-play | self-play | self-play | - |
| 52 | Trainer | nnue-pytorch | bullet | bullet | bullet | bullet | bullet | bullet | - |

Notes on the 3b matrix:

- Row 4. Cinder has no discrete steps: the extension is a tuned sum that can
  land anywhere from negative to triple. Coda tested a triple step and kept it
  out (H0).
- Row 7. Hobbes extends only the first quiet move of a node in check.
- Row 10. "minor" means a minor-piece table and no major-piece table.
- Row 12. Cinder scores captures through its threat-indexed tables without a
  captured-piece index.
- Row 25. Hobbes has only a TT-score shortcut, no ProbCut search.
- Row 33. pawnocchio has the extension half only.
- Row 43. Triumviratus picks one of 6 weight sets by material before the king
  bucket. Gaia doubles its 32 buckets by whether the opponent has a queen.
- Row 47. Gaia's and Cinder's last layers are gated (one half of the layer
  scales the other). Coda's hidden widths are from its README, not the code.
- Rows 51 and 52 describe the other engines only.

On the rows where Pygin differed at the first pass, the seven agree with the
first 22. All seven have
the net at qsearch, singular extensions, pawn and non-pawn correction history,
history and cut-node terms in LMR, the improving flag, node-fraction time
management and a bucketed TT. All seven keep or age their histories across
moves. Six of seven have capture history, and six have hindsight in some
form.

## 4. Ranked search backlog

Costs. A 10,000-game screen at 10+0.1 on 48 workers is about 1.5 box-hours
(estimate: ~25 s per game, not measured for this doc). A `--nodes 1.75M`
screen is in the same range. A fixed-budget confirm at 50+0.5 costs 6 to 10
box-hours (from `docs/null_bundle.md`). Build hours are my estimates for
someone who knows csearch.c.

Instruments, per the house rule. Changes that only alter search decisions are
screened at `--nodes 1.75M`. Changes that move NPS are screened timed. Confirms
are always timed. One screen per idea, one toggle per idea.

### 4.1 Screen QS_NNUE (the net at qsearch leaves)

**What.** Use the net, not the hand-crafted eval, for the stand-pat score in
qsearch.

**Who.** Every NNUE engine in the survey (matrix row 2). Frozenight 6.0 is the
cleanest example: a tiny search, a small net, and the net is the only eval at
every node.

**Pygin now.** qsearch stands pat on the hand-crafted eval: `qs_static()`
returns it unless QS_NNUE is on
([csearch.c#L4400-L4401](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L4400-L4401)),
and the comment at the top of nnue.c explains why: qsearch never touches the
accumulator stack, so the most common nodes pay nothing for the net
([NNUE/nnue.c#L28-L36](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/NNUE/nnue.c#L28-L36)).
The result is that leaves are scored by one eval and the pruning above them by
another. QS_NNUE is built (commit 89e4fa6), off by default, and its screen is
pending.

**Result (17.12.2026).** Screen ACCEPT H1 at +67.48 ±8.4 (10+0.1, stopped
early), then +78.05 ±7.7 over a fixed 3,200 games at 50+0.5 against v68. On
by default since v69. The guess above was too low.

**Tried before.** Not screened.

**Elo.** No engine reports a number for this, because none of them ever had
two evals. Guess +5 to +30 for Pygin. It could also lose: the net costs about
28% of NPS at the nodes where it runs today, and qsearch nodes are the
majority. The lazy-bound shortcut (FI-106) is not applied in qsearch yet.

**Second pass (18.12.2026).** All seven added engines run the net at every
qsearch node, and none has an on/off number. A related result: Hobbes gained
+12.17 (PR #241) and JustBot +4.66, +5.30 ±2.97 at LTC (PR #128), by writing the
static eval to the TT as soon as it is computed, so the net is not paid for
twice. In Pygin, negamax ignores depth-0 TT evals while QS_NNUE is off, because
they hold the hand-crafted eval
([csearch.c#L4678-L4681](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L4678-L4681)). With QS_NNUE on, those evals
become reusable, which was part of what the QS_NNUE screen measured.

**Cost.** Built. One timed screen.

**Instrument.** Timed. The node count is meaningless here because the cost is
per node.

**If it loses.** Try it with the lazy bound in qsearch and with the accumulator
refresh cache from [N4](#n4-accumulator-refresh-cache-finny-table) before
closing it. Every other NNUE engine pays this cost.

### 4.2 Confirm CONT_HIST

**What.** Continuation history: a quiet move's ordering score includes how
well it did after the opponent's last move (ply 1) and after our own previous
move (ply 2).

**Who.** 20 of 22. Most read plies 1, 2, 4 and often 6 (matrix row 13).

**Pygin now.** Built as CONT_HIST, coloured piece-to, plies 1 and 2, ordering
only. The 10+0.1 screen accepted H1 at 3,721 pairs (stopped early), so the
size of the effect is unknown. Default off.

**Elo.** Simbelmyne measured ply 1 at +21.6, ply 2 at +11.89 and ply 4 at
+5.40 (PR #215 in the v1.8.0 notes; the ply 2 and 4 numbers are in the
v1.9.0 notes). Sirius puts continuation history at ~40 in
its ablation. Guess +3 to +10 for Pygin, since the stopped screen says the
sign but not the size.

**Second pass (18.12.2026).** JustBot measured each ply on its own: ply 1
+6.30, ply 2 +8.35, ply 4 +6.44 STC / +7.65 LTC (PRs #37, #48, #115). Hobbes's
ply 4 read +1.95 / +1.45 (PR #434). Cinder's continuation history in LMR read
+5.04 (`1c7d95a`). Hobbes also gained +10.61 (PR #277) by using the
summed history of all plies as the base of the update.

**Cost.** One fixed-budget confirm, timed, 6 to 10 box-hours.

**Follow-ups, each its own screen after the confirm.**

1. Ply 4. Stash measured +2.31 STC / +3.66 LTC
   ([Stash PR #235, `4f1ccc1`](https://github.com/mhouppin/stash-bot/commit/4f1ccc1)).
2. Shared-base update: update all continuation entries against their average
   rather than each against itself. Stash +4.29 / +5.91
   ([`93a6d5f`](https://github.com/mhouppin/stash-bot/commit/93a6d5f)).
3. Use the continuation score in LMR and pruning (see 4.8).

### 4.3 Node-fraction time management

**What.** After each iteration, look at what share of the root nodes went to
the best move. A high share means the move is clear, so stop sooner. A low
share means the search is unsure, so keep going.

**Who.** 20 of 22. Weiss is the clearest:
`timeRatio = 0.52 + 3.73 * (1 - bestMoveNodes / totalNodes)` and stop when the
elapsed time exceeds the optimum times that ratio
([search.c#L752-L759](https://github.com/TerjeKir/weiss/blob/c735b8f3d2ddb0cdf42b135a5fb42e21c01f7a3d/src/search.c#L752-L759)).
Simbelmyne uses `(1.52 - fraction) * 1.74` as one of three scale factors.

**Pygin now.** The soft stop is a fixed fraction of the budget: 0.55, or 0.45
after 3 stable iterations, or 0.80 when unstable, checked between iterations in
Python. The budget comes from `lib/time_manager.py calculate_move_time`. No
node-fraction term. Easy-move and single-reply variants were null, and the
falling-eval rule was rejected in the 31.08.2026 campaign.

**Elo.**

| Engine | STC | LTC | Source |
|---|---|---|---|
| Weiss | +11.37 ±4.93 | +11.76 ±4.85 | [`1401211`](https://github.com/TerjeKir/weiss/commit/1401211) |
| Svart | +8.15 ±5.55 | +14.31 ±7.76 | PR #50, shipped in v6.0.0 |
| Simbelmyne | +9.24 ±5.53 | n/a | [`c55ba72`](https://github.com/sroelants/simbelmyne/commit/c55ba72) |
| Halogen | +7.88 ±3.82 | +13.37 ±6.20 | [`e875163`](https://github.com/KierenP/Halogen/commit/e875163) |

Guess +5 to +12. This one replaces a constant that Pygin tuned, so part of the
gain may already be in the 0.45/0.80 pair.

**Second pass (18.12.2026).** JustBot +29.66 STC / +22.43 LTC (PR #97) and
Cinder +29.69 (`9127a33`), both measured while the engines were young; Hobbes
+10.11 (PR #93, early). Coda's notes warn that self-play underrates time
management: one change that measured even in self-play cost about 48 Elo
against stronger engines
([search.rs#L260-L270](https://github.com/adamtwiss/coda/blob/266fd7aff47318b3e6591d719f2c8005ae1b557e/src/search.rs#L260-L270)).
Triumviratus gives extra time when the opponent does not play the expected
reply: +6.23 ±6.75 at 40+0.4, neutral at 16+0.16.

**Cost.** 2 to 4 hours. The C core has to report per-root-move node counts to
the Python driver after each iteration. Check whether the FI-06 root
bookkeeping already counts them.

**Instrument.** Timed. Time management cannot be judged at fixed nodes.

### 4.4 Capture history

**What.** A history table for captures, indexed by moving piece, target square
and captured piece type. Its score is added to the victim value to order
captures, and to decide which captures are "good".

**Who.** 20 of 22.
Stash `[piece][to][captured]`, bonus to the capture that cut, malus to the
captures tried before it, skipped when the first move cuts
([history.h](https://github.com/mhouppin/stash-bot/blob/0016be8723b1463be1c1ed7fef5b1bcbd7d4ec2c/src/include/history.h#L49-L98)).
Sirius adds whether the from and to squares are attacked
([history.h#L112-L122](https://github.com/mcthouacbb/Sirius/blob/c2abbc5772ce341a7284d1bf9f72ae8ad9a713fb/Sirius/src/history.h#L112-L122)).

**Pygin now.** Pure MVV-LVA plus a SEE band for bad captures, in the stager
([csearch.c#L2711](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L2711)).
FI-05 in `improvements.md` describes this and was never built.

**Elo.** Simbelmyne +19.86 ±9.10 (PR #244). Sirius ablation ~19. Guess +5 to
+15.

**Second pass (18.12.2026).** JustBot +8.75 (PR #22), Hobbes +8.63 (PR #58,
early). Hobbes added a qsearch update (+2.18, PR #264) and later removed it
(PR #282). Cinder has no captured-piece index and still rates 3761; its
capture ordering leans on threat flags and SEE instead.

**Cost.** 4 to 8 hours: table, update at the cutoff site
([csearch.c#L5179](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5179)),
scoring in the stager. A second screen can let the capture-history score shift
the SEE threshold for "bad" captures, which most engines do.

**Instrument.** `--nodes 1.75M`.

### 4.5 Correction history, rebuilt for the net

**What.** After each node, compare the search result with the static eval and
store the gap in small tables keyed by parts of the position: the pawn
structure, each side's non-pawn pieces, and sometimes minor pieces, major
pieces or the previous moves. Add the stored gap to the static eval the next
time a position with the same key comes up.

**Who.** 18 of 22. The standard set is pawn plus non-pawn per colour. Examples:

- Stash: five tables, applied in the main search and qsearch, update rule
  ([search.c#L1337-L1341](https://github.com/mhouppin/stash-bot/blob/0016be8723b1463be1c1ed7fef5b1bcbd7d4ec2c/src/sources/search.c#L1337-L1341)).
- Simbelmyne: pawn, non-pawn per colour, material
  ([negamax.rs#L145-L168](https://github.com/sroelants/simbelmyne/blob/025efdbac0181f803725a84b5a6b37ca20590240/simbelmyne/src/search/negamax.rs#L145-L168),
  update [L773-L814](https://github.com/sroelants/simbelmyne/blob/025efdbac0181f803725a84b5a6b37ca20590240/simbelmyne/src/search/negamax.rs#L773-L814)).
- Weiss: ten inputs including continuation corrections at plies 2 to 7
  ([history.h#L33-L54](https://github.com/TerjeKir/weiss/blob/c735b8f3d2ddb0cdf42b135a5fb42e21c01f7a3d/src/history.h#L33-L54),
  update condition [search.c#L644-L648](https://github.com/TerjeKir/weiss/blob/c735b8f3d2ddb0cdf42b135a5fb42e21c01f7a3d/src/search.c#L644-L648)).
- Obsidian: pawn, non-pawn per colour, continuation
  ([search.cpp#L374-L388](https://github.com/gab8192/Obsidian/blob/720614a61ed6201037516d555f0bd2f7e5aeae3c/src/search.cpp#L374-L388),
  update [L1223-L1239](https://github.com/gab8192/Obsidian/blob/720614a61ed6201037516d555f0bd2f7e5aeae3c/src/search.cpp#L1223-L1239)).
- Stockfish: pawn, minor, non-pawn per colour, continuation at plies 2, 4, 6
  ([search.cpp#L95-L135](https://github.com/official-stockfish/Stockfish/blob/feb944e2d7a5549e46a7fa741422e2729b4be706/src/search.cpp#L95-L135)).
- Sirius: nine inputs including a threat key
  ([search.cpp#L909-L914](https://github.com/mcthouacbb/Sirius/blob/c2abbc5772ce341a7284d1bf9f72ae8ad9a713fb/Sirius/src/search.cpp#L909-L914)).

The common rules, which almost every engine shares:

- Update only when not in check, when the best move is not a capture, and when
  the bound agrees with the direction of the gap.
- Weight by depth, usually `min(depth + 1, 16)` out of 256, with an
  exponential moving average toward the gap.
- Clamp each table's contribution to about ±32 cp (Stash, Simbelmyne).
- The TT stores the raw eval. The correction is applied every time the eval is
  read, in the main search and in qsearch, so every consumer sees it: RFP,
  futility, NMP, ProbCut, improving, and the qsearch stand-pat.

**Pygin now.** FI-109 exists as CORR_HIST, off. It is pawn-only, it corrects
only `prune_eval` in the main search
([csearch.c#L4817-L4827](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L4817-L4827)),
it updates only at depth 4 and above and skips no capture best moves
([csearch.c#L5262-L5270](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5262-L5270)),
and it computes the pawn key from scratch at every use
([csearch.c#L3383-L3391](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L3383-L3391)).
The stored table may range to ±512 cp, and the applied cap is 64 cp.

**Tried before.** Twice.

1. Closed pre-A/B in the hand-crafted era. The note in cengine.py argues that
   the Texel retune had already removed the systematic bias the table learns,
   and says not to retry "unless the eval changes family".
2. Re-armed under the net in the 31.08.2026 campaign (shim
   `engine_p1_corrhist`, v61 with the v12 net, 10+0.1) and **rejected**: H0 at
   3,244 pairs, LLR −2.960, 48.82% over 6,501 games
   ([`1628f15`](https://github.com/IchNukeDichWeg/Pygin/commit/1628f15ab341ae5819a59cc5f60b7ece6a40cdfe),
   `NNUE/campaigns/sprt_p1_corrhist_tc10+0.1.json`). The −8.18 quoted for it
   is bound-stopped, so it says "rejected", not "costs 8 Elo".

So "the eval changed family" is already spent as a reason. The second test
measured the same partial build as above.

**Why a retry could still differ.** The shim's own notes list two coverage
gaps: under the shipped defaults the update skips PV nodes and lazy-eval nodes,
so the table learned from a subset of the tree. Beyond that, the build differs
from what the other engines run in four ways:

- one pawn table, where every engine that gains from this also has non-pawn
  tables per colour (Stash's non-pawn table was worth more than its pawn
  table);
- the correction moves `prune_eval` only, so qsearch and everything that reads
  the raw eval still see the uncorrected value;
- updates only at depth ≥ 4, with no skip for capture best moves;
- the pawn key is recomputed from scratch each time.

A rebuilt version is a different mechanism, but a rejection under the net
lowers the prior. It also gets more useful if QS_NNUE ships, because then the
correction could reach the qsearch stand-pat too.

**Elo.**

| Engine | Table | STC | LTC | Source |
|---|---|---|---|---|
| Stash | pawn | +13.09 ±6.75 | +16.02 ±6.95 | [`302136d`](https://github.com/mhouppin/stash-bot/commit/302136d) |
| Stash | non-pawn (after pawn) | +26.33 ±9.86 | +27.37 ±9.37 | [`dcc25ed`](https://github.com/mhouppin/stash-bot/commit/dcc25ed) |
| Simbelmyne | pawn | +46 ±13.6 | n/a | [`8692c01`](https://github.com/sroelants/simbelmyne/commit/8692c01) |
| Simbelmyne | non-pawn (after pawn) | +19.73 ±8.64 | n/a | [`06af956`](https://github.com/sroelants/simbelmyne/commit/06af956) |
| Weiss | pawn | +4.87 ±3.10 | +11.70 ±4.81 | [`8591001`](https://github.com/TerjeKir/weiss/commit/8591001) |
| Weiss | non-pawn | +2.80 ±2.13 | +6.84 ±3.57 | [`54e8064`](https://github.com/TerjeKir/weiss/commit/54e8064) |
| Obsidian | non-pawn | +9.96 ±3.88 (15+0.15) | n/a | [`fe0637c`](https://github.com/gab8192/Obsidian/commit/fe0637c) |
| Sirius | all tables, ablation | ~104 | n/a | elo_estimates.md |

The large numbers come from hand-crafted engines, which have more systematic
bias to correct. Obsidian and Stockfish show it also pays on nets. Guess +3 to
+15 for Pygin, given the earlier rejection.

**Second pass (18.12.2026).** More numbers under a net. Cinder's first
correction history +5.61 (`9a6825e`), then follow-up tables +3.03 and +4.74.
Hobbes pawn +12.57 and non-pawn +10.55 (PRs #29, #30, early engine). Coda's
overhaul read +4.6 ±2.8 over 16,548 games (`5017fd4`): keep the tables across
moves and update with the full error. Coda notes that each of those two alone
was flat, and that updating at all node types added +1.8 (`dcb2dba`). That is
the coverage the 31.08.2026 build lacked (no update at PV nodes or after a lazy
eval). Since then CORR_FULL, which learns at every depth under Stockfish's update
rules, was rejected
twice on main (−99.90 and −66.63, see the status table in section 1), so the
coverage gap does not explain Pygin's result.

**Third pass (18.12.2026): why Pygin's version lost.** A line-by-line
comparison with nine engines found three places where Pygin's code differs from
all of them, each large enough to cost tens of Elo. Details, line numbers and
five retry variants are in [engine_survey_corr.md](engine_survey_corr.md).

- Negamax replaces the eval with the TT search value first and then adds the
  correction on top ([csearch.c#L5381-L5405](https://github.com/IchNukeDichWeg/Pygin/blob/c2636ef88ef2b26c83a1284e821aba569b8e3946/csearch.c#L5381-L5405)), so a
  TT-sharpened node prunes on a search result plus a learned bias. All nine
  references correct first and let the TT value replace the corrected eval.
  Pygin's own qsearch has the right order.
- The damped mode learns from `best - raw eval`
  ([csearch.c#L5992](https://github.com/IchNukeDichWeg/Pygin/blob/c2636ef88ef2b26c83a1284e821aba569b8e3946/csearch.c#L5992)); every reference learns from
  `best - corrected eval`. With the gravity update the raw target makes an
  entry settle near 100 cp times how one-signed the gaps are, whatever their
  size.
- The undamped mode learns at up to half a step per update, about 8x faster
  than Stash, with entries allowed to reach ±512 cp. That fits the measured
  47% of corrections at the cap.

Both screens also ran on v67, where the qsearch stand-pat was still the
hand-crafted eval, so the tables partly learned the gap between the two evals.
None of this was run; how often each case fires is inferred. The minimal
consensus port (correct first, learn the residual, Obsidian's update) is the
retry to screen first, after a counting build sizes the first point.

**Cost.** 1 to 2 days. Incremental pawn and non-pawn keys come first (FI-31),
built node-exact and measured for NPS with `bench/nps13.py`. Then the tables.

**Instrument.** `--nodes 1.75M` for the screen, timed confirm. If the key
maintenance costs measurable NPS, screen timed instead and say so.

### 4.6 Singular extensions, rebuilt as a full package

**What.** At a node with a deep TT move, search all the other moves at reduced
depth against a lowered beta. If all of them fail low, the TT move is the only
good move and gets extended. The modern version also acts on the other
outcomes:

- **Double and triple extension** when the other moves fail by a wide margin,
  with a per-line budget.
- **Multicut**: if the lowered-beta search itself fails high above beta, more
  than one move refutes the position, so return at once.
- **Negative extension**: if the TT move is not singular but its TT score is at
  or above beta, reduce it instead.

**Who.** 19 of 22 (matrix rows 3 to 6). Examples:

- Stash: depth ≥ 7, `singular_beta = tt_score - 10*depth/16`, search at
  `depth/2 + 1`
  ([search.c#L1142-L1145](https://github.com/mhouppin/stash-bot/blob/0016be8723b1463be1c1ed7fef5b1bcbd7d4ec2c/src/sources/search.c#L1142-L1145),
  outcomes [L1162-L1183](https://github.com/mhouppin/stash-bot/blob/0016be8723b1463be1c1ed7fef5b1bcbd7d4ec2c/src/sources/search.c#L1162-L1183)).
- Simbelmyne: depth ≥ 8, `se_beta = tt_score - 2*depth`, search at
  `(depth - 1)/2`
  ([negamax.rs#L440-L510](https://github.com/sroelants/simbelmyne/blob/025efdbac0181f803725a84b5a6b37ca20590240/simbelmyne/src/search/negamax.rs#L440-L510)).
- Weiss: depth > 4, `singularBeta = ttScore - depth*(2 - pvNode)`, double
  extension capped at 5 per path
  ([search.c#L490-L501](https://github.com/TerjeKir/weiss/blob/c735b8f3d2ddb0cdf42b135a5fb42e21c01f7a3d/src/search.c#L490-L501)).
- Sirius: depth ≥ 5 (+1 at ttPv nodes), margin about 0.8 to 1.2 cp per ply
  ([search.cpp#L708-L738](https://github.com/mcthouacbb/Sirius/blob/c2abbc5772ce341a7284d1bf9f72ae8ad9a713fb/Sirius/src/search.cpp#L708-L738)).

**Pygin now.** Absent. P-33 built a singular extension with a single +1
extension and no multicut or negative extension, and it was deleted later
(FI-91, commit `adb3d5d`). The SINGULAR toggle is refused by `__init__`.

**Tried before.** Twice. In the Python era, at search depth about 8, it read
null at min depth 8 and negative at min depth 6. In the C core (P-33, at depth
about 19) it was closed pre-A/B on matetrack and node count: the standard
depth-8 setting cost +57% nodes on the depth-11 bench and +25% at depth 16, and
the only setting that did not add nodes (min depth 14) lost 34 found mates on
matetrack, in two runs. No game screen was spent on the C version.

**Why a retry could differ.**

1. **Multicut and negative extension are the parts that save nodes.** The P-33
   build had neither, so it paid the full cost of the verification searches.
2. **More nodes per depth can still be a gain.** At a fixed node budget, the
   engines that use singular extensions trade nodes for better decisions.
   Sirius puts the whole package at ~81 STC and ~91 LTC.
3. **Matetrack tests mate finding**, which is one tactical skill. A loss there
   says singular extensions make mates harder to find in those positions. It
   does not say the engine plays worse.

**Elo.**

| Engine | Part | STC | LTC | Source |
|---|---|---|---|---|
| Sirius | whole package, ablation | ~81 | ~91 | elo_estimates.md |
| Simbelmyne | singular extension | +9.14 | n/a | release notes |
| Simbelmyne | double extension | +11.86 | n/a | release notes |
| Weiss | double extension | +11.52 ±7.15 | +11.18 ±6.84 | [`a15b415`](https://github.com/TerjeKir/weiss/commit/a15b415) |
| Weiss | multicut | +4.79 ±4.21 | +3.16 ±3.10 | [`728775e`](https://github.com/TerjeKir/weiss/commit/728775e) |
| Weiss | negative extension | +2.66 ±2.73 | +3.14 ±3.10 | [`d1dc0a0`](https://github.com/TerjeKir/weiss/commit/d1dc0a0) |
| Stash | negative extension | +2.66 | +2.05 | PR #171 |

Guess +10 to +30 for Pygin. Of all the ideas here, this one has the widest
range. The upside is large, and Pygin's two earlier attempts failed.

**Second pass (18.12.2026).** Hobbes measured the pieces: double +3.25,
negative +6.40 (PRs #83, #84), singular beta widened at ttPv nodes +5.28 STC /
+3.90 LTC (PR #227). Cinder's early steps read +6.75, +8.81, +6.29 and double
+4.82. Coda's PV- and correction-aware double margin +2.5 (`2a93ae9`), but a
straight port of another engine's rule first lost −12.5 until retuned.
A further step beyond Triumviratus's triple extension lost −13.61 ±9.47, and
Coda's triple was H0. Build
single, double and negative extension first; leave triple for later. JustBot
has no multicut and still reached 3749.

**Cost.** 1 to 2 days. The P-33 code is in git history at `b7a4dc5` as a
starting point. The excluded-move search needs its own TT handling; Stash
hashes the excluded move into the key, which avoids a separate path.

**Instrument.** `--nodes 1.75M` for the screen. Do not gate it on matetrack or
on bench node counts. Run matetrack only as a diagnostic, after the screen.

### 4.7 Keep histories across moves

**What.** Do not clear history tables between moves of the same game.

**Who.** All 22 keep at least some tables (matrix row 16). Simbelmyne removed
its aging with a non-regression test (bounds [-5, 0]) that read +6.85 ±6.05
([`7166638`](https://github.com/sroelants/simbelmyne/commit/7166638)), and
gained +2.96 ±2.36 by keeping countermoves
([`bb59a22`](https://github.com/sroelants/simbelmyne/commit/bb59a22)).

**Pygin now.** Zeroes main history, killers, counters and continuation history
at the start of every move
([csearch.c#L5322-L5330](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5322-L5330)).
HIST_KEEP (FI-12) halves main history instead of clearing it.

**Tried before.** HIST_KEEP read +1.74 ±15 on about 2,000 games, a flat null,
and is marked do-not-retry. It made the tree 12.8% cheaper at fixed depth and
gained nothing.

**Why a retry could differ.** The first test had only one table. Once
continuation and capture history exist, more of the ordering signal is lost at
every clear. And today's history is not used in LMR or pruning at all, so a
warm table could only change ordering. The history terms in 4.8 are where warm
tables pay in other engines. Run this after 4.2, 4.4 and 4.8, not before. Test
"keep everything" against "clear everything", not halving.

**Elo.** Guess +2 to +7.

**Second pass (18.12.2026).** None of the seven clears histories per move.
JustBot's switch to keeping them read +33.19 ±17.12 over 966 games, bundled
with two other changes, so it is not an ablation. Coda found stale histories
hurt only in its helper threads (`1bb2e62`), which does not apply to Pygin's
single-thread instrument.

**Cost.** 1 hour on top of the existing toggle.

**Instrument.** `--nodes 1.75M`.

### 4.8 History in LMR and in pruning margins

**What.** Use the move's history score in three places: reduce bad-history
quiets more and good-history quiets less in LMR; prune quiets whose history is
very negative at low depth; add history to the LMP and futility margins.

**Who.** History in LMR: 20 of 22 (row 19). History pruning: 18 of 22 (row
27). Examples: Stormphrax's history-adjusted LMP +4.50 / +1.72, futility +2.77
/ +3.82, history in the quiet SEE margin −1.02 / +4.12 (PR #355), capture
history in the capture SEE margin +3.08 / +6.48 (PR #269). Sirius's LMP with
history +6.20 / +6.22. PlentyChess history-adjusted LMP read +1.53 and +2.71
at LTC, but both runs stopped short of the SPRT bound.

**Pygin now.** Under the shipped defaults LMR has one adjustment, PV −1
([csearch.c#L5132-L5150](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5132-L5150)).
The same lines hold cut-node, ttPv, improving and history terms (CUTNODE_LMR,
TTPV_LMR, improving, LMR_HIST), all off. The history term reads the butterfly
table only and moves R by at most one ply. History pruning was built and
later deleted.

**Tried before.** CUTNODE_LMR + LMR_HIST 2048 screened at −1.51 ±12.4 over
3,000 games. CUTNODE_LMR alone read +2.43 (nodes) and +2.84 (timed) over 22,000
games and was never confirmable; its re-look under the net in the 31.08.2026
campaign stayed flat over 20,692 games and was called NULL. History-fed LMR
(LMR_HIST 512) was another null in that campaign. Q-01, FI-04, FI-23 were the
other history-refinement nulls.

**Why a retry could differ.** Today's history signal is weak. It comes from
one butterfly table, wiped each move, with a plain `depth*depth` bonus
([csearch.c#L2580-L2593](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L2580-L2593)).
In the other engines the LMR history term reads the sum of butterfly and
continuation history, from tables that are kept. So this item depends on
4.2 and 4.7, and should be re-screened after them. Weiss's history bonus
formula alone gained +23.19 / +14.72
([`2f7cb2e`](https://github.com/TerjeKir/weiss/commit/2f7cb2e)).

**Elo.** Guess +3 to +10 once the history tables are richer. Roughly zero
before that, as Pygin already measured.

**Second pass (18.12.2026).** The evidence splits. History in LMR is
supported: JustBot +7.35 (PR #100), Cinder +5.04 (`1c7d95a`). History in
pruning is not settled. Coda lost 7 to 9 Elo in three attempts at history
pruning of quiets and gained +3.0 by removing it (`269564e`). Cinder gained
+2.25 and +2.54 by taking history out of its futility and SEE margins
(`479d17b`, `6c44dad`). JustBot gained from the same terms: futility +6.33 /
+5.39 and SEE margin +8.20 / +5.00 (PRs #113, #186). Screen the LMR term
first and treat pruning by history as a separate screen with an open sign.

**Cost.** 4 to 8 hours per piece. LMR term first, history pruning second,
margins third, each its own screen.

**Instrument.** `--nodes 1.75M`.

### 4.9 Bucketed TT with small entries

**What.** Put several entries in one cache line, and pick which to replace by
depth and age. Shrink entries so more fit.

**Who.** 17 of 22 use buckets (row 35). Three 10-byte entries in 32 bytes is
the common layout (Alexandria, Ethereal, Halogen, Stormphrax, Viridithas and
others). Stockfish packs three 8-byte entries
([tt.cpp#L98-L109](https://github.com/official-stockfish/Stockfish/blob/feb944e2d7a5549e46a7fa741422e2729b4be706/src/tt.cpp#L98-L109)).
Stash uses four 16-byte entries in a 64-byte line
([tt.h#L25-L70](https://github.com/mhouppin/stash-bot/blob/0016be8723b1463be1c1ed7fef5b1bcbd7d4ec2c/src/include/tt.h#L25-L70)).

**Pygin now.** Direct-mapped, one 24-byte entry per index
([csearch.c#L2347-L2391](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L2347-L2391),
probe [L4672](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L4672)).
FI-115's dead-entry replacement shipped in v61 at +15.89 ±4.2, which shows the
replacement policy matters here.

**Tried before.** FI-20 was gated on the TT being saturated. It is now: at
192 MB and 1.4 s per move, hashfull is 833‰ at ply 8 and 1000 from ply 32.

**Elo.** Simbelmyne's shrink to 16-byte entries that never cross a cache
line gained +16.38 ±7.96 (PR #260). Guess +3 to +10 for Pygin, and more at long time controls where the
table fills.

**Second pass (18.12.2026).** Triumviratus moved from 2 x 24-byte entries
that crossed cache lines to 4 x 16-byte entries in one 64-byte line and
gained +6.30 ±5.06 over 5,365 games
([tt.h#L45](https://github.com/Tors3/Triumviratus/blob/36615aa8e976fdf6d152fc1b508e49dbbd28840c/source/tt.h#L45)).
That is the closest case to Pygin's 1 x 24-byte entry. Cinder's buckets of 3
read +3.08 (`2ee89e7`, 8 MB hash). JustBot's clustered TT read +10.38 (PR #33,
early; the PR also changed the replacement rule).

**Cost.** About a day: new entry layout, cluster probe, replacement rule, and
the FI-115 policy carried over.

**Instrument.** Timed. The gain is fewer misses at a given memory size, and
probing a cluster costs a few cycles.

### 4.10 Modern pruning margins and the improving flag

**What.** Several small changes to the existing pruning, each its own screen:

1. **Improving flag** (static eval better than two plies ago) in RFP, LMP and
   futility.
2. **RFP to a greater depth.** Most engines prune to depth 7 to 12 with a
   margin of about 50 to 90 cp per ply (row 23).
3. **LMP from a formula.** Stash uses `(70 + 7*d²)/16` when improving and
   `(13 + 4*d²)/16` when not, to depth 10.
4. **Futility on the LMR-reduced depth**, to about depth 8 to 12, with margins
   around `140 + 135*lmrDepth` (Sirius).
5. **SEE pruning of quiets** at a threshold that scales with depth (row 30).
   Simbelmyne prunes quiets with SEE below `-40*depth`.

**Pygin now.** RFP `80*(depth - improving)`, depth ≤ 6
([csearch.c#L4833](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L4833)),
with improving fixed at 0 at the first pass (IMPROVING is on since v68, see
the status table in section 1). LMP is a table of 6/10/14 for depths 1 to 3
([csearch.c#L5040](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5040)).
Futility at depth 1 only, margin 150. SEE pruning covers bad captures only
([csearch.c#L5091](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5091));
the quiet version (SEE_PRUNE) was deleted.

**Tried before.** P-04 (improving) was a dead null at v34 (+0.38). Its
re-test under the net was blocked in the 31.08.2026 campaign by two confirmed
defects in the improving code (shim `engine_p2_improving`, commit `0a128b1`),
so fix those first. (Both were fixed later: IMPROVING shipped in v68.) Many
margin sweeps were null in the Python and early C eras.

**Why a retry could differ.** Most of those measurements predate the net. A
net's static eval is closer to the search result, so a margin that was unsafe
on the hand-crafted eval may be safe now, and RFP/futility at depth 7+ prune
nothing if the margin is set for a worse eval. Correction history (4.5) makes
the eval more trustworthy still, so these screens belong after it.

**Elo.** Stash's LMP formula +2.99 / +4.10
([`240ff0f`](https://github.com/mhouppin/stash-bot/commit/240ff0f)). Sirius
ablation: RFP ~88, improving ~31, LMP ~23, futility ~1, SEE pruning ~5. Guess
+5 to +15 in total over three or four screens.

**Second pass (18.12.2026).** JustBot's improving terms in RFP, LMP and
NMP read +18.50, +20.29 and +15.71 while the engine was weak (PRs #38 to #40).
Cinder: treating in-check nodes as not improving +5.72 (`0fef9e2`, at 1+0.01). Triumviratus
scales LMP by a continuous improvement slope instead of a yes/no flag: +4.59
±2.79 (SPRT [-1, 2], an 8.1 change, not in the rated 8.0).

**Cost.** 2 to 4 hours each.

**Instrument.** `--nodes 1.75M`.

### 4.11 Null-move pruning: cut nodes only, eval gate, larger reduction

**What.** Try null move only at expected cut nodes, only when the static eval
is also at or above beta, and use a larger depth term in R.

**Who.** Stash: cut-node only, `eval >= beta + 30 && eval >= static_eval`,
`R = (855 + 61*depth)/256 + min((eval - beta)/111, 5)`
([search.c#L940-L947](https://github.com/mhouppin/stash-bot/blob/0016be8723b1463be1c1ed7fef5b1bcbd7d4ec2c/src/sources/search.c#L940-L947)).
Its cut-node-only change gained +9.74 / +2.99
([`e1381ca`](https://github.com/mhouppin/stash-bot/commit/e1381ca)).

**Pygin now.** Depth ≥ 3, `R = 2 + depth/6 + min((eval - beta)/200, 2)`, no
null after null, fail-soft
([csearch.c#L4845-L4913](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L4845-L4913)).
negamax already passes a `cutnode` flag (FI-103), so the cut-node gate needs
no new plumbing. NULL_DIV 5 and 7 have been screened before.

**Elo.** Guess +2 to +6.

**Second pass (18.12.2026).** Mixed on the cut-node gate. Cinder's
cut-node-only NMP read +4.98 (`fdd96fb`, at 1+0.01) and JustBot is cut-node only. Coda
went the other way: allowing null move at all non-PV nodes gained +1.1 ±0.9
(`04f2510`), and Hobbes has no cut-node gate. The eval term in R has better
support: Hobbes +13.05 (PR #201).

**Cost.** 1 to 2 hours.

**Instrument.** `--nodes 1.75M`.

### 4.12 Hindsight depth adjustment

**What.** If the parent reduced this node heavily and the static evals of
parent and child show the move was better than expected, add a ply back. If
both evals say the position is quiet and good for the side to move, take one
more ply off.

**Who.** Stormphrax: `+1` if the parent reduction ≥ 3 and the two evals sum to
≤ 0; `−1` if the parent reduction ≥ 2 and the sum ≥ 202
([search.cpp#L828-L838](https://github.com/Ciekce/Stormphrax/blob/8b52d1a76ce6a43aaf6ae55f432a30ac7039de1f/src/search.cpp#L828-L838)).
Also Stockfish, Berserk, PlentyChess, Reckless, Alexandria, Integral,
Viridithas, Clover, Halogen: 10 of 22 (row 33). The other 12, Obsidian and
Ethereal included, do without it.

**Pygin now.** None. The parent's reduction is not stored on the search stack.

**Elo.** Stormphrax +4.33 / +11.92
([`46d71a1`](https://github.com/Ciekce/Stormphrax/commit/46d71a1), PR #253;
the patch also extended heavily reduced moves when the parent was in check) and
+1.73 / +3.44 (`0e5c6b5`). Alexandria +1.42 / +2.79. Integral +2.70 / +1.48.
Guess +2 to +6.

**Second pass (18.12.2026).** Hobbes's extension +7.87 and reduction +4.84
(PRs #103, #104, early); JustBot's extension +3.78 and reduction +2.35 STC /
+3.93 LTC (PRs #144, #117); Coda +1.6 for a re-derived gate (`5301c01`). Both
Hobbes and JustBot keep the parent's reduction on the search stack in 1/1024
ply.

**Cost.** 2 hours.

**Instrument.** `--nodes 1.75M`.

### 4.13 Threat-indexed main history

**What.** Index the butterfly history by whether the from square and the to
square are attacked by the opponent. Moving a piece out of an attack and
moving into one get separate scores.

**Who.** 15 of 22 (row 15). Sirius indexes main and capture history this way
([history.h#L112-L122](https://github.com/mcthouacbb/Sirius/blob/c2abbc5772ce341a7284d1bf9f72ae8ad9a713fb/Sirius/src/history.h#L112-L122)).

**Pygin now.** `[colour][from*64+to]`
([csearch.c#L2580](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L2580)).
The opponent's attack map is needed; check whether the move generator already
has it at the node.

**Elo.** Simbelmyne +6.70. Caissa +5.9 (a 1.12.1 vs 1.12 version match, not
an isolated test). Halogen's first version +2.92 / +1.51 (PR #576) and the
refinement to all threats on both squares +5.15 ±2.98 (PR #699). Guess +3 to +6.

**Second pass (18.12.2026).** Cinder +10.16 (`e9d4e9c`, early, at
1+0.01); Hobbes +4.72 (PR #86, early). Six of the seven added engines have it.
Triumviratus tried threat tables and retired them, without an isolated number.

**Cost.** 4 hours, more if the attack map has to be computed.

**Instrument.** `--nodes 1.75M` if the attack map is free, timed otherwise.

### 4.14 More correction tables

After 4.5 passes, each of these is a separate screen:

| Table | Engines | Elo seen | Source |
|---|---|---|---|
| Continuation correction, plies 2 and 4 | 16 of 22 | Weiss first table +1.79 / +1.72, its plies 6-7 step +3.29 / +3.95; Obsidian +2.82 | [`3f9eb09`](https://github.com/TerjeKir/weiss/commit/3f9eb09), [`938d494`](https://github.com/TerjeKir/weiss/commit/938d494), [`a5219f6`](https://github.com/gab8192/Obsidian/commit/a5219f6) |
| Minor-piece key | 8 of 22 have minor and/or major | Stash +3.07 / +4.45 | [`ba73642`](https://github.com/mhouppin/stash-bot/commit/ba73642) |
| Major-piece key | (same 8) | Stash +3.82 / +2.22 | [`ea9fd72`](https://github.com/mhouppin/stash-bot/commit/ea9fd72) |
| Correction size as "complexity" in LMR and margins | SF, Reckless, Obsidian, Sirius, Cinder, JustBot, Gaia | Cinder RFP +2.16, LMR +2.08; JustBot LMR +1.85 | Cinder `b3c16a3`, `37b509b`; JustBot PR #165 |

**Second pass (18.12.2026).** The added engines lean against more tables.
Triumviratus closed its pawn-king and pair-keyed tables as losses, and Coda's
minor-piece table was H0 at −3.1 ±2.8 (`59af0b6`). Hobbes's minor plus major
read +2.67 while the engine was young, and a later removal test was neutral.
Coda's continuation-correction pair read +3.3 untuned and dropped to −0.3
after a retune (`66c1699`, `6113747`).

Guess +0 to +3 each. `--nodes 1.75M`.

### 4.15 Fail-high score blending

**What.** When a node fails high, return a score pulled toward beta rather
than the raw best score. The same trick appears in RFP, where Simbelmyne and
Obsidian return `(eval + beta)/2` instead of the eval.

**Who.** 15 of 22 (row 34). Integral blends the main-search fail-high as
`(best*depth + beta)/(depth + 1)`.

**Pygin now.** RFP returns `prune_eval`
([csearch.c#L4833-L4834](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L4833-L4834)).
The main search returns the best score.

**Elo.** Integral +7.57 / +2.04 (`eb531267`). Guess +2 to +6.

**Second pass (18.12.2026).** More support than the first pass found.
pawnocchio +5.29 in the main search (`940a4d4`), +2.92 in ProbCut and +1.50 in
qsearch. Cinder +6.11 for pulling the RFP score toward beta (`1e7e54d`) and
+3.15 for the depth blend (`de701b5`). JustBot +7.87 for the RFP blend
(PR #94) and +5.14 at the stand-pat (PR #181).

**Cost.** 1 hour.

**Instrument.** `--nodes 1.75M`.

### 4.16 SPSA tuning of the search constants

**What.** Tune all search margins and reductions together with SPSA, on
thousands of games, after the features above have settled.

**Who.** Most of the top engines. Simbelmyne gained +37.9 ±12 and +66.6 ±13.6
from two tuning rounds while its search was young (v1.7.0). Reckless tunes its
SMP parameters this way (+3.56).

**Pygin now.** Constants come from one-at-a-time screens and the v64 bundle.

**Why late.** Every new feature changes the best constants. Tuning before 4.3
to 4.13 land would be thrown away. And the house rule says tune on one machine,
in one round, not in fine-delta passes that overfit.

**Elo.** Guess +10 to +30 for a first round after the backlog settles.

**Second pass (18.12.2026).** Hobbes and JustBot both show first rounds
worth +7 to +20 and later rounds +2 to +4 at LTC. Cinder kept gaining when it
retuned at 40+0.4 after tuning at 1+0.01 (+5.53, `76505b8`). In Triumviratus,
a block of 24 constants tuned at 8+0.08 lost −7.7 ±6.3 at 20+0.2
and −10.2 on a second machine. A short-TC tune has to pass the 50+0.5 confirm
before it ships.

**Cost.** Box-heavy: tens of thousands of games. Building the SPSA driver is
1 to 2 days if one does not exist.

**Instrument.** Short time control for the tune itself, timed confirm after.

### 4.17 Smaller items worth a line each

| Idea | Who | Elo seen | Pygin now | Guess |
|---|---|---|---|---|
| Use the TT move's history bonus on a TT cutoff | Weiss, Stash, JustBot | Weiss +1.83 / +1.17 (`1eadc03`); JustBot +1.59 (PR #149) | not done | +1 to +2 |
| Clear next ply's killers on node entry | Simbelmyne, Hobbes, Gaia | Simbelmyne +10.90 ±6.45 (PR #239); Hobbes +1.72 (PR #260) | killers wiped per move | +1 to +4 |
| Prior-countermove bonus on fail-low | Halogen, Reckless, Hobbes, JustBot, Coda | Halogen +6.36 / +2.65 (`6a45c42`); JustBot +3.94 (PR #145); Coda +1.2 (`b8c1d7a`) | not done | +1 to +4 |
| Quiet malus that shrinks with move index | Reckless, JustBot | Reckless +4.67 / +5.18 (`5e669a6`); JustBot +3.42 / +2.45 (PR #203); Cinder's version +0.22 ±1.37 (`c56398d`) | flat malus to all tried quiets | +0 to +3 |
| TT score replaces eval when the bound allows | Sirius ~8, Weiss | ablation | done (`prune_eval = tt_sh_val`) | already in |
| Write the static eval to the TT as soon as it is computed | Hobbes, JustBot | Hobbes +12.17 ±5.46 (PR #241); JustBot +4.66 STC, +5.30 LTC (PR #128). Hobbes PR #232 (+4.67) was the plain eval store Pygin already has | eval stored only when the node finishes ([csearch.c#L5286](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5286)) | +1 to +4, more with QS_NNUE |
| Update the previous move's history from the eval swing | Hobbes, JustBot, Gaia, pawnocchio | JustBot +8.44 at 40+0.4 (PR #196); Hobbes +1.63 (PR #141) | not done | +1 to +4 |
| Skip LMP and futility for moves that give a direct check; LMR term for them | JustBot | futility guard +7.55 (PR #59), LMP guard +2.18 (PR #60); PR #155 (+7.33 / +5.51) bundles the check term with two other LMR terms | futility already exempts every check; LMR never reduces a checking move and the check extension adds a ply; LMP does not exempt checks ([csearch.c#L5065-L5080](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/csearch.c#L5065-L5080)) | +1 to +4 |
| Raise the best score to the futility value when futility prunes | JustBot | +7.85 / +2.18 (PR #202) | pruned move leaves `best` unchanged | +1 to +2 |
| Extra time when the opponent does not play the expected reply | Triumviratus, Coda | Triumviratus +6.23 ±6.75 at 40+0.4, neutral at 16+0.16 | not done | +0 to +4, timed only |
| Remove the check extension | JustBot, Cinder | JustBot +9.96 ±4.46 (PR #99); Cinder +5.60 ±3.25 at 1+0.01 (`b5868fc`) | on, budget 5 per line; P-01 measured +6.81 ±6.8 in the hand-crafted era | screen with `CHECK_EXT_BUDGET = 0`, no build |
| Re-search one ply deeper or shallower after a reduced fail-high | JustBot | +7.29 STC, +3.67 LTC (PR #194) | re-search at the full depth | +1 to +3 |
| Use the singular search score in multicut | Hobbes | +5.36 STC, +4.62 LTC (PR #454) | returns `sbeta` | +1 to +3 |
| Store a TT entry when ProbCut cuts | JustBot | +4.32 ±2.69 (PR #169) | ProbCut returns with no store | +0 to +2 |
| Reuse the outer eval in the singular exclusion search | JustBot | +4.53 ±2.76 (PR #103, bundled) | the excluded node misses the TT and runs the net again | +0 to +2, timed |

Port specs for the early eval write, the eval-swing history, the direct-check
LMP guard and the futility best score are in
[engine_survey_ports.md](engine_survey_ports.md), with more measured items
from the last 200 Hobbes and JustBot commits.

## 5. Net ideas

Pygin's net is small: 6144 king-bucketed inputs (8 buckets, horizontal
mirror) plus 16 aggregate threat scalars, 384 per perspective since v71 (256
before), a 784 -> 16 -> 32 -> 1 tail, one output, CReLU, QA 127 / QB 64, 4.7 MB.
The 256-wide net cost about 28% of NPS. H=512 was rejected at −33.92 ±8.1
(b89654b): worse validation loss and −12.4% NPS.

Two facts matter here. First, a small net alone does not hold Pygin back:
Frozenight (~0.6 MB) is rated 3361, level with v70's placement of ~3352, and
Svart (0.8 MB) is rated 3255.
Second, most of the top tier has threat inputs and 1024 widths, and every
engine there trained on billions of positions. JustBot reached 3749 with no
threat or pawn-pair inputs, on a 16-bucket 768-input net of about 25 MB.
For Pygin's data side, see private notes.

Each net idea needs a trained net before it can be screened. All net changes
move NPS, so all of them are screened timed.

### N1. Output buckets by material

**What.** Several output heads, picked by piece count, so the endgame and
middlegame get separate final weights.

**Who.** 13 of 18 NNUE engines (row 48). Most use 8 buckets by
`(pieces - 2)/4`; Frozenight uses 16 by material; Caissa uses 16 full
subnets.

**Pygin now.** One output.

**Elo.** No isolated output-bucket test was found. Caissa's switch to 16
multi-layer subnets read +18.21 / +20.58 (STC / LTC, `7d820a9`), but that
change also added the hidden layers. Frozenight's 6.0 jump of about +300
mixed this with a width change, so it cannot be split either. Guess +2 to
+10.

**Size and NPS.** Only the tail grows: 7 extra tails of 528x32 + 32x32 + 32
weights add well under 200 KB. The bucket choice is a popcount. NPS cost near zero.

**Cost.** Trainer change plus inference change, a day, plus one training run.

**Rank.** Sixth among the net ideas. It is cheap at inference and nearly
every engine uses it, but no engine history isolates its gain.

### N2. Pairwise or squared activation at the accumulator

**What.** Replace CReLU on the accumulator. Pairwise multiplies the clipped
first half of the accumulator by the clipped second half, which halves the
width fed to L1. SCReLU squares the clipped value.

**Who.** Pairwise: 11 of 18 (row 49). SCReLU: Starzix, Clover, Frozenight.

**Pygin now.** Clamp-then-shift CReLU.

**Elo.** Svart measured SCReLU on its single-layer net at −0.22 ±3.64, so it is
not free. Frozenight's SCReLU came with the width change. No clean pairwise
number was found.

**Size and NPS.** Pairwise makes L1 half as wide, so L1 gets cheaper at equal
accumulator width; the multiply itself costs a little. With H=256 the tail input would drop from 528
to 272.

**Cost.** Trainer and inference, 1 to 2 days, plus one training run.

**Note.** Pairwise at H=512 is the natural way to retry the width increase:
the L1 input stays at 512 + 16, about the same as today's tail.

### N3. Dual activation after L1

**What.** Feed L2 with both the clipped value and the clipped square of each
L1 output.

**Who.** Stockfish, Berserk, Stormphrax, Halogen, PlentyChess.

**Elo.** Stormphrax +6.20 / +12.05. pawnocchio +6.27 ±3.29 at 40+0.4
(`c91fce7`). Hobbes +9.51 for its dual-activation net step (net history file).

**Size and NPS.** Doubles the L2 input from 32 to 64; tiny.

**Cost.** Trainer and inference, half a day, plus a training run.

### N4. Accumulator refresh cache (Finny table)

**What.** Keep, per king bucket and mirror state, the last accumulator and the
board it was computed for. On a king move that changes bucket, update from the
cached accumulator by the piece difference instead of recomputing from
scratch.

**Who.** Ethereal, Koivisto, Seer and most of the top engines.

**Pygin now.** A king move refreshes the mover's perspective from scratch
([NNUE/nnue.c#L356](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/NNUE/nnue.c#L356)).

**Elo.** Ethereal +8.60 STC. Seer's king-square reset cache +10.67 / +5.79
(`7d3da06`). Koivisto +8.86 ±8.83. Second pass: Cinder +9.94 at 1+0.01
(`e8cb4e3`), Hobbes +13.60 at 5+0.05 (PR #100, early), JustBot +2.74
(PR #101). Speed gains like these read larger at very short time controls. For Pygin the gain is smaller than for
1024-wide nets, because a refresh at H=256 is cheaper. Guess +1 to +4, and
more if QS_NNUE ships.

**Cost.** Half a day to a day, no training. Node-exact, so verify with the
bench signature.

**Instrument.** Timed, plus `bench/nps13.py` pinned on an idle box first.

### N5. More king buckets

**What.** More input buckets by king square.

**Who.** 10 to 32 is typical (row 43). Alexandria went from 16 to 32 (PR #639,
`829daf4`).

**Pygin now.** 8 buckets: two each on ranks 1 to 3, one on rank 4, one for
ranks 5 to 8, after the horizontal mirror
([NNUE/nnue.c#L150-L152](https://github.com/IchNukeDichWeg/Pygin/blob/89e4fa65e595f7fc2f3257c0c3daac892a40a4a0/NNUE/nnue.c#L150-L152)).

**Size and NPS.** FT size scales with the bucket count: 16 buckets at H=256 is
about 6.3 MB. NPS cost is a slightly worse cache footprint and more refreshes,
which N4 offsets.

**Elo.** Alexandria's 16 to 32 step, measured alone: +17.96 ±5.85 STC,
+10.58 ±4.33 LTC (PR #639). JustBot's step to 16 buckets +8.01 at 40+0.4
(PR #187) on a plain 768-input net, and Cinder's 32 buckets +6.04
(`728ac17`). Guess +2 to +8 for Pygin, and it needs more data
per bucket.

### N6. A single-layer net

**What.** Drop the 32-32 tail and go straight from the accumulator to the
output, with output buckets.

**Who.** Starzix (1536, rated 3728), Clover (1280, 3726), Koivisto (512,
3682), Frozenight, Svart. Those three ratings are 8-CPU Blitz entries.

**Why consider it.** The tail is a fixed cost per eval. A single layer at
H=384 or 512 with SCReLU and 8 output buckets would cost roughly what today's
net costs (not measured), and it is the recipe that took Frozenight to 3361.

**Elo.** The second pass found the opposite move measured. JustBot went from
a single layer to 16-32-1 and gained +5.90 at 8+0.08 and +14.79 ±5.30 at
40+0.4 (PR #177). Hobbes made the same move: +42.56 ±11.55 at fixed nodes and
+9.03 ±4.72 at 8+0.08 (net hobbes-39). Pygin already has a tail, so
this idea is moved to [section 6](#6-things-not-worth-a-slot).

### N7. Threat inputs

**What.** One input per (attacking piece, attacked piece, squares) pair, with
some pairs excluded, about 60,000 features, int8 weights, updated
incrementally alongside the piece-square features.

**Who.** Stockfish, PlentyChess, Reckless, Alexandria, Integral, Viridithas,
Stormphrax, Halogen, and Berserk and Caissa at HEAD (row 44).

**Pygin now.** 16 aggregate threat scalars past the accumulator (T16), which is
a much weaker version of the same signal.

**Elo.**

| Engine | Change | STC | LTC | Source |
|---|---|---|---|---|
| Alexandria | threat inputs | +15.53 ±5.50 | +13.43 ±4.96 | `8989ede` |
| Integral | threat inputs | n/a | +24.43 | PR #243 |
| Viridithas | threat inputs | +2.98 ±2.09 | +5.38 ±2.97 | PR #425 (+27.43 at 25k nodes) |
| Reckless | threat inputs | +4.23 ±2.67 | +6.90 ±3.45 | PR #608 (+53.39 at fixed nodes) |
| Stormphrax | threat inputs | n/a | +9.85 | PR #293 |
| Cinder | threat inputs | n/a | +32.87 ±7.97 | `75cfd38` |
| Hobbes | threat inputs (width cut to 512 at the same time) | n/a | +23.66 ±7.67 | PR #403 (+35.77 at 20k nodes) |

Reckless measured +53 at fixed nodes but only +4 to +7 timed, and Viridithas
+27 at fixed nodes but +3 to +5 timed, because the inputs are expensive. The
same gap shows for width: Hobbes's step from 768 to 1024 read +25.98 at 20k
nodes and +3.57 ±2.34 at 40+0.4. For Pygin, net changes must be screened
timed.

**Size and NPS.** At H=256, 60,000 int8 threat weights add about 15 MB. The
update cost per move is several features rather than two or three. Expect a
large NPS hit until the incremental update is tuned.

**Cost.** The largest item in this document: feature generation, incremental
updates, trainer support, data. Weeks.

### N8. Pawn-pair inputs

**What.** One input for each pair of pawns on the same or adjacent files,
4,560 features.

**Who.** Stockfish, PlentyChess, Alexandria, Integral, Viridithas, Stormphrax,
Berserk at HEAD.

**Elo.** Alexandria +12.78 / +13.50. Integral +6.63 / +7.22 (`ea3f60ba`).
Second pass: pawnocchio +30.32 ±7.48 at 40+0.4 on a 768-wide net (`8069d01`),
Hobbes +21.06 (net history file), Coda +4.6 STC / +8.2 LTC (`892f94d`),
Cinder +3.92 (`78fb837`).

**Size and NPS.** About 1.2 MB at H=256 in int8. Pawn moves update a handful of
features.

**Cost.** Smaller than N7 and a good first step toward it: the same incremental
machinery on a small feature set. 2 to 4 days plus training.

**Status (23.12.2026): CONFIRMED in a bundle.** Together with TT_CUT_BONUS and
KILLER_CLEAR the first trained pairs net gained +4.45 ±3.9 over v70 in a fixed
10,000 games at 50+0.5. Its own share was not measured. Before that, the first trained pairs
net passed the timed 10+0.1 screen against v70: +8.27 ±4.9 over 7,729 games
(stopped early), LLR +2.947. Pygin keeps only the reachable
pairs, 1,536 rows instead of 4,560 (786 KB in int16 at H=256). Measured
price on the Mac: -10.6% to -11.1% NPS with a node-identical zero-pair net.
On x86 (EPYC 7R32) the trained net is about 8% slower.
Details in NNUE/README.md.

### N9. Training changes seen in other engines

These are things other engines do in training. Whether and how they apply to
Pygin's pipeline is for the trainer owner to judge.

| Practice | Engines | Elo seen |
|---|---|---|
| A final stage at a high result (WDL) weight | Berserk, Halogen, PlentyChess, Ethereal | Berserk game-result fine-tune +11.67 (`bc1f4ba`); Ethereal 100%-WDL retrain +42.67 / +35.63 (`8ab733e`) |
| Two-stage WDL schedule, low then high | Halogen (0 -> 0.7, then 1.0), PlentyChess (0.15 -> 0.6, then 1.0) | not isolated |
| Data filtered for piece-count balance and eval/result disagreement | Halogen | not isolated |
| Factorised king-bucket weights in training | Integral, Stormphrax | not isolated |
| Retrain at full WDL weight | pawnocchio | +4.16 ±2.57 (`27108fa`) |
| Train on scores only (WDL weight 0) | Cinder | +8.10 ±3.82 (`5d6531f`), the opposite direction to the rows above |

Ideas that concern Pygin's own training data source: see private notes.

### Net ideas, ranked

| Rank | Idea | Guess | Build | Instrument |
|---|---|---|---|---|
| 1 | N4 refresh cache | +1 to +4 | 1 day, no training | timed |
| 2 | N8 pawn pairs | +5 to +15 | 4 days + 1 run | timed |
| 3 | N9 high-WDL final stage | +0 to +15, sign open | hours + 1 run | timed |
| 4 | N5 more king buckets | +2 to +8 | 1 day + 1 run | timed |
| 5 | N3 dual activation | +2 to +8 | half a day + 1 run | timed |
| 6 | N1 output buckets | +2 to +10 | 1 day + 1 run | timed |
| 7 | N2 pairwise (then retry H=512) | +0 to +10 | 2 days + 1 run | timed |
| 8 | N7 threat inputs | +5 to +20 | weeks | timed |

Every row except N4 costs one training run, and that run costs more than the
build, so ranks 2 to 7 mostly follow the evidence. Pawn pairs moved up in the
second pass: six engines measured them, one on a 768-wide net at +30 LTC.
N6 (single layer) moved to section 6.

## 6. Things not worth a slot

| Idea | Why not |
|---|---|
| Lazy SMP improvements | The house instruments run one thread per engine. CCRL lists multi-CPU entries for many top engines (see the engine table), but Pygin's question is single-thread strength first. |
| Razoring | Pygin has it built and off; the Sirius ablation puts it at ~6 and Stash's "trimmed" version at +4.62 / +2.47. Behind everything above. |
| ProbCut changes | Pygin has ProbCut. Sirius ablation ~3. |
| Fractional depth (PlentyChess) | Every PR is about +1.4. A large refactor for many small steps. |
| ttPv in LMR alone | TTPV_LMR screened −0.69 ±15.2 with its pair; worth a look only after 4.8 and 4.9. |
| History halving instead of keeping | Already measured flat (FI-12). Test full keeping (4.7). |
| A single-layer net (N6) | JustBot and Hobbes both moved the other way, from a single layer to 16-32-1; JustBot measured +14.79 ±5.30 at 40+0.4 for it. Pygin already has a tail. |

## 7. Method and limits

**Engine selection.** Read the CCRL Blitz list (05.12.2026, 285 engines at
3000+) and the 40/15 list (08.12.2026, 308 at 3000+), kept the open-source
ones, and read in depth the top engines plus the ones closest to Pygin.
Halogen is on both lists (16.0.0: Blitz 3722, 40/15 3625). The first pass
(12.2026) read 22 engines. A second pass on 18.12.2026 read the seven
open-source engines rated above 3740 on the Blitz list that the first pass
skipped: Triumviratus, Gaia, Coda, Cinder, pawnocchio, Hobbes and JustBot.
For each it checked first whether the engine is derived from another one.

**Reading.** Each repo was cloned with `git clone --depth 1` (plus a blobless
clone for commit history), read only, never built or run. Elo numbers come
from commit messages, pull request bodies and release notes. Each engine tests
on its own OpenBench instance at its own time controls, usually 8+0.08 STC and
40+0.4 LTC.

**Commits read.**

| Engine | Repository | Commit |
|---|---|---|
| Stockfish | official-stockfish/Stockfish | `feb944e2d7a5549e46a7fa741422e2729b4be706` |
| Obsidian | gab8192/Obsidian | `720614a61ed6201037516d555f0bd2f7e5aeae3c` |
| Berserk | jhonnold/berserk | `3e3c96b742df1376ae9366bf83dbf2fcd057731c` |
| PlentyChess | Yoshie2000/PlentyChess | `6e2cfc704274e95a3995b7054f40b67357edfa1c` |
| Reckless | codedeliveryservice/Reckless | `8d7d1dd88eef69182b16fc10cfda0fc1daabac75` |
| Alexandria | PGG106/Alexandria | `bae807951c869143cd95d6b064fae79383d79818` |
| Integral | aronpetko/integral | `f8ad0c41a64365e63b994e0a7b92eed28ccd6e88` |
| Caissa | Witek902/Caissa | `f5b4b272b842961a3262ac50973a492d7e279874` |
| Viridithas | cosmobobak/viridithas | `976673b05b5cad6197be31120371174ee4e676be` |
| Stormphrax | Ciekce/Stormphrax | `8b52d1a76ce6a43aaf6ae55f432a30ac7039de1f` |
| Starzix | zzzzz151/Starzix | `2a1577fb153adeb1d251b41417cbd3c54a885d9a` |
| Clover | lucametehau/CloverEngine | `e647926a8f23b6b93f7f27c01cb6f686909ec482` |
| Ethereal | AndyGrant/Ethereal | `0e47e9b67f345c75eb965d9fb3e2493b6a11d09a` |
| Halogen | KierenP/Halogen | `fe9b4dafc7d8eb79259073f08215128ab04f9c23` |
| Koivisto | Luecx/Koivisto | `6de225ad856d35c365ec5dd5789351ba1374bf59` |
| Seer | connormcmonigle/seer-nnue | `8c7c0c9d5b4ab553b5219dd9c4f3ec33bd0b2e26` |
| Sirius | mcthouacbb/Sirius | `c2abbc5772ce341a7284d1bf9f72ae8ad9a713fb` |
| Weiss | TerjeKir/weiss | `c735b8f3d2ddb0cdf42b135a5fb42e21c01f7a3d` |
| Stash | mhouppin/stash-bot | `0016be8723b1463be1c1ed7fef5b1bcbd7d4ec2c` |
| Svart | 1337crisis/svart | tag v6.0.0, `f7fd183fca312b06a5cbe76a9a10f8dae664b4f6` |
| Simbelmyne | sroelants/simbelmyne | tag v1.10.0, `025efdbac0181f803725a84b5a6b37ca20590240` |
| Frozenight | MinusKelvin/frozenight | tag v6.0.0, `1b898916871c694b4d81326049ef3e258c7f0553` |
| Triumviratus | Tors3/Triumviratus | `36615aa8e976fdf6d152fc1b508e49dbbd28840c` |
| Gaia | jromang/gaiachess | `a0dcf9470d8fa73d3df70a3cea71e01f35cba52a` |
| Coda | adamtwiss/coda | `266fd7aff47318b3e6591d719f2c8005ae1b557e` |
| Cinder | brunocodutra/cinder | `6c794f895e3c5a0ce04e39cbfc99ea9aea6104a6` |
| pawnocchio | JonathanHallstrom/pawnocchio | `bd860905d38bcf4293d66845ad79ce21764abc40` (code equal to tag v2.0.1) |
| Hobbes | kelseyde/hobbes-chess-engine | `e413e294a56184a8a969b01da1f44252e10af40c` |
| JustBot | HasanFakih21/JustBot | `81e75bce99ae3e212cfa09f5f08d4f82078bbd0a` |

**Limits.**

- Commit hashes in the Elo tables are short hashes from the engines' own
  histories. A second pass (18.12.2026) checked the Elo numbers in sections 4
  and 5 against the commit, pull request or release they cite, and corrected
  15 that were wrong or misattributed. Not checked: 4.1, the 4.10 text, and
  the non-Simbelmyne text of 4.9.
- Matrix cells come from the per-engine reading notes. Rows 2, 8-13, 16, 19,
  20, 33, 35 and 39 were re-checked against the source for all 22 engines on
  18.12.2026; the other rows were sampled.
- Row 13 counts the plies a history is updated at. Integral, Obsidian and
  Berserk update ply 6 but read only plies 1, 2 and 4 in move ordering.
- Several rated builds are older than the code read (see the matrix notes).
  Weiss 2.0 and Starzix 6.0 differ the most.
- The Elo guesses for Pygin are guesses. Nothing here was run. For the items
  that move NPS, the house calibration (about 1.16 Elo per 1% NPS) prices the
  cost once `bench/nps13.py` has measured it.
- Integral has no license file. Nothing from any engine is copied here;
  formulas and identifiers are quoted only to say what the engines compute.

## 8. Appendix: open-source engines rated 3000+ on CCRL

344 distinct engines are rated 3000+ on at least one of the two lists. 240 are listed below as open source; 90 could not be classified and 14 are closed. "(?)" marks an engine whose open-source status or license was not checked against its repository. The list was built from the CCRL engine pages and the GitHub API; no source was read for engines outside section 2.

**Second pass (18.12.2026).** The unclassified engines and the "(?)" rows
were checked against GitHub, the CCRL engine pages and author homepages:

- Of the 90 not classified below, 23 turned out to have public source:
  Peras, Sturddle, Jackal, Erebus, Pea, Dolphin, Fizbo, Myrddin, Demolito,
  Hyperia, Hannibal, ChandraChess, Priessnitz, Sloth, Thom, Weak, Leaf,
  Chess-3, Zevra and Crafty (a repository whose tags or README match the CCRL
  version), CuckooChess (only a third-party copy of an older version), and
  Senpai and MagicTree (source on the author's homepage, no repository).
  Hyperia, ChandraChess, Thom and Crafty publish source without a licence
  grant. 9 are closed (Ynode, Cheng, Isa, Slate, Lavi, Orion, Caligula,
  Tornado, Ares). The other 58 stay unknown.
- A third check of the 58 (searching GitHub by name, without "chess" in the
  query) found 11 more with source for the CCRL version: clrsrc,
  SSSimpler, CeylonDemon, Nullstar, Aestra and EXchess (GPL), Dragon of MORS
  (AGPL-3.0), Dog (MIT), ShakeyBot and Colossus (no licence), and Expositor
  (public once, the repository is now gone). DanaSah, Critter, Strelka,
  Andscacs and Mythos have source only for older versions or as third-party
  copies. Toga IV (Toga II plus a third-party NNUE eval) and Bouquet (IvanHoe
  line) are derivatives with no confirmed source. About 30 names were not
  searched; 42 stay unknown.
- The 13 "(?)" rows: Allie, Elixir, Tucano, Uralochka, Stash, Nemorino and
  Protector are GPL-3.0, akimbo is MIT, PasKnight is MPL-2.0, Gull and Roc
  are public domain by their project metadata, and Integral and Booot have no
  licence file.
- None of the 232 GitHub repositories in the table is a GitHub fork of
  another engine. By their own descriptions, Horsie is a port of Lizard,
  Vault derives from Stash, and Rodent V builds on a port of Sungorus. Code
  copied by hand would not show in this check.

| Engine | Best Blitz version (rating) | Best 40/15 version (rating) | Language | License |
|---|---|---|---|---|
| [Stockfish](https://github.com/official-stockfish/Stockfish) | 19 (3804) | 19 (3649) | C++ | GPL-3.0 |
| [Triumviratus](https://github.com/Tors3/Triumviratus) | 8.0 (3786) | 8.0 (3647) | C++ | GPL-3.0 |
| [Gaia](https://github.com/jromang/gaiachess) | 4.4.3 (3778) | 4.4.3 (3640) | Rust | GPL-3.0 |
| [Obsidian](https://github.com/gab8192/Obsidian) | 16.0 (3775) | 16.0 (3635) | C++ | GPL-3.0 |
| [PlentyChess](https://github.com/Yoshie2000/PlentyChess) | 8.0.0 (3772) | 7.0.0 (3641) | C++ | GPL-3.0 |
| [Coda](https://github.com/adamtwiss/coda) | 0.9.4 (3768) | 0.9.4 (3638) | Rust | GPL-3.0 |
| [Reckless](https://github.com/codedeliveryservice/Reckless) | 0.9.0 (3768) | 0.9.0 (3644) | Rust | AGPL-3.0 |
| [Cinder](https://github.com/brunocodutra/cinder) | 0.6.1 (3761) | 0.6.1 (3636) | Rust | GPL-3.0 |
| [Berserk](https://github.com/jhonnold/berserk) | 20250606 (3760) | 14 (3627) | C | GPL-3.0 |
| [pawnocchio](https://github.com/JonathanHallstrom/pawnocchio) | 2.0 (3757) | 2.0.1 (3641) | Zig | GPL-3.0 |
| [Alexandria](https://github.com/PGG106/Alexandria) | 8.0.0 (3756) | 9.0.0 (3634) | C++ | GPL-3.0 |
| [Hobbes](https://github.com/kelseyde/hobbes-chess-engine) | 4.0 (3756) | 4.0 (3636) | Rust | MIT |
| [Integral](https://github.com/aronpetko/integral) (?) | 8 (3754) | v8 (3637) | C++ | ? |
| [Caissa](https://github.com/Witek902/Caissa) | 2.0 (3749) | 2.0 (3631) | C++ | MIT |
| [JustBot](https://github.com/HasanFakih21/JustBot) | 0.6.0 (3749) | 0.6.0 (3601) | Rust | AGPL-3.0 |
| [Viridithas](https://github.com/cosmobobak/viridithas) | 20.0.0 (3749) | 19.0.1 (3631) | Rust | AGPL-3.0 |
| [Stormphrax](https://github.com/Ciekce/Stormphrax) | 8.0.0 (3746) | 8.0.0 (3634) | C++ | GPL-3.0 |
| [Incipit](https://github.com/adamtwiss/incipit) | 0.6.0 (3742) | - | Rust | GPL-3.0 |
| [Horsie](https://github.com/liamt19/Horsie) | 1.1.0 (3736) | 1.1 (3615) | C++ | GPL-3.0 |
| [Ravager](https://github.com/erensh27/Ravager) | 3 (3734) | 3.0 (3595) | C | AGPL-3.0 |
| [Lizard](https://github.com/liamt19/Lizard) | 11.2 (3733) | 11.2 (3603) | C# | MIT |
| [PZChessBot](https://github.com/kevlu8/PZChessBot) | 8.0 (3732) | 7.1 (3618) | C++ | AGPL-3.0 |
| [Raphael](https://github.com/Orbital-Web/Raphael) | 4.2.0 (3732) | 4.2 (3616) | C++ | AGPL-3.0 |
| [Astra](https://github.com/h1me01/Astra) | 7.0 (3730) | 7.0 (3628) | C++ | GPL-3.0 |
| [RubiChess](https://github.com/Matthies/RubiChess) | 20240817 (3728) | 20240817 (3602) | C | GPL-3.0 |
| [Starzix](https://github.com/zzzzz151/Starzix) | 6.0 (3728) | 6.0 (3605) | C++ | WTFPL |
| [Clover](https://github.com/lucametehau/CloverEngine) | 8.2.5 (3726) | 9.0 (3620) | C++ | GPL-3.0 |
| [Ethereal](https://github.com/AndyGrant/Ethereal) | 14.25 (3723) | 14.25 (3599) | C | GPL-3.0 |
| [Halogen](https://github.com/KierenP/Halogen) | 16.0.0 (3722) | 16 (3625) | C++ | GPL-3.0 |
| [Tarnished](https://github.com/Bobingstern/Tarnished) | - (3722) | 6.0-Eternal (3626) | C++ | GPL-3.0 |
| [Quanticade Cronus](https://github.com/Quanticade/Quanticade) | 3.0 (3718) | 3.0 (3622) | C | GPL-3.0 |
| [Igel](https://github.com/vshcherbyna/igel) | 3.8.0 (3717) | 3.7.0 (3607) | C++ | GPL-3.0 |
| [ZigQueen](https://github.com/stierms/zigqueen) | 6.5.0 (3713) | 6.6.0 (3604) | Zig | GPL-3.0 |
| [Devre](https://github.com/OmerFarukTutkun/Devre) | 7.0 (3705) | 7.0 (3614) | C++ | GPL-3.0 |
| [Titan](https://github.com/jeff-pow/Titan) | 1.1.0 (3703) | 1.1.0 (3588) | Rust | GPL-3.0 |
| [Velvet](https://github.com/mhonert/velvet-chess) | 8.1.0 (3703) | 8.1.1 (3577) | Rust | GPL-3.0 |
| [Minke](https://github.com/enfmarinho/Minke) | 7.0.0 (3702) | 7.0.0 (3577) | C++ | GPL-3.0 |
| [Tcheran](https://github.com/tcheran-chess/tcheran) | 14.0 (3699) | 12.0 (3579) | Rust | AGPL-3.0 |
| [Uralochka](https://gitlab.com/freemanzlat/uralochka3/) (?) | 3.41a (3698) | 3.42a (3603) | ? | ? |
| [Lc0](https://github.com/LeelaChessZero/lc0) | 0.29.0 (3697) | w744204 (3443) | C++ | GPL-3.0 |
| [Seer](https://github.com/connormcmonigle/seer-nnue) | 2.8.0 (3697) | 2.8.0 (3585) | C++ | GPL-3.0 |
| [Motor](https://github.com/martinnovaak/motor) | 0.9.0 (3694) | 0.9.0 (3570) | C++ | none/unknown |
| [Renegade](https://github.com/pkrisz99/Renegade) | 1.3.0 (3694) | 1.2.0 (3582) | C++ | MIT |
| [Arasan](https://github.com/jdart1/arasan-chess) | 25.1 (3686) | 25.2 (3584) | C++ | MIT |
| [Clarity](https://github.com/Vast342/Clarity) | 7.2.0 (3686) | 7.2.0 (3568) | C++ | GPL-3.0 |
| [Heimdall](https://github.com/nocturn9x/heimdall) | 1.5.2 (3686) | 1.5.2 (3564) | Nim | ? |
| [Koivisto](https://github.com/Luecx/Koivisto) | 9.0 (3682) | 9.0 (3560) | C++ | GPL-3.0 |
| [Icarus](https://github.com/Sp00ph/icarus) | 1.0 (3671) | 1.1.1 (3608) | Rust | AGPL-3.0 |
| [Peacekeeper](https://github.com/Sazgr/peacekeeper) | 3.01 (3671) | 3.01 (3556) | C | GPL-3.0 |
| [Cwtch](https://github.com/Bastiball21/cwtch) | 7.1 (3669) | 7.1 (3540) | C | GPL-3.0 |
| [Zangdar](https://github.com/Carbecq/Zangdar) | 7 (3668) | 7.0 (3545) | C++ | MIT |
| [Avalanche](https://github.com/SnowballSH/Avalanche) | 5.0.0 (3662) | 5.0.0 (3537) | Zig | GPL-3.0 |
| [Minic](https://github.com/tryingsomestuff/Minic) | 3.40 (3661) | 3.41 (3529) | C++ | GPL-3.0 |
| [GOOB](https://github.com/Gabrielkaos/ChessEngineGoobC) | 3 (3658) | 2.1 (3212) | C | GPL-3.0 |
| [FunComp](https://github.com/Moxnar/FunComp) | 3.1 (3654) | - | C++ | GPL-3.0 |
| [Cataphract](https://github.com/masceron/Cataphract) | 1.5.1 (3653) | 1.5.1 (3569) | C++ | MIT |
| [Booot](https://github.com/booot76/Booot-chess-engine) (?) | 7.4 (3652) | 7.4 (3594) | Pascal | ? |
| [Sykora](https://github.com/sb2bg/sykora) | 4.2 (3650) | 4.2 (3545) | Zig | MIT |
| [Prune](https://github.com/tgirolami09/Prune) | 4.0.1 (3645) | 4.0.1 (3544) | C++ | MIT |
| [Thrawn](https://github.com/feftywacky/thrawn) | 3.3 (3640) | 3.3 (3529) | C++ | none/unknown |
| [Altair](https://github.com/Alex2262/AltairChessEngine) | 7.0.0 (3633) | 7.0.0 (3505) | C++ | MIT |
| [Bread](https://github.com/Nonlinear2/Bread-Engine) | 4.0.0 (3625) | 4.0.0 (3520) | C++ | GPL-3.0 |
| [SimpleChess](https://github.com/LinkLikesLattes/SimpleChess) | 3.7.0 (3625) | 3.5.0 (3484) | C++ | GPL-3.0 |
| [Black Marlin](https://github.com/jnlt3/blackmarlin) | 9.0 (3623) | 9.0 (3526) | Rust | GPL-3.0 |
| [Equisetum](https://github.com/justNo4b/Equisetum) | 1.0 (3615) | 1.0 (3469) | C++ | GPL-3.0 |
| [akimbo](https://github.com/jw1912/akimbo) (?) | 1.0.0 (3614) | 1.0.0 (3473) | Rust | ? |
| [Crownd](https://github.com/thomashuijbregts/Crownd) | - | 1.0 (3608) | C | GPL-3.0 |
| [Calvin](https://github.com/kelseyde/calvin-chess-engine) | 6.1.0 (3607) | 6.1.1 (3522) | Java | MIT |
| [Superpawn](https://github.com/johnwbyrd/superpawn) | 1.9.2 (3594) | - | C++ | AGPL-3.0 |
| [Eleanor](https://github.com/rektdie/Eleanor) | 4.1 (3588) | 4.1 (3533) | C++ | MIT |
| [Texel](https://github.com/peterosterlund2/texel) | 1.11 (3584) | 1.12 (3531) | C++ | GPL-3.0 |
| [Turbulence](https://github.com/ksw0518/Turbulence_v4) | 0.0.8 (3576) | 0.0.8 (3471) | C++ | none/unknown |
| [Farzin](https://github.com/ar-karkon/farzin) | 0.5.2 (3575) | - | Rust | GPL-3.0 |
| [Smallbrain](https://github.com/Disservin/Smallbrain) | 7.0 (3575) | 7.0 (3441) | C++ | GPL-3.0 |
| [Gyatso](https://github.com/GyatsoYT/GyatsoChess) | 1.6.0 (3570) | 1.6.0 (3491) | Nim | GPL-3.0 |
| [Allie](https://github.com/manyoso/allie) (?) | 0.5 (3568) | - | C++ | GPL-3.0? |
| [Elixir](https://github.com/ArjunBasandrai/elixir-chess-engine) (?) | 3.0 (3567) | 3.0 (3554) | C++ | ? |
| [Spaghet BologNNese](https://github.com/yl25946/spaghet) | - | 1.0 (3563) | C++ | GPL-3.0 |
| [Coco](https://github.com/NotKaede-11/Coco-Engine) | 2.0.0 (3557) | 1.5.1 (3007) | C++ | GPL-3.0 |
| [Fire](https://github.com/FireFather/fire) | 8 (3545) | 9.3 (3555) | C++ | GPL-3.0 |
| [pawn](https://github.com/ruicoelhopedro/pawn) | 4.0 (3553) | 4.0 (3503) | C++ | GPL-3.0 |
| [Serendipity](https://github.com/xu-shawn/Serendipity) | 1.0 (3550) | 1.0 (3483) | Java | AGPL-3.0 |
| [Quirky](https://github.com/Wind-Eagle/Quirky) | 3.0 (3549) | 3.0 (3469) | C++ | GPL-3.0 |
| [Kociolek](https://github.com/Koci0l/NNUE-Chess-engine) | 2.3 (3548) | 2.3 (3463) | C++ | none/unknown |
| [Nemorino](https://bitbucket.org/christian_g_nther/nemorino/downloads/) (?) | 6.00 (3545) | 6.00 (3455) | ? | ? |
| [StockDory Koi](https://github.com/TheBlackPlague/StockDory) | - (3542) | 0.3 (3441) | C++ | AGPL-3.0 |
| [Winter](https://github.com/rosenthj/Winter) | 5.0 (3542) | 4.0 (3501) | C++ | GPL-3.0 |
| [Patricia](https://github.com/Adam-Kulju/Patricia) | 5.0 (3540) | 5.1 (3489) | C++ | MIT |
| [Yukari](https://github.com/yukarichess/yukari) | 2025.11.1 (3540) | 2025.11.1 (3450) | Rust | NOASSERTION |
| [Rodent V](https://github.com/nescitus/Rodent-V) | 1.2 (3539) | 1.2 (3469) | Go | GPL-3.0 |
| [Mr Bob](https://github.com/bobsquared/Mr_Bob_Chess) | 2.0.0 (3536) | 2.0.0 (3454) | C++ | GPL-3.0 |
| [Oxide](https://github.com/Miguevrgo/Oxide) | 3.0.0 (3536) | 3.0.0 (3474) | Rust | MIT |
| [Sapling](https://github.com/Timmoth/Sapling) | 2.0.0 (3533) | 2.1.0 (3432) | C# | Apache-2.0 |
| [Willow](https://github.com/Adam-Kulju/Willow) | 4.0 (3532) | 4.0 (3443) | C++ | MIT |
| [Rice](https://github.com/rafid-dev/rice) | 8.0.0 (3530) | 8.0.0 (3430) | C++ | GPL-3.0 |
| [Sirius](https://github.com/mcthouacbb/Sirius) | 9.0 (3529) | 9.0 (3486) | C++ | none/unknown |
| [Superultra](https://github.com/A1exL1ang/Superultra) | 2.1 (3527) | 2.0 (3514) | C++ | GPL-3.0 |
| [Carp](https://github.com/dede1751/carp) | 3.0.1 (3525) | 3.0.0 (3502) | Rust | GPL-3.0 |
| [Panda](https://github.com/all-c-a-p-s/Panda) | 2.0 (3521) | 2.0 (3434) | Rust | MIT |
| [Lunar](https://github.com/Synthetica9/lunar) | 0.4.0 (3514) | 0.4.0 (3435) | Rust | none/unknown |
| [Ursus](https://github.com/zchown/Ursus) | 1.0 (3512) | 1.1.0 (3477) | Zig | AGPL-3.0 |
| [Caipora](https://github.com/ComputecOrg/caipora) | - | 3.8 (3512) | Rust | GPL-3.0 |
| [Trinity](https://github.com/ayman803/trinity) | - | 1.0.0 (3512) | Rust | GPL-3.0 |
| [Lambergar](https://github.com/jabolcni/Lambergar) | 1.5 (3505) | 1.5 (3435) | Zig | MIT |
| [Endspiel](https://github.com/thilo11/endspiel) | 2.0.0 (3503) | 2.4.0 (3460) | Rust | GPL-3.0 |
| [Schoenemann](https://github.com/Jochengehtab/Schoenemann) | 0.5.0 (3502) | 0.5.0 (3407) | C++ | AGPL-3.0 |
| [Bitfox](https://github.com/Azeel1/bitfox-engine) | 3.0.0 (3499) | 3.0.0 (3448) | Rust | GPL-3.0 |
| [Tucano](https://github.com/alcides-schulz/Tucano) (?) | 12.00 (3489) | 12.00 (3495) | C | GPL-3.0? |
| [Grail](https://github.com/jorgenhanssen/grail) | 3.0.0 (3489) | 3.0.0 (3421) | Rust | GPL-3.0 |
| [Leorik](https://github.com/lithander/Leorik) | 3.2 (3488) | 3.2 (3403) | C# | MIT |
| [Bagatur](https://github.com/bagaturchess/Bagatur) | 5.5c (3484) | 5.3 (3410) | Java | EPL-2.0 |
| [Midnight](https://github.com/archishou/MidnightChessEngine) | 9 (3478) | 9 (3439) | C++ | MIT |
| [Celeris](https://github.com/Hin-Yu-Evan-Fung/Celeris) | 2.0 (3477) | 2.0 (3413) | Rust | none/unknown |
| [Marvin](https://github.com/bmdanielsson/marvin-chess) | 6.3.0 (3459) | 6.3.0 (3467) | C | GPL-3.0 |
| [Prelude](https://github.com/Quinniboi10/Prelude) | 2.1 (3465) | 2.1 (3401) | C++ | GPL-3.0 |
| [Midge](https://github.com/rc397/mayfly-chess) | 0.2 (3464) | - | Python | GPL-3.0 |
| [Rose](https://github.com/87flowers/Rose) | - | 1.0.1 (3464) | C++ | AGPL-3.0 |
| [Xiphos](https://github.com/milostatarevic/xiphos) | 0.6 (3462) | 0.6 (3385) | C | GPL-3.0 |
| [Arcanum](https://github.com/LarsAur/Arcanum) | 2.8 (3458) | 2.8 (3392) | C++ | GPL-3.0 |
| [Sable](https://github.com/Silverrzz/sable) | 3.0.0 (3453) | 3.0.0 (3381) | Rust | none/unknown |
| [Clockwork](https://github.com/official-clockwork/Clockwork) | 20260705 (3450) | dev-20260611 (3409) | C++ | AGPL-3.0 |
| [Saturn](https://github.com/egormoroz/saturn) | 1.3 (3446) | 1.3 (3368) | C++ | none/unknown |
| [Onslaught](https://github.com/kachhy/Onslaught) | - | 2.1 (3442) | C++ | GPL-3.0 |
| [Zahak](https://github.com/amanjpro/zahak) | 10.0 (3441) | 10.0 (3375) | Go | MIT |
| [Laser](https://github.com/jeffreyan11/laser-chess-engine) | - (3439) | 1.7 (3337) | C++ | GPL-3.0 |
| [Illumina](https://github.com/Mergener/illumina) | 3 (3438) | 3.0 (3371) | C++ | MIT |
| [Weiawaga](https://github.com/Heiaha/Weiawaga) | 6.0 (3438) | 6.0 (3364) | Rust | GPL-3.0 |
| [BlackCore](https://github.com/SzilBalazs/BlackCore) | 6.0 (3437) | 6.0 (3435) | C++ | GPL-3.0 |
| [Combusken](https://github.com/mhib/combusken) | 2.0.0 (3437) | 2.0.0 (3369) | Go | GPL-3.0 |
| [Stash](https://gitlab.com/mhouppin/stash-bot) (?) | 37.0 (3417) | 37.0 (3436) | ? | ? |
| [Crustik](https://github.com/Dejon51/Crustik) | 0.4.0 (3433) | 0.5.0 (3428) | C | GPL-3.0 |
| [Scorpio](https://github.com/dshawul/Scorpio) | 3.0.15 (3433) | 2.8 (3005) | C++ | NOASSERTION |
| [Molybdenum](https://github.com/rn5f107s2/Molybdenum) | 4.1 (3431) | 4.1 (3364) | C++ | GPL-3.0 |
| [chess.cpp](https://github.com/GediminasMasaitis/chess-dot-cpp) | - | 4.10 (3428) | C++ | GPL-3.0 |
| [NGN](https://github.com/ehrlich-b/ngn-releases) | - | 0.3.0 (3427) | Go | GPL-3.0 |
| [Arabica](https://github.com/geniomdev/arabica-chess) | 0.4.1 (3426) | - | Rust | MIT |
| [Weiss](https://github.com/TerjeKir/weiss) | 2.0 (3425) | 2.0 (3380) | C | GPL-3.0 |
| [bitbit](https://github.com/spinojara/bitbit) | 1.7 (3407) | 1.7 (3353) | C | GPL-2.0 |
| [Shadow](https://github.com/Txnch/Shadow) | - | 0.3 (3405) | C++ | GPL-3.0 |
| [Pedantic](https://github.com/JoAnnP38/PedanticRF) | 2.1.0 (3401) | 2.1.0 (3357) | C# | MIT-0 |
| [Schneckbert](https://github.com/CommanderKugel/Schneckbert) | 3.0 (3401) | 3.0 (3355) | C# | MIT |
| [Vajolet2](https://github.com/elcabesa/vajolet) | 3.2 (3400) | 3.2 (3342) | C++ | GPL-3.0 |
| [Iris](https://github.com/citrus610/iris) | - | 2.0 (3400) | C++ | Apache-2.0 |
| [Perseus](https://github.com/TheRealGioviok/Perseus-Engine) | 1.1 (3398) | 1.1 (3349) | C++ | GPL-3.0 |
| [Defenchess](https://github.com/cetincan0/Defenchess) | 2.3 (3393) | 2.2 (3330) | C++ | GPL-3.0 |
| [Onyx](https://github.com/dylan2554/onyx) | 2.0 (3393) | 2.0 (3297) | C++ | MIT |
| [MACE-Kraken](https://github.com/TMagnusN/MagnusChessX) | 1 (3392) | v1 (3360) | C++ | MIT |
| [Ember](https://github.com/ExxDreamerCode/Ember) | 1.3.1 (3391) | 1.4.0 (3378) | Rust | MIT |
| [Belette](https://github.com/vincentbab/Belette) | 4.0.0 (3390) | - | C++ | GPL-3.0 |
| [Scarlet](https://github.com/EIG520/scarlet) | 2.0 (3386) | 2.0 (3301) | Rust | none/unknown |
| [Mantissa](https://github.com/jtheardw/mantissa) | 3.7.2 (3312) | 3.7.2 (3379) | Rust | GPL-3.0 |
| [RukChess](https://github.com/Ilya-Ruk/RukChess) | 4.2.0 (3376) | 4.2.0 (3317) | C++ | GPL-3.0 |
| [Counter](https://github.com/ChizhovVadim/CounterGo) | 5.5 (3360) | 5.0 (3373) | Go | GPL-3.0 |
| [Chessnix](https://github.com/ericlangedijk/chessnix) | 1.4 (3366) | 1.4 (3333) | Zig | NOASSERTION |
| [Lynx](https://github.com/lynx-chess/Lynx) | 1.11.0 (3364) | 1.11.0 (3319) | C# | MIT |
| [Yakka](https://github.com/CJDalrymple/Yakka) | 1.6 (3364) | 1.6 (3302) | Pascal | MIT |
| [Tunguska](https://github.com/fernandotenorio/Tunguska) | 2.1 (3351) | 2.2 (3362) | C | MIT |
| [Frozenight](https://github.com/MinusKelvin/frozenight) | 6.0.0 (3361) | 6.0.0 (3336) | Rust | Apache-2.0 |
| [Princhess](https://github.com/princesslana/princhess) | 0.22.0 (3353) | 0.22.0 (3251) | Rust | GPL-3.0 |
| [Gilipol](https://github.com/Lacovipo/Gilipol) | 3.20 (3352) | 2.00 (3294) | C | none/unknown |
| [Askaig](https://github.com/sophiathedev/askaig) | - | 20260811 (3348) | C++ | GPL-3.0 |
| [Odonata](https://github.com/akanalytics/odonata) | 1.1.0 (3346) | 1.1.0 (3300) | Rust | AGPL-3.0 |
| [Solo](https://github.com/yunusemreyldz07/Solo) | 2.2.0 (3308) | 2.2.0 (3345) | C | MIT |
| [Nalwald](https://github.com/tsoj/Nalwald) | 19 (3341) | 19 (3298) | Nim | NOASSERTION |
| [Catalyst](https://github.com/AnanyTanwar/Catalyst) | 3.1.0 (3338) | 3.1.0 (3303) | C++ | GPL-3.0 |
| [Dual](https://github.com/DSTGU/Dual) | 0.4.3 (3337) | 0.4.3 (3274) | Rust | AGPL-3.0 |
| [Luna CE](https://github.com/Spunc595/Luna-Chess-Engine) | 4.0.0 (3335) | - | Rust | GPL-3.0 |
| [NARC Next](https://github.com/Madushan996/NARC-Engine-Public-Repo) | - | 4.1 (3321) | C++ | GPL-3.0 |
| [Maelstrom](https://github.com/saisree27/Maelstrom) | 3.3.0 (3319) | 3.3.0 (3305) | Go | MIT |
| [Drofa](https://github.com/justNo4b/Drofa) | 4.1.0 (3287) | 4.0.0 (3316) | C++ | GPL-3.0 |
| [c4ke](https://github.com/citrus610/c4ke) | 3.0 (3310) | 3.0 (3292) | C++ | MIT |
| [Lozza](https://github.com/op12no2/lozza) | 10 (3300) | 11.0 (3248) | JavaScript | NOASSERTION |
| [Publius](https://github.com/nescitus/publius) | - | 1.1 (3289) | C++ | none/unknown |
| [Cadie](https://github.com/mwyngaarden/Cadie) | 2.1 (3283) | 2.1 (3258) | C++ | GPL-3.0 |
| [Kobra](https://github.com/jasper-sinclair/kobra) | 2.1 (3276) | 2.1 (3240) | C++ | GPL-3.0 |
| [StockNemo](https://github.com/TheBlackPlague/StockNemo) | 5.7.0.0 (3270) | 5.7.0.0 (3243) | C# | LGPL-3.0 |
| [Casanchess](https://github.com/casanche/casanchess) | 2.1 (3260) | 2.1 (3270) | C++ | MIT |
| [Kuma](https://github.com/kato-daichi/kuma) | - | 1.2 (3264) | C++ | GPL-3.0 |
| [Aspen](https://github.com/ATheofanis/aspen-chess) | 2.3.0 (3259) | 2.3.0 (3246) | C++ | GPL-3.0 |
| [Monolith](https://github.com/cimarronOST/Monolith) | 3 (3259) | 3 (3232) | C++ | GPL-3.0 |
| [Svart](https://github.com/1337crisis/svart) | 6 (3255) | 6 (3239) | Rust | MIT |
| [Potential Unlocked](https://github.com/ProgramciDusunur/Potential) | - | - (3253) | C | GPL-3.0 |
| [Gambit](https://github.com/TaeyangHan09/ChessEngine-Gambit) | 1.0 (3252) | - | Java | MIT |
| [TacTurn](https://github.com/umarzo/tacturn) | 1.1 (3248) | - | C++ | MIT |
| [Simbelmyne](https://github.com/sroelants/simbelmyne) | 1.10.0 (3239) | 1.10.0 (3192) | Rust | GPL-3.0 |
| [Roc](http://downloads.sourceforge.net/project/gullchess/) (?) | 1.8 (3224) | - | ? | ? |
| [ChessBrainVB](https://github.com/RZulu54/ChessBrainVB) | 3.74 (3180) | 3.74 (3223) | Visual Basic 6.0 | MIT |
| [Gull](http://downloads.sourceforge.net/project/gullchess/) (?) | - | 3 (3222) | ? | ? |
| [Pounce](https://github.com/0xflick/pounce) | 3.0.0 (3220) | 3.0.0 (3186) | Rust | MIT |
| [Parallax](https://github.com/mynameisname3033/Parallax) | 1.0.1 (3218) | - | C++ | MIT |
| [Seredina](https://github.com/Checkmate6659/seredina-chess) | 1.2c (3213) | 1.2c (3198) | C++ | none/unknown |
| [Facon](https://github.com/CMCanavessi/facon) | - (3212) | 1.8-Cabo (3204) | C++ | none/unknown |
| [Invictus](https://github.com/ed-apostol/InvictusChess) | r382 (3130) | r382 (3206) | C++ | GPL-3.0 |
| [WhiteCore](https://github.com/SzilBalazs/WhiteCore) | - | 0.2 (3201) | C++ | GPL-3.0 |
| [4kc](https://github.com/GediminasMasaitis/4k-dot-c) | 10.0 (3195) | 9.0 (3077) | C | MIT |
| [Jet](https://github.com/rafid-dev/jet) | 1.2 (3194) | 1.2 (3173) | C++ | GPL-3.0 |
| [chess22k](https://github.com/sandermvdb/chess22k) | 1.14 (3187) | 1.14 (3115) | Java | GPL-3.0 |
| [Pingu](https://github.com/WillChing01/Pingu) | 5.0.0 (3179) | 5.0.0 (3187) | C++ | MIT |
| [Anubis](https://github.com/Lacovipo/Anubis-chess-engine) | 3.06 (3171) | 3.06 (3186) | C | none/unknown |
| [ice4](https://github.com/MinusKelvin/ice4) | - | v6.1 (3183) | Rust | GPL-3.0 |
| [Protector](http://sourceforge.net/projects/protector/) (?) | 1.9.0 (3146) | 1.9.0 (3178) | ? | ? |
| [Jackknife](https://github.com/jack-ford/Jackknife) | 2.0.0 (3177) | - | C++ | MIT |
| [Echekinator](https://github.com/Tym972/Echekinator) | 1.3 (3170) | 1.3 (3136) | OCaml | GPL-3.0 |
| [Erinn](https://github.com/NichtElias/Erinn) | 2 (3170) | 2.0 (3136) | Kotlin | MIT |
| [Gecko](https://github.com/sgtqwq/Gecko) | 0.40 (3126) | 0.40 (3168) | C++ | GPL-3.0 |
| [Amoeba](https://github.com/abulmo/amoeba) | 3.1 (3111) | 3.4 (3154) | D | GPL-3.0 |
| [MIDA](https://github.com/GiacomoPorpiglia/Mida) | 2.3 (3106) | 2.3 (3147) | C++ | GPL-3.0 |
| [Pirarucu](https://github.com/ratosh/pirarucu) | 3.3.5 (3141) | 2.7.4 (3062) | Kotlin | GPL-3.0 |
| [Admete](https://github.com/orbita2d/admete) | 1.9.0 (3140) | 1.9.0 (3107) | C++ | none/unknown |
| [FabChess](https://github.com/fabianvdW/FabChess) | 1.15 (3106) | 1.16 (3140) | Rust | BSD-3-Clause |
| [Noggin](https://github.com/jeremyylimmm/noggin) | 2.1 (3139) | 2.1 (3099) | Rust | none/unknown |
| [Meltdown](https://github.com/hansbinderup/meltdown-chess-engine) | 1.11 (3135) | 1.11 (3062) | C++ | Apache-2.0 |
| [Topple](https://github.com/konsolas/ToppleChess) | 0.7.5 (3059) | 0.8.1 (3135) | C++ | MIT |
| [Chal](https://github.com/namanthanki/chal) | 2.0.0 (3133) | 2.0.0 (3098) | C | MIT |
| [Beef](https://github.com/jtseng20/Beef) | - | 0.3.6 (3122) | C++ | GPL-3.0 |
| [PasKnight](https://sourceforge.net/projects/pasknight/) (?) | 2.0.0 (3117) | 2.0.0 (3067) | ? | ? |
| [Fructosita](https://github.com/josantesbo/Fructosita-Chess-Engine) | 3.3.0 (3106) | 3.3.0 (3078) | Rust | GPL-3.0 |
| [Vault](https://github.com/mhouppin/vault) | 0.4.1 (3100) | - | C | GPL-3.0 |
| [Bit-Genie](https://github.com/Aryan1508/Bit-Genie) | 9 (3087) | 9 (3097) | C++ | GPL-3.0 |
| [Wahoo](https://github.com/spamdrew128/Wahoo) | 4.0.0 (3095) | 4.0.0 (3059) | Rust | MIT |
| [Inanis](https://github.com/Tearth/Inanis) | 1.6.0 (3092) | 1.6.0 (3046) | Rust | GPL-3.0 |
| [Rudim](https://github.com/znxftw/rudim) | 3.0.4 (3034) | 3.0.5 (3089) | Rust | GPL-3.0 |
| [Aurora](https://github.com/kjljixx/Aurora-Chess-Engine) | 1.28.1 (3086) | - | C++ | GPL-3.0 |
| [Aku](https://github.com/hoavu-cs/aku-chess-engine) | 2025.7.9 (3069) | - | C++ | NOASSERTION |
| [Bobcat](https://github.com/Bobcat/bobcat) | 8.0 (3068) | 8.0 (3051) | C++ | none/unknown |
| [Potential](https://github.com/ProgramciDusunur/Potential) | 3.0.0 (3064) | - | C | GPL-3.0 |
| [4ku](https://github.com/kz04px/4ku) | 5.1 (3059) | 4.0 (3029) | C++ | MIT |
| [tomitankChess](https://github.com/tomitank/tomitankChess) | 7.0 (3046) | 7.0 (3058) | JavaScript | GPL-3.0 |
| [Radiance](https://github.com/ppipelin/radiance) | 5.0 (3055) | 5.0 (3052) | Zig | GPL-3.0 |
| [Maharajah](https://github.com/Villi14/MaharajahCXX) | 1.3.2 (3054) | - | C++ | MIT |
| [Polaris](https://github.com/Ciekce/Polaris) | 1.8.1 (3050) | 1.8.1 (3021) | C++ | GPL-3.0 |
| [Phoenix](https://github.com/mtcamposgs/Phoenix-Chess-Engine) | 9 (3046) | - | C | GPL-3.0 |
| [Hakkapeliitta TCEC](https://github.com/mAarnos/Hakkapeliitta) | v2 (3044) | v2 (3028) | C++ | GPL-3.0 |
| [monty](https://github.com/jw1912/monty) | 1.0.0 (3043) | - | Rust | MIT |
| [FoxChess](https://github.com/nfaltermeier/fox-chess) | 1.2 (3037) | 1.2 (3021) | Rust | AGPL-3.0 |
| [Cheers](https://github.com/Algorhythm-sxv/Cheers) | 1.0.0 (3033) | 1.0.0 (3024) | Rust | none/unknown |
| [Asymptote](https://github.com/malu/asymptote) | 0.8 (3018) | 0.8 (3004) | Rust | GPL-3.0 |
| [Qapla](https://github.com/Mangar2/Qapla) | 0.4.0 (3018) | - | C++ | AGPL-3.0 |
| [Hunyadi](https://github.com/ThatHungarian/Hunyadi) | 4.0 (3014) | - | C++ | Apache-2.0 |
| [Truncator](https://github.com/CommanderKugel/Truncator) | - | 1.0 (3011) | C# | MIT |

Not classified (no repository link found, or a homepage that was not checked): Ginkgo Santiago, Revenge, Stoofvlees II, SlowChess Blitz, Ginkgo, Peras, Wasp, Ynode, Pseudo, SSSimpler, Lavi, Zoomies, Eonego, clrsrc, Strong Malt, Sturddle, Dragon of MORS, Jackal, Erebus, Cheng, Pea, Dolphin, EveAnn, Mythos, CeylonDemon, Expositor, Chiron, Caligula, Toga IV, Colossus, Andscacs, Fizbo, Little Goliath Evolution, Schooner, Protej, Myrddin, Zevra, Atlas, DanaSah, NirvanaChess, Isa, Orion, Senpai, Equinox, Slate, Demolito, Tornado, Hyperia, Critter, Hannibal, Dark Toga, Dog, KnightX, ChandraChess, Bouquet, Deep iCE, Alfil, ShakeyBot, Priessnitz, Sloth, BlackMamba, iCE, Naum, Strelka, ECE, MagicTree, Thom, PeSTO, Ceibo, Gogobello, Nullstar, SmarThink, Weak, CuckooChess, Leaf, Spike 1.4 Leiden, RuthIron, Deuterium, Chess-3, Dirty Catpaw, EXchess, Crafty, Francesca MAD, Spark, Dirty Urusel, Nu-chess, Ares, Zappa Mexico II, Aestra, Godel.
