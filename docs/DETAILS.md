# Pygin in detail

The long form of what the [README](../README.md) sums up. For the versions see
[VERSIONS.md](VERSIONS.md).

- [Two engines, one eval](#two-engines-one-eval)
- [Features](#features)
- [Placement on the CCRL Blitz scale](#placement-on-the-ccrl-blitz-scale)
- [Pawn odds against full-strength Stockfish 19](#pawn-odds-against-full-strength-stockfish-19)
- [Chess960](#chess960)
- [Skill Level](#skill-level)
- [Matches and tools](#matches-and-tools)
- [Setup notes](#setup-notes)

## Two engines, one eval

`cengine.py` + `csearch.c`, the C search core, is the shipped engine and about
50× the Python core: the whole per-node loop, NNUE included, runs in C, and
Python keeps only iterative deepening, time management and the book.
The net scores positions inside negamax and, since v69, the qsearch stand-pat
too (an early all-NN attempt with a much weaker net measured -203 to -273 Elo;
v69's switch measured +78.05 ±7.7).
`engine.py` is the reference Python engine and the single source of
*hand-crafted* eval truth, read by the C core at startup; the net's weights live
in `NNUE/nets/`.

## Features

- **Search:** PVS alpha-beta, iterative deepening with **aspiration windows**,
  partial-iteration salvage, **quiescence** with delta pruning and check evasions,
  Internal Iterative Reduction, and **ProbCut** confirmed by a reduced-depth
  search.
- **Transposition table** (24-byte lockless entries, `Hash` MB): **dead-entry
  replacement (FI-115, ours)** evicts first any entry whose piece count exceeds
  the root's, since material is irreversible. Kept warm across moves with a
  rule-50 guard; depth-preferred replacement, depth-independent mate scores, a
  child prefetch, and the static eval is stored before the node is searched.
  **Cuckoo** upcoming-repetition detection (Stockfish's scheme).
- **Selectivity:** null move (no double null, eval-scaled R), reverse futility,
  futility, **LMR** including root moves and reading continuation history, one
  late move limit for depth 1 to 10, SEE capture gating, an improving flag on
  the margins, and a cannot-win clamp. The margins were tuned together for v71 and v72.
- **Extensions:** singular extensions with multicut and a negative extension.
  Check extensions are off since v70.
- **Move ordering:** TT move, MVV-LVA with bad captures last, killers,
  counter-moves, continuation history, and main history split by threatened
  squares, with quiet malus. A cutoff by the TT move counts for the history too.
- **Correction history** (since v72): three tables learn by how much the static
  eval was wrong, keyed by the pawns and by the pieces of each side, and correct
  it before pruning reads it.
- **NNUE (armed):** `(6144 → 384)×2 + 16 → 16 → 32 → 1` with 8 king buckets,
  incremental perspective accumulators, int8/int16 quantized (QA 127, QB 64,
  output cp/400), NEON+dotprod / AVX2 kernels. A **lazy** bound skips the net
  where the cheap material-and-tables eval is already far outside the window, in
  the main search and in quiescence. Scalar builds stay on the hand-crafted eval
  (`NNUE_REQUIRE_SIMD`), where the ~3× slower tail makes the engine *worse*.
- **Hand-crafted eval** (the whole eval on non-SIMD hosts; the qsearch
  stand-pat until v68): tapered material and PSTs, pawn structure, king safety, mobility, rook
  files, bishop pair, threats, pins, tempo, endgame mop-up and cannot-win
  handling. 44 scalars Texel-fitted; the C port is **bit-exact** against the
  Python reference over 3M positions.
- **Internals:** magic-bitboard movegen matching python-chess's move order
  **byte-for-byte** (perft-verified over 1.49 billion nodes on the standard positions); **Lazy SMP** over
  pthreads on a lock-free shared TT (`Threads`).
- **Clock:** the engine sets its own time per move from the clock and the
  increment (since v71). Without an increment, or with `movestogo`, it keeps the
  older rule.
- **Play:** local **Syzygy** 3-4-5 (WDL + DTZ) with online Lichess probing for
  6-7 men; Polyglot book (`Perfect2023.bin`); pondering; **MultiPV**; certified
  instant premoves; `wdl` info lines; **Chess960** (`UCI_Chess960`, see
  [Chess960](#chess960)).
- **Built, measured, and deliberately OFF:** outpost and king-shelter terms,
  subtree-count root ordering, history-driven quiet pruning, capture history,
  pawn history, hindsight reductions, several qsearch-TT
  variants, a growing TT. None of them showed a confirmed gain, and each stays in
  the tree, switched off.

## Placement on the CCRL Blitz scale

**~3580 ±25 on the CCRL Blitz scale**, from 1,920 games at 2'+1" on 30.12.2026
and 31.12.2026 with **v72** against four opponents rated on that list (read on
30.12.2026), 480 games each, on two 96-thread servers with 48 games at a time:

| Opponent | Games | Score | Result | Places us at |
|---|---|---|---|---|
| rated 3530 | 480 | 59.69% (159W/255D/66L) | **+68.18 ±17.0** | 3598 |
| rated 3576 | 480 | 54.27% (124W/273D/83L) | **+29.75 ±15.7** | 3606 |
| rated 3633 | 480 | 41.56% (68W/263D/149L) | **-59.20 ±16.9** | 3574 |
| rated 3679 | 480 | 32.19% (32W/245D/203L) | **-129.45 ±16.7** | 3550 |

None of the matches stopped early. Pooled by inverse variance they give 3582. The
four placements lie 56 Elo apart, more than their match errors explain, and the two
strongest opponents place v72 lowest. The cause is not known. The match error of the
pool is only ±8, so the ±25 comes from the spread between the opponents instead.
The opponents' own ratings carry an error of their own on the list. This is a
**placement on that list's scale under our conditions, not a rating from it** (our
openings, our machine, opponents built from source); reproduce with
`scripts/rating_ladder.py`.

v71 placed at ~3500 ±9 (match error only) on 27.12.2026 and 28.12.2026, against
opponents rated 3319, 3425, 3530 and 3576. Two of them played v72 as well: against the
one rated 3530, v71 scored -19.56 ±19.4 and v72 +68.18 ±17.0, and against the one rated
3576, v71 scored -69.68 ±17.8 and v72 +29.75 ±15.7. That is a gain of 88 and 99 Elo,
less than the +117.63 of the direct match.

v70 placed at ~3352 ±11 on 23.12.2026 on the same type of server, against
opponents rated 3255, 3319 and 3425. v68 placed at ~3258 ±11 on 17.12.2026 and
v64 at ~3164 ±15 in September, both on other machines, so the gaps between
these numbers are not clean measurements.

The old ~2868 Elo was retracted 2026-09-05: the run's Elo cap never reached the
engine subprocess (T-14), and everything before 2026-08-13 came from a harness
that mis-scored repetitions in Stockfish's favour (fixed in `45dd989`). The bug was
near-symmetric between two Pygins, so it never inflated the A/B ledger.


## Pawn odds against full-strength Stockfish 19

v71 gives nothing and
Stockfish starts without one pawn: 200 games per pawn at 50+0.5 from the normal
start position, 100 with each colour, 28.12.2026. None of the matches stopped
early.

| Missing pawn | v71's score | W/D/L |
|---|---|---|
| f2 | 43.25% (-47 ±31) | 29/115/56 |
| g2 | 40.75% | 9/145/46 |
| e2 | 36.75% | 1/145/54 |
| c2 | 35.00% | 1/138/61 |
| b2 | 32.25% | 1/127/72 |
| d2 | 31.50% | 0/126/74 |
| a2 | 28.00% | 1/110/89 |
| h2 | 26.00% (-182 ±31) | 0/104/96 |

Stockfish still wins all eight matches. Knight and bishop odds at full strength are not measured.

The h pawn costs Stockfish the least. Why is **not explained** (the open-file
hypothesis was rejected).

## Chess960

`setoption name UCI_Chess960 value true` switches the whole engine to
Fischer-random rules. FENs take X-FEN or Shredder-FEN rights, the book is
skipped, and castles are **king takes own rook** (`e1h1`, `b1a1`).
**Standard chess is node-identical**: the bench signature and the pinned d14
ladder are unchanged with it built in.

Correctness is gated: `testing/perft.py` runs the 10-position chessprogramming
Chess960 perft table to depth 5 on both C generators, `selftest.py` walks every
castle shape, NNUE verify mode checks each incremental push against a full
refresh, and development fuzzing compared 20,000 random back-rank positions
with 11,554 legal castles against python-chess, 0 mismatches.
`match.py --chess960` needs both engines to declare `SUPPORTS_CHESS960`.

**Strength:** tested on 31.12.2026 against two engines rated 3611 and 3756 on the
CCRL 40/2 FRC list, 400 games each at 50+0.5. v72 scored 64.88% (186W/147D/67L,
+106.58 ±27.9) and 41.50% (40W/252D/108L, -59.64 ±19.8), which puts it at about
3700 ±20 on that list. v71 had scored 50.12% against the first one and was at about
3620. This is our own estimate, and the list has its own scale, so it does not
compare with the ~3580 on the Blitz list.

**The net** was trained on standard chess only and still helps: v71 beat itself
with the net off by +470 ±79 Elo from Chess960 start positions and by +443 ±68
from standard openings (200 games each at 5+0.05).

## Skill Level

**On `Skill Level` and the missing `UCI_Elo`.** The scheme is Stockfish's
(bias each of at least four root candidates by how far it trails the best) on a
0-40 scale: weakness `120 - level`, depth cap `1 + level // 2`. `UCI_Elo` and
`UCI_LimitStrength` are **deliberately not implemented**: no Elo curve has been fitted for this engine, while `Skill Level`
promises only a relative ordering. `scripts/calibrate_skill.py` measures what
each level is currently worth.

⚠️ **Never measure engine progress against a skill-limited opponent.** A limiter
injects errors at a fixed *rate*, so real differences compress: a version pair
worth +119 Elo read as ~22 against an Elo-limited one.

## Matches and tools

`match.py` plays engine-vs-engine with a live scoreboard + Elo, per-game logs
and PGN.

```bash
# the live engine vs the previous release: 100 positions (×2 colours)
python3 match.py cengine.py "Old Engine/70/engine70.py" 100 0 --workers 0
```

- Positional args are `engine1 engine2 NUM_POSITIONS OFFSET`; each position is
  played with both colours, so games = `NUM_POSITIONS × 2`.
- Flags: `--workers 0` = cores-1, `--adj on|off` adjudication, `--sf-elo N`,
  `--smp N`, `--book1/--book2 PATH`, `--start-pos True`, `--chess960`.
- Openings default to the bundled `UHO_4060_v4.epd`; point `FEN_FILE` at a
  larger set from the [Stockfish books repo](https://github.com/official-stockfish/books).

**vs Stockfish** (binary on `PATH`):

```bash
python3 match.py engine.py stockfish_engine.py 100 0 --sf-elo 2000   # 0 = full strength
```

**Material / time odds** are set in `odds.py`'s `CONFIG` block (default pawn
odds, `h2`) against the Stockfish on your `PATH` at **full strength**, true of
the code only since 05.09.2026. Each worker runs two engines, so `--workers 0` here means cores/2,
not cores-1, to keep the clock unstarved:

```bash
python3 odds.py --positions 500 --workers 0
```

| Script | Purpose |
|---|---|
| `testing/perft.py` | Move-generator correctness gate, standard and Chess960 (`--deep` for the full 1.84 B-node suite: 1.49 B standard + 0.34 B Chess960 on both generators). |
| `bench/profile_bench.py` | Real NPS + a per-function bottleneck breakdown (`--graph` for an HTML report). |
| `bench/nps_history_bench.py` | NPS / depth benchmark across the `Old Engine/` snapshots. |
| `bench/benchmark.py` | NPS / depth / nodes for the C core (`--type`, `--threads`, `--hash`, `--runs`). |
| `tuning/fit_wdl_model.py` | Fit the WDL models (`data/wdl_model.json` + `data/wdl_model_nnue.json`) from match logs; `--sync-only` copies them into `cuci.py`. |

## Setup notes

> **Isolated install:** `python3 -m venv .venv && source .venv/bin/activate`, then `./setup.sh`.
> **Windows:** build a Unix `.so`, so use [WSL](https://learn.microsoft.com/windows/wsl/install) (`wsl --install`) or Git Bash / MSYS2.
> **Rebuild C by hand:** `python3 scripts/eval_build.py && python3 scripts/movegen_build.py` (for `csearch.so`, re-run `./setup.sh`).

- C `.so` files are platform-specific and not committed; `setup.sh` builds them.
- If a `.so` won't load, the engine falls back to pure Python (correct, slower);
  the self-test reports which path is active.
