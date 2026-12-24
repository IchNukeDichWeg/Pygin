#!/usr/bin/env python3
"""NNUE/gen_data.py -- FI-15 Phase 2: self-play training-data generation.

    python3 NNUE/gen_data.py out.pygdata --positions 100000 \
        --nodes 5000 --workers 0 --seed 1

Plays fixed-node self-play games with the LABELING engine config and writes
quiet, shaping-free positions to the .pygdata format (data_format.py):
label = the engine's own search score (White POV cp) + the game WDL result.

LABELING ENGINE (the F49-30 amendment, binding):
  * CYCLE_DETECT = False  -- FI-29's forcible-repetition alpha-raise
    draw-flattens labels via path history that position-only features
    cannot see; labels are v48-era search semantics. The PLAYING config
    keeps FI-29 on at inference -- this class exists only here.
  * every OTHER toggle follows cengine's confirmed defaults (F5-19:
    labels come from the strongest confirmed search -- when FI-56 was
    merely armed this file pinned ROOT_LMR off; v51 confirmed it).
  * cold TT per labeling search (cs_tt_reset before every move): labels are
    (near-)position-deterministic, so verify_labels.py's re-search audit can
    reproduce them. Residual history dependence: in-window repetition
    scoring for records with hmc > 0 (the audit gates exactly on hmc == 0
    records and reports drift on the rest). Game history IS still passed
    (correct in-game draw play).

POSITION FILTER (F5-19 + riders; every rule doubles as the audit spec):
  * skip the randomized opening plies, in-check nodes, positions whose
    bestmove is a capture/promotion (non-quiet), |score| > 2000 cp or
    mate-range, hmc >= 40 (rule-50 shuffle window);
  * F5-19 shaping exclusions, all detectable at label time:
    cantwin (favored-by-score side has no pawns/R/Q and <= 1 minor or 2N),
    mop-up (lone-loser + npm advantage >= MOPUP_MIN_ADV, the C shortcut's
    exact gate), contempt/draw shaping (score in {0, +/-CONTEMPT} at
    hmc >= 8);
  * within-game transposition dedup.

Threat bytes (T16) are computed by the C truth (csearch.so nnue_threats)
at generation time and stored per record, so trainer and engine consume
byte-identical threat inputs (threat_ver stamps the dataset).

Parallelism: the parent spawns worker SUBPROCESSES (fresh process per
engine, per the repo's one-process-one-config .so rule), each writing a
shard; shards are merged into the final file. --workers 0 (the default)
means all cores but one, exactly like match.py. Fixed-NODE labeling means
a slower server changes only wall clock, never label quality.

TWO SERVERS, one logical run: same --seed on both, box A --offset 0 and
box B --offset <above its worker count> (e.g. 375000). NOT match.py's
offset semantics: there offset slices a shared position pool and must
equal the other window's size, whereas here worker seed = seed*100003 +
offset + w, so the only requirement is that the two seed blocks do not
collide (the parent refuses an offset below its own worker count).
Verified: offsets 0 / 1000 / 375000 are mutually disjoint. Merge the
outputs at the end with data_format.py merge.
"""

import argparse
import ctypes
import os
import random
import subprocess
import sys
import time

import numpy as np

NNUE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(NNUE_DIR)
sys.path.insert(0, NNUE_DIR)
sys.path.insert(0, REPO_DIR)

import chess

from config import (LABEL_NODES, LABEL_MAX_ABS_CP, LABEL_MAX_HMC,
                    LABEL_MIN_RANDOM_PLIES, LABEL_MAX_RANDOM_PLIES,
                    LABEL_MAX_PLIES, LABEL_ADJ_CP, LABEL_ADJ_STREAK, LABEL_TT_BITS,
                    engine_fingerprint)
from data_format import (RECORD_DTYPE, PygdataWriter, write_pygdata,
                         merge_pygdata)
from tablebase import Tablebase, add_arg as add_tb_arg


def make_label_engine(label_nnue=False):
    import cengine

    class LabelEngine(cengine.Engine):
        CYCLE_DETECT = False   # F49-30: the ONLY deviation from the
                               # confirmed defaults -- FI-29's path-history
                               # alpha-raise draw-flattens labels; it stays
                               # on at inference
        USE_NNUE = bool(label_nnue)   # --label-nnue. Default OFF: every
                               # existing corpus was labelled with the HCE and
                               # verify_labels reproduces against that, so the
                               # default must not move under old data.
                               # MEASURED 2026-08-29: at 25,000 nodes the net
                               # labeller is closer to a 200,000-node reference
                               # than the HCE one on all four comparisons
                               # (+0.0009/+0.0026 vs an hce reference,
                               # +0.0042/+0.0060 vs an nnue reference, two
                               # seeds, 2,000 positions). Small, but never
                               # negative, and it is the direction a bootstrap
                               # has to move: a teacher that never improves
                               # caps the student at its own ceiling.
                               # (ROOT_LMR etc. follow cengine's confirmed
                               # defaults -- FI-56 confirmed into v51, so
                               # labels now come from the strongest
                               # confirmed search, per F5-19)
        TT_BITS = LABEL_TT_BITS   # 2^16 x 24B = 1.5 MB, NOT the 48 MB
                               # default. The loop below cs_tt_reset()s
                               # before EVERY labeling search (a cold TT is
                               # what makes a label reproducible), so the
                               # table is memset once per move: 48 MB of
                               # memset to serve a 5,000-node search that
                               # touches ~100 KB of it. That is ~500x more
                               # memory traffic than the search itself, and
                               # it is shared-bus work, so it gets WORSE the
                               # more workers a box has -- the reason a
                               # 111-worker server read an ETA ~7x above the
                               # estimate taken from a small local run.
                               # 5,000 nodes cannot fill 65,536 entries, so
                               # nothing collides and label quality is
                               # unchanged; verify_labels.py mirrors this.

    eng = LabelEngine()
    eng.use_book = False
    eng.use_tb = False
    eng.smp_workers = 1
    lib = eng._lib
    B = ctypes.c_uint64
    lib.nnue_threats.argtypes = [B] * 8 + [ctypes.c_int] * 2 + \
        [B, ctypes.POINTER(ctypes.c_uint8)]
    return eng


def random_book_fen(path, size, rng):
    """One random line from a plain-FEN/EPD file in O(1) memory: seek to a
    random byte offset, discard the partial line, read the next full one
    (wraps to the start at EOF). Line-length bias is irrelevant here."""
    with open(path, "rb") as f:
        f.seek(rng.randrange(max(1, size)))
        f.readline()                          # partial line
        line = f.readline()
        if not line:                          # hit EOF: wrap
            f.seek(0)
            line = f.readline()
    return line.decode("ascii", "replace").strip()


def fmt_dur(sec):
    """Minutes below an hour, hours above it. '0.03h elapsed, ETA 0.76h'
    is unreadable at the scale most slices actually run at."""
    return f"{sec / 60:.0f}m" if sec < 3600 else f"{sec / 3600:.2f}h"


def cantwin_shaped(board, score_w):
    """F5-19: would the CW-01 clamp (or its horizon shadow) shape this
    label? Conservative: uses the SEARCH score's sign as the favored-side
    proxy, so it over-excludes slightly -- exclusion is always safe."""
    def bare(color):
        occ = board.occupied_co[color]
        if (board.pawns | board.rooks | board.queens) & occ:
            return False
        nb = bin(board.bishops & occ).count("1")
        nn = bin(board.knights & occ).count("1")
        return nb + nn <= 1 or (nb == 0 and nn == 2)
    if score_w > 0:
        return bare(chess.WHITE)
    if score_w < 0:
        return bare(chess.BLACK)
    return bare(chess.WHITE) or bare(chess.BLACK)


def mopup_shaped(board, mopup_min):
    """F5-19: the lone-loser strong mop-up shortcut's exact C gate
    (eval_white): one side bare (king+pawns only), npm advantage >= min."""
    kings, pawns = board.kings, board.pawns
    npm = {}
    lone = {}
    for color in (chess.WHITE, chess.BLACK):
        occ = board.occupied_co[color]
        lone[color] = (occ & ~kings & ~pawns) == 0
        npm[color] = (320 * bin(board.knights & occ).count("1")
                      + 330 * bin(board.bishops & occ).count("1")
                      + 500 * bin(board.rooks & occ).count("1")
                      + 900 * bin(board.queens & occ).count("1"))
    if lone[chess.WHITE] == lone[chess.BLACK]:
        return False
    if not (kings & board.occupied_co[chess.WHITE]) or \
       not (kings & board.occupied_co[chess.BLACK]):
        return False
    return abs(npm[chess.WHITE] - npm[chess.BLACK]) >= mopup_min


def _terminal(board):
    """Game genuinely over -- no phantom draw claims.

    python-chess's claim_draw=True reports a draw when the side to move
    merely HAS a legal move that would produce a third repetition (and the
    fifty-move helper carries the identical clause), not when one has
    actually occurred. In self-play that ended games early AND wrote a DRAW
    into the WDL half of the label for a game still being won, so it fed
    wrong targets to the net rather than just losing positions. Measured in
    the match harness at 419 of 2,000 games with zero real repetitions --
    see match.py's game loop.
    """
    return (board.is_game_over() or board.is_repetition(3)
            or board.halfmove_clock >= 100)


TB_WIN_CP = 1000       # matches relabel_tb.py's --win-cp default


def play_game(eng, rng, nodes, contempt, mopup_min,
              book=None, book_size=0, endgame=False, eg_men=14,
              tb=None, win_cp=TB_WIN_CP):
    """One self-play game; returns a list of RECORD_DTYPE rows.

    book: path to a plain-FEN/EPD file -- games start from a random line
      (e.g. UHO exits, ~8-12 plies deep by design) instead of random plies.
    endgame: endgame-harvest mode -- early win adjudication is DISABLED
      (games run to their natural end, so real endgames are actually
      reached; plain self-play under-samples them because decisive games
      get adjudicated first) and only positions with <= eg_men total men
      on the board are recorded.
    """
    if book:
        board = None
        for _ in range(10):                   # skip rare bad/terminal lines
            try:
                b = chess.Board(random_book_fen(book, book_size, rng))
                if b.is_valid() and not _terminal(b):
                    board = b
                    break
            except ValueError:
                continue
        if board is None:
            return []
    else:
        board = chess.Board()
        for _ in range(rng.randint(LABEL_MIN_RANDOM_PLIES,
                                   LABEL_MAX_RANDOM_PLIES)):
            moves = list(board.legal_moves)
            if not moves:
                return []
            board.push(rng.choice(moves))
    if _terminal(board):
        return []

    lib = eng._lib
    tbuf = (ctypes.c_uint8 * 16)()
    recs = []
    tb_marks = []
    seen = set()
    streak = 0
    adjudicated = None
    score_w = 0                    # defined even if the first move errors out
    while (not _terminal(board)
           and len(board.move_stack) < LABEL_MAX_PLIES):
        lib.cs_tt_reset()              # cold TT: (near-)reproducible labels
        eng.node_limit = nodes
        mv = eng.get_best_move(board, 24)
        if mv is None:
            break
        score_w = eng.last_score
        mate = abs(score_w) >= eng.MATE_THRESHOLD
        if mate or abs(score_w) >= LABEL_ADJ_CP:
            streak += 1
        else:
            streak = 0

        tkey = board._transposition_key()
        keep = (not mate
                and tkey not in seen
                and not board.is_check()
                and not board.is_capture(mv) and mv.promotion is None
                and abs(score_w) <= LABEL_MAX_ABS_CP
                and board.halfmove_clock < LABEL_MAX_HMC
                and not (score_w in (0, contempt, -contempt)
                         and board.halfmove_clock >= 8)
                and not cantwin_shaped(board, score_w)
                and not mopup_shaped(board, mopup_min)
                and (not endgame
                     or bin(board.occupied).count("1") <= eg_men))
        if keep:
            seen.add(tkey)
            lib.nnue_threats(*eng._bargs(board), tbuf)
            r = np.zeros((), dtype=RECORD_DTYPE)
            r["pawns"] = board.pawns
            r["knights"] = board.knights
            r["bishops"] = board.bishops
            r["rooks"] = board.rooks
            r["queens"] = board.queens
            r["kings"] = board.kings
            r["occ_w"] = board.occupied_co[chess.WHITE]
            r["castling"] = board.clean_castling_rights()
            r["score"] = score_w
            r["stm"] = 1 if board.turn else 0
            r["ep"] = board.ep_square if board.ep_square is not None else -1
            r["hmc"] = board.halfmove_clock
            r["threat"] = np.frombuffer(bytes(tbuf), dtype=np.uint8)
            recs.append(r)
            if tb is not None and tb.enabled:
                v = tb.probe(board)            # -1/0/+1, WHITE POV
                if v is not None:
                    # both columns, or LAMBDA of the target keeps the wrong
                    # number (see NNUE/relabel_tb.py)
                    r["score"] = 0 if v == 0 else win_cp * v
                    tb_marks.append((len(recs) - 1, v))

        board.push(mv)
        if streak >= LABEL_ADJ_STREAK and not endgame:
            adjudicated = 1 if score_w > 0 else -1   # (endgame mode plays
            break                                    # on: the endgame IS
                                                     # the harvest)

    if adjudicated is not None:
        result = adjudicated
    else:
        out = board.outcome()
        if out is not None:
            result = (0 if out.winner is None
                      else (1 if out.winner == chess.WHITE else -1))
        elif board.is_repetition(3) or board.halfmove_clock >= 100:
            result = 0                          # a REAL repetition / 50-move
        elif endgame and abs(score_w) >= LABEL_ADJ_CP:
            result = 1 if score_w > 0 else -1   # ply-cap hit while clearly
                                                # won: don't mislabel the
                                                # WDL half as a draw
        else:
            result = 0
    for r in recs:
        r["result"] = result
    # the game result must NOT overwrite tablebase truth: a game that was
    # eventually won says nothing about a position the tablebase calls drawn
    for i, v in tb_marks:
        recs[i]["result"] = v
    return recs


FLUSH_RECORDS = 1 << 16        # ~5.8 MB per shard write


def _flush(writer, buf, cap):
    """Append buffered games to the shard. cap > 0 truncates at that many
    total records (the --positions mode stops mid-game rather than overrunning
    its share). Returns how many records were written."""
    # a game can legitimately yield NO positions, and an empty python list
    # has dtype float64 -- concatenating one into structured records raises
    # DTypePromotionError, so drop them before stacking
    parts = [np.asarray(g, dtype=RECORD_DTYPE) for g in buf if len(g)]
    if not parts:
        return 0
    arr = np.concatenate(parts) if len(parts) > 1 else parts[0]
    if cap and writer.count + len(arr) > cap:
        arr = arr[:max(0, cap - writer.count)]
    return writer.append(arr)


def run_worker(shard_path, positions, nodes, seed, book, endgame, eg_men,
               games_quota=0, syzygy=None, win_cp=TB_WIN_CP,
               label_nnue=False):
    """games_quota > 0: play exactly that many games, keep EVERY extracted
    position (position count becomes the variable). games_quota == 0: play
    until `positions` are collected (game count becomes the variable)."""
    eng = make_label_engine(label_nnue)
    # Raises if the path is unusable: a run that quietly found no tables would
    # look exactly like "the labels were already right", and would bake wrong
    # <=5-man labels into the whole corpus with nothing in the log to show it.
    tb = Tablebase(syzygy)
    if shard_path.endswith("shard0"):      # once per run, not once per worker
        print(engine_fingerprint(eng) + "   <- must MATCH verify_labels'",
              flush=True)
        print(f"tablebase: {tb.n_tables} WDL tables from {syzygy!r}"
              if tb.enabled else
              "tablebase: DISABLED (no --syzygy) -- <=5-man labels come from "
              "the search, which is wrong on ~31% of them", flush=True)
    contempt = eng._py.CONTEMPT
    mopup_min = eng._py.MOPUP_MIN_ADV
    rng = random.Random(seed)
    book_size = os.path.getsize(book) if book else 0
    games = 0
    stopped = False
    # Records STREAM to the shard instead of accumulating in RAM: a 200M
    # corpus is 17.6 GB, and holding that per-run capped the corpus at the
    # box's memory. Buffer a little so writes stay chunky, flush the rest at
    # close. A game's records are complete when play_game returns (it
    # back-patches `result` on the whole game), so flushing per game is safe.
    buf, nbuf = [], 0
    writer = PygdataWriter(shard_path)
    try:
      try:
        while (games < games_quota) if games_quota \
                else (writer.count + nbuf < positions):
            buf.append(play_game(eng, rng, nodes, contempt, mopup_min,
                                 book=book, book_size=book_size,
                                 endgame=endgame, eg_men=eg_men,
                                 tb=tb, win_cp=win_cp))
            nbuf += len(buf[-1])
            games += 1
            if nbuf >= FLUSH_RECORDS:
                nbuf -= _flush(writer, buf, positions if not games_quota else 0)
                buf = []
            if games % 5 == 0:
                # progress beacon for the parent's aggregate ETA line (tiny
                # atomic-enough single write; parent polls, never blocks).
                # Every 5 games so even short test runs show real numbers.
                try:
                    with open(shard_path + ".progress", "w") as pf:
                        pf.write(f"{games} {writer.count + nbuf}")
                except OSError:
                    pass
      except KeyboardInterrupt:
        # Ctrl-C in the terminal signals the whole process group, so EVERY
        # worker lands here at once. Swallow it: 111 simultaneous tracebacks
        # are unreadable, and the parent already reports the stop. Fall
        # through to the flush below -- the games played so far are real
        # data, and a partial shard is a valid .pygdata file (merge and the
        # label audit take any number of records), so an interrupted run is
        # salvage, not loss.
        stopped = True
      _flush(writer, buf, positions if not games_quota else 0)
    finally:
        total = writer.close()             # patches the header count
    try:                               # final beacon: the parent's last poll
        with open(shard_path + ".progress", "w") as pf:   # sees full counts
            pf.write(f"{games} {total}")
    except OSError:
        pass
    print(f"[worker seed={seed}] {'STOPPED' if stopped else 'done'}: "
          f"{total} positions from {games} games"
          + (f", {tb.hits:,} tablebase-labelled" if tb.enabled else "")
          + f" -> {shard_path}",
          flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--positions", type=int, default=100_000,
                    help="stop rule A: collect exactly this many positions "
                         "(game count varies)")
    ap.add_argument("--games", type=int, default=0,
                    help="stop rule B (overrides --positions): play exactly "
                         "this many games, keep every extracted position "
                         "(position count varies, ~65/game random, "
                         "~72/game book, ~20/game endgame)")
    ap.add_argument("--nodes", type=int, default=LABEL_NODES)
    ap.add_argument("--workers", type=int, default=0,
                    help="0 (default) = all cores but one, match.py's rule")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--offset", type=int, default=0,
                    help="split ONE logical run across servers: same "
                         "--seed on both boxes, box A --offset 0, box B "
                         "--offset <anything above the worker count> "
                         "(e.g. 375000 or 1000 -- both work). NOTE this is "
                         "NOT match.py's offset: there it indexes a shared "
                         "position pool (pool[offset:offset+n]) and must "
                         "equal the other window's size; here it shifts the "
                         "worker SEEDS (seed*100003 + offset + w), so only "
                         "non-collision matters. Merge the outputs after.")
    ap.add_argument("--book", help="plain-FEN/EPD file: start games from a "
                                   "random line (e.g. UHO_Lichess_4852_v1."
                                   "epd) instead of random opening plies")
    ap.add_argument("--endgame", action="store_true",
                    help="endgame harvest: no early win adjudication, "
                         "record only positions with <= --eg-men total men")
    ap.add_argument("--eg-men", type=int, default=14)
    add_tb_arg(ap)
    ap.add_argument("--label-nnue", action="store_true",
                    help="label with the NNUE eval instead of the "
                         "hand-crafted one. Default OFF so existing corpora "
                         "keep reproducing. MEASURED 2026-08-29 at 25,000 "
                         "nodes: net labels sit closer to a 200,000-node "
                         "reference on all four comparisons (+0.0009/+0.0026 "
                         "vs an hce reference, +0.0042/+0.0060 vs an nnue "
                         "one; two seeds, 2,000 positions). The fingerprint "
                         "line prints nnue=1 when this is on.")
    ap.add_argument("--win-cp", type=int, default=TB_WIN_CP,
                    help="cp magnitude written for a tablebase WIN/LOSS "
                         "(draws get 0); matches relabel_tb.py")
    ap.add_argument("--shard", help=argparse.SUPPRESS)   # internal
    args = ap.parse_args()
    if args.book:
        args.book = os.path.abspath(args.book)
        if not os.path.exists(args.book):
            sys.exit(f"gen_data: book not found: {args.book}")
        # play_game gives up on a book after 10 bad lines and returns no
        # positions; in positions mode the worker then looped for ever with
        # no message. Own Random: game seeds and labels do not change.
        _size, _probe = os.path.getsize(args.book), random.Random(0)
        for _ in range(100):
            try:
                if chess.Board(random_book_fen(args.book, _size, _probe)).is_valid():
                    break
            except ValueError:
                pass
        else:
            sys.exit(f"gen_data: no usable FEN in 100 sampled lines of {args.book}")
    # Workers run with cwd=REPO_DIR, so every path they get must be absolute:
    # a relative out put the shards under the repo root while the parent
    # polled and merged relative to its own cwd (FileNotFoundError at merge,
    # after all the work), and a relative --syzygy failed in every worker.
    if not args.shard:
        args.out = os.path.abspath(args.out)
        if args.syzygy:
            args.syzygy = os.path.abspath(args.syzygy)

    if args.shard:                     # worker mode (fresh process = fresh
        run_worker(args.shard, args.positions, args.nodes, args.seed,  # .so)
                   args.book, args.endgame, args.eg_men,
                   games_quota=args.games, syzygy=args.syzygy,
                   win_cp=args.win_cp, label_nnue=args.label_nnue)
        return

    # --- parent only (workers inherit an explicit count from below) ---
    if args.workers <= 0:                  # match.py's --workers 0 rule
        import multiprocessing as mp
        args.workers = max(1, mp.cpu_count() - 1)
        print(f"gen_data: --workers 0 -> {args.workers} "
              f"(cpu_count {mp.cpu_count()} - 1)", flush=True)
    if args.offset and args.offset < args.workers:
        sys.exit(f"gen_data: --offset {args.offset} is smaller than "
                 f"--workers {args.workers}; the seed ranges would OVERLAP "
                 "and both boxes would generate some identical games. Use a "
                 "round offset larger than either box's worker count "
                 "(e.g. 1000).")

    # Exact split: the first N % workers workers take one extra. Ceiling
    # division gave every worker the rounded-up share, so --positions 5
    # --workers 2 wrote 6 (help: "collect exactly this many").
    # Never more workers than units: a worker with a games share of 0 would
    # fall back to positions mode.
    args.workers = max(1, min(args.workers, args.games or args.positions))

    def _share(n, w):
        return n // args.workers + (1 if w < n % args.workers else 0)
    shards = []
    procs = []
    for w in range(args.workers):
        sp = f"{args.out}.shard{w}"
        shards.append(sp)
        per, per_g = _share(args.positions, w), _share(args.games, w)
        procs.append(subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), args.out,
             "--shard", sp, "--positions", str(per),
             "--games", str(per_g),
             "--nodes", str(args.nodes),
             "--seed", str(args.seed * 100003 + args.offset + w)]
            + (["--book", args.book] if args.book else [])
            + (["--endgame", "--eg-men", str(args.eg_men)]
               if args.endgame else [])
            + (["--syzygy", args.syzygy] if args.syzygy else [])
            + ["--win-cp", str(args.win_cp)]
            + (["--label-nnue"] if args.label_nnue else []),
            cwd=REPO_DIR))

    # aggregate progress + ETA, one plain line per interval -- survives
    # nohup/tail -f (match.py's in-place bar is TTY-gated and would not).
    t0 = time.time()
    games_mode = bool(args.games)
    target = args.games if games_mode else args.positions
    unit = "games" if games_mode else "positions"
    try:
      while any(p.poll() is None for p in procs):
        time.sleep(30)
        g_done = p_done = 0
        for sp in shards:
            try:
                with open(sp + ".progress") as pf:
                    a, b = pf.read().split()
                    g_done += int(a)
                    p_done += int(b)
            except (OSError, ValueError):
                pass
        done = g_done if games_mode else p_done
        elapsed = time.time() - t0
        rate = done / elapsed if elapsed > 0 else 0
        eta = (target - done) / rate if rate > 0 else 0
        extra = (f"  positions harvested {p_done:,}" if games_mode
                 else f"  games played {g_done:,}")
        print(f"progress: {done:,}/{target:,} {unit} "
              f"({100.0 * done / max(1, target):.1f}%)"
              f"{extra}  rate {rate:,.0f}/s  elapsed {fmt_dur(elapsed)}  "
              f"ETA {fmt_dur(eta)}", flush=True)
    except KeyboardInterrupt:
        # Same SIGINT already reached every worker; each one writes the games
        # it finished and exits 0. Just wait for them, then merge as usual --
        # the output is a smaller but completely valid dataset.
        print("\ngen_data: interrupted -- waiting for workers to write the "
              "games they already finished (a few seconds)...", flush=True)

    fails = sum(p.wait() != 0 for p in procs)
    if fails:
        sys.exit(f"gen_data: {fails} worker(s) failed; shards kept for "
                 "inspection")
    total = merge_pygdata(args.out, shards)
    for sp in shards:
        os.remove(sp)
        try:
            os.remove(sp + ".progress")
        except OSError:
            pass
    print(f"gen_data: {total} positions -> {args.out}")


if __name__ == "__main__":
    main()
