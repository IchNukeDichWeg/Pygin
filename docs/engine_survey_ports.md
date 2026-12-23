# Port specs: four small search items from Hobbes, JustBot and others

A companion to [engine_survey.md](engine_survey.md), section 4.17. Research only. Nothing was built or run. Pygin line numbers are `csearch.c`
at `c2636ef` (main, 18.12.2026). The survey doc's links point at `89e4fa6`,
so its line numbers are off by 60 to 700 lines.

Reference engines at their cloned HEAD:

| Engine | HEAD | Notes |
|---|---|---|
| Hobbes | `e413e29` | `src/search.rs`; PR texts fetched for every PR in the last 200 commits |
| JustBot | `81e75bc` | `src/search.rs`; Elo blocks are in the commit bodies |
| Stockfish | `84eda06` (13.12.2026) | `src/search.cpp` read from GitHub master; line numbers below refer to that file. No Stockfish Elo was verified. |
| Gaia | `a0dcf94` | history is squashed to 24 commits, no Elo found |
| pawnocchio | `bd86090` (clone), hist `d47028e` | no Elo in commit messages |
| Cinder | `6c794f8` | fastchess result blocks in commit bodies |

Labels: **[code]** = read in source at the cited line. **[PR]** = read in the
PR text or commit body. **[inferred]** = my reasoning, not checked by running.

---

## Corrections to the survey doc (4.17 table)

1. **Hobbes PR #232 is not "write early".** It is "Store static eval in TT"
   (the plain eval cache Pygin has had since FI-03), and it was a
   non-regression SPRT with bounds [-5, 0]: 4.67 ±4.76. Only PR #241 is the
   early write. [PR]
2. **JustBot PR #155 is a bundle.** One commit added a cut-node LMR term
   (+1200/1024), raised the ttPv LMR term (193 to 1200), and added the
   direct-check term (-800/1024). The 7.33 / 5.51 cannot be credited to the
   check term. [PR, code diff `ff2c017`]
3. **JustBot PR #59 (futility check guard, 7.55) is already in Pygin, in a
   stronger form.** Pygin's frontier futility skips every move that gives
   check (direct or discovered), not just direct checks. [code]
4. **Pygin never reduces a checking move in LMR at all**, and extends it by one
   ply. So JustBot's "reduce direct checks 0.87 ply less" is not a missing
   term in Pygin; Pygin is already past it in the same direction. JustBot and
   Cinder both *removed* their check extensions before adding these terms (see
   item 3). [code, PR]

---

## 1. Write the static eval to the TT as soon as it is computed

### Reference code

**Hobbes** [code] `src/search.rs:275-297` (main search) and `:1169-1189` (qsearch):

```rust
raw_eval = if singular_search { td.stack[ply].raw_eval }
           else if tt_hit && is_defined(tt_eval) { tt_eval }
           else { td.nnue.evaluate(board) };
if !tt_hit && !singular_search {
    td.tt().insert(board.hash_with_50mr_bucket(), Move::NONE, score::MIN,
                   raw_eval, 0, ply, TTFlag::None, tt_pv);
}
```

`TTFlag::None = 0` (`src/search/tt.rs:86`); `bounds_match` returns false for
it (`tt.rs:95`), and `insert` treats a `None` entry as a free slot
(`tt.rs:282`). History of the line:

| Commit | Date | Change | Result [PR] |
|---|---|---|---|
| `8c30c73` (#232) | 08.11.2025 | store static eval in TT at all | 4.67 ±4.76, 8+0.08, 8MB, non-reg [-5,0] |
| `f486c05` (#241) | 21.11.2025 | early write, score 0, depth = node depth | **12.17 ±5.46**, 8+0.08, 8MB, [0,4], 4,284 games, LLR 3.00 |
| `7df8478` (#392) | 04.06.2026 | score 0 to `score::MIN` (no score) | -0.13 ±1.67, 8+0.08, non-reg [-4,0] |
| `c7dd7c4` (#444) | 07.11.2026 | depth = node depth to depth 0 | +3.41 ±3.40, 8+0.08, 16MB, non-reg [-4,0] |

**JustBot** [code] `src/search.rs:291-302` (main) and `:872-882` (qsearch):

```rust
if !excluded && tt_entry.is_none() {
    data.shared.tt.add_entry(Move::NONE, Score::NONE, raw_eval, Bound::None,
                             data.board.hash(), 0, ply, tt_pv);
}
```

Probe filters `Score::NONE` (`search.rs:237`), the cutoff match has
`Bound::None => false`, and `add_entry` picks a `Bound::None` slot first
(`types/transposition.rs:188`). Added in `34493ea` (#128, 20.08.2026), which
also rewrote the probe to filter `Score::NONE`. JustBot already cached the eval
before #128 (the old probe reads `e.get_eval()`), so #128 is the same step
Pygin would take. [code diff]

**Stockfish** [code] `search.cpp:899-906`: on a TT miss,
`ttWriter.write(posKey, VALUE_NONE, ss->ttPv, BOUND_NONE, DEPTH_UNSEARCHED,
Move::none(), unadjustedStaticEval, tt.generation())`. Commit and Elo not
verified (no local history).

**Obsidian** [code] `search.cpp:827-833` (`720614a`): on a TT miss it stores
`NO_FLAG`, depth 0, `SCORE_NONE` and the raw eval. Elo not looked up.

### Elo record

| Engine | Test | Elo | TC | Bounds |
|---|---|---|---|---|
| Hobbes #241 | early write | 12.17 ±5.46 | 8+0.08, 8MB | [0,4] |
| JustBot #128 | early write | 4.66 ±2.75 | 8+0.08, 32MB | [0,3] |
| JustBot #128 | early write | 5.30 ±2.97 | 40+0.4, 128MB | [0,3] |
| JustBot #146 | store at qsearch stand-pat | 5.91 ±3.39 | 8+0.08 | [0,3] |
| JustBot #169 | store after ProbCut cut | 4.32 ±2.69 | 8+0.08, 16MB | [0,3] |

Pygin already has the #146 equivalent (P-44, stand-pat store). It does not
have #169 (see the extras table).

### Pygin now [code]

- **Entry format** (`csearch.c:2321-2346`): 24 bytes, `d1` = value (32 bit) |
  move15; `d2` = depth (int16) | flag (2-bit bound, bit 2 = ttPv) | piece
  count (6 bits, FI-115) | generation | eval (int16, top 16 bits).
  `TT_EVAL_NONE = -32768` marks "no eval". **There is no "no score" marker.**
  Bounds are 0 EXACT, 1 LOWER, 2 UPPER; `TT_FLAG` masks to 2 bits, so
  **value 3 is free** and can mean "no bound, eval only".
- **Every reader of the flag compares against a named bound** (`==`), except
  three places that test `>= 0` as "had a hit": `qs_sharpen_stand` (4712,
  then compares to named bounds, safe), FI-25 sharpen (5382, same, safe), and
  the ProbCut TT veto (5515: `tt_sh_flag >= 0 && tt_depth >= depth -
  g_probcut_red && tt_sh_val < pbeta`). The veto is safe today only because
  depth 0 < `depth - 4` at ProbCut depth >= 5. Do not rely on that: zero the
  flag at the probe (below).
- **Negamax eval store.** The eval reaches the TT only with a finished store:
  the final store (`tt_store_raw(..., store_eval, ttpv)` at 6008) and the
  null-move cutoff store (5477-5496). `store_eval` is `TT_EVAL_NONE` when the
  FI-106 lazy bound was used (5346).
- **Negamax exits that lose a computed eval:** RFP return (5415), ProbCut
  return (5548), multicut return (5626), razoring (5423, off by default), and
  `CS_UNWINDING` returns. RFP is the big one.
- **The QS_NNUE-off rules.** Negamax drops cached evals with `TT_DEPTH < 1`
  while QS_NNUE is off (5217-5220, "F49-B02"); qsearch mirrors it and drops
  evals with `TT_DEPTH != 0` (4853-4856). Both are inactive since v69
  (`QS_NNUE = True`, cengine.py:1828), because then every depth holds the
  net's eval.
- **Qsearch already caches its eval at every exit that evaluated**: stand-pat
  cut (4927, 5026), TT-first cutoff (4986), loop end (5117, `raw_stand`, NONE
  in check). The exceptions are QS_LAZY lazy values (by design), unwinding,
  stalemate returns, and stores refused by the replacement rule. **An early
  write in qsearch adds nothing**; do not port that half. [code]
- **Razoring calls `qsearch(b, ...)` on the same position** (5421). That
  qsearch misses the TT and runs the net again, so with RAZOR on the net is
  paid twice at that node. The early write fixes this as a side effect.
  RAZOR_MARGIN is 0 by default. [code + inferred]
- **Singular exclusion search re-evaluates.** The excluded node mixes the
  excluded move into its key (5201), so it never sees the real node's cached
  eval and calls the net again. JustBot #103 (reuse eval in excluded search,
  +4.53) and Hobbes #231 fixed this. Separate item, in the extras table.

### Port sketch: `TT_EVAL_EARLY` (default off)

```c
#define TT_NONE 3                       /* eval-only entry: no bound, no score */
static int g_tt_eval_early = 0;
void set_tt_eval_early(int v) { g_tt_eval_early = v ? 1 : 0; }

/* negamax probe, 5210-5226 */
+   int tt_hit = 0;
    if (tt_load(tte, key, &e)) {
+       tt_hit = 1;
        tt_move = TT_MOVE(e);
        tt_eval = TT_EVAL(e);
        ...F49-B02 gate unchanged...
+       if (TT_FLAG(e) == TT_NONE) {    /* eval only: nothing else is data */
+           if (TT_ISPV(e)) ttpv = 1;   /* optional, references keep it */
+           goto tt_done;               /* tt_sh_flag stays -1, tt_depth -1 */
+       }
        tt_sh_flag = TT_FLAG(e); ...
    }
+ tt_done:

/* after store_eval is set, 5346 */
+   if (g_tt_eval_early && tte && !tt_hit && store_eval != TT_EVAL_NONE
+           && !excluded && !CS_UNWINDING()
+           && (!g_use_nnue || g_qs_nnue))   /* one eval scale only */
+       qs_tt_store(tte, key, 0, ply, 0, TT_NONE, store_eval, 0);

/* qsearch probe, 4860 */
+   if (fl == TT_NONE) { tt_move = 0; /* eval already read */ }
+   else { ...existing cutoff/sharpen block... }
```

- **Reuse `qs_tt_store` with depth 0 for the write.** On a miss it applies the
  different-key rule: an older generation is replaced only if FI-115 marks it
  dead or its depth+bonus <= 0; the current generation only if its depth+bonus
  <= 0. So the write never evicts a searched entry deeper than qsearch. Every
  later store of the same key (qsearch at depth 0, negamax final, null-move)
  replaces it, because each same-key rule is "stored depth <= new depth".
  `g_node_pc` is still this node's (no child searched yet).
- **Depth 0, not -1.** Matches Hobbes #444 and JustBot. Depth 0 with QS_NNUE
  off would let qsearch read a net eval as a hand-crafted stand-pat (its gate
  keeps depth 0). The `(!g_use_nnue || g_qs_nnue)` guard closes that.
- **Write only on a miss**, like both references. A variant that patches the
  eval into a same-key entry that lacks one (null-move or root entries,
  lazy-node entries) is possible but rewrites a live entry; keep it out of
  the first screen.

**Node-identical when off:** yes. With it off, no flag-3 entry is ever
written, so the new probe branches never fire.

**On:** not node-identical. A cached eval is exact (FI-03), so reusing it
changes nothing, but the extra writes evict entries. The gain is time per node,
not tree shape.

**Instrument: TIMED** (like QS_NNUE). A `--nodes` run cannot see a per-node
saving. Pre-screen oracle: a counter of `nn_eval` calls on the fixed bench must
drop with the toggle on. A second counter of evaluated negamax nodes that exit
through RFP, ProbCut or multicut prices the gain before any match.

**Risks.**
- TT pressure: eval-only entries compete with depth-0 qsearch entries of the
  current generation and win ties (`<=`). Hobbes still gained +12 at an 8MB
  table.
- `cs_hashfull` (2510) counts eval-only entries as used, so UCI hashfull rises
  faster. FI-116 growth (`TT_GROW`, off) would trigger earlier.
- With `TT_WAYS=2` (pending screen), `tt_worth` (2631) scores an eval-only
  entry like a depth-0 entry. Both references take a no-bound slot first.
  Optional: `if (TT_FLAG(e) == TT_NONE) w -= 1024;`.
- LAZY_NNUE is on, so many RFP-exit nodes used the cheap bound and have no
  net eval to write. The Pygin gain is probably below Hobbes's. [inferred]
- The root store (6266) and `cs_tt_probe_move` read only the move, so an
  eval-only entry looks like a miss there. [code]

**Elo guess:** +1 to +5 timed. [inferred]
**Build cost:** 3 to 4 h (probe branches in both searches, write site, setter,
cengine attribute plus abi bump to 72, selftest pin, the two counters).

---

## 2. Update the previous move's quiet history from the eval swing

### Reference code

**JustBot** [code] `src/search.rs:316-323`:

```rust
if !Node::ROOT && !in_check && !excluded && data.stack[ply - 1].eval != Score::NONE {
    if data.stack[ply - 1].m.is_quiet() && depth < 7 {
        let value = 12 * -(static_eval + data.stack[ply - 1].eval);
        let bonus = value.clamp(-58, 209);
        data.quiet_history.update(data.stack[ply - 1].threats, !stm,
                                  data.stack[ply - 1].m, bonus);
    }
```

Added in `dc0a7f1` (#196, 06.11.2026) with `depth < 6`, mult 10, clamp
(-65, 200). HEAD values are tuned later. `static_eval` is the corrected eval.
Scale: JustBot's quiet cutoff bonus is `min(279*d, 916) - 123` (793 at depth
4+, 156 at depth 1; `search.rs:723`), quiet history max 8386
(`types/history.rs:13`).

**Hobbes** [code] `src/search.rs:313-331`, constants `parameters.rs:46-48`:

```rust
if !in_check && !root_node && !singular_search
    && td.stack[ply - 1].mv.is_some() && td.stack[ply - 1].captured.is_none()
    && is_defined(td.stack[ply - 1].static_eval) {
    let value = hindsight_hist_mult() * -(static_eval + prev_eval);   // 9
    let bonus = value.clamp(hindsight_hist_min(), hindsight_hist_max()) as i16; // -63, 218
    td.history.quiet_history.update(!board.stm, &prev_mv, prev_pc, prev_threats, bonus, bonus);
}
```

Added in `c6b2fa0` (#141, 27.07.2025) as "dynamic policy" (mult 10, -93, 199).
No depth gate.

**Stockfish** [code] `search.cpp:1040-1047`, with `staticEvalDiff =
(ss-1)->staticEval + ss->staticEval` (915-917):

```cpp
if ((ss - 1)->currentMove.is_ok() && !(ss - 1)->inCheck && !priorCapture) {
    int evalDiff = std::clamp(-staticEvalDiff, -191, 177) + 60;
    mainHistory[~us][(ss - 1)->currentMove.raw()] << evalDiff * 10;
    if (!ttHit && type_of(pos.piece_on(prevSq)) != PAWN && ...)
        sharedHistory.pawn_entry(pos)[pos.piece_on(prevSq)][prevSq] << evalDiff * 14;
}
```

**Gaia** [code] `src/search.rs:2300-2330`: `896 * -(eval + prev_eval) / 128`,
clamp (-93, 364) (`tune.rs:283-288`), plus the same signal to pawn history when
the previous move left the pawns alone and there was no TT hit.

**pawnocchio** [code] `src/Searcher.zig:858-877`: `clamp(-(prev + cur - 106),
-87, 88) * 1070 / 1024` into quiet history (`tuning/defaults.txt:37-40`). Last
change `d47028e` "dynamic policy updates, tuned", no Elo given.

### Elo record

| Engine | Elo | TC | Games | Bounds |
|---|---|---|---|---|
| JustBot #196 | 8.44 ±3.85 | 40+0.4, 64MB | 7,326 | [0,3] (LTC only; no STC in the PR) |
| Hobbes #141 | 1.63 ±1.34 | 8+0.08, 8MB | 71,742 | [0,4] |
| Stockfish, Gaia, pawnocchio | not found | | | |

### Pygin now [code]

- **The template is PRIOR_CM** (5930-5935), which writes to the same table
  entry: `hist_update(color ^ 1, (int)prev12, depth * depth, g_threat_hist ?
  g_thr[ply - 1] : 0)`, guarded by `prev12 != 0xFFFFFFFF` (no null move, no
  ProbCut child), `g_pq[ply]` (move into this ply was quiet, not a promotion),
  `!excluded`, `!g_no_null` (no double credit from the CB-02 re-entry).
- **PRIOR_CM was REJECTED**: -5.42 ±4.6 over 8,785 games at 1.75M nodes vs v67
  (cengine.py:1497-1499). It credits the same move from a different signal
  (fail-low). This is the closest Pygin evidence, and it is negative.
- **Parent's eval** is on the `g_seval` stack (4034). It is written only when
  IMPROVING is on (5372), which is the shipped default. It holds
  `SEVAL_NONE` in check and for a lazy eval. The root writes `g_seval[0] =
  SEVAL_NONE` with the net on (6120), so ply 1 never updates. The SE
  exclusion search saves and restores it (5602-5607).
- **Scale.** `hist_update` (2912) is gravity toward `HIST_MAX = 16384`; the
  cutoff bonus is `depth*depth` (5866), so depth 6 gives 36. LMR_CHIST (on)
  divides the summed history by 256 into ±2 ply (5794-5802), so this table
  also moves reductions.
- Histories are wiped per move (HIST_KEEP off).

### Port sketch: `EVAL_SWING_HIST` (default off)

After the IMPROVING block (5376), before the FI-25 sharpen:

```c
static int g_evh = 0, g_evh_mult = 32, g_evh_min = -3, g_evh_max = 9, g_evh_depth = 7;

+   if (g_evh && g_improving && ply >= 1 && depth < g_evh_depth
+           && want_eval && !lazy_used && !in_chk && !excluded && !g_no_null
+           && prev12 != 0xFFFFFFFF && g_pq[ply]
+           && g_seval[ply - 1] != SEVAL_NONE) {
+       int v = -(static_eval + g_seval[ply - 1]) * g_evh_mult / 64;
+       if (v < g_evh_min) v = g_evh_min; else if (v > g_evh_max) v = g_evh_max;
+       hist_update(color_of_parent = b->turn ^ 1, (int)prev12, v,
+                   g_threat_hist ? g_thr[ply - 1] : 0);
+   }
```

- **Units.** The defaults keep JustBot's ratio of swing bonus to cutoff bonus
  at depth 6: 209/793 = 0.26, times Pygin's 36, gives about 9; -58/793 times
  36 gives about -3; 12/793 per cp times 36 gives about 0.5 per cp (mult
  32/64). Matching JustBot's ratio to the table maximum instead (209/8386 of
  16384, about 400) would swamp every cutoff bonus below depth 20. **The scale
  is the main risk.** Sweep `g_evh_mult` at 32 and 128 if the first screen is
  flat.
- **Eval:** Pygin's raw `static_eval` (no correction applies while CORR_FULL
  is off). The references use the corrected eval.
- **Depth gate 7** follows JustBot's HEAD. Hobbes and Stockfish have none.
- Main history only. Stockfish and Gaia also feed pawn history (PAWN_HIST is
  off in Pygin).

**Node-identical when off:** yes. **NPS:** one `hist_update` per eligible node,
negligible. **Instrument:** `--nodes 1.75M`.

**Risks.** PRIOR_CM's rejection on the same entry; the history vein in Pygin
is mostly NULL (cengine.py comment lists FI-04, FI-12, FI-23, Q-01,
HIST_KEEP_ALL, CAPT_HIST). Nodes reached through LMR scouts and re-searches
all update, so one parent move can be credited several times per visit, as in
the references.

**Elo guess:** -3 to +4. [inferred]
**Build cost:** 2 h.

**Result (23.12.2026): REJECTED**, −49.67 ±7.3 over 3,021 games (stopped early).
The sketch above misses one step. `static_eval + g_seval[ply - 1]` is about 161
after a neutral move, because the net and `NNUE_TEMPO` both favour the side to
move. pawnocchio subtracts 106 at this point. Any port that adds the evals of
both sides needs this offset first.

---

## 3. Exempt direct checks from LMP; an LMR term for checks

### Reference code

**JustBot** [code] `src/search.rs:534, 551-559, 562-569, 605`; direct-check test
`board.rs:115-118` (`checking_squares[piece].contains(to)`, no discovered
checks):

```rust
if !in_check && !is_direct_check && !is_win(beta) && is_quiet
    && move_count as i32 > (2951 + (1296 + 262 * improving as i32) * depth * depth) / 1024
{ skip_quiets = true; continue; }
...
r -= 891 * is_direct_check as i32;          // in 1/1024 ply
```

`skip_quiets` stops the move picker from emitting any further quiet
(`movepicker.rs:74, 84`). So JustBot's LMP guard only saves the direct checks
that come before the first non-checking quiet past the limit. [code]

**Cinder** [code] `lib/search/engine.rs:1066-1077` (LMP `break` unless a direct
check), `1082` (futility guard), `1141` (LMR factor `lmr_gives_check`).

**Stockfish** [code]: no check exemption in quiet LMP (1240-1241) or quiet
futility (1290); captures skip futility when giving check (1253); LMR changes
for checks only when seeking a mate: `r += (givesCheck ? -r : r) / 4`
(1436-1437).

**Hobbes** [code]: no check guard in futility or LMP (617-638); a tuned
`gives_check` LMR factor in the factorised table (712-722, `lmr.rs`).

### Elo record

| Engine | Change | Elo | TC | Note |
|---|---|---|---|---|
| JustBot #59 `e1a0241` | futility direct-check guard | 7.55 ±4.08 | 8+0.08 | early engine (bench 341,774); Pygin already has a stronger form |
| JustBot #60 `af25df5` | LMP direct-check guard | 2.18 ±1.74 | 8+0.08 | 63,366 games, early engine |
| JustBot #110 `64f9c16` | direct-check guard in **qsearch** LMP | 7.92 ±3.79 / 7.02 ±3.45 | 8+0.08 / 40+0.4 | Pygin has no qsearch LMP |
| JustBot #155 `ff2c017` | cut-node + ttPv + direct-check LMR **bundle** | 7.33 ±3.77 / 5.51 ±3.08 | 8+0.08 / 40+0.4 | not attributable |
| JustBot #99 `4de7773` | **removed check extension** | 9.96 ±4.46 | 8+0.08 | |
| Cinder `6a0a21b` | futility direct-check guard | 3.80 ±2.57 | 1+0.01 | |
| Cinder `b5868fc` | **removed blanket check extension** | 5.60 ±3.25 | 1+0.01 | |
| Cinder `f63a544` | `lmr_is_check` factor (in check, not gives check) | 5.09 ±3.86 | 4+0.04 | non-reg [-3,1] |
| Hobbes #354 `637e83d` | LMR bundle incl. `lmr_gives_check` + SPSA | 1.76 ±1.43 | 40+0.4 | bundle |
| Hobbes #361 `8fc6f26` | exact `gives_check` for that term | -0.38 ±1.53 | 8+0.08 | non-reg |

### Pygin now [code]

- **LMP** (5688, 5715): depth 1 to 3, limits 6/10/14 searched quiets
  (`P26_LMP*`, 4052-4054), non-PV, not in check. Per-move `continue` in the
  array path. In the staged path (default, `g_staged = 1`, 2954) the stager
  stops emitting quiets once `st.sat` is set (3187-3190) and only partially
  sorts the top K quiets (XTOPK, 3154-3178).
- **Futility** (5722-5730 XFUT pre-make, 5762-5766 post-make; stager XFUT2 at
  3119-3131): depth 1 only, margin 150 (+40 when not improving). It already
  exempts every check: XFUT and XFUT2 prune only moves proven not to check
  (`CheckInfo`, 2969-2988, direct squares per piece type plus discovered-check
  candidates); the post-make gate needs `!gives_check`.
- **LMR** (5787): `!gives_check` is required, so a checking move is never
  reduced.
- **Check extension** (5778): +1 ply for a checking move while the per-line
  budget lasts (`CHECK_EXT_BUDGET = 5`). P-01 measured +6.81 ±6.8 vs v33, in the
  hand-crafted-eval era (cengine.py:463).

### Port sketch A: `LMP_CHECK` (default off), the JustBot guard

Built 23.12.2026 along this sketch, screen pending.

Direct checks only (JustBot's definition): pre-make test
`ci.chk[mover] & (1ULL << to)` with `CheckInfo` built once per node (reuse
`ci`/`ci_state` at 5689).

```c
/* array/loop gate, 5715 */
-   if (quiet && best > -MATE_THRESH && nq >= lmp_lim) continue;
+   if (quiet && best > -MATE_THRESH && nq >= lmp_lim
+           && !(g_lmp_check && direct_check(b, &ci, &ci_state, m))) continue;

/* stager stage 5, 3187 */
    if (st->sat && !st->qpromo) {
-       st->skipped = st->nqt - st->iqt; st->iqt = st->nqt;
+       if (!g_lmp_check) { st->skipped = st->nqt - st->iqt; st->iqt = st->nqt; }
+       else {   /* emit remaining direct checks, count the rest as skipped */
+           if (!st->ci_ok) { check_info(b, &st->ci); st->ci_ok = 1; }
+           while (st->iqt < st->nqt) {
+               uint32_t m = st->qt[st->iqt++];
+               if (st->partial && in_topk(st, m)) continue;   /* already emitted */
+               if (is_direct(&st->ci, m)) return m;
+               st->skipped++;
+           }
+       }
    }
```

- **Duplicate hazard:** with XTOPK (`st->partial`), `qt[]` still holds the top
  K moves already emitted from `tq[]`. The scan must skip them (K <= 16,
  compare against `tq[0..qk)`), or turn XTOPK off when the toggle is on (costs
  NPS).
- `st.skipped` feeds the move index `i` (5701), which drives LMR (`i >= 3`) and
  `best_move` on `i == 0`. Count only the passed-over non-checks.
- **Broader than JustBot:** Pygin's array path continues past every
  non-checking quiet, so all late quiet checks get searched. JustBot's
  `skip_quiets` loses later checks. The staged sketch above matches Pygin's
  semantics, not JustBot's.
- Node-identical when off: yes. NPS: `check_info` only at saturated nodes.
  Instrument `--nodes 1.75M`.
- **Elo guess:** 0 to +2. [inferred] **Build cost:** 4 to 5 h (stager path,
  dedupe, both gates, a stream test under `g_staged = 2` verify mode).

### Port sketch B: the LMR term (my recommendation: do not port as written)

There is no missing "reduce checks less" term: Pygin reduces checks by 0 and
extends them. JustBot and Cinder **removed** the check extension first (+9.96
and +5.60) and then reduced checks less than other moves. The Pygin analog is a
two-step screen:

1. `CHECK_EXT` off (`set_check_ext(0)`, already a setter; budget 0 does the
   same). Matrix row 7 shows most surveyed engines without it. Zero build
   cost. `--nodes 1.75M`.
2. Only if step 1 is not negative: `LMR_CHECK` lets quiet checks into LMR with
   `R - 1` (JustBot's 891/1024), by dropping `!gives_check` from 5787 when
   the toggle is on. Build 1 to 2 h. `--nodes 1.75M`.

---

## 4. Raise the best score to the futility value when futility prunes

### Reference code

**JustBot** [code] `src/search.rs:562-569`, added `17a3268` (#202, 28.11.2026):

```rust
let futility = static_eval + 75 * depth + 158 + 63 * history / 1024;
if !in_check && !is_direct_check && is_quiet && depth < 14 && futility <= alpha {
    if !is_decisive(best_score) && best_score < futility { best_score = futility; }
    skip_quiets = true;
    continue;
}
```

**Stockfish** [code] `search.cpp:1285-1295` (quiet futility) and `1866-1872`
(qsearch futility, `bestValue = std::max(bestValue, futilityValue)`):

```cpp
Value futilityValue = ss->staticEval + 112 * lmrDepth + 86 * (ss->staticEval > alpha) + 152;
if (!ss->inCheck && lmrDepth < 12 && futilityValue <= alpha) {
    if (bestValue <= futilityValue && !is_win(futilityValue)) bestValue = futilityValue;
    continue;
}
```

**Hobbes** [code] does not do it (`search.rs:617-626`, `skip_quiets; continue`).

### Elo record

| Engine | Elo | TC | Games | Bounds |
|---|---|---|---|---|
| JustBot #202 | 7.85 ±3.77 | 8+0.08, 16MB | 8,408 | [0,3] |
| JustBot #202 | 2.18 ±1.67 | 40+0.4, 64MB | 38,942 | [0,3] |
| Stockfish | not verified | | | |

### Pygin now [code]

- Futility is depth 1 only, so the raise can only touch depth-1 nodes. JustBot
  prunes to depth 13 and Stockfish to `lmrDepth < 12`, so expect less here.
- The futility value is the same for every move at a node:
  `prune_eval + g_fut_margin + ((g_improving && !improving) ? g_rfp_margin/2 : 0)`,
  written out three times (stager gate 5694-5697, XFUT 5722-5725, post-make
  5762-5765).
- Three prune sites: stager XFUT2 drops (3125-3131, never reach the loop), XFUT
  `continue` (5729), post-make `continue` (5766). All require
  `best > -MATE_THRESH`.
- A pruned move leaves `best` unchanged; the node returns fail-soft `best`
  (6012) and stores an UPPER bound.

### Port sketch: `FUT_BEST` (default off)

```c
+   int fut_val = prune_eval + g_fut_margin
+               + ((g_improving && !improving) ? g_rfp_margin / 2 : 0);
    /* use fut_val in the three existing conditions (no behaviour change) */

/* at 5729 and 5766, before `continue` */
+   if (g_fut_best && best < fut_val && fut_val < MATE_THRESH) best = fut_val;

/* stager: XFUT2 sets st->fdrop = 1 when it drops a quiet (3131);
 * loop top after stager_next: */
+   if (g_fut_best && st.fdrop) { if (best < fut_val && fut_val < MATE_THRESH) best = fut_val; st.fdrop = 0; }
```

- `fut_val <= alpha` holds at every prune (alpha only rises), so the node
  still fails low. Only the returned upper bound and its TT value rise.
- `best_move` is not changed. Later moves with `v` between the old best and
  `fut_val` no longer become `best_move` (ordering-only effect, same as the
  references).
- CORR_HIST (off) learns from `best - static_eval` at UPPER nodes; a raised
  best can only make it skip an update, never add a wrong one. [code, 5981-5984]
- Optional sibling, Stockfish's qsearch form: at the delta-prune `continue`
  (5090), `best = max(best, stand + DELTA_VAL[victim] + g_delta_margin)`.
  Separate toggle, separate screen.

**Node-identical when off:** yes. **NPS:** neutral. **Instrument:** `--nodes 1.75M`.
**Elo guess:** 0 to +2 alone. Worth more if bundled as a sub-toggle with
deeper futility (survey 4.10 item 4; JustBot #189 below). [inferred]
**Build cost:** 2 to 3 h.

---

## Extra ideas from the last 200 commits of hobbes-hist and justbot-hist

Measured gain above +4 and not in `docs/engine_survey.md` before this pass
(grep by idea and PR number). The 4.17 table now lists the first five. Single thread throughout. "STC" = 8+0.08, "LTC" = 40+0.4.

| Idea | Source | Elo [PR] | Pygin now [code] |
|---|---|---|---|
| Re-search depth after a reduced fail-high: +1 if `score > best + 50`, -1 if `score < best + 8` | JustBot #194 `1d097f2` | 7.29 ±3.63 STC, 3.67 ±2.37 LTC | re-search at full `nd` (5840-5841) |
| Use the singular search score in multicut (Hobbes HEAD returns `lerp(singular_score, beta, f)`) | Hobbes #454 | 5.36 ±3.09 STC, 4.62 ±2.73 LTC | returns `sbeta` (5626) |
| Store a LOWER entry when ProbCut cuts | JustBot #169 `cb22abf` | 4.32 ±2.69 STC | ProbCut returns with no store (5546-5548) |
| Reuse the outer node's eval in the singular exclusion search | JustBot #103 `7d8bb1c` (bundled with mate-distance pruning, which Pygin has) | 4.53 ±2.76 STC | excluded node misses the TT (mixed key) and calls the net again; `g_seval[ply]` still holds the outer eval at entry. Timed. |
| Remove the check extension | JustBot #99 `4de7773`; Cinder `b5868fc` | 9.96 ±4.46 STC; 5.60 ±3.25 at 1+0.01 | on, budget 5. Before this pass no backlog item named it. |
| Direct-check guard in qsearch move-count pruning | JustBot #110 `64f9c16` | 7.92 ±3.79 STC, 7.02 ±3.45 LTC | Pygin has no qsearch LMP for captures, so the base feature is missing first |
| TT cutoff at non-PV only if `tt_score < alpha` or cut node | Hobbes #358 | 5.12 ±3.33 STC, 2.95 ±2.25 LTC | cuts on any bound match (5249-5266) |
| Run qsearch when eval passes the RFP margin but depth is up to 8 plies past the RFP limit; return if >= beta | Hobbes #426 | 4.55 ±2.78 STC, 2.19 ±1.68 LTC | RFP stops at depth 6, nothing above |
| SF-style small ProbCut (cut on a TT LOWER bound above beta + margin) | Hobbes #319 | 5.29 ±3.37 STC, 3.74 ±2.68 LTC | only the full ProbCut |
| Running average of the LMR reduction, fed back as a correction | JustBot #167 `42cb61c` | 4.48 ±2.75 STC, 4.17 ±2.59 LTC | none (needs a fractional R) |
| After an aspiration fail, also move the other bound toward the fail | JustBot #127 `3e85fb5` | 4.63 ±2.76 STC, 2.94 ±2.06 LTC | Python driver (`ASPIRATION_FI21`), not checked |
| Scale the soft time bound by the number of legal root moves | JustBot #108 | 10.85 ±4.66 STC, 5.15 ±2.87 LTC | not checked in the driver |
| Correction history update on an upcoming repetition | Hobbes #422 | 2.58 ±1.92 STC, 4.56 ±2.72 LTC | CORR off, low priority |
| Thread voting for the final move (SMP) | Hobbes #397; JustBot #151 | 5.02 ±3.25 at 5+0.05; JustBot 12.10 ±4.93 then 0.44 ±2.52 | SMP_WORKERS = 1, skip |

Listed in the doc already but with a new number: JustBot #189 "deeper
futility" (depth < 8 to < 14) 4.92 ±2.87 STC / 3.66 ±2.38 LTC belongs to 4.10
item 4. JustBot #185 (SEE-prune quiets) 9.75 ±4.22 / 6.24 ±3.25 belongs to row
30. JustBot #181 (fail-firm stand-pat) is already cited in 4.15.

Not counted: net, SMP-overhaul, speed and bug-fix PRs (Hobbes #316, #344,
#346, #394, #403, #409, #428, #431, #432; JustBot nets, #143, #156, #205).

---

## Suggested order

| Rank | Toggle | Instrument | Build | Why |
|---|---|---|---|---|
| 1 | `TT_EVAL_EARLY` | timed | 3-4 h | two engines, three positive SPRTs; Pygin has the same gap (RFP, ProbCut and multicut exits) |
| 2 | `CHECK_EXT` off (existing setter) | `--nodes 1.75M` | 0 h | two engines gained by removing it; gate for item 3B |
| 3 | `EVAL_SWING_HIST` | `--nodes 1.75M` | 2 h | best LTC number (+8.44), but PRIOR_CM's rejection on the same entry |
| 4 | `FUT_BEST` | `--nodes 1.75M` | 2-3 h | depth-1 futility limits it; pair with deeper futility |
| 5 | `LMP_CHECK` | `--nodes 1.75M` | 4-5 h | smallest evidence (+2.18, early engine), most code |

Unmeasured: everything above. No Elo guess here comes from a Pygin run.
