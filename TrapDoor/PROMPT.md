# Prompt: build a Trap Door Chess engine in Pygin

Paste everything below this line into a new coding session that runs in the
Pygin repository root. It is self-contained: the rules, the reference
code, the design and the milestones are all here. `TrapDoor/PLAN.md` holds
the same material as a reference document.

---

You are adding chess.com's new variant **Trap Door Chess** to Pygin, the
chess engine in this repository (C search core `csearch.c`, Python driver
`cengine.py`, NNUE code in `NNUE/`, match tooling `match.py`, regression
suite `selftest.py`). The goal is the strongest Trap Door engine we can
measure, built as a variant mode of Pygin behind a visible toggle, with
standard chess left untouched.

Work through the milestones in section 6 in order. Stop and report after
each one. Do not start a later milestone before the earlier one's gate
passes.

## 1. The rules (verified, do not re-derive)

The official text is one sentence: standard chess, except that after
Black's 12th move the outer ring of squares drops out of the board, taking
every piece on it, and a king that falls loses. In chess.com's analysis
board the variant's rule string is `prm/p8$qrbn snk/12`: normal promotion
plus the "Shrinking Board" rule with parameter 12. No other rule is on, and
stalemate is a draw.

Every row below was played on chess.com's own Trap Door analysis board
(which runs the variant's rule engine) on 17.12.2026, and every row is a
test in `TrapDoor/test_trapdoor.py`. Treat this table as the specification.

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
| 10 | A pawn already on rank 7 when the floor drops | Stays a pawn and can never move again (its push and capture squares are gone) | 12.c7 Ke6 13.Kd3 |
| 11 | Double step after the drop | Still allowed from rank 2 / rank 7 | 13.d2-d4 legal |
| 12 | En passant across the drop | Allowed | 12...d7-d5 13.exd6 |
| 13 | Castling | Normal before the drop, impossible after it | 4.O-O legal |
| 14 | Threefold repetition before the drop | A draw. The countdown is not part of the position, and the start position counts | Nf3 Nf6 Ng1 Ng8 twice: draw after 4...Ng8 |

Not verified (the analysis board does not decide them): insufficient
material (score it as a draw anyway), whether the drop resets the 50-move
clock (leave it unchanged; at most 24 at the drop, so it cannot matter), and
whether a post-drop position can repeat a pre-drop one (near impossible).

The old "Trapdoor Chess" on chessvariants.org is a different game. Ignore it.

What the rules imply for play (reasoning, not measured):

- The first 24 plies are a race. Every piece on the rim at the drop is
  lost. Capturing a rim piece the opponent would lose anyway wastes a tempo.
- Minimum moves to leave the rim, ignoring blockers: king, knights, bishops
  and the queen 1; rooks in the corners 2 (every square on their lines is
  rim); a- and h-pawns only by capturing toward the centre. Pawns on b-g are
  already safe.
- Castling is pointless: the castled king still sits on the rim.
- After the drop it is chess on 6x6: promotion is two or three steps away,
  and a pawn frozen on the last rank is a dead blocker.
- Repetition before the drop is a legal draw, so the side losing the race
  will try to repeat or give perpetual check until the clock runs out.

## 2. The reference implementation (the oracle)

`TrapDoor/trapdoor.py` is a pure-Python bitboard move generator that
implements section 1 exactly. Read it completely before writing C. It is
the oracle for everything you build, the same role `NNUE/nnue_ref.py` plays
for `NNUE/nnue.c`. Do not change its behaviour; if you think it is wrong,
stop and report with a position.

API: `Position(fen)` (copy-make), `.legal_children()` -> `[(move, child)]`,
`.legal_moves()`, `.push(move)`, `.push_uci(uci)`, `.status()` -> `None` or
`(result, termination)`, `.countdown`, `.dropped`, `.rep_key()`,
`.tt_key()`, `.fen()`; `Game(fen)` adds repetition and the 50-move rule;
`perft(pos, depth)`. Moves are ints `from | to << 6 | promo << 12` with
a1 = 0. FENs may carry chess.com's suffix (`- - prm/p8$qrbn snk/12`); it is
ignored. A FEN with fullmove > 12 is a dropped position, and pieces on the
rim there raise `ValueError`.

`python3 TrapDoor/test_trapdoor.py` (~3 s, `--full` ~10 s) checks it:
standard perft numbers before the drop, a second independent
implementation on python-chess that must agree move for move through the
drop (perft divides plus 120 random games), the 14 chess.com cases, and
helpers. Eight planted bugs were each confirmed to fail the suite.

Two state facts drive the design:

- The phase lives in the fullmove number. `countdown` = plies until the drop:
  24 at the start, 1 before Black's 12th move, 0 after. No FEN extension.
- Two keys. `rep_key` (pieces, side, castling, e.p. only if an e.p. capture
  is legal) is what repetition compares. `tt_key` adds the countdown,
  because a rook on a4 at countdown 9 is safe and at countdown 1 it is lost.

## 3. Engine design: a variant mode in Pygin

Build it into `csearch.c` behind a visible toggle, `cs_set_trapdoor(int)`,
modelled on how `g_chess960` / `cs_set_chess960` work. Search, TT, time
control, NNUE code and match tooling carry over. With the toggle off,
standard chess must stay node-identical: the bench node count must not
move.

### 3.1 Board and move generation

1. `Board` gains `int countdown` (24 at the start, 0 after the drop).
2. One mask per position: `bmask = countdown ? ~0ULL : INNER`, with
   `INNER = 0x007E7E7E7E7E7E00`. AND every target set with it: pawn pushes,
   pawn captures, knight, king and magic slider attacks. The 6x6 board is
   convex, so a ray between two inner squares never crosses the rim and the
   magic tables need no change.
3. Promotion mask per side and phase: rank 8 / rank 1 before the drop,
   rank 7 / rank 2 (inner files only) after it. After the drop a pawn
   landing on rank 7 (White) must promote.
4. Castling only while `countdown > 0`; the drop clears the rights.
5. `apply_move`: if `countdown > 0`, decrement it; when it hits 0, apply the
   drop: AND all piece boards with `INNER`, recompute `occ`, clear an e.p.
   square that lies on the rim, and recompute the Zobrist key, the FI-42
   material/PST accumulator and the NNUE accumulator from scratch (once per
   line, so a full refresh is fine).
6. Legality of the move that triggers the drop is judged on the pre-drop
   8x8 board (rule 8). Pygin tests legality before applying a move
   (`legal()`), which is the right order; keep it.
7. After the drop, a missing king is terminal: that side is mated at this
   ply; both missing is a draw. Test this BEFORE mate/stalemate (rule 5).

### 3.2 Hashing and repetition

- TT key: `key ^= Z_COUNT[countdown]`, 25 random keys (0..24).
- Repetition (game history and in-search) and FI-29's cuckoo cycle test
  must use a key without the countdown. Keep a separate `rkey` in `Board`
  that never sees `Z_COUNT`. Otherwise no repetition is ever found before the
  drop, and chess.com does declare one.
- The Python driver passes the game history to the C search. It must send
  the countdown and the repetition keys, and it must use `trapdoor.Game`
  (not python-chess) to track the game, because python-chess cannot play
  this variant (rule 9 alone breaks it).

### 3.3 Search changes (each one its own toggle, measured alone)

- Null move: a null move also takes a ply off the countdown. Switch it off
  while `countdown` is 1-4 at first, then measure whether the limit can go
  lower.
- Forward pruning (RFP, futility, LMP, razoring) trusts static eval. While
  the drop is inside the remaining depth, the eval must price doomed pieces
  (3.4) or pruning cuts the rescue moves. Start with no futility-type
  pruning when `countdown <= 2`.
- Qsearch: captures take time too, so a qsearch line can cross the drop and
  must apply it and the king test like the main search.
- Move ordering before the drop: a bonus for rescue moves (rim square to
  inner square) that grows as the countdown shrinks.
- Time management: spend more around moves 8-13.

### 3.4 Hand-written evaluation (the bootstrap)

Needed first, because no teacher engine exists for this variant (see 4.3).

- After the drop: material and piece-square tables for 6x6, passed pawns
  scaled for a two- or three-step promotion, frozen last-rank pawns worth
  about zero, king safety and mobility re-tuned for the small board.
- Before the drop: the normal 8x8 eval for pieces that will survive, plus a
  doomed-material term. Moves left before the drop: side to move
  `ceil(countdown/2)`, the other side `floor(countdown/2)`. Compute each rim
  piece's rescue cost (section 1 table, blockers included), spend the moves
  on the king first and the most valuable pieces after it; what cannot be
  saved counts as lost, weighted toward full value as the countdown runs out.
- A king on the rim with no time left to escape is a lost game, not a penalty.
- All weights are Texel-tuned on self-play games (Pygin has the tuner). The
  starting values are guesses. Do not trust forum claims about piece values
  (for example "knights beat bishops on 6x6"); let the tuner decide.

## 4. NNUE

### 4.1 Inputs

Pygin's KA8T feature set (8 king buckets x 768 piece-squares + T16
threats, see `NNUE/config.py` and `docs/DESIGN_nnue.md`) works as it is:
the 6x6 board is a subset of the 64 squares, and rim squares are never
active after the drop. Add:

1. Countdown features: 25 one-hot inputs (0 = dropped, 1..24) added into
   the accumulator for both perspectives. One row out and one row in per
   ply. Without them the net cannot tell a safe rook from a doomed one.
2. A second king-bucket map for the post-drop phase: the king is always on
   b2-g7 then, so half of the current `QK_MAP` buckets go unused.

### 4.2 Output

Three output stacks (one 2H->32->32->1 tail each), selected per position:
countdown above 8, countdown 1-8, dropped. The feature transformer is
shared. Positions just before the drop behave unlike both other phases,
which is why the middle stack exists.

### 4.3 Data and training

- No external teacher: Fairy-Stockfish has no known rule for a board that
  shrinks after a fixed move. Check its `variants.ini` options before you
  rely on that; if it can express the rules, say so before using it.
- Bootstrap: the tuned HCE engine plays self-play games from the start
  position with 4-8 random opening plies. Each position gets a fixed-node
  search score (as in `NNUE/gen_data.py`) blended with the game result.
- Iterate: net v1 makes the data for v2, and so on. Every generation must
  beat both the previous net and the HCE baseline in a match; lower
  validation loss alone does not count. Self-consistent drift is the known
  risk of this loop.
- Labels near the drop swing hard. Keep pre-drop positions whose labelling
  search reaches past the drop (`countdown <= depth`), or weight the game
  result more for the others.
- The data format needs the countdown: store the fullmove number or one
  extra byte per record in `NNUE/data_format.py`, and bump `DATA_VERSION`.

## 5. Testing and measurement

- C port gate: perft and per-ply legal-move sets of the C generator must
  match `trapdoor.py` on a random-game corpus (at least the 120 seeded games
  of `test_trapdoor.py`) and the 14 rule positions. Add that comparison as
  a new check in `selftest.py`, and plant at least one bug to prove the
  check fails.
- Toggle off: the standard bench node count is unchanged and `selftest.py`
  passes.
- Referee: `match.py` referees with python-chess and cannot play this
  variant. Add `--variant trapdoor` with `trapdoor.Game` as the referee
  (it only pushes one move per ply, so its speed is fine). Results must
  include king falls and both draw types.
- Openings: a fixed EPD of start-position lines with 2-6 random plies.
- Instrument: the same SPRT setup as standard chess. One change per run.

## 6. Milestones

| # | Milestone | Gate |
|---|-----------|------|
| M0 | Rules + reference move generator | done (`TrapDoor/`) |
| M1 | C move generation, drop, keys, toggle | parity with `trapdoor.py` (5), bench unchanged with the toggle off, `selftest.py` passes |
| M2 | Driver + referee + match harness | `match.py --variant trapdoor` plays full games and scores king falls, mates and draws correctly |
| M3 | Search changes + doomed-material HCE | each toggle measured against the drop-aware but otherwise standard engine |
| M4 | Texel tune on self-play | tuned HCE beats the hand values |
| M5 | NNUE v1 from HCE self-play, then iterate | each net beats the previous one and the HCE |
| M6 | Opening book for the 24-ply race + time management | measured against no book |

## 7. Working rules

- Follow the repo's CLAUDE.md and its commit format (the commit-msg hook in
  `.githooks/` checks it). One logical change per commit.
- Run `python3 selftest.py` and `python3 TrapDoor/test_trapdoor.py` before
  every commit.
- No environment-variable switches. Every new behaviour gets a visible
  toggle (in-file constant or `setoption`), and the docstrings say whether
  it is pending, confirmed or rejected.
- Never start long jobs yourself (match campaigns, self-play generation,
  training, tuning runs). Hand over the exact command with a measured time
  estimate, and continue with other work.
- Elo is always reported with its error margin. A sequential test that
  stopped at a bound gives a verdict, not an effect size.
- The engine is for analysis and engine-vs-engine play only. chess.com's
  fair-play rules forbid engine help in rated games and in the Trap Door
  championship, so build no live-game integration.

After each milestone, report: what changed (files and commits), the gate
results with numbers, anything unverified, and the next milestone's first
step.
