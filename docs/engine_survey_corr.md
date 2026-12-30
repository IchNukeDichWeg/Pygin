# Correction history in Pygin: why it lost, and how to retry

A companion to [engine_survey.md](engine_survey.md), section 4.5. Read-only
survey, 18.12.2026. Nothing was built or run.

**Update 29.12.2026.** V1 (section 5) is built as `CORR_FULL = 3`, on by
default since v72. Its screen passed on 30.12.2026: +41.46 ±6.8 over 3,014 games at 1.75M
nodes, stopped early. Counts on v71 (depth 15 or 16, 8 positions) change
two weights in section 4. D1 is smaller than written there: about 4% of the
evaluated nodes take the TT value, 6% with the correction on. D3 no longer
shows: mode 1 now averages 37 cp with 0.3% at the cap, against 64 cp and 47%
on v67. D2 holds: the mean correction falls from 43 cp to 25 cp when the
tables learn against the corrected eval.

Pygin checkout: current main (c2636ef). Pygin line numbers are `csearch.c:N` and
`cengine.py:N` in that tree.

Reference engines were read from local clones. Their line numbers refer to
these commits:

| Engine | Commit | Files read |
|---|---|---|
| Stockfish | 84eda06 (13.12.2026) | src/search.cpp, src/history.h, src/position.h, src/uci.cpp |
| Obsidian | 720614a | src/search.cpp, src/history.h |
| Reckless | 8d7d1dd | src/search.rs, src/history.rs, src/evaluation.rs |
| Alexandria | 5df088e | src/search.cpp, src/history.cpp, src/eval.h, src/tune.h |
| JustBot | 81e75bc | src/search.rs, src/search/data.rs, src/types/history.rs |
| Hobbes | e413e29 | src/search.rs, src/search/correction.rs, src/search/parameters.rs |
| Berserk | 3e3c96b | src/search.c, src/history.c, src/history.h |
| Stash | 0016be8 | src/sources/search.c, src/include/history.h |
| Viridithas | 976673b | src/search.rs, src/history.rs |

Labels: **[V]** = verified in code. **[I]** = inferred, not measured.

---

## 1. The short answer

The conclusion in `cengine.py:1446-1465` ("the loss is in applying a learned
correction to this net's pruning eval at all") is not supported. Both tested
modes share the same structural differences from every reference engine, and
three of them can each plausibly cost tens of Elo:

1. **Double correction through the TT-sharpened eval [V].** Pygin first
   replaces the raw eval with the TT search value (FI-25, `TT_EVAL_SHARPEN`,
   on since v45), and then adds the correction on top
   (`csearch.c:5381-5405`). Every reference engine does the opposite: correct
   the raw eval first, then let the TT value replace the corrected eval, with
   no correction added to a search value. In Pygin a TT-sharpened node prunes
   on "search result + learned bias", so the bias is counted twice. FI-109
   (`CORR_HIST`, the 31.08 "corrhist" campaign) had the same order
   (`csearch.c:5392`), so all three attempts carried it.
2. **Mode 2 copied the gravity rule but not its residual target [V].** Every
   gravity engine updates with `best - corrected_eval`. Pygin updates with
   `best - raw_eval` (`csearch.c:5992`). With gravity, the raw target has no
   mean-gap fixed point: an entry settles at `1024 * E[bonus] / E[|bonus|]`, so
   the applied correction is about `100 cp * (sign consistency of the gap)`,
   whatever the size of the gap [I, algebra]. A steady +5 cp gap with 15 cp
   of Gaussian noise reads out as about 40 cp.
3. **Mode 1's EWMA learned 8x faster than the consensus [V].** Weight is
   `min(depth+1,16) * 8 / 256`, up to one half per update (`csearch.c:3819`,
   `3833`). Stash uses `min(depth+1,16) / 256`, at most 1/16
   (`stash src/sources/search.c:1675`, `src/include/history.h:112-118`). Each
   Pygin table may range to +-512 cp (`csearch.c:3715`), Stash +-32 cp
   (`history.h:31`). With entries that large, the summed read-out often hits
   its own 100 cp cap (`g_cf_cap`, `csearch.c:3771`), which fits the measured
   "mean 64 cp, 47% at the 100 cp cap".

Two more Pygin-specific conditions made it worse at the time of the screens:

4. **The v67 qsearch stand-pat was the hand-crafted eval [V].** `QS_NNUE`
   only became default in v69 (`cengine.py:1828`), and both CORR_FULL screens
   ran against v67 (`NNUE/shims/engine_corrfull*.py`). So at the shallow
   nodes that make up most updates, `best` came from HCE leaves while
   `static_eval` was the net. The tables learned an HCE-minus-net offset per
   pawn structure and piece set, and then pushed the net's pruning eval toward
   the HCE view [I].
5. **Fail-soft RFP returns the full corrected eval [V]**
   (`csearch.c:5414-5416`, `RFP_BLEND` off). All six reference engines return
   a value pulled toward beta. A full return feeds the correction back into
   the parent's search score, which the parent then learns again. Together
   with item 1 the loop gain can exceed 1 and drive entries to the cap [I].

The `QS_NNUE` change alone is a valid "new reason" under the do-not-retry note.
D1, D2 and D6 in section 4 are code divergences that were never tested.

---

## 2. Pygin implementation, as built

All [V].

| Item | Pygin | Where |
|---|---|---|
| Tables | `g_cf_pawn[2][16384]`, `g_cf_np[2][2][16384]` (stm, owner), int16, per thread | `csearch.c:3712-3713`, `3772-3773` |
| Pawn key | From scratch every call: XOR of `Z_PSQ[c][PT_PAWN][sq]` | `csearch.c:3725-3732` |
| Non-pawn key | From scratch: `cf_mix` of each piece-type bitboard of colour c, kings included | `csearch.c:3789-3803` |
| Readout mode 1 | `(2*pawn + npw + npb) / (4*32)` cp, clamped +-100 | `csearch.c:3804-3816` |
| Readout mode 2 | `(2*pawn + npw + npb) * 25 / 1024` cp, max 100 by construction | `csearch.c:3810-3811` |
| Update mode 1 | EWMA toward raw gap, weight `min(depth+1,16)*8/256`, entry +-512 cp | `csearch.c:3817-3823`, `3843-3845` |
| Update mode 2 | `bonus = clamp(gap*depth/8, +-256)`, gravity limit 1024, raw gap | `csearch.c:3824-3840` |
| Update site | At the TT store, after the move loop | `csearch.c:5985-5992` |
| Update conditions | `want_eval`, `!lazy_used`, `!in_chk`, `!excluded`, best move not capture/promo, best non-mate, `(best < static && flag != LOWER) or (best > static && flag != UPPER)` | `csearch.c:5985-5991` |
| Gap reference | `static_eval` = RAW net eval | `csearch.c:5992` |
| Applied to | `prune_eval` in negamax, AFTER the TT sharpen | `csearch.c:5381-5405` |
| Consumers of `prune_eval` | RFP (`5411-5416`), razoring (`5419-5425`, margin 0 so off), NMP gate and R (`5427-5436`), frontier futility (`5694-5697`, `5722-5725`, `5762-5765`) | |
| Not corrected | `improving` and the seval stack (`5368-5377`), hindsight (`5349-5361`), LMR, ProbCut, lazy-eval nodes | |
| qsearch | Stand-pat corrected only when QS_NNUE puts the net there, BEFORE `qs_sharpen_stand` | `csearch.c:4915-4920`, `5016-5021` |
| TT eval store | Raw (`store_eval = static_eval`) | `csearch.c:5346` |
| Lifetime | Wiped once per game via `cs_new_game` generation | `csearch.c:6056-6062`, `6353-6359` |
| Eval units | Net output `cp = out * 400 / 8128` (cp), margins in cp: RFP 80/ply depth <= 6, futility 150 | `NNUE/nnue.c:25`, `csearch.c:4048-4050` |

Toggle state at the time of the screens (v67): `TT_EVAL_SHARPEN` True
(`cengine.py:855`), `LAZY_NNUE` True (`1986`), `RFP_BLEND` False (`1860`),
`FH_BLEND` False (`1869`), `IMPROVING` False (became the v68 default,
`1495`), `QS_NNUE` False (v69 default, `1828`). With `IMPROVING` off,
`want_eval` is false at PV nodes (`csearch.c:5306`), so there was no update and
no correction at PV nodes.

---

## 3. Reference engines

### 3.1 Comparison table

"Residual" = the update uses `best - corrected_eval`. "TT then corr" = the
TT value replaces the corrected eval, nothing is added on top.

| Engine | Keys and sizes | Update conditions | Bonus | Corrected eval used in | TT stores | RFP return |
|---|---|---|---|---|---|---|
| **Pygin mode 1** | pawn, np W, np B; 16k per stm; int16; entry +-512 cp | not in check, best move not capture (best move = highest scorer, even at fail-low), bound agrees with sign, not excluded, not lazy; non-PV only under v67 | EWMA to RAW gap, weight up to 1/2 | prune_eval after TT sharpen: RFP, NMP, futility; qsearch only with QS_NNUE | raw | full `prune_eval` |
| **Pygin mode 2** | same | same | gravity 1024, `clamp(raw_gap*d/8, +-256)` | same | raw | full `prune_eval` |
| **Stockfish** | pawn [queen present], minor, np W, np B; 131072 bundles per thread, stm XORed into keys (`position.h:320-326`); cont-corr plies 2/4/6; i16, limit 1024 (`history.h:41`, `161-177`) | not in check, `!(bestMove && capture)`, `(bestValue > staticEval) == bool(bestMove)`; bestMove only set when alpha raised (`search.cpp:1598-1600`); also on multicut when `value > staticEval` (`1352-1359`) | `clamp(res*depth*(bestMove?12:19)/128, +-256) * 1057/1024`; per table x1, x144/128, x179/128 (`search.cpp:1704-1713`, `118-139`) | `ss->staticEval` corrected (`892`, `902`); `eval` = ttValue if bound vs corrected (`895-897`); razor, RFP on `eval`; NMP gate and R on corrected staticEval (`1074-1081`); improving corrected (`918`); qsearch stand-pat corrected then TT (`1793-1816`); `|cv|` widens RFP margin (`1065`), cuts LMR (`1398`), shrinks SE margins (`1331`) | raw (`904-906`, `1693-1701`) | `(702*beta + 322*eval)/1024` (`1068`) |
| **Obsidian** | pawn, np W, np B [key % 32768][stm]; cont-corr ply 2; int16 limit 1024 (`history.h:7-43`) | not in check, not (bestMove && capture), `canUseScore(bound, best, staticEval)` (`search.cpp:1223-1227`, `415-417`) | `clamp(res*depth/8, +-256)`, gravity (`1229-1238`) | 50-move scaled, then corrected, clamped (`374-388`); then ttScore replaces (`835-837`); RFP/razor/NMP on `eval`; futility on corrected staticEval (`1020`); improving corrected (`847-850`); qsearch corrected then TT (`543-550`) | raw (`832`, `1243`) | `(eval+beta)/2` (`868`) |
| **Reckless** | pawn, np W, np B [16 fifty-move buckets][stm][65536]; cont-corr plies 2, 4; max 14605 (`history.rs:159-189`) | not in check, best move not noisy, `!(Upper && best >= eval)`, `!(Lower && best <= eval)` (`search.rs:1193-1199`) | `clamp(148*depth*res/128, -4678, 2496)`, gravity (`1424-1430`) | corrected after material/optimism/50-move scaling (`evaluation.rs`); `estimated_score` = TT value vs corrected (`471-482`); razor/RFP/NMP on it (`540-589`); `|cv|` in margins and LMR (`556`, `732-735`, `865`, `943`); qsearch corrected then TT (`1284-1296`) | raw (`465`, `1189`) | `lerp(est, beta, 0.6945)` (`563`) |
| **Alexandria** | pawn, np W, np B [stm][32768]; cont-corr ply pairs; int, limit 1024, grain 256 (`history.h:17-19`) | not in check, best move not tactical, `!(LOWER && best <= se)`, `!(UPPER && best >= se)` (`search.cpp:947-951`) | `clamp(res*depth/8, +-256)`, gravity (`history.cpp:186-197`); weights 24/32/29/23 over 256 (`tune.h:193-196`) | 50-move and material scaled, corrected, clamped (`eval.h:36-46`); ttScore replaces after (`515-517`); RFP/NMP/razor on `eval`; futility on corrected (`726`); qsearch corrected (`1017-1029`) | raw (`525`, `955`) | `(eval - margin + beta)/2` (`578`) |
| **JustBot** | pawn, np W, np B [stm][16384]; cont-corr plies 2, 4; max 11706 (`history.rs:152-175`) | not in check, best move none or quiet, bound agrees with sign vs corrected (`search.rs:786-793`) | `clamp(198*depth*res/130, -4385, 2335)`, gravity (`data.rs:180-186`); readout sum/62 (`208-232`) | `static_eval = raw + corr` (`search.rs:282-285`), no TT-value sharpen at all; razor/RFP/NMP/probcut on it (`347`, `361`, `372`, `418`); LMR `-= |corr|` (`599`); qsearch corrected (`864-868`) | raw (`290-300`) | `ilerp(eval, beta, 665/1024)` (`361`) |
| **Hobbes** | pawn, np W, np B, major, minor [stm][16384]; cont-corr plies 1, 2; i32 max 14734 (`correction.rs:16-30`, `135`) | not in check, not singular, `bounds_match` vs corrected, best move none or quiet or SEE-losing (`search.rs:1054-1063`); also at upcoming repetition with score 0 (`183-189`) | `clamp(mult*depth*res/div)` per table (`correction.rs:185-192`, `parameters.rs:222-251`); RE-corrects with fresh tables just before the update (`1048-1051`) | `static_eval = raw + corr` (`295-296`); RFP/razor/NMP on it (`373-387`); no TT sharpen of static eval; qsearch corrected (`1187-1188`) | raw (`282-290`) | `lerp(beta, eval, f)` (`376`) |
| **Berserk** | pawn, np W, np B, 131072 shared; cont-corr 2 plies (`history.h:29-38`, `96-104`) | not in check, best move not capture, bound vs corrected (`search.c:974-977`) | `clamp(K*res*depth)`, gravity (`history.c:95-104`) | corrected, then 50-move scaled, then TT score replaces (`search.c:119-145`) | raw (`135`, `972`) | n/a (not read) |
| **Stash** (EWMA form) | pawn, np W, np B, minor, major [stm][16384]; grain 256, entry +-32 cp (`history.h:28-31`) | not in check, best move not noisy, bound vs corrected (`search.c:1336-1340`) | EWMA, weight `min(16, depth+1)/256` toward residual (`search.c:1675`, `history.h:105-120`) | `static_eval = raw + corr` (`878`, `888`); qsearch (`1428`, `1438`) | raw | n/a |
| **Viridithas** | pawn, np W, np B, minor, major | not in check, not tactical-and-SEE-good, bound vs FRESH corrected eval (`search.rs:1695-1703`); also at upcoming repetition (`823-829`) | `clamp(res*depth*ttcomplexity/64, +-max/4)` (`history.rs:195-211`) | corrected `adj_shuffle` (`978`, `1008`) | raw | n/a |

### 3.2 Consensus (all nine references agree) [V]

- The correction is added to the raw eval first. Where a TT value sharpens the
  eval, it replaces the corrected eval and nothing is added after it.
- The update gap is measured against the corrected eval (residual), never the
  raw eval. Hobbes and Viridithas even re-read the tables just before the
  update.
- The capture filter only reads a best move that raised alpha. At a
  fail-low node there is no best move, so the update always passes that filter.
- The TT stores the raw eval.
- The qsearch stand-pat is corrected.
- RFP returns a value pulled toward beta, never the full eval.
- `improving` reads the corrected eval (Stockfish, Obsidian, Alexandria,
  JustBot, Hobbes, Reckless).
- Stockfish, Reckless, JustBot and PlentyChess (read in part, not in the
  tables above) also use `|corr|` as
  an uncertainty signal: wider margins, less LMR.

### 3.3 Units [V, arithmetic]

Pygin's eval is in centipawns (`nnue.c:25`), and so are its margins. Stockfish
works in internal units: `to_cp = 100 * v / a`, with `a` = 304 at the anchor
material (`uci.cpp:532-588`), so 1 cp is about 3.04 internal units.

| Quantity | Stockfish, in cp | Pygin mode 2 |
|---|---|---|
| cp per pawn-table entry unit | 14120 / 131072 / 3.04 = 0.035 | 2 * 25 / 1024 = 0.049 |
| cp per non-pawn entry unit (each) | 12401 / 131072 / 3.04 = 0.031 | 25 / 1024 = 0.024 |
| Max from pawn + 2 non-pawn | ~100 cp | 100 cp |
| Entry units per cp of gap per ply | 3.04 * 12/128 * 1057/1024 = 0.29 | 1/8 = 0.125 |

The ported constants land at the same readout scale as Stockfish; Pygin only
learns about 2.3x slower per update. Units are **not** the cause of the loss.

---

## 4. Every difference in Pygin

Ordered by how much each could cost. "Tens of Elo?" is my judgement [I] unless
stated otherwise.

| # | Difference | Evidence | Modes | Tens of Elo? |
|---|---|---|---|---|
| D1 | **Correction added after the TT sharpen.** A node with a usable TT bound prunes on `tt_value + corr`. The TT value is already a search result, so the bias is counted twice. The sharpen also compares the TT value with the raw eval, not the corrected one. qsearch has the right order (`4915-4921`), negamax does not. | `csearch.c:5381-5388` then `5403-5405`; reference order e.g. `stockfish search.cpp:892-897`, `obsidian search.cpp:824-837` | 1, 2, FI-109 | **Yes.** It hits every TT-sharpened non-PV node. In iterative deepening most nodes revisited from the previous iteration have a TT hit [I]. A 28-64 cp error is comparable to the RFP margin of 80 cp/ply at depth 1-2. |
| D2 | **Raw gap target with the gravity rule.** The entry's equilibrium is `1024*E[b]/E|b|`, so the correction is ~`100 cp * sign consistency`, not the mean gap. | `csearch.c:5992` (`best - static_eval`, raw); every reference uses the corrected eval (table above) | 2 | **Yes.** Over-corrects whenever gaps are small but one-signed, which the bound-agreement filter makes them. |
| D3 | **EWMA rate 8x the consensus, table range 16x.** Weight up to 128/256; entries to +-512 cp. | `csearch.c:3819`, `3832`, `3715`; Stash `min(16,d+1)/256`, +-32 cp | 1 | **Yes.** It is the measured "47% at the cap". |
| D4 | **HCE leaves in v67.** With `QS_NNUE` off the qsearch stand-pat was HCE, so shallow gaps were HCE-vs-net offsets, learned per pawn structure and piece set. | `cengine.py:1828`; `nnue.c` header "HCE stand-pat"; shims say "v67 exactly" | 1, 2 | **Plausibly.** The pawn and non-pawn keys are exactly what an HCE-vs-net material/structure offset depends on. Gone on v69. |
| D5 | **Full fail-soft RFP return of the corrected eval.** The parent's `best` contains the child's correction, which the parent learns again. With D1 the loop gain can exceed 1. | `csearch.c:5414-5416`; references return a blend toward beta (table above) | 1, 2 | **Interacts.** Alone (RFP_BLEND) it measured NULL; with a correction it raises the gain of the loop. |
| D6 | **Capture filter at fail-low reads an arbitrary move.** Pygin sets `best_move` for the first move and every new maximum, even below alpha. A fail-low node whose highest-scoring move is a capture never updates. References have no best move at fail-low. | `csearch.c:5708`, `5852`, filter `5987-5988`; `stockfish search.cpp:1598-1600`, `obsidian search.cpp:604-605`, `alexandria search.cpp:898-899` | 1, 2 | **Possibly.** Captures are searched first, so they often hold the highest fail-low bound. That skips negative-gap updates more than positive ones, which biases corrections upward and makes RFP/NMP prune more [I]. |
| D7 | **NPS cost charged.** Three keys from scratch at the read and again at the update. Measured -5.1% NPS on the Mac (commit b830198). The `--nodes` budgets are NPS-calibrated (`match.py:11-21`). | `csearch.c:3804-3809`, `3838-3845` | 1, 2 | **No.** About -6 Elo by the ~1.16 Elo per 1% NPS rule [I]. |
| D8 | **No updates or correction at PV nodes** under v67 (`IMPROVING` off makes `want_eval` false there). | `csearch.c:5306` | 1, 2 | No. Coda measured +1.8 for updating at all node types. On v69 `IMPROVING` is on, so this is gone. |
| D9 | `improving` and hindsight read the raw eval. | `csearch.c:5372-5375` | 1, 2 (on v69) | No. Low single digits at most. |
| D10 | Lazy-eval nodes get neither correction nor update. | `csearch.c:5403`, `5985` | 1, 2 | No. These nodes are far outside the window anyway. |
| D11 | `|corr|` is not used as an uncertainty signal (margins, LMR). | absent | 1, 2 | No. A missed gain, not a loss. |
| D12 | No continuation, minor or major tables. | absent | 1, 2 | No. A missed gain. |
| D13 | Excluded (singular) nodes skip the update; Stockfish updates there. | `csearch.c:5986` | 1, 2 | No. Obsidian and Hobbes skip too. |
| D14 | No 50-move scaling before the correction (Obsidian, Alexandria, Reckless, Berserk scale). | absent | 1, 2 | No. Unrelated to the loss. |

Checked and **not** found [V]:

- **Sign and perspective.** Tables are indexed by `b->turn`; `best` and
  `static_eval` are both side-to-move values; the correction is added to the
  side-to-move `prune_eval`.
- **Stale or constant keys.** Both keys are computed from scratch from the
  board at every use, so they cannot go stale. `np_key` includes the king,
  as Stockfish's non-pawn key does (`position.cpp:614`).
- **Double correction of the stored eval.** The TT stores the raw eval
  (`csearch.c:5346`), and the reload is corrected exactly once. The double
  correction goes through the TT *value* (D1), not the eval field.
- **Corrected eval in history updates.** Not found.
- **Updates from qsearch.** Not found.
- **Integer overflow.** Worst case `diff * 32 * 128` at |diff| < 30000 is about
  1.2e8, which fits int32. The read-out sum is at most 65536.
- **Divisor mismatch.** Mode 1 `/ (4 * CORR_GRAIN)` matches the `*CORR_GRAIN`
  storage; mode 2 `*25/1024` matches the 1024 limit.
- **Mate guard.** The correction is only added to non-mate values, and the
  result cannot cross `MATE_THRESH` = 29000 (`csearch.c:2313`).

### 4.1 Why the measured numbers fit [I]

- Mode 1: D3 makes each entry roughly the last few gaps. D1 and D5 feed those
  gaps back in. The 47% at the cap is what a loop gain near or above 1 looks
  like.
- Mode 2: D3 is gone and D2 replaces it. The mean |corr| halves (64 to 28 cp),
  but D1, D4, D5 and D6 remain. The loss went from -99.90 to -66.63, about a
  third smaller. That fits an error that grows with |corr| on top of a fixed
  part (D4, D6, D7). It does not fit "any correction hurts this net".

---

## 5. Retry variants

Base for all variants: current main (v69: `QS_NNUE`, `IMPROVING`,
`SINGULAR_EXT`, `CONT_HIST`, `LMR_CHIST` on). Instrument for all: `--nodes
1.75M`, `--workers 0`, shim vs `cengine.py`, `--sprt --sprt-min-pairs 1500`.
These are search-decision changes, so the nodes instrument is the right one,
but it charges NPS. So in every variant, compute the three keys once per node
and reuse them at the update.

### V1 (rank 1): `CORR_FULL = 3`, the minimal consensus port

This is the Obsidian/Alexandria form, which mode 2 meant to copy, with the
Pygin-specific twists removed.

1. **Correct first.** When `want_eval && !lazy_used` and `static_eval` is not a
   mate: `corr = corr_full_get(b)` (mode 2 read-out, max 100 cp),
   `ceval = static_eval + corr`.
2. **TT sharpen second.** `prune_eval = ceval`. Then FI-25 compares the TT
   value with `ceval` and replaces it; nothing is added after it.
3. **Improving.** `g_seval` and `improving` record `ceval` (all six references
   do this).
4. **Update at the TT store.** Residual `r = best - ceval`. Conditions:
   - not in check, not excluded, `!lazy_used`, `best` not a mate;
   - skip only if `best > alpha_orig` and `best_move` is a capture or a
     promotion;
   - LOWER needs `r > 0`, UPPER needs `r < 0`, EXACT always;
   - PV nodes included (`want_eval` is true there on v69).

   Bonus `clamp(r * depth / 8, +-256)`, gravity with limit 1024 on all three
   tables (`obsidian search.cpp:1229-1234`).
5. **qsearch.** Correct the net stand-pat before `qs_sharpen_stand`, as now.
6. **Unchanged.** The TT stores the raw eval. RFP return, margins, LMR and
   per-game wipe stay as they are.

**Why first.** It removes D1, D2, D6 and D8 together, and D4 is gone on v69.
It is the form 18 of 22 surveyed engines run, and the survey's guess was +3 to
+15. If this fails, Pygin really does differ, and V3 isolates it.

**Before the screen** (minutes, local, Mac). Add a counting build behind a
compile flag, like `CS_LAZY_PROBE`. Run it at depth 11 over 16 game moves, the
setup of the 12.12 note (`NNUE/campaigns/box_run_2026-12-10.md:83-89`), and
record:

- mean |corr| and the share at 100 cp;
- mean residual at the updates, which should drift toward 0;
- the share of non-PV nodes where FI-25 replaced the eval (this sizes D1);
- under the old rule, the share of fail-low updates the capture filter
  dropped (this sizes D6).

Oracle: V1 off must stay node-exact (bench 862,766 per the v69 record).

### V2 (rank 2): V1 with the RFP return pulled toward beta

Shim: `RFP_BLEND = True` in both arms, `CORR_FULL = 3` in the test arm only,
so the one variable is still the correction.

**Why.** All six references return a blend toward beta. A full fail-soft
return feeds the correction back into the parent's score (D5). `RFP_BLEND`
alone measured NULL, so it costs little as a base. Run it only if V1 is NULL
or slightly negative. If V1 passes, run V2 as a follow-up screen on top of
V1 instead.

### V3 (rank 3): `CORR_FULL = 4`, correction as uncertainty only

Learn the tables exactly as V1 does (the residual against `ceval`, so the
estimator stays right). Do **not** add the correction to any eval. Use it
only to make pruning more careful:

- RFP and frontier futility margins widen by `|corr| * 3 / 4` cp. This is
  Stockfish's `+ |cv| / 187260` converted to cp.
- LMR: `R--` when `|corr| >= 40` cp (Stockfish `r -= |cv| / 25622`, JustBot
  and Reckless similar).

**Why third.** It can only prune less, so it cannot reproduce a -66 loss. The
upside is small (+0 to +4 [I]). It is the test for the survey's open idea:
"if the correction may not touch the pruning eval, can it still help?" If V1
loses and V3 is NULL or positive, the net/pruning interaction is real.

### V4 (rank 4): V1 with half the read-out

Read-out `* 25 / 2048`, at most 50 cp. Run it only if V1 shows a negative
lean that is not significant. It tests whether the remaining problem is the
size. Ranked low because the arithmetic in 3.3 says mode 2's scale already
matches Stockfish in cp.

### V5 (rank 5): V1 plus continuation correction at plies 2 and 4

Table `[stm][piece][to]` of the move two (and four) plies back, `[piece][to]`
of the last move; same bonus; read-out weight equal to one non-pawn table.
Five of six references have it (Stockfish plies 2/4/6, Obsidian 2, Reckless
and JustBot 2/4, Hobbes 1/2). Only after V1 passes; it is a gain item, not a
fix.

### Not recommended

- **Re-screen mode 2 on v69 unchanged.** D1, D2 and D6 would still be there,
  so the result could not tell a net problem from the bugs.
- **A pawn-only V1.** The non-pawn tables were worth more than the pawn table
  in Stash (+26 vs +13 STC). It also tests less of the consensus at the same
  screen cost.

---

## 6. Verified vs inferred

**Verified in code:**

- Every line cited in sections 2 to 4.
- The order D1 in negamax (correct after sharpen) against the opposite order
  in all nine references, and the correct order in Pygin's own qsearch.
- The raw gap target (D2) against the corrected target everywhere else.
- The 8x EWMA rate and the +-512 cp range (D3).
- The v67 defaults the screens ran with (`QS_NNUE`, `IMPROVING`,
  `RFP_BLEND`, `TT_EVAL_SHARPEN`, `LAZY_NNUE`).
- The best-move assignment at fail-low (D6).
- The unit arithmetic.
- The absence of sign, key, overflow and divisor bugs.

**Inferred, not measured:**

- How often FI-25 fires (D1).
- How much of the update mix the HCE leaves made up (D4).
- The direction of the capture-filter bias (D6).
- The loop-gain argument (D5 with D1).
- The gravity fixed point as an explanation of the 28 cp (D2). The algebra
  is exact; that it explains the measurement is not shown.
- All Elo guesses.

The diagnostic build before V1 would turn the first three into numbers.
