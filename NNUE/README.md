# NNUE -- the net lane

The NNUE side of Pygin: data generation, the PyTorch trainer, quantized
export, C inference (incremental accumulator, NEON and AVX2 forward pass) and
the hybrid integration in `cengine.py`. The architecture and file formats are
frozen in **docs/DESIGN_nnue.md -> "Phase 1 spec (FROZEN)"**: KA8T features
(8 king buckets, horizontal mirror, 12 planes, 6144 inputs per perspective)
plus T16 threat encoding (16 int8 aggregate scalars from one attack-union
pass), `.nnue` format v1, `.pygdata` training data format v1.

## Current state (31.12.2026, v72)

| | |
|---|---|
| Net | `nnue_v18_f9e1138e4a44.nnue`, shipped since v72 (31.12.2026): the shape of v17, trained on more positions |
| Armed | `USE_NNUE = True` since v58 (04.08.2026) |
| Shape | `(6144 -> 384)x2 + T16 -> 16 -> 32 -> 1`, int16/int8, QA=127, QB=64 (H was 256 up to v70; `train.py --hidden` takes up to 512) |
| Where it scores | negamax static eval and, since v69 (`QS_NNUE`), the qsearch stand-pat |
| Lazy evaluation | `LAZY_NNUE = True` since v59; at the qsearch stand-pat too since v70 (`QS_LAZY_NNUE`) |
| Tempo | `NNUE_TEMPO = 55` with this net (50 in v71, 15 from v66 to v70) |
| SIMD | NEON+dotprod or AVX2; a scalar build plays the hand-written eval (`NNUE_REQUIRE_SIMD`) |
| Speed cost | the net takes ~28% of the search's NPS (v68, 5.98M nps single-thread on the Mac); not swept for the 384-wide net |

Turning `USE_NNUE` off plays the hand-written eval only, which is the A/B
control. The bench signature changes with every ship and every eval change,
so check an NNUE-side change by running `bench` before and after it (it must
not move), never against a number copied from a doc. For reference, v72
benches 250,810.

## Pawn-pair inputs (N8, built 21.12.2026, confirmed 23.12.2026)

Feature set 2 adds one input for each pair of pawns on the same or adjacent
files: 1,536 rows after the 6,144 piece rows (spec in docs/DESIGN_nnue.md).
The shipped nets have no pair rows. Adding the feature left the search
node-identical (bench 683,814 on v70), and the v70 path measured -0.24% NPS
(nps13 d13, p=0.61, inside the instrument's run-to-run floor).

A pairs net costs speed. Saved with zero pair rows, so the search is
node-identical, v15 runs 10.6% to 11.1% slower on the Mac (nps13 d13). The
cost is the pair columns that a pawn move changes, about 10 to 30 per
perspective. At ~1.16 Elo per 1% NPS, the pairs must win about 12 Elo at
fixed nodes to break even. On x86 (EPYC 7R32) a trained pairs net runs about
8% slower.

The first trained pairs net was accepted against v70 on the clock, so with its
speed cost included: 7,729 games at 10+0.1, stopped early, LLR +2.947. At
50+0.5 it was confirmed in one arm with the search changes `TT_CUT_BONUS` and
`KILLER_CLEAR`: **+4.45 ±3.9** over v70 in a fixed 10,000 games. The net's own
share of that was not measured. The 384-wide nets of v71 and v72 have no pair rows;
pairs on top of it are not tried yet.

Training: `train.py --pawn-pairs --pairs-only --init <checkpoint>` trains
only the pair rows on top of a frozen net. One cached epoch over 4M
positions takes 20.7 s on the Mac (mps), against 9.9 s for the plain net.

## What the net has been worth

| Release | Change | Elo | How measured |
|---|---|---|---|
| v58 | first net that pays (`nnue_v4`); the gain came from a cosine learning-rate schedule | +19.11 ±7.8 | SPRT, stopped early, x86 50+0.2 |
| v59 | `LAZY_NNUE` on | +13.84 ±6.4 | SPRT, stopped early, x86 50+0.5 |
| v60 | `nnue_v12`, trained on positions from Pygin's own match logs | +42.50 ±17.3 | SPRT, stopped early, 50+0.5 |
| v64 | `nnue_v14` | +78.82 ±8.3 | SPRT, stopped early, 3,004 games |
| v65 | `nnue_v15` | **+61.91 ±4.3** | fixed 9,976 games, x86 50+0.5 |
| v66 | `NNUE_TEMPO` +15 | **+25.62 ±4.2** | fixed 10,000 games, x86 50+0.5 |
| v69 | `QS_NNUE`: the net is the qsearch stand-pat too | **+78.05 ±7.7** | fixed 3,200 games, x86 50+0.5 |
| v71 | `nnue_v17`, 384 wide, with `NNUE_TEMPO` 50, `TT_CUT_BONUS`, `KILLER_CLEAR` and `LMP_DEEP` | **+117.90 ±4.2** | fixed 10,000 games, x86 50+0.5; the net alone was not measured |
| v72 | `nnue_v18`, same size, trained on more positions, `NNUE_TEMPO` 55 | +35.14 ±7.7 | SPRT, stopped early, 3,006 games, x86 10+0.1 |

A run that stopped at an SPRT bound gives a verdict, not a size: it stops on
a favourable swing, so its Elo reads high. Only the fixed-budget rows are
effect sizes.

Tried and not shipped:

| Idea | Result |
|---|---|
| H=512 (wider accumulator) | REJECTED 25.11.2026, -33.92 ±8.1: worse validation loss and -12.4% NPS |
| `NNUE_MATSCALE` (E-04, output scaled by material) | REJECTED 11.09.2026, -10.64 ±6.3 |

## x86 vs arm64 (FI-110, 31.07.2026)

The net's last layers (pure int8 dot products) ran 3.24x slower on the x86
box than on the Mac, while the rest of its work ran 2.54x slower. FI-110
tested whether that extra gap was code: it batched four rows per horizontal
reduction, which is the step where AVX2 needs several instructions and NEON
needs one.

  tail       before    after
  arm64        174n     154n    -11.5%
  x86          546n     499n     -8.6%     (predicted -21%)

The kernel was kept (about +3 Elo on each platform, node-exact), but it sped
up both machines by a similar amount, so the ratio did not move (27% off
pace before, 28% after). The remaining gap is the hardware: Apple's SDOT
throughput lead is larger than its general lead over an Ice Lake-SP core.
Do not spend another kernel pass on this ratio without a new hypothesis.
The Elo read at the time (+5.91 ±8.1 vs v55 on x86, with the v4 net) is out
of date; the v65 and v66 confirms above ran on x86.

## Layout

| file | what |
|---|---|
| `nnue.c` | the entire C side, `#include`d by `csearch.c` (single TU -- no build change). Loader, feature extraction, T16, F49-31 ply-indexed accumulator stack, NEON+scalar forward, verify mode, oracles |
| `config.py` | frozen constants shared by every tool (the C loader cross-checks them per net file) |
| `data_format.py` | `.pygdata` v1 writer/reader/merger (88-byte records, mmap-able) |
| `gen_data.py` | self-play labeling harness (F49-30 + F5-19 rules baked in) |
| `logs_to_pygdata.py` | converts match.py A/B battle logs into training data (same filters; per-side `--allow` version gate -- pre-v49/CYCLE_DETECT sides only; tested: 20k-game log → 791,168 positions, 0 desyncs) |
| `verify_labels.py` | label audit: exact-reproduction gate + FI-29 shaping report |
| `nnue_ref.py` | numpy truth: feature extraction, `.nnue` I/O, EXACT quantized reference forward |
| `model.py`, `train.py` | PyTorch float model (QAT-style clipping) + trainer + quantized export |
| `verify_c.py` | Phase-4 gates: `forward`, `increment`, `nps`, `threatcost` |
| `selftest_nnue.py` | NNUE unit checks (spawned by `selftest.py`; exit 42 = skip when no net) |
| `selfplay_smoke.py` | 100-game stability smoke (`--net`, defaults to the toy net) |
| `verify.py` | runs every acceptance gate and prints one verdict -- the command to use after training |
| `tools/` | browser inspector, its local build script, and the HCE-vs-NNUE comparator |
| `nets/` | **tracked** -- the live nets ship with the repo so a rented A/B box gets them on `git pull` |
| `datasets/`, `checkpoints/`, `venv/`, `Old NNUE/*.nnue` | local-only (gitignored) |

## Setup (one-time, training machine only)

The engine side needs nothing beyond `./setup.sh`. Training needs PyTorch
(system python here is 3.14; torch wants 3.12):

```
python3.12 -m venv NNUE/venv && NNUE/venv/bin/pip install torch numpy python-chess
```

## Commands (all from the repo root)

Generate data (any size). `--workers 0` means all cores but one and is the
only value worth passing -- the boxes differ, and a hardcoded count is wrong
on the next one:

```
python3 NNUE/gen_data.py NNUE/datasets/run1.pygdata --positions 100000 --nodes 5000 --workers 0 --seed 42
```

Labeling runs a 1.5 MB TT (`LABEL_TT_BITS`), not the engine's 48 MB default:
a cold TT is reset before every labeling search, so the table is memset once
per move, and wiping 48 MB to serve a 5,000-node search is ~500x the memory
traffic of the search itself. That is shared-bus work, so it degrades as
worker count rises -- it cost a 111-worker box a 26x slowdown before it was
found. `verify_labels.py` mirrors the constant; the fingerprint prints `tt=`
so a mismatch shows up as version skew rather than phantom corruption.

Two stop rules: `--positions N` collects exactly N positions (game count
varies); `--games N` (overrides it) plays exactly N games and keeps every
extracted position -- measured yields ~65/game random, ~72/game book,
~20/game endgame. The Phase-6 recipe is games-targeted: 750k random +
50k UHO + 250k endgame ≈ ~57M positions.

Without `--book`, each game opens with a uniform-legal random walk of
`LABEL_MIN_RANDOM_PLIES..LABEL_MAX_RANDOM_PLIES` plies (6..12). The floor is
6 because the search is deterministic at fixed nodes, so two games that draw
the same opening are byte-identical duplicates -- and there are only
perft(4)=197,281 distinct 4-ply lines, which at 750k games means ~17.5k
collisions (~2% of the slice). perft(6)=119,060,324 makes it ~0. Lowering
the floor re-introduces duplicate training rows; it does not affect the
`verify_labels.py` gate either way.

Opening/coverage modes (mixable into a multi-slice dataset via
`data_format.py merge` -- the recommended Phase-6 recipe is random +
UHO-book + endgame slices):

```
--book data/UHO_Lichess_4852_v1.epd   # start games from random book lines
                                   # (O(1) memory: random-offset sampling)
--endgame [--eg-men 14]            # endgame harvest: early win adjudication
                                   # OFF (games reach real endgames), record
                                   # only positions with <= eg-men total men;
                                   # ply-cap games score-adjudicated so the
                                   # WDL label is not a fake draw
```

Audit the labels (hard gate: hmc==0 records reproduce exactly):

```
python3 NNUE/verify_labels.py NNUE/datasets/run1.pygdata --sample 200
```

Check a `.pygdata` is intact -- header record count vs actual bytes, so a
truncated transfer is caught before it is trusted (a short file still parses
and still mmaps):

```
python3 NNUE/data_format.py check NNUE/datasets/*.pygdata
```

Train + export (writes `best.pt`, `loss_curve.csv`, and the quantized net):

```
NNUE/venv/bin/python NNUE/train.py NNUE/datasets/run1.pygdata --epochs 20 --chunk 2000000 --out NNUE/nets/nnue_v1.nnue
```

The holdout is GAME-granular: every 20th contiguous block of `--val-block`
(5000) records, not every 20th record. gen_data writes a game's positions
contiguously and the WDL label is per game, so a strided split put 3–4
positions of every game in val and the rest in train -- measured 100.0% of
val games also present in train, which flatters val and drags the chosen
best-epoch later. Blocks cut that to 3.9%.

Other flags that exist because a multi-hour run needs them: `--checkpoint-dir`
(two runs sharing one directory overwrite each other's only artifact),
`--export-only` (recover a net from `best.pt` if a run died), and a per-chunk
heartbeat so an epoch is not silent for 15 minutes. Ctrl-C exports the best
epoch rather than discarding the run.

`--loss wdl` (built 25.12.2026) trains in win-probability space instead of
centipawns. The loss is
`mse(sigmoid(cp/S), L*sigmoid(score/S) + (1-L)*(result+1)/2)`, with `S` from
`--wdl-scale` (default 174) and `L` from `--lambda`. The reason is one
measurement on 4,383 quiet positions with search scores. On the centipawn
scale the positions above 1000 cp, which are already decided, carried more
than half of the loss. At scale 174 they carried a few percent of it. The
measurement was not repeated, so take it as a direction. The figures are in
the comment at `WDL_SCALE` in `train.py`. The net still outputs centipawns,
so the export and the engine do not change. The default is `cp`, and no net
trained with `wdl` has been tested in play yet. Loss values of the two modes
cannot be compared, and every loss line the trainer prints names its mode.

Every export also prints the net's side-to-move offset, measured by
`NNUE/tools/stm_offset.py`, and the command that measures the shipped net on
the same positions. A candidate net is a fair test only when its offset plus
`NNUE_TEMPO` equals the shipped net's. Given both nets, the tool prints the
`NNUE_TEMPO` value to set in the candidate's shim. With `--float` it splits
the offset into the float model's part and the rounding part. It then stops
if the checkpoint is not the one the net was exported from.

Verify the C side (run after ANY nnue.c / trainer / format change):

```
python3 NNUE/verify_c.py forward --positions 100000        # C == numpy ref, exact
python3 NNUE/verify_c.py increment --pushes 1000000 --net NNUE/nets/toy.nnue
python3 NNUE/verify_c.py nps --net NNUE/nets/toy.nnue      # on/off throughput
python3 NNUE/verify_c.py threatcost                        # T16 recompute cost
```

Stability smoke + unit checks:

```
python3 NNUE/selfplay_smoke.py --games 100 --nodes 3000
python3 NNUE/selftest_nnue.py          # also auto-run by selftest.py
```

Enable in play (visible class attrs, no env vars -- the house rule):

```python
import cengine
cengine.Engine.USE_NNUE = True                      # master toggle, default True since v58
cengine.Engine.NNUE_FILE = "NNUE/nets/toy.nnue"     # default is the shipped net
```

`cuci.py`'s fingerprint echoes `use_nnue=` for PGN forensics. Toggle OFF is
byte-exact vs the same build with it off; after any NNUE-side change run
`bench` and `selftest.py` and confirm the signature is UNCHANGED from
before the change (the absolute value moves with every engine ship).

## Accepting a trained net

One command runs every gate and prints a verdict; exit 0 means safe to arm.

```
python3 NNUE/verify.py --nnue NNUE/nets/nnue_v1_<hash>.nnue
```

| gate | what it proves | |
|---|---|---|
| `forward` | C forward == numpy reference | HARD |
| `increment` | accumulator == full refresh | HARD |
| `selftest` | oracle, mates, draws, fortress | HARD |
| `smoke` | 100 self-play games, no crash/leak | HARD |
| `nps` | net ON vs OFF throughput | report only |

`nps` deliberately cannot fail the run: the `--nodes` screen already charges
the net's speed cost by scaling each side's node budget, so it is a number to
know, not a bar to clear. `--quick` shrinks the samples 10x for a plumbing
check -- not an acceptance run.

## Screening a net

A screen changes only the net. Copy a shim such as
`NNUE/shims/engine_v15net.py` (a subclass of `cengine.Engine` that sets
`NNUE_FILE`), point it at the candidate, and play it against the shipped
tree. A shim means arming a candidate never touches `cengine.py`, so cuci,
the selftest and every other consumer keep the shipped net.

```
python3 match.py NNUE/shims/engine_v15net.py cengine.py 5000 0 --workers $(($(nproc)/2)) --tc 10+0.1 --sprt --sprt-min-pairs 1500
```

`nproc` is Linux; on the Mac use `$(($(sysctl -n hw.ncpu)/2))`. A short
timed screen prices the net's speed along with its judgement. A
net that passes is then confirmed over a fixed 10,000 games at 50+0.5 on the
reference box before it ships.

A wrong `NNUE_FILE` raises from the loader rather than falling back to the
HCE -- otherwise a typo would produce an HCE-vs-HCE run reading as "the net is
exactly as strong as the old engine", the most convincing wrong result
available.

## Inspecting a net -- NNUE/tools/

| | |
|---|---|
| `nnue_inspector.html` | browser tool: per-piece values, T16 decomposition, legal moves, drag-and-drop editing. Verified bit-exact against the C engine on 40 exported positions, and its move generator against python-chess on 186 |
| `make_local.py` | wraps the inspector into a standalone document for opening off disk |
| `compare_eval.py` | HCE vs NNUE on the same positions, both numbers from the engine (`csearch_eval_white` / `nnue_eval_oracle`) |

## Net naming & retirement (mirrors Old Engine/)

Live net: **`NNUE/nets/nnue_vN_<12 hex>.nnue`** -- e.g.
`nnue_v1_52724f038139.nnue`. The suffix is the first 12 hex characters of
the file's own sha256, Stockfish's `nn-<12 hex>.nnue` convention. A net is
an opaque 3 MB blob, so two different nets under one filename are
undetectable by eye -- and that is exactly what silently invalidates an
A/B (you think you screened v2 and you screened v1). With the hash in the
name, a mismatched net is a wrong *filename*, which is impossible to miss.
`vN` stays because the hash says nothing about ORDER, and the ordering is
the part a human reads: vN bumps per bootstrap round / retrain on new
data, a small same-data fix bumps the minor (`nnue_v1.1_<hash>.nnue`).

`NNUE/train.py` applies the hash itself at export
(`config.stamp_net_hash`): pass `--out NNUE/nets/nnue_v1.nnue` and it
writes, hashes, renames, and prints the real name in its
`exported ... -> PATH` line. Use that printed name in `--net` flags and in
`cengine.NNUE_FILE`. Re-stamping is idempotent (an existing hash suffix is
replaced, not appended).

Retired nets move FLAT into `NNUE/Old NNUE/`
(`mv NNUE/nets/nnue_v1_<hash>.nnue "NNUE/Old NNUE/"`). `toy.nnue` is the
pipeline-proof artifact, not a version, and is **exempt** from the hash --
`selftest_nnue.py` and `selfplay_smoke.py` open it by fixed path. cengine's
`NNUE_FILE` default names the current live net. **Nets in `NNUE/nets/` are
TRACKED** (changed 2026-07-27): a rented A/B box has to get the net somehow,
and copying it across by hand every time is a step that eventually gets
forgotten or done wrong, so `git pull` now brings it. 3 MB each. Retired nets
in `NNUE/Old NNUE/` stay ignored so history does not grow without bound --
git keeps them regardless.

## Generating real training data (Phase 6 -- DONE, see below)

On a generation server (~50M positions, see docs/DESIGN_nnue.md for the
rationale; TC-free -- the labeling budget is fixed NODES, so machine
speed changes wall clock only, never label quality; split across
servers with different --seed values and merge):

```
python3 NNUE/gen_data.py NNUE/datasets/random750k.pygdata --games 750000 --nodes 5000 --workers 0 --seed 1
```

`--workers 0` means every core the box has. Never write a count into this
command: generation servers have been rented at 95, 111 and 18 cores, and a
number copied from the last one either oversubscribes or leaves the box idle.

Wall-clock: measured ~70 positions/s per worker locally (~1 s/game at
5,000 nodes/move) -> est. **~4-6 h** for the full three-slice mix on one
95-core server (~2-3 h on two; generation games are ~70x shorter than
50+0.2 match games). Supplementary
source: existing A/B battle logs convert via `logs_to_pygdata.py` (deeper
50+0.2 labels; version-gate the sides to pre-v49 engines per F49-30, then
`data_format.py merge` the results with the self-play file).

Then: `verify_labels.py` on the result, train with `--epochs 20`-ish
(watch `loss_curve.csv`; val must fall and not diverge), export, run all
four `verify_c.py` gates + `selfplay_smoke.py`, and only then the 2k
screen per docs/DESIGN_nnue.md Phase 6.

## Measured numbers (2026-07-18, this Mac, toy net)

- Phase-2 pipeline: 100k positions / ~1,500 games in ~3 min (8 workers,
  5k nodes/move). Scores symmetric (mean +7.5 cp, σ 495); F5-19 audit: 0
  shaped positions in 5,000 sampled.
- Label audit: 62/62 hmc==0 labels reproduced exactly; FI-29 would have
  draw-flattened 32/200 labels (the F49-30 population, measured).
- Phase-3 trainer: val MSE 0.996 → 0.054 in 30 epochs (~0.5 s/epoch);
  float-vs-int MAE 17.4 cp (three layers of QA/QB rounding noise).
- Phase-4 gates: forward -- 100,000 random positions, C vs numpy reference,
  **0 mismatches** (+ 0 feature-set mismatches); increment -- **1,021,688
  pushes, 0 mismatches** (ordinary/captures/castling/promotions/ep);
  NPS -- off 6.05M → on 3.76M = **−37.8%** (design doc expected 40–60%);
  threatcost -- ~1.7 µs/call through ctypes (upper bound; in-search cost is
  inside the NPS delta).
- Phase-5 smoke: NNUE selftest all-pass (oracle exact, accumulator exact,
  mates found, fortress 0 at d16, KNvK draw); 100-game self-play smoke:
  no crash, legal play, sane scores, no RSS growth, TT intact.
