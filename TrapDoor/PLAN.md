# Trap Door Chess: rules and engine plan

Status 17.12.2026: rules pinned, reference move generator done and tested
(`trapdoor.py`, `test_trapdoor.py`). No engine work has started yet.

Decision 17.12.2026: the engine is a new standalone project, not a mode
inside Pygin. `PROMPT.md` is the build prompt for it. Sections 4-7 below
describe the design in Pygin terms; the same design carries over, with
Pygin's techniques copied in rather than switched on.

Trap Door Chess is the variant chess.com built with the MrBeast team for
*Beast Games: World Champions* (episode 2). It went live on chess.com on
16.12.2026 at `chess.com/variants/trap-door`.

## 1. The rules

The official text is one sentence: standard chess, except that after
Black's 12th move the outer ring of squares drops out of the board, taking
every piece on it, and a king that falls loses. The variant's rule string in
chess.com's analysis board is `prm/p8$qrbn snk/12`: normal promotion plus
the "Shrinking Board" rule with parameter 12 (tooltip: "The outer ring
disappears after move 12."). No other rule is switched on, and stalemate is
a draw.

The one sentence leaves many cases open. Each row below was played on
chess.com's own Trap Door analysis board, which runs the variant's rule
engine, on 17.12.2026. The same cases are pinned in `test_trapdoor.py`.

| # | Question | chess.com's answer | Test position / moves |
|---|----------|--------------------|-----------------------|
| 1 | When does the floor drop? | Right after Black's move number 12, tied to the fullmove number (a FEN at `b ... 0 12` drops after one ply) | `8/6k1/8/8/8/8/8/K7 b - - 0 12`, 12...Kf6 |
| 2 | Which squares? | The 28 rim squares (files a/h, ranks 1/8). The board left is b2-g7, 6x6 | screenshot of the shrunk board |
| 3 | Both kings fall | Draw, "Kings exploded" | 12 pawn moves each, kings on e1/e8 |
| 4 | One king falls | That side loses, "King exploded", even if it was its own move | 12.Ke2 d5 gives 1-0 |
| 5 | Black mates on move 12 with its own king on the rim | Black loses. The king loss is decided before the mate | `r1r4k/8/8/8/8/3q4/1K6/8 b - - 0 12`, 12...Qc2 gives 1-0 |
| 6 | Is mate judged on 8x8 or 6x6? | 6x6. An 8x8 mate whose guard falls is only check | `r1r5/6k1/8/8/8/3q4/1K6/8 b - - 0 12`, 12...Qc2+ 13.Kxc2 |
| 7 | Stalemate created by the drop | Draw | `8/6k1/8/8/2q5/8/1K6/8 b - - 0 12`, 12...Qd3 |
| 8 | May Black's 12th move ignore a check from a rim piece that will fall? | No. Legality is normal 8x8 chess | `8/8/R2k4/8/8/8/3K4/8 b - - 0 12`: 12...Ke6 rejected, 12...Kc5 accepted |
| 9 | Promotion after the drop | On the new last rank (rank 7 for White, rank 2 for Black), mandatory, to Q/R/B/N | c6-c7 rejected, c6-c7=Q accepted |
| 10 | A pawn already on rank 7 when the floor drops | Stays a pawn. It can never move again (its push and capture squares are gone) | 12.c7 Ke6 13.Kd3 |
| 11 | Double step after the drop | Still allowed from rank 2 / rank 7 | 13.d2-d4 accepted |
| 12 | En passant across the drop | Allowed | 12...d7-d5 13.exd6 |
| 13 | Castling | Normal before the drop, impossible after it (kings and rooks start on the rim) | 4.O-O accepted |
| 14 | Threefold repetition before the drop | A draw. The countdown is not part of the position, and the start position counts | Nf3 Nf6 Ng1 Ng8 twice: "Threefold repetition" after 4...Ng8 |

Not verified, because the analysis board does not decide them:

- Insufficient material. K vs K played on in the analysis board; the live
  server may still adjudicate it. The engine should score it as a draw.
- Whether the drop resets the 50-move clock. It cannot matter in practice:
  the clock is at most 24 at the drop, so a claim needs 76+ more quiet plies.
- Whether a position after the drop can count as a repeat of one before it.
  That needs a pre-drop position with no piece on the rim and no castling
  rights, which is close to impossible in a real game.

The old "Trapdoor Chess" on chessvariants.org (a piece left standing for five
moves falls through) is a different game and does not apply here.

## 2. What the game rewards

Read straight from the rules, before any measurement:

- The first 24 plies are a race. Every piece still on the rim at the drop is
  lost, so each side has 12 moves to get its king and its valuable pieces off
  the edge. Capturing a rim piece the opponent was going to lose anyway is a
  wasted tempo.
- Rescue costs differ by piece. Minimum moves to leave the rim, ignoring
  blockers: king, knights, bishops and the queen 1; rooks on a1/h1/a8/h8 2,
  because every square on their lines is rim; a- and h-pawns can only escape
  by capturing toward the centre. Pawns on b-g are already safe.
- Castling is pointless: the castled king still sits on the rim.
- After the drop the game is chess on 6x6. Promotion is two or three steps
  away, pawn structure is cramped and king safety works on a tiny board. A
  pawn frozen on the last rank is a dead blocker.
- Draw by repetition before the drop is legal, so the side that is losing
  the race will try to repeat or give perpetual check until the clock runs out.

The forum guide on chess.com claims knights beat bishops after the drop.
That is one player's opinion. The engine should learn piece values from games.

## 3. Reference move generator (done)

`trapdoor.py` is a standalone Python bitboard generator: `Position`
(copy-make, `push`, `legal_children`, `status`, `rep_key`, `tt_key`, FEN with
chess.com's rule suffix accepted and ignored), `Game` (repetition and 50-move)
and `perft`. It is the oracle for the C port, the same role `nnue_ref.py`
plays for `nnue.c`.

`test_trapdoor.py` (3 s, `--full` 10 s on the M-series Mac):

| Check | Result |
|-------|--------|
| Standard perft before the drop: start d3, kiwipete d2, pos3 d4, pos4 d3, pos5 d2 (`--full`: start d4, kiwipete d3, pos5 d3) | all match the published numbers |
| python-chess oracle (second implementation): perft divide d3/d4 from 8 positions at move 11-12, d3 from 4 single-castling-right positions | identical |
| 120 random games (400 with `--full`), legal-move sets and status compared every ply | 0 differences; all reach the drop, 23 survive it with a median of 137 plies on 6x6 |
| The 14 chess.com rule cases from section 1 | all pass |
| Eight planted bugs (listed in the `test_trapdoor.py` docstring) | each one fails the suite |

Two state details decide most of the engine design:

- The phase lives in the fullmove number: `countdown` is the number of plies
  until the drop (24 at the start, 1 before Black's 12th move, 0 after). FEN
  needs no extension.
- Two position keys. `rep_key` (pieces, side, castling, legal e.p.) is
  what repetition compares, because chess.com ignores the countdown. `tt_key`
  adds the countdown, because a rook on a4 at countdown 9 is safe and at
  countdown 1 it is lost.

## 4. Engine: a variant mode in Pygin

Build it into Pygin's C core behind a visible toggle (`cs_set_trapdoor(1)`,
the same way `g_chess960` works), not as a new engine. Search, TT, time
control, the NNUE code and match tooling all carry over, and standard chess
must stay node-identical with the toggle off.

### 4.1 Board and move generation (`csearch.c`)

1. `Board` gains `int countdown` (24 at the start, 0 after the drop).
2. One mask per position: `bmask = countdown ? ~0ULL : INNER` with
   `INNER = 0x007E7E7E7E7E7E00`. Every target set (pushes, captures, knight,
   king and magic slider attacks) is ANDed with it. The 6x6 board is convex,
   so a slider ray between two inner squares never crosses the rim: the
   magic tables need no change.
3. Promotion mask per side and phase: rank 8 / rank 1 before the drop,
   rank 7 / rank 2 (inner files only) after it.
4. Castling is generated only while `countdown > 0`; the drop clears the
   rights.
5. `apply_move`: if `countdown > 0`, decrement it; when it reaches 0, apply
   the drop: AND all 12 piece boards with `INNER`, recompute `occ`, the
   Zobrist key, the FI-42 material/PST accumulator and the NNUE accumulator
   from scratch (once per game line, so a full refresh is fine). The legality
   test must run on the pre-drop board. Pygin tests legality before applying
   the move (`legal()`), which is already the right order; the rule-8 test
   (12...Ke6 rejected) is what breaks if this changes.
6. A missing king after the drop is a terminal node: the side without a king
   is mated at this ply; both missing is a draw. Check this BEFORE the
   mate/stalemate test (rule 5).

### 4.2 Hashing and repetition

- `key ^= Z_COUNT[countdown]` for 25 keys (0..24) in the TT key.
- Repetition (game history and in-search) compares
  `key ^ Z_COUNT[countdown]`. Before the drop the countdown changes every
  ply, so with the countdown in the key no repetition would ever be found,
  and chess.com does declare one.
- FI-29's cuckoo cycle test also has to work on the repetition key. Easiest:
  keep a separate `rkey` in `Board` that never sees `Z_COUNT`.

### 4.3 Search changes

- Null move: a null move also takes one ply off the countdown. Switch it off
  while `countdown` is between 1 and 4 at first, then measure whether the
  limit can go lower. A pass that triggers the drop is legal under the rules,
  but zugzwang and verification logic were never tuned for it.
- Forward pruning near the drop (RFP, futility, LMP, razoring) trusts static
  eval. While the drop is inside the remaining depth, that eval has to price
  the doomed pieces (4.4), or pruning cuts the rescue moves. Start with a
  conservative rule: no futility-type pruning when `countdown <= 2`.
- Qsearch across the drop: captures still take time, so a qsearch line can
  cross the drop and must apply it (and the king test) like the main search.
- Move ordering before the drop: rescue moves (a rim piece to an inner
  square) get a bonus that grows as the countdown shrinks.
- Time management: spend more around moves 8-13, where the drop is inside
  the search horizon and mistakes cost whole pieces.

### 4.4 Hand-written evaluation (the bootstrap)

Needed first, because there is no teacher for this variant (see 5.3), and it
stays as a fallback.

- After the drop: material and piece-square tables for 6x6, passed pawns
  scaled for a two- or three-step promotion, frozen last-rank pawns worth
  about zero, king safety and mobility re-tuned for the small board.
- Before the drop: the normal 8x8 eval for the pieces that will survive,
  plus a doomed-material term. For each side, count the moves it has
  left before the drop (side to move `ceil(countdown/2)`, the other side
  `floor(countdown/2)`), compute each rim piece's rescue cost from the table
  in section 2 (blockers included), then spend the moves on the king first
  and the most valuable pieces after it. What cannot be saved counts as lost
  material, weighted toward full value as the countdown runs out.
- King on the rim with no time left to escape is a lost game, not a penalty.
- All weights get Texel-tuned on self-play games (Pygin already has the
  tuner); the starting values above are guesses.

## 5. NNUE

### 5.1 Inputs

Pygin's KA8T feature set (8 king buckets x 768 piece-squares + T16 threats)
works as it is, because the 6x6 board is a subset of the 64 squares: rim
squares are simply never active after the drop. Two additions:

1. Countdown features: 25 one-hot inputs (0 = dropped, 1..24) added into
   the accumulator for both perspectives. It changes every ply, which costs
   one row subtract and one row add, nothing next to a piece move. Without it
   the net cannot tell a safe rook from a doomed one.
2. King buckets for 6x6: after the drop the king is always on b2-g7,
   so half of the current `QK_MAP` buckets go unused. Add a second map for
   the post-drop phase (6x6 squares folded by the existing mirror) so the
   buckets stay busy in both phases.

### 5.2 Output

Three output stacks (one 2H->32->32->1 tail each), picked per position:
countdown above 8, countdown 1-8, and dropped. The feature transformer is
shared. The middle stack exists because positions just before the drop
behave unlike both other phases: material on the rim is worth something
that depends on tempo.

### 5.3 Data and training

- No external teacher exists. Fairy-Stockfish has no rule I know of for a
  board that shrinks after a fixed move; check its `variants.ini` options
  before relying on that.
- Bootstrap: the HCE engine plays self-play games from the start position
  with 4-8 random plies of opening diversity; each position gets a
  search score (fixed nodes, as in `gen_data.py`) blended with the game
  result.
- Iterate: net v1 makes the data for v2, and so on. The known risk is
  self-consistent drift, so every
  generation must beat both the previous net and the HCE baseline in a
  match. Lower validation loss alone does not count.
- Labels near the drop swing hard. Only keep pre-drop positions whose
  labelling search reaches past the drop (`countdown <= depth`), or weight
  the game result more for the others.
- The data format needs the countdown. `data_format.py` stores the
  fullmove number or an extra byte per record; bump `DATA_VERSION`.

## 6. Testing and measurement

- C port gate: perft and per-ply legal-move sets of the C generator must
  match `trapdoor.py` on the random-game corpus and the 14 rule positions
  before any search work starts. With the toggle off, the standard bench node
  count must not change.
- Referee: `match.py` uses python-chess to referee, which cannot play
  this variant (rule 9 alone breaks it). It needs a `--variant trapdoor`
  mode with `trapdoor.Game` as the referee. `trapdoor.py` is slow, but the
  referee only pushes one move per ply.
- Openings: a small EPD of start-position lines with 2-6 random plies,
  kept fixed per campaign.
- Instrument: the same SPRT setup as standard chess. Every change in
  section 4 is a toggle and is measured on its own.

## 7. Milestones

| # | Milestone | Done when |
|---|-----------|-----------|
| M0 | Rules + reference move generator | done (this folder) |
| M1 | C move generator, drop, keys | perft and move-set parity with `trapdoor.py`, bench unchanged with the toggle off |
| M2 | Referee + match harness | `match.py --variant trapdoor` plays and scores full games including king falls |
| M3 | Search changes + doomed-material HCE | each toggle measured against the drop-aware but otherwise standard engine |
| M4 | Texel tune on self-play | tuned HCE beats the hand values |
| M5 | NNUE v1 from HCE self-play, then iterate | each net beats the previous one and the HCE |
| M6 | Opening book for the 24-ply race + time management | measured against no book |

The engine is for analysis and engine-vs-engine play. chess.com's fair
play rules forbid engine help in rated games and in the Trap Door
championship, so it does not get a live-game integration.
