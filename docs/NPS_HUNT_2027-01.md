# NPS hunt, 2027-01

Goal: at least 20% more nodes per second on one thread, with the same moves.
Baseline is v72 (`30c94cd`). Everything on the branch is **node-identical**:
bench 250,810 before and after.

**Whole stack against v72** (cloud Xeon, paired runs, mean of the rounds
+/- standard error; cold = table cleared before each position, warm = fixed-depth
self-play from several openings with the table kept):

| Build | Cold table | Warm table | Noise floor (A/A, cold / warm) |
|---|---|---|---|
| gcc 13, `-march=znver2` | **+59.7% +/- 1.1** | **+55.8% +/- 0.8** | +0.1 +/- 0.3 / -0.3 +/- 0.4 |
| clang 18, `-march=znver2` | **+40.6% +/- 0.5** | **+38.2% +/- 0.4** | -0.5 +/- 0.4 / -0.3 +/- 0.2 |
| gcc 13, `-march=native` | +60.8% +/- 1.8 | +59.1% +/- 0.6 | not run |
| clang 18, `-march=native` | +40.3% +/- 0.4 | +39.4% +/- 0.6 | -0.6 +/- 0.4 / -0.8 +/- 0.2 |

Main moved on during the work (`f7a4efe`: `TT_DEADSIG` and `CLOCK_FACTORS`, both
off). It is merged in, and the merged branch against that main reads the same:
gcc +58.9% +/- 2.5 cold, +56.4% +/- 0.6 warm; clang +44.4% +/- 1.0 cold, +41.4%
+/- 0.3 warm. Bench stays 250,810.

`bench/nps13.py --repeat 3 --cpu 2` on the znver2 builds says the same: clang
+44.0% (median, between-run spread 5.2 points), gcc +65.6% (spread 3.2 points).
It warned that the machine was not quiet.

Instructions per node (callgrind, gcc, znver2): **5,520 -> 3,941 (-28.6%)**.

The gcc numbers are larger because gcc was 11% slower than clang on v72. Both
are level now. `setup.sh` takes clang when it is installed and gcc otherwise,
so a fresh Ubuntu box without clang plays the gcc build.

**Measured after the merge (31.12.2026).** Both machines have the merged code
and give bench 250,810:

| Machine | Tool | Gain over v72 |
|---|---|---|
| EPYC 7R32 (Zen 2, c5a.24xlarge), gcc | `bench/nps13.py`, 3 runs | **+69.7%** (+69.69 / +69.77 / +69.72) |
| Apple M5 Pro, clang | 10 paired runs | **+21.2% +/- 0.3** |

On the EPYC the speed is worth **+81.15 +/- 5.2 Elo** over v72: 5,000 games at
10+0.1, 48 workers, ptnml 7 / 218 / 1013 / 1145 / 117
(`NNUE/campaigns/sprt_v721_vs_72_tc10+0.1.json`). Longer games and Apple
Silicon are not measured.

## 1. Machine and method

| | |
|---|---|
| CPU | 4 vCPU Intel Xeon (Sapphire Rapids), 3.2 GHz, L2 2 MB, shared L3 260 MB |
| OS | Linux 6.18 VM, no hardware perf counters (perf cpu-clock and callgrind only) |
| Primary build | `-O3 -march=znver2 -mno-sse4a`: AVX2, no VNNI, no AVX-512 (`sse4a` is AMD only) |
| Compilers | gcc 13.3, clang 18.1 |

- Baseline and candidate ran as two processes from two worktrees, pinned to one
  CPU, interleaved, with nothing else running.
- **Code layout alone moves a build by about 1%.** From the fifth commit on,
  small changes were therefore built with three alignment settings and both
  compilers, and the table shows the mean over the layouts. Two ideas that
  gained about 1% on one build were gone over three layouts.
- Single gains do not add up. Only the stack number above counts.

## 2. Kept changes

Gain against the commit before, znver2, cold / warm table, in percent. The
first four rows are single builds, the others are means over three layouts.

| Commit | Change | gcc 13 | clang 18 | Instr. per node (gcc) |
|---|---|---|---|---|
| `30c94cd` | v72 | | | 5,520 |
| `6f2ff6d` | AVX2 forward pass: one kernel for the whole net, zero inputs skipped | +24.1 / +22.0 | +16.9 / +16.4 | 4,490 |
| `e4aabcc` | Table line of the next move fetched while the current one is searched | +4.2 / +4.2 | +3.6 / +4.1 | 4,547 |
| `9e920e5` | Pawn key kept on the board, correction tables fetched before the net runs | +2.9 / +2.8 | +3.1 / +2.0 | 4,521 |
| `e6800de` | Exchange evaluation asks "at least this much?" and stops early | +1.4 / +1.6 | -0.2 / +0.6 | 4,448 |
| `5673fd2` | Quiescence: table line of the next capture | -0.1 / +1.1 | +0.4 / +0.4 | 4,453 |
| `5c93011` | Quiet moves are picked, not sorted | +3.7 / +4.1 | +3.2 / +3.5 | 4,422 |
| `2b14841` | Move generation: legality once per piece, king steps from the attack map | +3.6 / +2.5 | +1.0 / +1.8 | 4,354 |
| `4f4835c` | Piece on a square without branches | +1.3 / +0.8 | -0.1 / +1.5 | 4,373 |
| `6a66d48` | Second instance of the search with the shipped switch values compiled in | +4.3 / +4.1 | +2.7 / +4.3 | 4,195 |
| `f695f31` | Thread state passed down as a pointer (no `__tls_get_addr`) | +3.0 / +5.0 | +0.8 / +0.5 | 3,950 |
| `36190f5` | Bug fix from review: negative `QS_SEE_MARGIN` | not measured | not measured | 3,953 |
| `6b3e4b1` | Attack map as a flood fill, history tables int16 | +1.5 / +0.5 | +0.2 / +0.5 | 3,954 |
| `2641917` | Check evasions: one attack map for all king steps | +1.0 / +0.3 | 0.0 / +0.5 | 3,941 |

The last two rows are means of two runs. They are small, about half a percent,
and close to what this method can resolve.

### One change needs attention: FAST_SEARCH

`csearch.c` now holds the search twice. One instance reads the switches, the
other has the shipped values compiled in. It runs only while every switch has
its shipped value, so the tree cannot change. `TT_DEADSIG` is not on that list
and can be tested without a speed loss. Two consequences:

- **In a timed match that tests a switch, set `FAST_SEARCH = False` on both
  sides.** Otherwise the changed side also loses about 4% speed. Matches at
  fixed nodes need nothing.
- When a default changes in `cengine.py`, its `FIXED` value in `csearch.c` must
  follow. `testing/test_fast_search.py`, part of `selftest.py`, fails if not.

## 3. Profile before and after

Samples at the same 4.89M nodes, gcc 13, znver2, search code only:

| Part | v72 | now |
|---|---|---|
| Forward pass of the net (`nn_tail`, `nn_forward`, threat inputs; now `nn_net_avx2`, inlined threat inputs) | 5,274 | 1,992 |
| `negamax` | 2,224 | 2,063 |
| Table read (`tt_snapshot`; clang and the new build inline it) | 1,305 | in the callers |
| `qsearch` | 1,256 | 862 |
| Accumulator updates and refreshes | 1,157 | 1,125 |
| Move picker, ordering, sorting | 1,378 | 811 |
| Move generation | 1,162 | 819 |
| Exchange evaluation | 631 | 457 |
| `__tls_get_addr` stubs | 154 | 0 |
| **All** | **15,542** | **9,354** |

Where the time goes now (clang build): `negamax` 21%, net 16% plus threat
inputs 3%, accumulators 11%, `qsearch` 10%, move generation about 9%, move
picker 10%, exchange evaluation 5%. About 30% of `negamax` and 69% of `qsearch`
is one instruction: waiting for the table line from memory. That is about 13% of all
time, and four more ways to fetch it earlier did not help (section 5).

## 4. Checks

- Bench 250,810 with gcc and clang (znver2) and clang (native) after every commit.
- Differential run against v72: 560 searches, 13,981,158 nodes at depth 10. 280
  positions with a cold table (openings, middlegames, tactics, endgames,
  checks, promotions, en passant, castling, Chess960) and warm games. Nodes,
  move and score equal, on all three builds, after every commit.
- The checks can fail. A changed threat order made 553 of the 560 searches
  differ. A planted en passant bug in the accumulator left bench at 250,810 and
  made 538 differ, so bench alone is not enough.
- 30 other switch settings search the same nodes as v72.
- `selftest.py` passes. New tests: `testing/test_avx2_forward.py`,
  `testing/test_see_ge.py`, `testing/test_fast_search.py`.
- `NNUE/verify_c.py`: 30,000 forward positions and 300,342 increments with the
  shipped net, six random nets with other shapes: 0 mismatches. The AVX2,
  AVX-VNNI and AVX-512 VNNI builds of the kernel equal the scalar code.
- All 22 `Old Engine/` snapshots that compile the live `nnue.c` give the same
  object code as before. The new kernels are opt-in (`NN_FAST_X86`,
  `NN_THREAD_ARG`).
- ASan and UBSan (gcc) over the whole differential run: nothing. ThreadSanitizer
  at 4 threads, with the net: nothing. Threads 2 and 4 play.
- arm64 (NEON, dotprod) under qemu: 190 positions, 4,697,004 nodes, same as v72
  and as x86. Correctness only; the arm64 speed is in the table at the top.
- Three independent reviews. They found four problems: snapshots 71 and 72
  would have received the new kernel, a strict aliasing violation, an aligned
  load of thread-local memory, and the negative margin above. All are fixed.
  The last review compared move lists on 12 million random boards. The only
  difference left needs two own kings on one board, which is not a legal position.

## 5. Dropped ideas

Speed change in percent, cold / warm. "Priced" means the best case was measured
without building the idea.

| Idea | Result |
|---|---|
| Prefetch two moves ahead | -1.0 +/- 0.3 |
| Prefetch the killers' table lines | -0.7 +/- 0.3 |
| Prefetch the table move's child after the probe | -0.5 +/- 0.6 |
| Prefetch the null move's child | 0.0 +/- 1.1 |
| Prefetch accumulator columns at the push | warm: 2 lines -1.3, 4 lines -0.9, 12 lines -1.7 |
| Prefetch the second side's columns during the first | clang -0.1 / -0.2, gcc -0.7 / -0.5 (one build had shown +1.3) |
| Accumulator refresh cache (`NNUE_FINNY`), again because the net is wider now | clang -2.0 / -0.8, gcc +0.5 / +0.5 |
| The same with all deltas in one pass | clang +0.9 / +0.8, gcc -1.3 / 0.0; refreshes are only 2.4% of the time |
| Accumulator update in hand-written AVX2 | clang -0.8 / -0.2, gcc -0.5 / +0.4 |
| Evaluation cache | priced: 0.13% (4K entries) to 0.43% (1M) of net runs repeat a position |
| int8 feature weights | impossible: 6% of the weights exceed 127, spread over 85% of the columns |
| Non-pawn correction keys kept on the board | clang -0.1 / -0.3, gcc +1.7 +/- 1.6 / +0.4 +/- 0.4 |
| Magic numbers, masks and pointers in one record per square | clang +0.7 / +0.4, gcc -1.4 / -0.3 |
| Hidden visibility for the constant tables | about 0, and it would change old snapshots |
| Piece-square terms packed beside the Zobrist key, no divide by `PHASE_MAX` | clang -0.1 / -0.5, gcc -1.2 / +0.2 |
| Smaller `Board` | priced: 64 bytes more cost 2.1 / 0.3; at most 16 can be saved |
| Smaller picker frame | priced: 4 KB more cost 0.9 / 0.5; about 2 KB can be saved |
| Depth-0 nodes run the preamble twice | priced: no line of it above 0.2% in the profile |
| Shipped values as constants in about 35 helpers too | priced: clang +1.3 / +2.5, gcc -0.1 / +0.3; needs one more parameter everywhere |
| Initial-exec pointer to the thread state | impossible: the whole 2.8 MB segment becomes static and `dlopen` fails |
| Thread state through a `const` function (gcc) | +4.9 / +2.2, replaced by `f695f31` |

A tree-changing speedup did not come up, so there is no OFF switch waiting for
an Elo match.

## 6. Build flags, not part of the numbers above

| Flag | clang 18 | gcc 13 | Decision |
|---|---|---|---|
| PGO, trained on bench (`setup.sh --pgo` has it) | +4.8 +/- 1.0 / +5.3 +/- 0.1 | +0.7 +/- 0.7 / -0.3 +/- 0.1 | default unchanged |
| PGO, trained on 70 varied positions | +4.0 / +4.2 | -0.5 / -0.3 | not better than bench |
| BOLT 18, trained on bench | +0.5 +/- 1.0 / +1.0 +/- 0.9 | +0.8 +/- 0.3 / +1.3 +/- 0.2 | Linux only, extra tools |
| `-fno-semantic-interposition -fno-plt` | +3.7 +/- 1.9 / +0.1 +/- 0.5 | -0.3 / -0.2 | no |
| `-mtls-dialect=gnu2` | not available | +0.1 +/- 0.3 / +0.1 +/- 0.1 | no |
| `-O2` | +0.3 / +0.2 | **-27.9 / -25.7** | keep `-O3` |

The default build did not change.

### Ideas that need a retrained net

Time of the AVX2 kernel per position on real accumulators, with more input
groups set to zero at random:

| Zero groups of four | 50% (now) | 60% | 70% | 80% | 90% |
|---|---|---|---|---|---|
| clang, ns | 133 | 116 | 100 | 85 | 70 |
| gcc, ns | 132 | 118 | 100 | 87 | 72 |

- **Training for sparsity.** The kernel is about 16% of the time now. From 50%
  to 80% zeros it takes 35% less time, which would be roughly +6% NPS. That is
  a calculation, not a measurement of the engine.
- **Pairwise multiplication of the accumulator halves.** It halves the input of
  the first layer from 768 to 384. The kernel gets faster only if fewer than
  about 97 groups of four stay non-zero, the count of today. No such net was
  built, so there is no measurement.

## 7. Confirm on real hardware

EPYC Zen 2 (Linux, idle machine), gcc:

```bash
git clone https://github.com/IchNukeDichWeg/Pygin A && git clone A B
```
```bash
git -C A checkout 30c94cd && git -C B fetch https://github.com/IchNukeDichWeg/Pygin speed/nps-hunt && git -C B checkout FETCH_HEAD
```
```bash
for d in A B; do make -C $d CC=gcc csearch.so eval_c.so movegen.so; (cd $d && printf 'bench\nquit\n' | python3 cuci.py | tail -1); done
```
```bash
python3 B/bench/nps13.py A/cengine.py B/cengine.py --repeat 3 --cpu 2
```

Both benches must say 250810 nodes. For clang, delete the libraries first
(`rm A/*.so B/*.so`) and use `CC=clang`.

Apple Silicon: the same commands with `CC=clang` and without `--cpu 2`. The
AVX2 parts do not exist there, so expect a smaller gain.
