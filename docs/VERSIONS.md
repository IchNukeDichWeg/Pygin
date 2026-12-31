# Version history

Each of the 72 versions is A/B-tested against the one before it. Regenerate the
list and the charts with `bench/bench_progress.py` and
`scripts/make_readme_charts.py`. Frozen copies of the old versions are in
[`Old Engine/`](../Old%20Engine/README.md). Back to the [README](../README.md).

- [Every version](#every-version)
- [Reading the list](#reading-the-list)
- [The biggest jumps](#the-biggest-jumps)
- [Before the net: v31 to v57, +305 Elo](#before-the-net-v31-to-v57-305-elo)
- [Speed and mate-finding](#speed-and-mate-finding)

## Every version

- **v72.1** -- **the same search at a higher speed, and a UCI fix.** Net, settings and search tree are those of v72 (bench 250,810). The nodes per second rise by 69.7% on an AMD EPYC 7R32 with gcc, by 40 to 61% on a cloud Xeon and by 21% on an Apple M5 Pro. The largest part is a new AVX2 kernel for the net, so x86 gains more than Apple Silicon. The fix: over UCI, v72 searched every move on a new thread and lost its correction history each time. The match harness was not affected, so the results and ratings of v72 stand. *(Against v72 on the EPYC, 5,000 games each at 10+0.1, fixed length: **+81.15 ±5.2** from the speed alone, 1,798 wins, 2,551 draws, 651 losses; +89.78 ±5.3 against v72 as it played over UCI, 1,877 wins, 2,510 draws, 613 losses. The ledger counts matches at 50+0.5, so it stays at ~+984. Not measured in games on Apple Silicon.)*
- **v72** -- **a net trained on more data, correction history and two more tunes.** The new net has the size of v71's, so it costs the same time per position. Correction history is on for the first time: the engine remembers by how much its static eval was wrong in positions with the same pawns or pieces and corrects the next one. The first two forms of it lost 100 and 67 Elo. This one corrects before the hash table's score is used, and it learns from the corrected value. A quiet move that causes a cutoff now earns a much larger history bonus, and a node that fails low keeps the old hash move. 23 constants of the search come from two tunes in a row, 20,000 game pairs each. *(Everything together: **+117.63 ±3.7** vs v71 over a **fixed** 10,000 games at 50+0.5, 4,163 wins, 4,936 draws, 901 losses. No early stop, so the ledger advances: +866 -> **~+984**. The parts at 10+0.1, all stopped early, so they read high: the net +35.14 ±7.7, the history bonus and the correction history together +74.34 ±7.4, the kept hash move +12.10 ±5.8, the tunes +30.71 ±6.9 and +6.71 ±4.0. Bench 362,336 -> 250,810. The WDL model was refit on 2,100 games of the new net.)*
- **v71** -- **a wider network, a new clock rule and a full tune.** The net's first layer grows from 256 to 384 units per side. It runs at about three quarters of v70's nodes per second and still searches almost a ply deeper in games, because the search is more selective too: a late move limit for depth 1 to 10 replaces the old table that ended at depth 3. A cutoff by the hash move now counts for the move history, and every node clears the killer moves two plies further down. The engine also owns its clock rule. The old rule left a median of 18.5 s unused in a 50+0.5 game. At the end, 14 constants of the search and the clock were tuned together over 22,703 game pairs. *(Everything together: **+171.07 ±4.2** vs v70 over a **fixed** 10,000 games at 50+0.5, 5,181 wins, 4,199 draws, 620 losses. No early stop, so the ledger advances: +695 -> **~+866**. Parts at 50+0.5: the net with the first search changes +117.90 ±4.2, the clock rule +16.90 ±3.7, the late move limit +10.57 ±3.7, 10,000 games each; the tune +51.8 ±5.7 over 4,050 games. The parts were measured on different bases, so they do not add up to the total. Bench 683,814 -> 362,336. The WDL model was refit on the new net's games.)*
- **v70** -- **threat-aware history, and no check extensions.** Four changes are on by default now. The main history table is split by threats: a quiet move gets its own score for each case of its from square and its to square being attacked or not, so moving a piece out of danger and moving it into danger no longer share one number. A node that misses the hash table stores its static eval there as soon as it computes it, so a node that pruning cuts early does not pay for the net again on its next visit. Quiescence search skips the net when the cheap material-and-tables eval is already far outside the window. Check extensions are off. *(Threat history alone: +22.48 ±3.9 vs v69; the other three together: +24.60 ±4.0; all four: **+43.38 ±4.0** vs v69 over a **fixed** 10,000 games at 50+0.5. No early stop, so the ledger advances: +652 -> **~+695**. Bench 862,766 -> 683,814. The WDL model was refit on 27.6M scored positions from Pygin's games and barely moved.)*
- **v69** -- **the net scores the leaves too.** Quiescence search used to stand pat on the hand-written eval, while the net only gave the static eval that the pruning above it reads. The leaves were scored by a different function than the nodes that pruned on them. Now the stand-pat comes from the net as well, and the eval cache holds one scale at every depth. The score scale did not move: over 399 game positions at depth 9, the new score regresses on the old one with a slope of 1.015, so the WDL model stays as it is. *(Screen: +67.48 ±8.4 at 10+0.1, stopped early. Confirm: **+78.05 ±7.7** vs v68 over a **fixed** 3,200 games at 50+0.5. No early stop, so the ledger advances: +574 -> **~+652**. Bench 718,610 -> 862,766.)*
- **v68** -- **singular extensions and a sharper search.** Four search changes are on by default now. Singular extensions search the hash move one ply deeper when no other move comes close to it at a lowered bound. If the search without the hash move still beats beta, the node is cut (multicut). If the hash move is not singular but its stored score is at or above beta, it is searched one ply shallower. Continuation history orders quiet moves by how they did after the opponent's last move and our own move before it, and late-move reductions now read that history. The improving flag (is the side to move's static eval better than two plies ago?) changes the pruning margins and reductions again. It had been comparing the net's evals with hand-written ones, and that is fixed. *(Measured together: **+90.45 ±4.2** vs v67 over a **fixed** 10,000 games at 50+0.5. Singular extensions alone: +39.32 ±4.0; the two history changes together: +6.95 ±4.1; the improving flag was confirmed only inside the bundle. No early stop, so the ledger advances: +483 -> **~+574**. Bench 593,598 -> 718,610.)*
- **v67** -- **score fixes and a faster search.** Four fixes from the November bug hunt are now on by default. Checkmate on the 100th half-move counts as mate, not a 50-move draw. Won tablebase pawn endings get converted instead of shuffled. ProbCut no longer invents mate distances. A cached mate that no longer fits before the 50-move draw is not trusted. Futility pruning also tests quiet moves before making them, and the quiet-move sort stops at the late-move limit. Same nodes, **+5.1 to +6.1%** search-only NPS on x86. *(**+9.17 ±4.1** vs v66 over a **fixed** 10,000 games at 50+0.5 on x86. No early stop, so the ledger advances: +474 -> **~+483**. Bench 593,598, unchanged.)*
- **v66** -- **a tempo term for the net, and a faster search.** E-05 gives the net the +15 cp tempo bonus the hand-written eval always had; the node-identical NPS audit adds **+11.29% ±0.29%** search-only NPS on x86, **+4.57% ±0.45%** on arm64. Also carried: Chess960. *(Each alone vs v65, **fixed** 10,000 games at 50+0.5 on x86. Tempo: **+25.62 ±4.2**, after a 10+0.1 screen ACCEPTed H1. NPS audit: **+26.32 ±4.1**. No early stop, so the ledger advances: +422 -> **~+474**, assuming the two add (v66 vs v65 as a whole is unmeasured). Bench 672,025 -> 593,598.)*
- **v65** -- **a new evaluation network.** Same architecture and search as v64; `NNUE_FILE` moves to `nnue_v15_4f85b4f247cd.nnue`, plus small fixes and a 4-row NEON dot kernel (4.5% fewer search cycles on arm64). *(**+61.91 ±4.3** over a **fixed** 9,976-game budget at 50+0.5 on x86. No early stop, so the ledger advances: +360 -> **+422**. 10+0.1 arm64 screen: +60.46 ±8.5, ACCEPT H1. Bench 785,901 -> 672,025.)*
- **v64** -- **a new net, and four settings that only pay together.** Four search parameters that each measured as nothing alone (`LMR_DIV` 170, `SEE_SCALED_K` 75, two clock settings) pass as one change; a profile-guided build adds **+4.7%** speed, node-identical. *(Bundle: **+6.19 ±4.1** over 11,896 games at 50+0.5, SPRT[0,4] LLR +2.969 **ACCEPT H1**; its first tranche ran a **full** 10,000 games at +5.94 ±4.4. Net, on top of the bundle: **+78.82 ±8.3** over 3,004 games, LLR +9.264 **ACCEPT H1**. Bench 1,123,567 -> 785,901.)*
- **v63** -- **losing captures near the leaves are no longer searched, and v62's rejected TT rule is gone.** FI-38 skips a SEE-losing capture (over 50cp per remaining ply) at depth 6 or less, off the PV, on v61's core again. *(HEAD vs v61: **+20.95 ±7.9** over 3,006 games, SPRT[0,4] LLR +3.049 **ACCEPT H1**. FI-38 K=50 on top: **+9.50 ±6.0** over 6,802 games, LLR +2.961 **ACCEPT H1**, after +9.34 ±5.3 on the 10+0.1 screen; K=75 and K=100 were NULL. All at 50+0.5 and **stopped early, so the ledger is not advanced**; a fixed-budget run vs v61 is owed. Bench 1,203,792 -> 1,123,567.)*
- **v62** -- **the aspiration window stopped fighting itself.** A score-scaled opening delta, a midpoint `beta` on fail-low and 1.5&times; growth end the low/high oscillation out to the 1920 fallback. v62 also shipped the already-rejected b05 FI-115 completion (ACCEPT H0, LLR -5.98), shared by both A/B arms and reverted in v63. *(**+18.40 ±7.6** at 50+0.5 over 3,439 games, SPRT[0,4] LLR +2.959 **ACCEPT H1**, and **+2.969 ACCEPT** on the 10+0.1 screen. Both **stopped early, so the magnitude is bound-biased and the ledger is not advanced on it**; a fixed-budget run is owed. Bench 1,140,099 -> 1,203,792.)*
- **v61** -- **dead entries in the transposition table are now evicted first.** An entry whose piece count exceeds the root's can never recur, so it goes first. Plus a two-cache-line TT prefetch, +1.09% NPS. *(**+15.89 ±4.2** over a **fixed** 10,000-game budget at 50+0.5, 192 MiB both sides. No early stop, so the ledger advances: +338 -> **+354**. A cold-TT bench cannot see the rule, so the signature stays 1,140,099.)*
- **v60** -- **the first net trained on real games, not generated ones.** Only `NNUE_FILE` moves, to `nnue_v12_bf86c4ced057.nnue`, learned from **24,825,823 positions harvested out of Pygin's own A/B match logs** with the game-result term off (`LAMBDA 1.0`), because **1,479/1,479** of those logs' repetition draws were phantom. *(GSPRT[0,4] LLR **+2.957 ACCEPT** at 793 pairs vs `Old Engine/59`, TIMED 50+0.5, 1,594 games -> +42.50 ±17.3, **stopped early, so the magnitude is bound-biased and the ledger is not advanced on it**. Against the v10 net it drew over a full 10,000 games.)*
- **v59** -- **lazy NNUE evaluation, and the first release measured as exactly the config that ships.** `LAZY_NNUE` skips the net's forward pass wherever a cheap bound already decides the node (bench 1,074,820 -> **1,214,534**). v58's +19.11 had been measured with it ON while v58 shipped it OFF. *(GSPRT[0,4] LLR **+2.950 ACCEPT** at 2,264 pooled pairs vs `Old Engine/58`, TIMED 50+0.5 on x86 -> **+13.84 ±6.4**, stopped early so the magnitude is bound-biased.)*
- **v58** -- **the first HCE/NNUE hybrid, and the first net that pays.** `USE_NNUE` arms `nnue_v4_6f910e35bb1e.nnue` inside negamax; the Elo is *net* of the roughly 30% NPS it costs. The only change from v3, which read **+0.52 ±6.8**, is the **learning-rate schedule**: cosine in place of flat took held-out val 0.074417 -> 0.066663. *(**+19.11 ±7.8** over 3,404 games TIMED 50+0.20 on x86, GSPRT[0,4] LLR **+2.950 ACCEPT** at 1,702 pairs. An arm64 confirmation is owed: v3 read +5.70 ±4.6 there. Bench 1,145,629 -> **1,074,820**.)*
- **v57** -- **the last pure-HCE release.** Host layer only and **node-identical** (bench 1,145,629), so no A/B was spent: a ponderhit honours the soft-stop (1.666 s → 0.686 s), the soft-stop knobs are on UCI, and `cuci.py` stops overwriting them with a hardcoded 0.55.
- **v56** -- **ProbCut**: a qsearch filter at `beta + 200` is confirmed by a reduced-depth search before anything is cut. Cuts **21.6% of nodes** at fixed depth (bench 1,461,732 → 1,145,629). *(**+11.44 ±6.9** over 5,924 games TIMED 50+0.20, GSPRT[0,4] LLR **+2.953 ACCEPT**; the `--nodes` campaign read **+4.11 ±4.2** over 21,806 games, so the fixed-node instrument reads CONSERVATIVE.)*
- **v55** -- **node-identical speed pair**: FI-11 pin-aware legality + FI-42 the (mg,eg,phase) accumulator on Board. Same moves (bench UNCHANGED at 1,461,732), found faster: **+8.3% NPS on x86, +13.5% on arm64**. *(**+9.66 ±8.2** over 6,874 games, TIMED 50+0.20, GSPRT[0,4] LLR +2.946 ACCEPT; **~1.16 Elo per 1% NPS**)*
- **v54** -- **PST retune** (736 piece-square entries fitted, 735 values moved; GSPRT[0,2] LLR +7.806, 11.7k games, second-largest release) *(**+31.20 ±5.6**)*
- **v53** -- **Texel eval retune** (44 scalars refitted on 4M own-self-play positions, game-result labels; LLR +9.918, 12k pooled games, largest single release) *(**+37.52 ±6.3**)*
- **v52** -- null-move refinements (no double null + eval-scaled R; 12k pooled games) *(+6.63 ±4.5)*
- **v51** -- root-move LMR (late quiet root scouts reduced; 9.3k pooled games) *(+11.12 ±5.3)*
- **v50** -- rule50 TT staleness guard + depth-independent TT mate handling (null kept as correctness) *(+1.60 ±6.8)*
- **v49** -- cuckoo upcoming-repetition (forcible draw scored one ply early; null kept as correctness) *(+0.97 ±6.8)*
- **v48** -- qsearch TT-quality batch (TT value sharpens stand-pat; 21.6k games) *(+4.73 ±3.2)*
- **v47** -- TT to 192 MB (diminishing) + MultiPV (node-exact off) *(+3.16 ±6.8)*
- **v46** -- transposition table doubled to 96 MB (borderline) *(+5.94 ±6.8)*
- **v45** -- TT search value sharpens the pruning eval (same NPS, smarter cuts) *(+13.52 ±6.8)*
- **v44** -- TT prefetch (node-identical, +5–6 % NPS) *(+13.31 ±6.8)*
- **v43** -- verified-null REMOVED (the insurance cost ~1 ply) *(+5.18 ±6.8)*
- **v42** -- cannot-win eval clamp (correctness) *(+3.27 ±6.8)*
- **v41** -- verified null + 50-move + TT-store policy (correctness) *(-2.88 ±6.8)*
- **v40** -- FIDE-exact en-passant hashing (correctness) *(+4.31 ±6.8)*
- **v39** -- incremental Zobrist + eval-in-TT + NPS batch *(+8.86 ±6.8)*
- **v38** -- score-hygiene batch (correctness) *(+1.36 ±6.8)*
- **v37** -- exact PV (correctness) *(+0.17 ±6.8)*
- **v36** -- staged move ordering *(+24.67 ±6.8)*
- **v35** -- noisy-only qsearch gen + qsearch TT *(≈ +72)*
- **v34** -- check extensions *(+6.81 ±6.8)*
- **v33** -- transposition table kept warm across moves *(+23.52 ±6.8)*
- **v32** -- internal iterative reduction *(+7.30 ±6.8)*
- **v31** -- **C search core** (whole per-node loop in C) *(29W/1D/0L gate ¹)*
- **v30** -- stability-scaled time (U-06); last Python *(+10.91 ±6.8)*
- **v29** -- soft-stop time management (P-35) *(+38.34 ±6.9)*
- **v28** -- node-identical speed batch (+4 %) *(+13.13 ±6.0)*
- **v27** -- node-identical speed batch (+12 %) *(+35.17 ±7.7)*
- **v26** -- node-identical speed batch *(+41.90 ±5.7)*
- **v25** -- 18-item bug block; Lazy-SMP production fixes *(+2.91 ±11.6)*
- **v24** -- TT-dispatch de-branching (± is the v21→v24 span) *(+11.75 ±6.8 ²)*
- **v23** -- Zobrist dispatch de-branching (code quality) *(≈ +0 est ²)*
- **v22** -- nine correctness bug fixes + six NPS wins *(≈ +8 est ²)*
- **v21** -- capture history, SEE capture pruning, LMR losing captures *(+16 ±10 ⁴)*
- **v20** -- rook-on-7th, mobility area, threats; one-call C eval *(+45 ±11 ⁴)*
- **v19** -- lock-free shared TT, multi-process SMP, packed move word *(≈ +5 est ⁵)*
- **v18** -- incremental Zobrist hashing (off by default; SMP infra) *(≈ +0 est ⁵)*
- **v17** -- **move generation ported to C** (`movegen.c`) *(+69 ±16 ³)*
- **v16** -- **evaluation ported to C** (`eval_c.c`) *((in ³))*
- **v15** -- LMR-divisor tune (tie); probcut tried & removed *(≈ +0 est ⁵)*
- **v14** -- Syzygy TB probe, internal iterative reduction, pawn hash *(≈ +8 est ⁵)*
- **v13** -- eval-weight retune *(≈ +4 est ⁵)*
- **v12** -- check-extension budgeting + max-extensions cap *(≈ +4 est ⁵)*
- **v11** -- incremental base eval (byte-identical) *(≈ +3 est ⁵)*
- **v10** -- TT refactor (two-tier + depth-preferred replacement) *(≈ +8 est ⁵)*
- **v9** -- late-move pruning, history malus, improving heuristic *(≈ +12 est ⁵)*
- **v8** -- quiescence stand-pat, trade-down simplify, PV extraction *(≈ +12 est ⁵)*
- **v7** -- pin evaluation *(≈ +4 est ⁵)*
- **v6** -- lone-king endgame eval fix *(≈ +8 est ⁵)*
- **v5** -- recapture extension *(≈ +3 est ⁵)*
- **v4** -- SEE move ordering + losing-capture pruning *(≈ +20 est ⁵)*
- **v3** -- endgame mop-up, contempt draws, counter-moves *(≈ +15 est ⁵)*
- **v2** -- search + eval build-out: PVS, futility, LMR, aspiration, pawn/mobility/king-safety eval, book *(≈ +120 est ⁵)*
- **v1** -- first working engine (naive negamax + material eval) *(--)*

## Reading the list

- **Elo Δ** is the A/B vs the previous version (C-era = 10,000 games). It is
  not summable down the whole column, because the TCs differ (Python era
  assorted ⁴, v32–36 at 45+0.10, v37–47 at 50+0.20, v48+ on `--nodes`).
- **`est` ⁵** is a feature-based estimate, not an A/B; the real anchor is ≈2442
  by v25.
- **Bundled A/Bs:** v16+v17 vs v15 = +69 ±16 ³; v22–24 vs v21 = +11.75 ±6.8 ².
  v31's ≈+215 ¹ was odds-derived on the pre-`45dd989` harness and is
  **withdrawn**; the v30→v31 gate (29W/1D/0L over 30 games) stands on its own.

## The biggest jumps

| Jump | NPS | What |
|---|---|---|
| **v15→v17** | 28.7k → 52.7k | eval, then movegen ported to C (byte-identical) |
| **v25→v28** | 49.1k → 69.0k | node-identical speed batches |
| **v30→v31** | 69.0k → **2.34M (~34×)** | whole per-node loop moves to C |
| **v34→v36** | 2.13M → 3.19M | noisy-only qsearch gen + staged ordering |
| **v43→v44** | 3.23M → 3.67M | TT prefetch: +13.31 ±6.8 Elo, ~2.7 Elo per 1% NPS |
| **v53** | -- | Texel eval retune: +37.52 ±6.3 Elo, the biggest eval change before the net |
| **v54→v55** | +8.3% x86, +13.5% arm64 | pin-aware legality + eval accumulator, node-identical: +9.66 ±8.2 Elo, ~1.16 Elo per 1% NPS |
| **v55→v56** | -- | ProbCut: **+11.44 ±6.9 timed** (+4.11 on `--nodes`) at -21.6% nodes; S-06 pool +9.83% at 4 threads |
| **v56→v57** | -- | host layer only, node-identical. **Last pure-HCE release** |
| **v57→v58** | 1.48× → **1.11×** | NNUE armed: **+19.11 ±7.8 timed** while giving the net about a quarter of the NPS. First hybrid; the gain is the training schedule, not the architecture |
| **v60→v61** | 1.21× | dead-entry TT eviction (FI-115, ours): **+15.89 ±4.2** over a fixed 10,000 games |
| **v63→v64** | 1.08× | a new net on top of a four-setting bundle: **+78.82 ±8.3** for the net, stopped early, so not in the ledger |
| **v64→v65** | 1.08× → 1.16× | the v15 net: **+61.91 ±4.3** |
| **v65→v66** | 1.23× | tempo term for the net (+25.62 ±4.2) and the node-identical NPS audit (+26.32 ±4.1, +11.29% on x86) |
| **v67→v68** | 1.16× | singular extensions, continuation history, improving flag: **+90.45 ±4.2** |
| **v68→v69** | not swept yet | the net scores the qsearch leaves too: **+78.05 ±7.7** |
| **v69→v70** | not swept yet | threat-aware history, early TT eval store, lazy net in qsearch, no check extensions: **+43.38 ±4.0** |
| **v70→v71** | not swept yet | a 384-wide net, a new clock rule, one late move limit for depth 1 to 10, 14 tuned constants: **+171.07 ±4.2**, the largest C-era step |
| **v71→v72** | not swept yet | a net trained on more data, correction history, a larger history bonus, two tunes of 23 constants: **+117.63 ±3.7** |

From v58 on, the NPS column is single-thread speed as a multiple of v31, from one
sweep of every version on one Mac (the speed chart below). A single version's
step in that sweep is only good to about 10%, so a paired measurement is given
where one exists. The ×-figures this table used to show for v54 to v58 came from
an older column that mixed machines, so they are replaced.

*Not visible as NPS:* v39→v40 (ep-key merge) and the v41→v43 verified-null
removal are nodes-to-depth gains at flat speed.

## Before the net: v31 to v57, +305 Elo

<img src="elo_c_era.svg?v=71" width="100%" alt="Cumulative A/B Elo from v31=0 to +305 at v57, before the neural net"/>

Each step is the A/B result against the version before it. v31 is the first
version with the whole per-node search in C (~34× faster than v30), so it is the
zero of this table.

| Version | Step | Total | Version | Step | Total | Version | Step | Total |
|---|---:|---:|---|---:|---:|---|---:|---:|
| v31 | 0 (baseline) | 0 | v40 | +4.31 | +149 | v49 | +0.97 | +196 |
| v32 | +7.30 | +7 | v41 | -2.88 | +146 | v50 | +1.60 | +198 |
| v33 | +23.52 | +31 | v42 | +3.27 | +149 | v51 | +11.12 | +209 |
| v34 | +6.81 | +38 | v43 | +5.18 | +155 | v52 | +6.63 | +216 |
| v35 | +72.00 | +110 | v44 | +13.31 | +168 | v53 | +37.52 | +253 |
| v36 | +24.67 | +134 | v45 | +13.52 | +181 | v54 | +31.20 | +284 |
| v37 | +0.17 | +134 | v46 | +5.94 | +187 | v55 | +9.66 | +294 |
| v38 | +1.36 | +136 | v47 | +3.16 | +191 | v56 | +11.44 | +305 |
| v39 | +8.86 | +145 | v48 | +4.73 | +195 | v57 | +0.00 | +305 |

## Speed and mate-finding

<img src="speed_progression.svg?v=68" width="100%" alt="Single-thread speed as a multiple of v31, peaking at 1.48x and ending at 1.16x"/>

<img src="mate_progression.svg?v=71" width="100%" alt="Mate-finding on mates2000.epd across the C era, rising from 23.8% at v31 to a 50-52% plateau, dipping to 37.9% at v58 and climbing to 56.1% at v71"/>

The speed of v69 to v72.1 is not swept yet. v72 has no mate-finding run yet; v71 finds 56.1% of the 2,000 mates in
`mates2000.epd` at 0.25 s each, the most of any version measured. Mate-finding does
**not** track Elo, though: it sat at ~51% from v39 on and then fell to about 40%
as the search got more selective and the net came in, although the versions in
between did not get weaker in games. Where a tactical suite and an A/B disagree,
the A/B decides. v68 to v71 were measured in a separate session, which reads
0.8 points higher for v68.
