# Prompt: build the strongest Trap Door Chess engine, as a new project

Paste everything below the line into a new coding session started in the
folder that holds the ClaudeChess (Pygin) checkout. It is self-contained:
rules, reference code, design, correctness gates and milestones are all
here. `TrapDoor/PLAN.md` in ClaudeChess holds the same rules as a reference
document.

---

Build a new, standalone chess engine for chess.com's variant **Trap Door
Chess**, aiming for the strongest engine that can be measured: C search
core, NNUE evaluation, a proven-correct move generator, and the testing
infrastructure to show each step is real. It is a new project, not a mode
inside Pygin. Pygin (the ClaudeChess repository next to it) is a source of
proven techniques and tools to copy from, not a dependency.

Work through the milestones in section 8 in order. Stop and report after
each one. A milestone is finished only when its gate passes.

## 1. Project setup

- Create the project in a new folder `TrapDoorEngine/` next to `ClaudeChess/`,
  run `git init` with `main` as the branch, and commit to `main`. Do not
  create a GitHub remote or publish anything until the owner says so.
- Layout: `src/` (C11 engine), `tools/` (Python: referee, match runner,
  SPRT, datagen driver, tuner, trainer), `oracle/` (the reference
  implementation, section 3), `tests/` (correctness suites), `nets/`,
  `docs/`. One `Makefile` with `release`, `debug` (asserts on),
  `sanitize` (`-fsanitize=address,undefined`), and `pgo` targets, building
  for the host (`-march=native` / Apple arm64) with a portable fallback.
- One command, `make test`, runs every correctness suite (section 4). It
  must pass before every commit.
- Write the README and design notes as you go; record every measured
  result in `docs/results.md` with date, machine, instrument and numbers.

## 2. The rules (verified, treat as the specification)

The official text is one sentence: standard chess, except that after
Black's 12th move the outer ring of squares drops out of the board, taking
every piece on it, and a king that falls loses. In chess.com's analysis
board the variant's rule string is `prm/p8$qrbn snk/12`: normal promotion
plus the "Shrinking Board" rule with parameter 12. No other rule is on, and
stalemate is a draw.

Every row below was played on chess.com's own Trap Door analysis board on
17.12.2026, and every row is a test in the oracle's test suite.

| # | Question | Answer | Test position / moves |
|---|----------|--------|-----------------------|
| 1 | When does the floor drop? | Right after Black's move number 12, tied to the fullmove number (a FEN at `b ... 0 12` drops after one ply) | `8/6k1/8/8/8/8/8/K7 b - - 0 12`, 12...Kf6 |
| 2 | Which squares? | The 28 rim squares (files a/h, ranks 1/8). The board left is b2-g7, 6x6 | |
| 3 | Both kings fall | Draw, "Kings exploded" | 12 pawn moves each, kings on e1/e8 |
| 4 | One king falls | That side loses, "King exploded", even if it was its own move | 12.Ke2 d5 gives 1-0 |
| 5 | Black mates on move 12 with its own king on the rim | Black loses. The king loss is decided before the mate | `r1r4k/8/8/8/8/3q4/1K6/8 b - - 0 12`, 12...Qc2 gives 1-0 |
| 6 | Is mate judged on 8x8 or 6x6? | 6x6. An 8x8 mate whose guard falls is only check | `r1r5/6k1/8/8/8/3q4/1K6/8 b - - 0 12`, 12...Qc2+ 13.Kxc2 |
| 7 | Stalemate created by the drop | Draw | `8/6k1/8/8/2q5/8/1K6/8 b - - 0 12`, 12...Qd3 |
| 8 | May Black's 12th move ignore a check from a rim piece that will fall? | No. Legality is normal 8x8 chess | `8/8/R2k4/8/8/8/3K4/8 b - - 0 12`: 12...Ke6 illegal, 12...Kc5 legal |
| 9 | Promotion after the drop | On the new last rank (rank 7 for White, rank 2 for Black), mandatory, to Q/R/B/N | c6-c7 illegal, c6-c7=Q legal |
| 10 | A pawn already on rank 7 when the floor drops | Stays a pawn and can never move again | 12.c7 Ke6 13.Kd3 |
| 11 | Double step after the drop | Still allowed from rank 2 / rank 7 | 13.d2-d4 legal |
| 12 | En passant across the drop | Allowed | 12...d7-d5 13.exd6 |
| 13 | Castling | Normal before the drop, impossible after it | 4.O-O legal |
| 14 | Threefold repetition before the drop | A draw. The countdown is not part of the position, and the start position counts | Nf3 Nf6 Ng1 Ng8 twice: draw after 4...Ng8 |

Not verified (the analysis board does not decide them): insufficient
material (score it as a draw), whether the drop resets the 50-move clock
(leave it unchanged; it is at most 24 at the drop), and whether a post-drop
position can repeat a pre-drop one (close to impossible in a real game).

The old "Trapdoor Chess" on chessvariants.org is a different game. Ignore it.

What the rules imply for play (reasoning, not measured):

- The first 24 plies are a race: every piece on the rim at the drop is lost.
  Capturing a rim piece the opponent would lose anyway wastes a tempo.
- Minimum moves to leave the rim, ignoring blockers: king, knights, bishops
  and the queen 1; rooks in the corners 2 (every square on their lines is
  rim); a- and h-pawns only by capturing toward the centre. Pawns on b-g
  start safe.
- Castling is pointless: the castled king still sits on the rim.
- After the drop it is chess on 6x6: promotion is two or three steps away,
  and a pawn frozen on the last rank is a dead blocker.
- Repetition before the drop is a legal draw, so the side losing the race
  will try to repeat or give perpetual check until the clock runs out.

## 3. The oracle (reference implementation)

Copy `ClaudeChess/TrapDoor/trapdoor.py` and `ClaudeChess/TrapDoor/test_trapdoor.py`
into `oracle/` unchanged and read `trapdoor.py` completely before writing
any C. It is a pure-Python bitboard generator that implements section 2
exactly; every C component is checked against it. Do not change its
behaviour. If you believe it is wrong, stop and report with a position.

What backs it: `python3 oracle/test_trapdoor.py` (~3 s, `--full` ~10 s)
checks standard perft numbers, a second independent implementation built on
python-chess that agrees move for move through the drop (perft divides and
120 seeded random games), the 14 chess.com cases, and the helpers. Eight
planted bugs were each confirmed to fail it.

API: `Position(fen)` (copy-make), `.legal_children()` -> `[(move, child)]`,
`.legal_moves()`, `.push(move)`, `.push_uci(uci)`, `.status()` -> `None` or
`(result, termination)`, `.countdown`, `.dropped`, `.rep_key()`,
`.tt_key()`, `.fen()`; `Game(fen)` adds repetition and the 50-move rule;
`perft(pos, depth)`. Moves are ints `from | to << 6 | promo << 12`, a1 = 0.
FENs may carry chess.com's suffix (`- - prm/p8$qrbn snk/12`), which is
ignored. A FEN with fullmove > 12 is a dropped position; pieces on the rim
there raise `ValueError`.

Two state facts drive the whole design:

- `countdown` = plies until the drop: 24 at the start, 1 before Black's 12th
  move, 0 after. The FEN fullmove number determines it; no FEN extension.
- Two keys. The repetition key (pieces, side, castling, e.p. only if an
  e.p. capture is legal) has no countdown, because chess.com ignores it. The
  TT key adds the countdown, because a rook on a4 at countdown 9 is safe and
  at countdown 1 it is lost.

## 4. Correctness: the gates every change must keep green

The engine is only as strong as it is correct. Build these before the search,
and run all of them in `make test`:

1. **Perft parity.** The engine answers `perft <depth>` and `divide <depth>`
   over UCI (plus a `moves` command listing legal moves). Standard perft
   numbers before the drop (start d6, kiwipete d5, positions 3-5), and divide
   parity with the oracle from at least 50 positions at fullmove 10-13 at
   depth 4-5.
2. **Move-set fuzzing.** A driver plays at least 10,000 seeded random games
   through the oracle and the engine side by side and compares the legal
   move set, the status, the countdown and both keys' equality classes at
   every ply. Bias the random moves toward the centre so that a good share
   of games survive the drop (the oracle's tests use 80 %; about 20 % of
   games survive the drop that way).
3. **Incremental-vs-scratch checks** in the debug build: after every
   make/unmake, the Zobrist keys, occupancy, and the NNUE accumulator must
   equal a from-scratch recomputation (assert). Run the fuzz corpus under
   the debug and sanitize builds.
4. **Colour symmetry.** The rules are colour-symmetric given the countdown:
   flipping colours and the board while keeping the countdown must negate
   the eval and mirror the move list. Test it on the internal state (a
   flipped position with Black to move and an even countdown cannot come
   from a FEN, so build it directly).
5. **Drop tactics suite.** Positions around moves 9-13 with one correct
   answer that the oracle can prove by exhaustive search to the drop (king
   escape races, the 12th-move mate that loses, the guard that falls, the
   stalemate made by the drop, the pawn frozen on rank 7). The engine must
   solve all of them within a fixed node budget.
6. **Bench signature.** `bench` searches a fixed position set to a fixed
   depth and prints the node count. Every commit message states it; a
   change that should not alter search must keep it identical.
7. **Plant the bug.** Every new check must be shown to fail on a planted
   bug before it is trusted. Record which bugs each suite catches.

## 5. Engine design (C)

Copy proven techniques from Pygin's `csearch.c` (magic bitboards, TT design,
history tables, the search features that passed SPRT there, time management)
instead of reinventing them. Adapt each to the variant, and re-measure every
one here: a gain in standard chess is not a gain in Trap Door.

### 5.1 Board and move generation

- Bitboards, `a1 = 0`, magic or PEXT sliders, legal move generation with
  check and pin masks, staged generation (TT move, captures by MVV-LVA/SEE,
  killers, quiets by history).
- `Board.countdown` (24 at the start, 0 after the drop).
- One mask: `bmask = countdown ? ~0ULL : INNER`, with
  `INNER = 0x007E7E7E7E7E7E00`. AND every target set with it. The 6x6 board
  is convex, so rays between inner squares never cross the rim and the magic
  tables need no change.
- Promotion masks per side and phase: rank 8 / rank 1 before the drop,
  rank 7 / rank 2 (inner files) after it, mandatory.
- Castling only while `countdown > 0`; the drop clears the rights.
- Making a move decrements `countdown`; when it reaches 0, apply the drop:
  AND all piece boards with `INNER`, recompute occupancy, clear an e.p.
  square on the rim, recompute both keys and refresh the NNUE accumulator
  from scratch (once per line). Unmake restores a saved copy.
- Legality of the move that triggers the drop is judged on the 8x8 board
  before the drop (rule 8).
- After the drop a missing king is terminal (that side is mated at this ply;
  both missing is a draw), tested BEFORE mate and stalemate (rule 5).
- Keys: `Z_COUNT[25]` goes into the TT key only. Repetition (game history,
  in-search, and any cuckoo upcoming-repetition test) uses a separate key
  without it.

### 5.2 Search

- Iterative deepening, aspiration windows, PVS alpha-beta, quiescence,
  lockless TT with depth/age replacement, Lazy SMP, mate-distance pruning.
- Pruning and reductions (each behind a toggle, measured alone): null move,
  reverse futility, futility, LMP, LMR with history, SEE pruning, ProbCut,
  internal iterative reductions, singular extensions with multicut,
  check extensions, improving flag, history / continuation history /
  capture history / correction history.
- Drop awareness:
  - A null move also takes a ply off the countdown. Start with no null move
    while `countdown` is 1-4; measure whether the limit can go lower.
  - Forward pruning trusts static eval. While the drop is inside the
    remaining depth the eval must price doomed pieces (5.3), or pruning cuts
    the rescue moves. Start with no futility-type pruning at
    `countdown <= 2`.
  - Qsearch lines can cross the drop; apply it and the king test there too.
  - Move ordering before the drop: a bonus for rescue moves (rim square to
    inner square), growing as the countdown shrinks.
- UCI: `UCI_Variant` with value `trapdoor`, standard `position fen ... moves
  ...` (the fullmove number carries the countdown), `go` with clocks, nodes,
  depth and movetime; `Threads`, `Hash`, `EvalFile`, and one option per
  search toggle.
- Time management: more time around moves 8-13, where the drop enters the
  horizon and mistakes cost whole pieces.

### 5.3 Hand-written evaluation (bootstrap and fallback)

- After the drop: material and piece-square tables for 6x6, passed pawns
  scaled for a two- or three-step promotion, frozen last-rank pawns worth
  about zero, king safety and mobility for the small board.
- Before the drop: the 8x8 eval for pieces that will survive, plus a
  doomed-material term. Moves left: side to move `ceil(countdown/2)`, the
  other side `floor(countdown/2)`. Compute each rim piece's rescue cost
  (blockers included), spend the moves on the king first and the most
  valuable pieces after it; what cannot be saved counts as lost, weighted
  toward full value as the countdown runs out.
- A king on the rim with no time left to escape is a lost game, not a penalty.
- Texel-tune all weights on self-play games (port Pygin's tuner). Do not
  trust forum claims about piece values; let the tuner decide.

## 6. NNUE

### 6.1 Architecture (starting point; every change is measured)

- Inputs per perspective: king buckets x 768 piece-squares (port Pygin's
  KA8T bucket scheme as the start), plus 25 one-hot countdown features
  (0 = dropped, 1..24). The countdown changes every ply: one row out, one
  row in. Without it the net cannot tell a safe rook from a doomed one.
- A post-drop king-bucket map: the king is always on b2-g7 after the drop,
  so the 8x8 bucket map leaves half the buckets unused.
- Feature transformer of width H (start at 256, try 512 once the data
  supports it) with SCReLU, then output stacks selected by phase: countdown
  above 8, countdown 1-8, dropped (optionally times a material bucket).
- Quantized int16 accumulator, int8 tail weights, SIMD inference (NEON on
  arm64, AVX2 on x86) with a scalar reference path that the SIMD path must
  match bit for bit (a test). Incremental accumulator updates with a full
  refresh at the drop and on king-bucket changes.
- The net file carries a header (format version, feature set, H, output
  buckets, a hash) that the loader checks.

### 6.2 Data

- No teacher engine exists: Fairy-Stockfish has no known rule for a board
  that shrinks after a fixed move. Check its `variants.ini` options first;
  if it can express these rules, report that before using it.
- Datagen in C inside the engine (a `genfens`/`datagen` command): self-play
  from the start position with 4-8 random opening plies, fixed-node search
  per move (find the node count where label quality stops improving, as
  Pygin did: there it was ~25,000), adjudication by the rules only.
- Records store the position, the countdown, the search score and the game
  result. A versioned binary format with a magic header.
- Labels near the drop swing hard. Keep pre-drop positions whose labelling
  search reaches past the drop (`countdown <= depth`), or weight the game
  result more for the others.

### 6.3 Training and the loop

- Trainer in PyTorch under `tools/`, with a float reference forward pass
  that the quantized C inference must match within a stated tolerance
  (a test), loss on a blend of search score and WDL result, LR schedule,
  checkpoints, and a validation split by game, not by position.
- Iterate: the HCE makes the data for net v1, v1 for v2, and so on. Every
  net must beat the previous net AND the HCE in an SPRT match before it
  replaces either. Lower validation loss alone does not count; the
  self-consistent drift of this loop is the known risk.

## 7. Measurement

- Referee and match runner in `tools/` (port Pygin's `match.py` and
  `testing/sprt.py`): the oracle's `Game` is the referee, so no game result
  can come from engine code. Pentanomial SPRT, paired openings with colours
  swapped, a fixed opening EPD (start position plus 2-6 random plies) per
  campaign.
- Instruments: fixed nodes for search-decision screens, a fixed time control
  for anything that changes speed, with the worker count tied to the core
  count (timed runs: half the cores). Never pool runs from different
  instruments.
- One change per test. Elo always with its error margin. A test that stopped
  at an SPRT bound gives a verdict, not an effect size; quote sizes only from
  fixed-budget runs.
- Keep an anchor ladder: the HCE version, each released net, and the first
  working search, so progress stays measurable against fixed points.

## 8. Milestones

| # | Milestone | Gate |
|---|-----------|------|
| M0 | Project setup, oracle copied, `make test` runs the oracle suite | oracle suite passes in the new repo |
| M1 | Board, legal move generation, drop, keys, perft/divide/moves over UCI | gates 4.1-4.3 and 4.6 pass, plus planted-bug proof |
| M2 | Referee, match runner, SPRT, opening EPD | a full match between two engine builds runs and scores king falls, mates and all draw types correctly |
| M3 | Search core + drop-aware HCE | drop tactics suite (4.5) solved; beats a random mover and a 1-ply greedy engine by a wide margin |
| M4 | Full search feature set, each toggle measured | every kept feature has its SPRT verdict in `docs/results.md` |
| M5 | Texel-tuned HCE | beats the hand values |
| M6 | NNUE v1, then iterate | each net beats the previous one and the HCE; symmetry and SIMD-vs-scalar tests pass |
| M7 | Opening book for the 24-ply race, time management, Lazy SMP scaling | each measured against the version without it |

## 9. Working rules

- Follow the owner's global CLAUDE.md (commit format with a `Type:` line
  and a `Session:` trailer, one logical change per commit, never amend,
  dates as DD.MM.YYYY, Zurich time).
- `make test` before every commit; a fresh-eyes review by a subagent for
  every non-trivial diff.
- No environment-variable switches: every behaviour has a visible toggle
  (UCI option or in-file constant), and docs say whether it is pending,
  confirmed or rejected.
- Never start long jobs yourself (match campaigns, datagen, training,
  tuning). Hand over the exact command with a time estimate measured on
  this machine, and keep working on other items.
- Anything over ~10 s shows a progress bar with count, rate and ETA.
- No personal data in the repo: no names, emails or absolute home paths.
- The engine is for analysis and engine-vs-engine play only. chess.com's
  fair-play rules forbid engine help in rated games and in the Trap Door
  championship, so build no live-game integration.

After each milestone, report: what changed (files, commits), the gate
results with numbers, what is still unverified, and the first step of the
next milestone.
