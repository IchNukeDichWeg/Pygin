#!/usr/bin/env python3
"""
cuci.py -- UCI wrapper for the C search core (cengine.py).

    python3 cuci.py

Speaks standard UCI for external GUIs / match runners (cutechess-ob, Arena,
lichess-bot, ...). The engine is cengine.Engine (csearch.so under a Python
root driver); `go wtime/btime/winc/binc` asks the engine for its budget
(cengine.Engine.clock_budget_ms), the same rule a match uses.

Options:
    Threads       (spin 1..512, default 1) -- Lazy-SMP helper threads in C
    MultiPV       (spin 1..20, default 1)  -- k best lines per go (analysis;
                                              >1 bypasses the opening book,
                                              else book hits show no lines;
                                              =1 is byte-identical to before,
                                              match play never sets it)
    OwnBook       (check, default false)   -- engine's own Polyglot book
    BookFile      (string, default empty)  -- path to a custom Polyglot .bin
                                              (empty = bundled Perfect2023.bin)
    UseTB         (check, default false)   -- root Lichess-Syzygy probe
                                              (difficulty-gated; needs network)
    Ponder        (check, default false)   -- real go-ponder/ponderhit:
                                              search the predicted position
                                              on the opponent's clock, hold
                                              bestmove until ponderhit (then
                                              a timed release) or stop.
                                              Mutually exclusive with Premove
                                              by construction (held searches
                                              skip PM-01 certification)
    Move Overhead (spin 0..5000, default 40) -- per-move clock slack, ms
    Hash          (spin 2..6144 MB, default 192) -- C TT size (FI-10;
                                              resize wipes the table; the
                                              table is a power-of-two ENTRY
                                              count, so a request rounds DOWN
                                              and FB-46 says so in an
                                              info string)
    (+ the P-26 tuning spins; `bench [depth]` prints the OpenBench nodes
    signature -- CONFIG-RELATIVE: it re-baselines after every tree-changing
    ship, so compare only within one confirmed version; `go nodes N` is
    honored via a C-side node budget)

`stop` aborts the search via engine.stop() -- the host-owned `_abort` flag
plus cs_stop(); the search thread then prints the bestmove found so far
(UCI-required). `go infinite` relies on that path. The flag (cleared only
here, at each `go`) is what makes a stop that races the search thread's
startup stick: cs_stop() alone was erased by cs_search_begin, leaving
`go infinite` running to the depth cap with the host hung in join().
"""
# lib/ holds the shared support modules (time_manager, interruptible,
# smp, shared_tt) since the 2026-07-24 reshuffle. They stay importable by
# their plain names, so nothing else in the tree had to change.
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "lib"))

import os
import queue
import struct
import sys
import threading
import time
import traceback

import chess

import cengine
import math

# WDL model -- fitted by tuning/fit_wdl_model.py (coefficients from wdl_model.json). Converts pygin's own
# cp score + game phase into Stockfish-style win/draw/loss permille, so the extension's WDL readout
# works on pygin too. Local-only (pygin is not in the public fork). Refit via tuning/fit_wdl_model.py; do
# not hand-edit the coefficients.
#
# hce: refit 04.08.2026 from 8,733,752 samples. nnue: refit 31.12.2026 from
# 249,804 samples of the v18 net.
# Keep these in step with
# data/wdl_model.json -- they drifted apart once already, and the file said it
# took its numbers from there the whole time. match.py reads the json directly.
_WDL_AS = [-149.64916927492763, 455.96521022945683, -478.9409658684033, 276.49690384866153]
_WDL_BS = [83.9952667919631, 0.571979115933054, -95.9143821000079, 106.51542351556262]
# NNUE-family WDL model, fitted by fit_wdl_model.py alongside the hce one and
# kept in step by it. LIVE since v58: the runtime reports WDL on the eval it
# actually plays, so arming USE_NNUE has to move this too or every `wdl` line
# is calibrated to an eval the engine is no longer using.
_WDL_AS_NNUE = [-222.56316410083295, 586.9341148542037, -559.013688195565, 280.90807940036393]
_WDL_BS_NNUE = [-37.262419051915245, 140.19982428701525, -145.43974476942222, 80.11947248874289]

# Which family we report WDL on. Bound ONCE, by _bind_wdl_family() right after
# the engine is constructed -- deliberately not from cengine.Engine.USE_NNUE at
# import time. The class attribute is only the REQUEST: NNUE_REQUIRE_SIMD
# disarms the net during construction on a CPU with neither NEON nor AVX2, and
# such a host plays the HCE while the class still says True. Reading the class
# would report NNUE-calibrated win probabilities for hand-crafted scores on
# exactly the machines the guard exists to protect.
_WDL_A, _WDL_B = _WDL_AS, _WDL_BS


def _bind_wdl_family(engine):
    """Point the WDL polynomials at the eval the engine ACTUALLY armed."""
    global _WDL_A, _WDL_B
    _WDL_A, _WDL_B = ((_WDL_AS_NNUE, _WDL_BS_NNUE) if engine.USE_NNUE
                      else (_WDL_AS, _WDL_BS))

_WDL_PHASE_MAX = 24
_WDL_PHASE_CLAMP_MIN = 6

def _win_rate_model(cp, phase):
    """P(win) for a score of `cp` centipawns (side-to-move POV) at game `phase` (0..24)."""
    cp = max(-1000, min(1000, cp))                       # match the fit's cp clamp
    m = min(max(phase, _WDL_PHASE_CLAMP_MIN), _WDL_PHASE_MAX) / _WDL_PHASE_MAX
    a = ((_WDL_A[0] * m + _WDL_A[1]) * m + _WDL_A[2]) * m + _WDL_A[3]
    b = ((_WDL_B[0] * m + _WDL_B[1]) * m + _WDL_B[2]) * m + _WDL_B[3]
    z = max(-60.0, min(60.0, (a - cp) / b))              # guard math.exp overflow
    return 1.0 / (1.0 + math.exp(z))

def _wdl_permille(cp, phase):
    """(win, draw, loss) permille ints summing to 1000 -- Stockfish's UCI `wdl` convention."""
    w = _win_rate_model(cp, phase)
    l = _win_rate_model(-cp, phase)
    d = max(0.0, 1.0 - w - l)
    vals = [round(w * 1000), round(d * 1000), round(l * 1000)]
    vals[vals.index(max(vals))] += 1000 - sum(vals)       # rounding can miss 1000 by +/-1
    return vals[0], vals[1], vals[2]

def _nnue_banner(engine):
    """Stockfish-style `info string` naming the net actually in use.

    Dimensions come from the file's own header (magic PYGINNUE, then version
    and the int32 fields), so this cannot drift from what the C side loaded.
    """
    if not getattr(engine, "USE_NNUE", False):
        # A net that was ASKED for and then disarmed is a different story from
        # one that was never asked for: the class attribute is the request,
        # the instance is what survived construction. An engine whose class
        # default is already False (a pre-v58 snapshot) never wanted a net.
        wanted = getattr(type(engine), "USE_NNUE", False)
        why = ("no SIMD on this CPU, and the scalar tail is ~3x slower than "
               "the eval is worth" if wanted else "this build has USE_NNUE off")
        return f"info string NNUE evaluation disabled ({why}) -- playing the HCE"
    path = engine.NNUE_FILE
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(cengine.__file__)),
                            path)
    try:
        with open(path, "rb") as fh:
            hdr = fh.read(64)
        f = struct.unpack("<7I", hdr[12:40])       # feature_set, in, h, tdim, kb, d2, d3
        arch = f"({f[1]}, {f[2]}, {f[3]}, {f[5]}, {f[6]}, 1)"
        mib = max(1, round(os.path.getsize(path) / (1 << 20)))
        extra = ""
        try:
            extra = f", {engine._lib.nnue_kernel_name().decode()}"
        except Exception:
            pass                                   # pre-FI-104 csearch.so
        return (f"info string NNUE evaluation using {os.path.basename(path)} "
                f"({mib}MiB, {arch}{extra})")
    except (OSError, struct.error) as ex:
        # The net loaded (construction raises otherwise), so this is only the
        # banner failing -- say so rather than claiming the eval is off.
        return f"info string NNUE evaluation armed; could not read header ({ex})"


def _board_phase(board):
    """Mirror engine.py's tapered-eval phase: N/B weight 1, R weight 2, Q weight 4, capped at 24."""
    return min(24, bin(board.knights).count("1") + bin(board.bishops).count("1")
               + bin(board.rooks).count("1") * 2 + bin(board.queens).count("1") * 4)

NAME = "Pygin C-core"   # version-neutral: the old "Pygin C31" went stale
AUTHOR = "Nuke"         # version-neutral pseudonym; snapshots carry the number


def out(line):
    print(line, flush=True)


TT_ENTRY_BYTES = 24          # csearch.c TTEntry -- keep in sync with the C side


# Hash ceiling in MB. The table is indexed with `key & TT_MASK`, so the entry
# count must be a power of two; at 24 bytes/entry the reachable sizes near the
# top are 2^29 = 12,288 MB and 2^30 = 24,576 MB. NOTHING lands on 20,480.
#
# The ceiling is therefore 24,576, not the 20,480 first set here on 2026-07-30
# for a "20 GB" request: a 20,480 cap makes the 2^30 rung UNREACHABLE, so the
# largest table anyone could actually get was 12 GB while the option advertised
# 20. Cap on a reachable size, not on the number that was asked for.
HASH_MAX_MB = 24576


def apply_hash(engine, mb):
    """FI-10: Hash MB -> power-of-two TT bits, applied to the C table.

    FB-46: the table can only be a power of two, so a request lands on the
    largest size <= it (200 MB -> 192, 400 -> 384). Say so instead of
    silently shrinking. Caller must guarantee the engine is idle -- a resize
    is a realloc.
    """
    mb = max(2, min(HASH_MAX_MB, int(mb)))
    bits = (mb * 1024 * 1024 // TT_ENTRY_BYTES).bit_length() - 1
    engine._lib.set_tt_bits(bits)
    engine.TT_BITS = bits                    # FB-30: fingerprint honesty
    actual = (1 << bits) * TT_ENTRY_BYTES // (1024 * 1024)
    if actual != mb:
        # Name the next rung UP too: "rounded down" alone leaves the user
        # guessing which number would not have been rounded at all.
        nxt = (1 << (bits + 1)) * TT_ENTRY_BYTES // (1024 * 1024)
        hint = (f"; {nxt} MB is the next size up"
                if nxt <= HASH_MAX_MB else "")
        out(f"info string Hash {mb} MB rounded down to {actual} MB "
            f"(the table is a power of two of {TT_ENTRY_BYTES}-byte "
            f"entries{hint})")


def info_line(rec, white_to_move, engine, multipv=None, board=None):
    """Map a cengine record dict (White-POV, v30 mate convention) to UCI.
    `multipv` (int) tags the line for MultiPV consumers; None = untagged
    (identical to the pre-MultiPV output). `board` (when given) adds a `wdl`
    token from the fitted model so the extension can show win/draw/loss."""
    score = rec.get("score", 0)
    stm = score if white_to_move else -score
    if abs(stm) >= engine.MATE_THRESHOLD:
        plies = engine.MATE_SCORE - abs(stm)
        moves = (plies + 1) // 2
        score_str = f"mate {moves if stm > 0 else -moves}"
    else:
        score_str = f"cp {stm}"
    t = max(1, rec.get("time_ms", 0))
    nodes = rec.get("nodes", 0)
    # FI-13a: seldepth (deepest ply incl. extensions/qsearch) + hashfull
    # (TT permille) -- standard GUI fields, sampled from the C side.
    booky = bool(rec.get("book") or rec.get("tb"))   # FB-25: no search ran;
    parts = [f"info depth {rec.get('depth', 0)}",     # the C counters still
             f"seldepth {0 if booky else engine._lib.cs_seldepth()}",  # hold
             *([f"multipv {multipv}"] if multipv is not None else []),
             f"score {score_str}",                    # the PREVIOUS search's
             f"nodes {nodes}", f"nps {int(nodes * 1000 / t)}",  # values
             f"hashfull {0 if booky else engine._lib.cs_hashfull()}",
             f"time {t}"]
    # WDL (permille, side-to-move POV) for real cp scores only -- not mate/book/tb positions.
    if (board is not None and not booky and getattr(engine, "show_wdl", True)
            and abs(stm) < engine.MATE_THRESHOLD):
        win, draw, loss = _wdl_permille(stm, _board_phase(board))
        parts.append(f"wdl {win} {draw} {loss}")
    pv = rec.get("pv", "")
    if pv:
        parts.append(f"pv {pv}")
    return " ".join(parts)


# FI-13c: OpenBench-style `bench` -- fixed suite, fixed depth, cold TT per
# position; the node total is the reproducible signature.
# FB-39: 6 FENs. Adding/removing a FEN re-baselines the signature and
# invalidates every stored comparison; only do that at a tree-changing ship.
BENCH_FENS = [
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 3",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2k5/3p4/p2P1p2/P2P1P2/8/8/4K3 w - - 0 1",
    "r2q1rk1/pP1p2pp/Q4n2/bbp1p3/Np6/1B3NBn/pPPP1PPP/R3K2R b KQ - 0 1",
]


def run_bench(engine, depth=11):
    import time as _time
    saved = (engine.use_book, engine.use_tb, engine.smp_workers,
             engine.on_depth, engine.on_final, engine.contempt)
    engine.use_book = engine.use_tb = False   # FB-20: the signature must not
    engine.smp_workers = 1                    # depend on .bin files -- nor on
    engine.on_depth = engine.on_final = None  # Threads (FB-32): 1-thread only.
                                              # FB-37: a prior go()'s closure
                                              # must not spray info lines into
                                              # the nodes/nps output (same
                                              # leak class as FB-20/FB-32)
    # FB-52: ...nor on CONTEMPT, which is the same leak one dimension further.
    # draw_score is live and contempt-driven, so a host that sends
    # `setoption name Contempt value 0` and then `bench` got a DIFFERENT
    # signature from a fresh process -- and the signature's whole job is to
    # prove the config has not drifted. Force the shipped defaults.
    _py = engine._py
    engine._lib.csearch_set_draw(_py.CONTEMPT, _py.DRAW_AVOID_MARGIN)
    engine.contempt = _py.CONTEMPT
    engine.new_game()        # ...nor on what an earlier bench or game learned
    try:
        total, t0 = 0, _time.perf_counter()
        for fen in BENCH_FENS:
            engine._lib.cs_tt_reset()
            engine.get_best_move(chess.Board(fen), depth)
            total += engine.nodes_searched
        dt = max(1e-9, _time.perf_counter() - t0)
        out(f"{total} nodes {int(total / dt)} nps")
    finally:
        (engine.use_book, engine.use_tb, engine.smp_workers,
         engine.on_depth, engine.on_final, engine.contempt) = saved
        engine._lib.csearch_set_draw(engine.contempt,   # FB-52: restore the
                                     _py.DRAW_AVOID_MARGIN)  # host's value


def _search_multipv(engine, board, k, budget, max_depth, white_to_move,
                    stop_evt, fixed_depth=None):
    """Stockfish-style PROGRESSIVE MultiPV: at EVERY iterative-deepening
    depth, search all k lines and emit all k, so a GUI shows k lines from
    the first depth and watches them refine together.

    Replaces the old emit-at-the-end design (2026-08-14), which ran the
    main search to completion and only THEN re-searched k-1 extra lines,
    printing everything in one burst at the very end. Two faults, both
    measured on `setoption MultiPV 5` + `go movetime 3000`: nothing
    appeared for 6.19s and then all five lines landed at once, and the
    search overran its own budget by 2x because each extra line was given
    a fresh time slice on top of the main search.

    Lines 2..k are searched with the better lines' first moves EXCLUDED at
    the C root (root_exclude_*, abi 10); the warm TT makes those cheap.
    Returns line 1's move -- the caller's bestmove -- with the engine's
    last_* snapshot left describing line 1, which is what PM-01's premove
    certification and the GUI-facing state read.

    MultiPV > 1 is an ANALYSIS feature and never active in match play, so
    the extra node cost is deliberate: it buys the display GUIs expect.
    """
    import time as _t
    lib = engine._lib
    t0 = _t.perf_counter()
    deadline = (t0 + budget) if budget is not None else None
    top = fixed_depth if fixed_depth is not None else max_depth
    sv = (engine.use_book, engine.use_tb, engine.on_depth, engine.on_final)
    engine.use_book = False          # a book reply has no PV to show
    engine.use_tb = False            # a table hit ignores the exclusions: one line
    engine.on_depth = engine.on_final = None   # we emit; no per-depth spam
    best_first, best_state, total_nodes = None, None, 0
    # `go nodes N` is ONE budget for the whole go: each sub-search used to get
    # all N again (MultiPV 3 + go nodes 20000 spent 3,311,188 nodes).
    node_cap, spent = engine.node_limit, 0
    partial_first = None   # last resort only: no depth ever completed
    try:
        for d in range(1, max(1, top) + 1):
            if stop_evt.is_set() or engine._abort:
                break
            # Do not START a depth that cannot finish: past ~45% of the
            # budget the next depth reliably costs more than what is left,
            # and overrunning `movetime` is a protocol violation.
            if deadline is not None and _t.perf_counter() - t0 > 0.45 * budget:
                break
            lines, excl, depth_state, depth_first = [], [], None, None
            cut = False          # depth abandoned mid-way, vs finished
            for i in range(k):
                if stop_evt.is_set() or engine._abort:
                    cut = True
                    break
                if deadline is not None and _t.perf_counter() >= deadline:
                    cut = True
                    break
                if node_cap is not None:
                    if spent >= node_cap:
                        cut = True
                        break
                    engine.node_limit = node_cap - spent
                lib.root_exclude_clear()
                for m in excl:       # 15-bit key: from|to<<6|promo<<12
                    lib.root_exclude_add(m.from_square | (m.to_square << 6)
                                         | ((m.promotion or 0) << 12))
                # A stop landing between sub-searches is live, not stale:
                # without this, get_best_move's FB-10 clear erased it and the
                # next line ran to its depth (3.8 s late with a widened gap).
                engine._go_pending = True
                if deadline is None:
                    mv = engine.get_best_move(board, d)
                else:
                    # A hard deadline inside the line too, as in _search_skill.
                    # With the clock read only between lines, one line that
                    # explodes took 5.6 s of `go wtime 20000` (many queens).
                    _sv = (engine.soft_stop_frac, engine.use_stability_time)
                    engine.soft_stop_frac, engine.use_stability_time = None, False
                    try:
                        mv = engine.get_best_move_timed(
                            board, max(0.001, deadline - _t.perf_counter()), d)
                    finally:
                        engine.soft_stop_frac, engine.use_stability_time = _sv
                spent += engine.nodes_searched
                if (deadline is not None and (engine.last_depth or 0) < d
                        and _t.perf_counter() >= deadline):
                    cut = True           # out of time inside this line
                    if partial_first is None:
                        partial_first = mv
                    break
                # Two ways to run out of lines. None is the clean one; the
                # other is the C root ignoring a fully-exhausted exclusion
                # list and handing back an already-listed move, which used
                # to print k copies of the same PV on a position with one
                # legal reply. Either way we are done: k is capped by the
                # legal move count, as in every other engine.
                if mv is None or mv in excl:
                    break
                total_nodes += engine.nodes_searched
                lines.append((engine.last_score, engine.last_pv,
                              engine.last_depth or d, mv,
                              engine.nodes_searched))
                excl.append(mv)
                if i == 0:
                    # Not best_first yet: this depth may still be cut, and a
                    # bestmove from an abandoned depth disagrees with the
                    # line-1 PV the GUI was last shown (and drops its ponder
                    # token). Promoted only when the depth completes, below.
                    depth_first = mv
                    if partial_first is None:
                        partial_first = mv
                    depth_state = (engine.last_score, engine.last_pv,
                                   engine.last_depth, engine.nodes_searched)
                if node_cap is not None and spent >= node_cap:
                    cut = True       # this line ran out mid-search
                    break
            lib.root_exclude_clear()
            if not lines:
                break
            # A depth is emitted only when it COMPLETED: a partial set
            # would make a GUI drop lines mid-search, which looks like a
            # crash. "Complete" means the k-loop ended on its own -- either
            # it produced all k lines or it ran out of legal moves, which is
            # why this tests `cut` and NOT `len(lines) == k`: k is passed
            # through uncapped, so on a position with fewer legal replies
            # than k a length test would suppress every depth forever.
            # (Until 2026-08-22 this read `len(lines) == min(k, len(lines))`,
            # which is true for every reachable value and so guarded
            # nothing; a timed search leaked its final part-depth to the GUI.)
            # A stop INSIDE the last line leaves that line at a shallower depth,
            # and the sort below could put its score on top.
            if stop_evt.is_set() or engine._abort:
                cut = True
            if not cut and depth_state is not None:
                # line 2 can come back above line 1 (each is its own search):
                # sort, best for the side to move first; ties keep their order
                lines.sort(key=lambda x: x[0] if white_to_move else -x[0],
                           reverse=True)
                best_state = (lines[0][0], lines[0][1], lines[0][2],
                              lines[0][4])
                best_first = lines[0][3]
                el = max(1, int((_t.perf_counter() - t0) * 1000))
                for i, (score, pv, dd, _m, _n) in enumerate(lines, 1):
                    out(info_line({"depth": dd, "score": score, "pv": pv,
                                   "nodes": total_nodes, "time_ms": el},
                                  white_to_move, engine, multipv=i,
                                  board=board))
    finally:
        lib.root_exclude_clear()     # NEVER leak exclusions into play
        (engine.use_book, engine.use_tb,
         engine.on_depth, engine.on_final) = sv
        engine.node_limit = node_cap
        if best_state is not None:   # leave line 1 as the visible state
            (engine.last_score, engine.last_pv, engine.last_depth,
             engine.nodes_searched) = best_state
    return best_first if best_first is not None else partial_first


# --------------------------------------------------------------------------- #
# Skill Level (Stockfish's weakening scheme, on a 40-step scale).
#
# Stockfish picks a deliberately imperfect move by searching at least 4
# candidates, then adding a randomised bias to each candidate's score that
# grows with how far that candidate trails the best one -- so at low skill the
# worse moves routinely win the comparison. It does this at a capped depth
# (SF: 1 + level). This is that scheme with the scale doubled to 0..40, which
# halves the step size without changing the endpoints:
#
#     weakness   120 - level        SF: 120 - 2*level    (both span 120..~81)
#     depth cap  1 + level // 2     SF: 1 + level        (both span 1..20)
#
# so every step moves the noise term and every SECOND step also moves the
# depth -- twice SF's resolution over the same range.
#
# LEVEL 40 IS OFF, and off means byte-identical to a build without this: the
# caller never enters here, no MultiPV is forced, no depth is capped.
#
# THIS IS NOT AN ELO SCALE, and must never be quoted as one. UCI_Elo is a
# calibrated claim in Elo units; Pygin has no such calibration, and shipping
# Stockfish's curve would assert a number nobody measured (SF's tops out at
# ~3200, roughly 700 above Pygin's own class estimate). Until a campaign
# fits the curve, the UCI_Elo/UCI_LimitStrength options are answered with an
# info string rather than a lie.
#
# DO NOT MEASURE PYGIN AGAINST A SKILL-LIMITED PYGIN. Measured 2026-07-07 on
# Elo-limited Stockfish: a real +119 Elo gap between two versions read as ~22
# against the limiter, because errors are injected at a fixed RATE and
# exploiting them is nearly fixed-yield. Limited engines compress differences
# ~5x, which is why limited SF was retired as a progress instrument here.
import random as _skill_random
_SKILL_RNG = _skill_random.Random()   # system-seeded: two games at the same
                                      # level must not play the same mistakes
SKILL_MAX = 40                 # = full strength = feature off
SKILL_CANDIDATES = 4           # SF's floor; MultiPV may raise it


def _skill_pick(lines, level, rng):
    """SF's pick_best on (move, score) candidates, best-first.

    push = (weakness*(top - score) + delta*rand(weakness)) / 128, added to
    each candidate's score; the winner is the max. The first term rewards
    being WORSE (it is zero for the best move), so low skill = high weakness
    = worse moves routinely outbid the best one.
    """
    top = lines[0][1]
    delta = min(top - lines[-1][1], 100)      # SF caps this at a pawn
    weakness = 120.0 - level                  # 40-step scale
    best_mv, best_val = lines[0][0], -10 ** 9
    for mv, sc in lines:
        push = int((weakness * (top - sc)
                    + delta * (rng.randrange(int(weakness)))) / 128)
        if sc + push >= best_val:             # >= : ties go to the worse move
            best_val, best_mv = sc + push, mv
    return best_mv


def _search_skill(engine, board, level, budget, max_depth, white_to_move,
                  stop_evt, rng):
    """Search SKILL_CANDIDATES root moves at the capped depth, then pick.

    Candidates come the same way MultiPV gets them -- re-search with the
    better moves excluded at the C root -- so this needs no new C. Returns
    the chosen move; engine.last_* is left describing the CHOSEN line, not
    line 1, because that is what the GUI and the bestmove must agree on.
    """
    import time as _t
    lib = engine._lib
    t0 = _t.perf_counter()
    deadline = (t0 + budget) if budget is not None else None
    depth = max(1, min(1 + level // 2, max_depth))
    k = max(SKILL_CANDIDATES, getattr(engine, "multipv", 1))
    sv = (engine.use_book, engine.use_tb, engine.on_depth, engine.on_final)
    engine.use_book = False        # a book move bypasses the whole scheme
    engine.use_tb = False          # so does a tablebase move
    engine.on_depth = engine.on_final = None
    lines, excl, states, total = [], [], {}, 0
    node_cap = engine.node_limit     # one `go nodes N` budget, not N per line
    try:
        for _ in range(k):
            if stop_evt.is_set() or engine._abort:
                break
            if deadline is not None and _t.perf_counter() >= deadline:
                break
            if node_cap is not None:
                if total >= node_cap:
                    break
                engine.node_limit = node_cap - total
            lib.root_exclude_clear()
            for m in excl:
                lib.root_exclude_add(m.from_square | (m.to_square << 6)
                                     | ((m.promotion or 0) << 12))
            engine._go_pending = True    # a raced stop is live (see MultiPV)
            if deadline is None:
                mv = engine.get_best_move(board, depth)
            else:
                # Each candidate used to run an UNTIMED search to the capped
                # depth (up to 20) with the clock checked only between
                # candidates: Skill 38 + `go movetime 200` took 7.9 s. One
                # shared deadline, hard (soft-stop off, as in cert_search).
                _sv = (engine.soft_stop_frac, engine.use_stability_time)
                engine.soft_stop_frac, engine.use_stability_time = None, False
                try:
                    mv = engine.get_best_move_timed(
                        board, max(0.001, deadline - _t.perf_counter()), depth)
                finally:
                    engine.soft_stop_frac, engine.use_stability_time = _sv
                # A cut-short extra line is not comparable with the others;
                # the first one stays (it is the best move found so far).
                # Cut short means out of time: a search that proves a mate also
                # ends early, and dropping it left the best move alone in the
                # list, so a weak level always played it.
                if (lines and (engine.last_depth or 0) < depth
                        and _t.perf_counter() >= deadline):
                    total += engine.nodes_searched
                    break
            if mv is None or mv in excl:
                break
            if lines and (stop_evt.is_set() or engine._abort):
                total += engine.nodes_searched
                break                # stopped mid-search: same reason
            total += engine.nodes_searched
            # last_score is White-POV; _skill_pick ranks for the side to
            # move, so Black's candidates were picked worst-first.
            lines.append((mv, engine.last_score if white_to_move
                          else -engine.last_score))
            states[mv] = (engine.last_score, engine.last_pv,
                          engine.last_depth or depth)
            excl.append(mv)
    finally:
        lib.root_exclude_clear()   # NEVER leak exclusions into play
        (engine.use_book, engine.use_tb,
         engine.on_depth, engine.on_final) = sv
        engine.node_limit = node_cap
    if not lines:
        return None
    lines.sort(key=lambda x: x[1], reverse=True)   # best-first, as _skill_pick
                                                   # needs; ties keep order
    chosen = _skill_pick(lines, level, rng)
    sc, pv, dd = states[chosen]
    engine.last_score, engine.last_pv, engine.last_depth = sc, pv, dd
    engine.nodes_searched = total
    el = max(1, int((_t.perf_counter() - t0) * 1000))
    out(info_line({"depth": dd, "score": sc, "pv": pv,
                   "nodes": total, "time_ms": el},
                  white_to_move, engine, board=board))
    return chosen



# --------------------------------------------------------------------------- #
# PM-01: certified instant reply (opt-in via `setoption name Premove value
# true`; inert by default, zero effect on match play).
#
# After `bestmove m1` the engine keeps working ON THE OPPONENT'S CLOCK for up
# to PREMOVE_CAP_S and FOLLOWS ITS OWN LINE, emitting an ordered CHAIN of
# certified pairs via spec-ignored info-string lines the bridge parses:
#   info string pygin-reply <r> <m>     -- "if the opponent plays r, answer m
#                                          instantly" (the client walks the
#                                          chain on exact matches only: zero
#                                          misfire risk)
#   info string pygin-end               -- collection terminator (always)
# Chain caps (don't trade depth for speed): at most 2 pairs where the
# opponent had a CHOICE, and only while the searched line REMAINING after
# each pair is >= PREMOVE_MIN_LINE plies (a d13 search affords 1 pair, d14+
# the full 2, below d12 none) -- but UNCAPPED while the opponent's reply is
# FORCED (single legal move: mate funnels, forced recaptures -- nothing to
# search, no depth lost).
# Quality gate: the answer must be depth-stable (d6 and d9 agree) -- a missing
# reply costs one normal round-trip; a wrong one would cost a game. The
# certification searches warm the TT with exactly the position the next move
# will face (a free poor-man's ponder), and the loop bails on stop_evt between
# sub-searches -- a new go/stop/ucinewgame aborts the in-flight one (FB-32) and
# joins within one ms-scale step.
# --------------------------------------------------------------------------- #
# Certification gate raised 2026-08-01 (user call): agreement at d13 AND d14,
# and nothing is offered unless the real search reached d14. The old d6/d9 pair
# cost ~0.03s and proved little; d13/d14 costs ~0.7s per pair and is a genuine
# claim. MEASURED first, because the caps below had to move with it: d13 runs
# 0.24-0.35s and d14 0.38-0.48s, against the previous 0.25s per-search cap --
# left unchanged, cert_search would have missed its depth every time, returned
# None, and the feature would have silently never fired again.
PREMOVE_CHECK_DEPTH = 13
PREMOVE_TABLE_DEPTH = 14
PREMOVE_MIN_DEPTH = 14   # the REAL search must have reached this before any
                         # premove is offered at all
PREMOVE_FORCED_DEPTH = 10
PREMOVE_MIN_LINE = 10    # a choice-pair may only be played while the line
                         # REMAINING after it is >= this deep: each instant
                         # reply consumes 2 plies of the searched line, so a
                         # d13 search affords 1 pair (13-2=11 ok, 13-4=9 no),
                         # d14+ affords the max 2, below d12 none at all
PREMOVE_CAP_S = 1.5      # budget checkpoint: no NEW sub-search starts past it
PREMOVE_SEARCH_CAP_S = 0.8    # FB-45: and each sub-search carries its own
                         # deadline, so the true wall-clock bound on the whole
                         # certification is CAP_S + SEARCH_CAP_S = 0.35 s --
                         # spent on the OPPONENT's clock and abortable by
                         # go/stop (FB-32). Before this the cap was tested only
                         # BETWEEN searches, so one full d9/d10 ran past it
                         # unbounded and "bullet-safe" was not guaranteed.
                         # Sized ~5x a normal d9 (~35 ms at 4M nps): a search
                         # that actually hits it is pathological, and its pair
                         # is DISCARDED rather than certified from a shallower
                         # result -- never trade the depth-stability gate for
                         # the bound (a wrong premove costs a game).


def certify_premoves(engine, board, my_move, stop_evt):
    """Return an ordered CHAIN of certified (predicted_reply, answer) pairs,
    following the engine's own PV. BOARD is the position MY_MOVE was played
    from. Two caps, per the design rule "don't trade depth for speed":
      * at most 2 pairs where the opponent had a CHOICE (each instant reply
        skips a full search, so an uncapped chain would play shallow) --
      * UNCAPPED while the opponent's reply is FORCED (single legal move --
        mate funnels, forced recapture ladders: no depth is lost, there was
        nothing to search)."""
    import time as _t
    t_end = _t.perf_counter() + PREMOVE_CAP_S

    def cert_search(pos, depth):
        """FB-45: a bounded sub-search. The deadline makes PREMOVE_CAP_S a
        real bound instead of a between-search checkpoint; a search that did
        not REACH `depth` returns None so a truncated result can never be
        certified while wearing the deeper search's name."""
        # The soft-stop must NOT apply here. This search's contract is "reach
        # `depth` or return None", and a timed search normally ends at
        # soft_stop_frac (0.55) of its budget -- so it would stop at ~0.44s of
        # a 0.8s cap, never reach d13/d14, and certify nothing. With the old
        # d6/d9 gate that never bit, because those finish in milliseconds; the
        # deeper gate exposed it. The cap still bounds the search: the deadline
        # is enforced regardless of the fraction.
        _sv = (engine.soft_stop_frac, engine.use_stability_time)
        engine.soft_stop_frac, engine.use_stability_time = None, False
        engine._go_pending = True        # a raced stop is live (see MultiPV)
        try:
            mv = engine.get_best_move_timed(pos, PREMOVE_SEARCH_CAP_S, depth)
        finally:
            engine.soft_stop_frac, engine.use_stability_time = _sv
        return None if engine.last_depth < depth else mv

    pv = (engine.last_pv or "").split()      # read BEFORE any cert search
    d0 = engine.last_depth or 0              # the searched line's depth
    if d0 < PREMOVE_MIN_DEPTH:
        return []                            # too shallow to certify anything
    b = board.copy()
    b.push(my_move)
    chain = []
    normal = 0                               # pairs where opponent had choice
    pvi = 1                                  # next PV token = opponent reply
    pv_ok = True                             # PV still aligned with the chain
    while not stop_evt.is_set() and _t.perf_counter() < t_end:
        if b.is_game_over():
            break
        replies = list(b.legal_moves)
        if len(replies) == 1:                # FORCED: safe, uncapped
            r = replies[0]
            bb = b.copy(); bb.push(r)
            if bb.is_game_over():
                break
            m = cert_search(bb, PREMOVE_FORCED_DEPTH)
            if m is None:
                break
            chain.append((r, m))
            # keep PV alignment only if the line predicted this exchange
            if pv_ok and pvi + 1 < len(pv) and pv[pvi] == r.uci() \
                    and pv[pvi + 1] == m.uci():
                pvi += 2
            else:
                pv_ok = False
            b = bb; b.push(m)
            continue
        # CHOICE: follow the PV prediction -- capped at 2 such pairs AND
        # only while the line remaining after this pair is >= d10 deep
        # (PREMOVE_MIN_LINE): never trade real depth for instant speed.
        if (normal >= 2 or d0 - 2 * (normal + 1) < PREMOVE_MIN_LINE
                or not pv_ok or pvi >= len(pv)):
            break
        try:
            r = chess.Move.from_uci(pv[pvi])
        except ValueError:
            break
        if r not in b.legal_moves:
            break
        bb = b.copy(); bb.push(r)
        if bb.is_game_over():
            break
        m6 = cert_search(bb, PREMOVE_CHECK_DEPTH)
        s6 = engine.last_score
        if m6 is None or stop_evt.is_set() or _t.perf_counter() > t_end:
            break
        m9 = cert_search(bb, PREMOVE_TABLE_DEPTH)
        s9 = engine.last_score
        if m9 is None or m6 != m9 or abs(s9 - s6) > 60:
            break                            # not depth-stable: stop here
        if pvi + 1 < len(pv) and m9.uci() != pv[pvi + 1]:
            break                            # fresh checks must agree with
        chain.append((r, m9))                # the line's own answer
        normal += 1
        pvi += 2
        b = bb; b.push(m9)
    return chain


class SearchJob:
    """One `go`, with the calls of a Thread. All jobs run on ONE thread.

    The C core keeps the correction history (CORR_FULL, on since v72) from
    move to move, per thread. Until 31.12.2026 every `go` started a new
    thread, so over UCI each move began with an empty one; match.py searches
    on one thread and never showed it.
    """
    _jobs = None

    def __init__(self, target):
        self._target = target
        self._begun, self._done = threading.Event(), threading.Event()

    def start(self):
        if SearchJob._jobs is None:
            SearchJob._jobs = queue.SimpleQueue()
            threading.Thread(target=SearchJob._loop, daemon=True).start()
        SearchJob._jobs.put(self)
        self._begun.wait()          # as Thread.start: a `stop` right behind the
                                    # `go` must not overtake the search

    @staticmethod
    def _loop():
        while True:
            job = SearchJob._jobs.get()
            job._begun.set()
            try:
                job._target()
            except BaseException:            # the next `go` needs the thread
                traceback.print_exc()
            finally:
                job._done.set()

    def is_alive(self):
        return self._begun.is_set() and not self._done.is_set()

    def join(self, timeout=None):
        self._done.wait(timeout)


def main():
    engine = cengine.Engine()
    _bind_wdl_family(engine)     # AFTER construction: the SIMD guard may have
                                 # disarmed the net, and WDL follows what plays
    # The engine's OWN time-policy defaults, captured once. `go movetime`
    # disables the soft-stop and clock mode restores it -- and "restore" used
    # to mean the literal 0.55, which silently overwrote whatever cengine.py
    # had set. Nothing broke because the two agreed, but it meant any future
    # soft-stop tuning would work under match.py and be discarded under UCI:
    # tuned in testing, ignored in every real game. Restore what the engine
    # actually shipped with.
    SOFT_BASE = engine.soft_stop_frac
    STAB_BASE = engine.use_stability_time
    # FB-42: _board_phase (wdl display) and time_manager._phase_24 hand-type
    # the 1/1/2/4/24 taper weights. If PHASE_WEIGHTS is ever retuned, fail
    # loudly here instead of letting the wdl field and the moves-to-go guess
    # drift silently. Explicit raise, not assert: python -O must not strip it.
    _pw = engine._py.PHASE_WEIGHTS
    if ((_pw[chess.KNIGHT], _pw[chess.BISHOP], _pw[chess.ROOK],
         _pw[chess.QUEEN], engine._py.PHASE_MAX) != (1, 1, 2, 4, 24)):
        raise SystemExit(
            "PHASE_WEIGHTS retuned: update cuci._board_phase, "
            "cuci._WDL_PHASE_MAX and time_manager._phase_24 to match")
    # OpenBench CLI mode: `pygin bench [depth]` prints the node signature
    # and exits -- the OpenBench worker runs `./engine bench` (argv, not
    # UCI) to verify every build. Same run_bench as the UCI `bench` command
    # (FB-20/FB-32/FB-37 hygiene: book/tb/threads/closures all forced off).
    if len(sys.argv) > 1 and sys.argv[1] == "bench":
        run_bench(engine,
                  depth=int(sys.argv[2]) if len(sys.argv) > 2 else 11)
        return
    engine.pv_uci = True                     # UCI pv format
    engine.move_overhead_ms = 40             # FI-13b: UCI Move Overhead
    # P-26: shadow copies of the paired C-side tuning values (set_rfp sets
    # two values; UCI options arrive one at a time).
    # FB-06: PUSH them once so Python is authoritative -- if a C default ever
    # drifts, the first setoption would otherwise pair a stale shadow with it.
    engine.premove_on = False                # PM-01 (opt-in)
    # FB-56: the class attributes; selftest.py checks them against the C table.
    engine._rfp_margin = int(engine.RFP_MARGIN)
    engine._rfp_depth = int(engine.RFP_DEPTH)
    engine._lib.set_rfp(engine._rfp_margin, engine._rfp_depth)
    # UCI_Chess960: the board carries the rule set, so every later step --
    # FEN castling (X-FEN or Shredder), move parsing, the C core's encoding
    # and the bestmove/pv strings -- follows from python-chess's chess960
    # flag. Castles read and print as king-takes-rook (e1h1), per the spec.
    chess960 = False
    board = chess.Board()
    board_rejected = False   # the last `position` failed: go must not search
    search_thread = None
    # FB-44: the ponderhit release watcher wakes up to `budget` seconds later
    # and stops "the search" -- but engine._abort is PROCESS-wide, so if a new
    # `go` started meanwhile it would truncate THAT search instead. The
    # watcher therefore checks that the thread it was armed for is still the
    # live one, and this lock makes the check-then-stop atomic against the go
    # handler's swap (identity IS the generation counter: every go builds a
    # fresh thread object).
    swap_lock = threading.Lock()
    pending_hash_mb = None                   # FB-25: Hash sent mid-search
    # Threads / OwnBook sent while a search thread runs: MultiPV, Skill and
    # the PM-01 premove certification save and restore use_book and
    # smp_workers around their sub-searches, so a value set meanwhile was
    # silently reverted ("Using 2 threads", then threads=1). Applied at the
    # next idle go / ucinewgame, like Hash.
    pending_opts = {}
    pending_contempt = None                  # Contempt sent mid-search: since
                                             # 6fe8c3e a real change resets the
                                             # TT, which must not run under a
                                             # live search -- deferred like Hash

    def apply_contempt(v):
        engine.contempt = v
        engine._lib.csearch_set_draw(v, engine._py.DRAW_AVOID_MARGIN)
    engine.show_wdl = True                   # FI-45: UCI_ShowWDL default
    dbg = {"on": False}                      # FI-45: `debug on` channels
    hf_ring = []                             # FI-45: hashfull trajectory

    def searching():
        return search_thread is not None and search_thread.is_alive()

    def apply_pending_opts():
        # options sent during a search; call it only when the engine is idle
        for k, v in pending_opts.items():
            setattr(engine, k, v)
            if k == "smp_workers" and v == 1:   # FB-51: as the option itself
                engine._lib.cs_pool_shutdown()
        pending_opts.clear()

    def end_premove_check():
        # After bestmove the job can go on for about 2 s with the premove
        # check. The GUI has its move and thinks we are idle, so a command
        # that needs an idle engine ends the check instead of being dropped.
        if (searching() and search_thread.holding.is_set()
                and not search_thread.hold):
            search_thread.stop_evt.set()
            engine.stop()
            search_thread.join()
            engine._abort = False

    def go(tokens):
        # Host-clears rule (engine.py P-05, now mirrored by cengine): _abort
        # is set by engine.stop() and only ever cleared HERE, before the next
        # search starts -- so a stop that raced the previous search thread's
        # startup can never leak into (or get erased by) this one.
        engine._abort = False
        engine._go_pending = True            # FB-21: a stop arriving before
                                             # the search thread starts is
                                             # LIVE, not stale
        params = {}
        # FI-45: `searchmoves m1 m2 ...` -- collect the whitelist (tokens up
        # to the next keyword), strip it, invert to the C exclusion list at
        # search time (the MultiPV root_exclude_* infra, g_rx now 256-wide).
        if "searchmoves" in tokens:
            kw = {"wtime", "btime", "winc", "binc", "movestogo", "movetime",
                  "depth", "nodes", "mate", "infinite", "ponder"}
            i = tokens.index("searchmoves")
            j = i + 1
            while j < len(tokens) and tokens[j] not in kw:
                j += 1
            params["searchmoves"] = tokens[i + 1:j]
            tokens = tokens[:i] + tokens[j:]
        it = iter(tokens)
        for tok in it:
            if tok in ("wtime", "btime", "winc", "binc", "movestogo",
                       "movetime", "depth", "nodes", "mate"):
                # B-06: a malformed number must not swallow the whole go
                # (no bestmove ever = host hang); skip the bad token.
                try:
                    params[tok] = int(next(it, 0))
                except (ValueError, TypeError):
                    pass
            elif tok == "infinite":
                params["infinite"] = True
            elif tok == "ponder":
                params["ponder"] = True     # FI-13e: real go-ponder (2026-07-21)

        # depth 0 or below skipped the ID loop and played legal[0] unsearched
        max_depth = max(1, int(params.get("depth", 60)))
        if "mate" in params and "depth" not in params:   # FB-25: `go mate N`
            max_depth = min(60, 2 * max(1, params["mate"]))
        # FB-09: honor `go nodes N` (deterministic testing / OpenBench);
        # None = unlimited. Applied per-go, cleared after.
        engine.node_limit = (max(1, params["nodes"])
                             if "nodes" in params else None)   # FB-25: 0 -> 1
        if engine.node_limit and engine.smp_workers > 1:
            # FB-25: the C budget counts MAIN-thread nodes only -- helpers
            # would make the reported total blow past the limit, and
            # node-limited runs exist for determinism anyway.
            engine._lib.set_threads(1)
        on_clock = hard = None
        if "movetime" in params:
            # FB-09/B-22: movetime 0 (or negative) means "move now", not
            # "search until the depth cap" -- clamp to a near-instant budget.
            budget = max(1, params["movetime"]) / 1000.0
        elif "wtime" in params or "btime" in params:
            my = params.get("wtime" if board.turn else "btime", 0)
            opp = params.get("btime" if board.turn else "wtime", 0)
            inc = params.get("winc" if board.turn else "binc", 0)
            budget = engine.clock_budget_ms(
                board, my, opp, inc,
                overhead_ms=engine.move_overhead_ms,   # FI-13b
                movestogo=params.get("movestogo"))
            on_clock = (budget, my, inc)
            budget /= 1000.0
        elif "nodes" in params:
            budget = None                    # node-limited: C aborts at N
        elif "infinite" in params or "depth" in params:
            budget = None                    # until `stop` / depth cap
        else:
            budget = None                    # bare `go` == go infinite

        # B-05: `go movetime X` means SPEND X -- the P-35 base soft-stop
        # (soft_stop_frac 0.55) and the U-06 stability scaling are clock-game
        # economies that would end an exact-time search at 40-80% of the
        # budget. Disable BOTH for movetime; restore for clock mode.
        if "movetime" in params:
            engine.use_stability_time = False
            engine.soft_stop_frac = None
        else:
            engine.use_stability_time = STAB_BASE
            engine.soft_stop_frac = SOFT_BASE   # what cengine.py shipped,
                                                # not a hardcoded copy of it
        if on_clock:                 # CLOCK_FACTORS; reads soft_stop_frac, so
            hard = engine.clock_hard_s(             # only after it is restored
                *on_clock, overhead_ms=engine.move_overhead_ms,
                movestogo=params.get("movestogo"))

        # FI-13e ponder: search the predicted position open-ended on the
        # OPPONENT'S clock, holding bestmove until ponderhit/stop -- the
        # B-03 hold rail does the holding, the ponderhit handler does the
        # timed release. The go's clocks are SAVED for that conversion; the
        # ponder search itself runs the budget-None (depth-mode) path.
        ponder_mode = bool(params.get("ponder"))
        if ponder_mode:
            budget = None
        # B-03: UCI requires `go infinite` (and bare `go`) to hold bestmove
        # until `stop`, even if the search finishes early (mate break,
        # depth cap). Depth/time/clock/node-limited gos report on completion.
        # Ponder holds by definition (release = ponderhit/stop). Holding
        # also auto-skips PM-01 certification below -- the Ponder/Premove
        # mutual exclusion falls out of the existing `not hold` gate.
        hold = ponder_mode or ("infinite" in params) or not any(
            k in params for k in ("movetime", "wtime", "btime", "depth",
                                  "nodes", "mate"))   # FB-25: mate reports
        stop_evt = threading.Event()
        holding = threading.Event()          # FB-14: search DONE, only holding

        white_to_move = board.turn == chess.WHITE
        # FB-13d: snapshot the position NOW -- a `position` command racing
        # the thread's startup must not change what gets searched. on_depth
        # reads the SNAPSHOT too: it derives the WDL phase from the board, and
        # main's live `board` can be reassigned by a `position` command while
        # the search is still streaming info lines (same race FB-13d closed
        # for the search itself).
        search_board = board.copy()
        prev_nodes = [0]                     # FI-45: per-go EBF tracking
        # HOST-01: best-move stability, tracked here because the ponder search
        # runs on the DEPTH-mode hold rail -- cengine's own soft-stop lives in
        # get_best_move_timed and never sees this search.
        stab = {"move": None, "iters": 0, "changed": False}
        def on_depth(rec):
            mv = rec.get("move")
            if mv:
                if mv == stab["move"]:
                    stab["iters"] += 1
                    stab["changed"] = False
                else:
                    stab["move"], stab["iters"], stab["changed"] = mv, 0, True
            if rec.get("book"):
                out(f"info string book move {rec['move']}")
            elif rec.get("tb"):
                out(f"info string tablebase move {rec['move']} wdl {rec['wdl']}")
            out(info_line(rec, white_to_move, engine, board=search_board))
            if dbg["on"]:                    # FI-45: `debug on` observability
                n = rec.get("nodes", 0)
                if prev_nodes[0] > 0 and n > prev_nodes[0]:
                    out(f"info string ebf={n / prev_nodes[0]:.2f}"
                        f" depth={rec.get('depth', 0)}")
                prev_nodes[0] = n
        engine.on_depth = on_depth
        def on_final(rec):
            # The final record equals the last depth line only when no
            # iteration was cut off. A cut-off iteration can change the move
            # and always adds its nodes: without this line the last info
            # named another move than the bestmove, and `go nodes N` ended
            # on a node total far below N. Depth and score stay those of the
            # last completed iteration (the driver does not take a partial
            # score; only a cut depth 1 reports its own partial score, and
            # before this line that case printed no info at all).
            # The log holds this record already, so [-2] is the last
            # depth record; book, tablebase and single-reply answers repeat
            # theirs and print nothing here.
            log = engine.search_log
            if len(log) < 2 or (log[-2].get("move"), log[-2].get("nodes")) != (
                    rec.get("move"), rec.get("nodes")):
                out(info_line(rec, white_to_move, engine, board=search_board))
        engine.on_final = on_final

        def run():
            # FB-02: an unhandled exception here used to kill the thread
            # silently -- no bestmove EVER = the host hangs the whole slot.
            # Always emit a bestmove; 0000 on error (arbiter-visible, not
            # a hang).
            mv = None
            sm_active = False
            mpv_book = None
            try:
                # FI-45: searchmoves -> exclude every legal move NOT listed
                # (root TT store + FI-06 recorder auto-suppressed while the
                # exclusion list is non-empty, per the MultiPV design).
                if params.get("searchmoves"):
                    want = set()
                    for u in params["searchmoves"]:
                        try:
                            # parse_uci: normalised to the board's own
                            # castling notation, so the set test below holds
                            m = search_board.parse_uci(u)
                            if m:                    # not "0000"
                                want.add(m)
                        except ValueError:
                            pass
                    if want:
                        engine.search_moves = want   # FB-53: the book and TB
                                                     # probes run before the
                                                     # C search and must obey
                                                     # the same whitelist
                        engine._lib.root_exclude_clear()
                        for m in search_board.legal_moves:
                            if m not in want:
                                engine._lib.root_exclude_add(
                                    m.from_square | (m.to_square << 6)
                                    | ((m.promotion or 0) << 12))
                        sm_active = True
                # MultiPV > 1 = analysis: bypass the opening book for the
                # MAIN search too -- a book hit returns a bare bestmove with
                # no PV, so every book position would show ZERO lines in the
                # GUI (the gate below needs a real search). =1 keeps the
                # book path byte-identical (match play never sets MultiPV).
                if getattr(engine, "multipv", 1) > 1 and engine.use_book:
                    mpv_book, engine.use_book = engine.use_book, False
                # MultiPV > 1 (analysis, never match play) replaces the
                # single search entirely: _search_multipv runs its own
                # deepening loop so all k lines appear from depth 1 and
                # refine together, Stockfish-style. =1 and searchmoves keep
                # the original path byte-identical. A Skill Level below the
                # maximum goes first: with both set, the level was ignored
                # and the best line of a full search was played. That search
                # prints its chosen line only, not k lines.
                if getattr(engine, "multipv", 1) > 1 and not sm_active \
                        and getattr(engine, "skill_level", SKILL_MAX) >= SKILL_MAX:
                    mv = _search_multipv(
                        engine, search_board, engine.multipv, budget,
                        max_depth, white_to_move, stop_evt,
                        fixed_depth=(max_depth if "depth" in params else None))
                elif getattr(engine, "skill_level", SKILL_MAX) < SKILL_MAX \
                        and not sm_active:
                    # Skill Level: deliberately imperfect play. Off (=40)
                    # keeps every path below byte-identical.
                    mv = _search_skill(
                        engine, search_board,
                        int(engine.skill_level), budget, max_depth,
                        white_to_move, stop_evt, _SKILL_RNG)
                elif budget is None:
                    mv = engine.get_best_move(search_board, max_depth)
                else:
                    # `hard` only when there is one: a frozen engine behind
                    # uci/cuci_old.py takes three arguments, and a fourth
                    # (even None) made every timed go answer 0000.
                    mv = engine.get_best_move_timed(
                        search_board, budget, max_depth,
                        *(() if hard is None else (hard,)))
                if mv is None and not sm_active and (
                        getattr(engine, "multipv", 1) > 1
                        or getattr(engine, "skill_level", SKILL_MAX) < SKILL_MAX) \
                        and any(search_board.legal_moves):
                    # _search_multipv and _search_skill leave on a stop or a
                    # spent budget BEFORE their first sub-search and return
                    # None, which printed "bestmove 0000" with legal moves on
                    # the board. The plain search finishes depth 1 after an
                    # abort, so its answer is a searched move.
                    mv = (engine.get_best_move(search_board, max_depth)
                          if budget is None else
                          engine.get_best_move_timed(search_board, budget,
                                                     max_depth))
            except Exception as ex:
                print(f"cuci: search error: {ex!r}", file=sys.stderr)
            finally:
                if mpv_book is not None:     # restore the book setting the
                    engine.use_book = mpv_book   # MultiPV bypass overrode
                if sm_active:                # FI-45: NEVER leak exclusions
                    engine._lib.root_exclude_clear()
                    engine.search_moves = None   # FB-53: nor the whitelist
                engine.node_limit = None     # FB-09: per-go, don't leak
                holding.set()                # FB-14/FI-27: set BEFORE the
                                             # hold-wait AND as early as the
                                             # search result exists -- a go
                                             # arriving in the gap is handed
                                             # off, not dropped. Release
                if hold:                     # is instant -- no search running
                    stop_evt.wait()          # B-03: hold until `stop`
                bm_str = mv.uci() if mv is not None else "0000"
                pv = (engine.last_pv or "").split()
                if mv is not None and len(pv) >= 2 and pv[0] == bm_str:
                    out(f"bestmove {bm_str} ponder {pv[1]}")   # FI-45 hint;
                else:                        # go-ponder itself is real now
                    out(f"bestmove {bm_str}")  # (FI-13e, 2026-07-21)
                if ("mate" in params and mv is not None
                        and abs(engine.last_score) < engine.MATE_THRESHOLD):
                    out(f"info string no mate found in <={params['mate']}")
                hf_ring.append(engine._lib.cs_hashfull())   # FI-45: per-move
                del hf_ring[:-64]            # trajectory, dumped on quit
                # PM-01: certified premoves, computed on the OPPONENT'S clock
                # (we are idle after bestmove). Not for held searches (a new
                # position is coming) or after a stop.
                if engine.premove_on and not hold:
                  try:                       # pygin-end ALWAYS follows (the
                    if mv is None or stop_evt.is_set():   # bridge's collector
                        raise StopIteration  # needs a terminator either way)
                    _sv = (engine.last_score, engine.last_pv,
                           engine.last_depth, engine.nodes_searched,
                           engine.use_book, engine.smp_workers,
                           engine.on_depth, engine.on_final)
                    try:
                        engine.on_depth = engine.on_final = None
                        engine.use_book = False   # cert needs real scores
                        engine.smp_workers = 1    # ms-scale probes: no SMP
                        pairs = certify_premoves(
                            engine, search_board, mv, stop_evt)
                        for r, m in pairs:
                            out(f"info string pygin-reply {r.uci()} {m.uci()}")
                    except Exception as ex:
                        print(f"cuci: premove cert error: {ex!r}",
                              file=sys.stderr)
                    finally:
                        (engine.last_score, engine.last_pv,
                         engine.last_depth, engine.nodes_searched,
                         engine.use_book, engine.smp_workers,
                         engine.on_depth, engine.on_final) = _sv
                  except StopIteration:
                    pass
                  finally:
                    out("info string pygin-end")

        th = SearchJob(run)
        th.stop_evt = stop_evt
        th.holding = holding
        th.hold = hold
        th.ponder = {"active": ponder_mode, "hit": False,
                     "params": params, "board": search_board}
        th.stab = stab                       # HOST-01: read by the ponderhit
                                             # watcher, written by on_depth
        return th

    if hasattr(sys.stdin, "reconfigure"):    # one stray byte must not end us
        sys.stdin.reconfigure(errors="surrogateescape")
    for raw in sys.stdin:
        # BUG-01: malformed input must never kill the process mid-game --
        # that's an instant forfeit (uci.py's Z-02 rule). Log + continue.
        try:
            line = raw.strip()
            if not line:
                continue
            tokens = line.split()
            cmd = tokens[0]
            if pending_opts and not searching():   # thread done: apply now
                apply_pending_opts()

            if cmd == "uci":
                out(f"id name {NAME}")
                out(f"id author {AUTHOR}")
                out("option name Threads type spin default 1 min 1 max 512")
                out("option name MultiPV type spin default 1 min 1 max 20")
                out("option name OwnBook type check default false")
                out("option name BookFile type string default <empty>")
                out("option name UseTB type check default false")
                out("option name SyzygyPath type string default <empty>")
                # P-26 tuning knobs are NOT advertised (2026-07-24): they are
                # search internals with no user-facing meaning, and eleven
                # extra spins in every GUI's option dialog is noise. The
                # setoption handlers below still accept them, so
                # chess-tuning-tools and any script that sets them by name
                # keeps working -- they are hidden, not removed.
                out("option name Premove type check default false")
                out("option name UCI_ShowWDL type check default true")
                out("option name Ponder type check default false")
                out("option name Clear Hash type button")
                out("option name UCI_Chess960 type check default false")
                out("option name Skill Level type spin default 40 min 0 max 40")
                out("option name Contempt type spin default 50 min -100 max 100")
                out("option name Move Overhead type spin default 40 min 0 max 5000")
                # P-35/U-06 time policy, exposed so the neighbourhood can be
                # swept from a GUI or a match harness without editing source
                # or rebuilding. Defaults ARE the shipped values, so an engine
                # nobody configures is byte-identical to before.
                out(f"option name SoftStop type spin default "
                    f"{0 if SOFT_BASE is None else int(round(SOFT_BASE * 100))}"
                    f" min 0 max 100")
                out(f"option name SoftStopStable type spin default "
                    f"{int(round(engine.SOFT_STOP_STABLE_FRAC * 100))}"
                    f" min 0 max 100")
                out(f"option name SoftStopUnstable type spin default "
                    f"{int(round(engine.SOFT_STOP_UNSTABLE_FRAC * 100))}"
                    f" min 0 max 100")
                out(f"option name SoftStopStableIters type spin default "
                    f"{int(engine.SOFT_STOP_STABLE_ITERS)} min 1 max 20")
                out(f"option name Hash type spin default 192 min 2 "
                    f"max {HASH_MAX_MB}")
                # Stockfish-style eval banner, read from the net's own 64-byte
                # header rather than from constants that could drift from the
                # file. self.USE_NNUE (not the class attr) is what actually
                # got armed, so a SIMD guard that disarmed the net says so
                # here instead of leaving the GUI to guess from a silent line.
                out(_nnue_banner(engine))
                # FI-13d: self-identifying config line (A/B forensics: PGN
                # headers grep this to know exactly what was playing).
                out(f"info string abi={engine._lib.csearch_abi()}"
                    f" pv_exact={int(engine.PV_EXACT)}"
                    f" check_ext_budget={engine.CHECK_EXT_BUDGET}"
                    f" outpost={int(engine.USE_OUTPOST)}"
                    f" score_hygiene={int(engine.SCORE_HYGIENE)}"
                    f" simplify={int(engine.USE_SIMPLIFY)}"
                    f" ep_filter={int(engine.EP_FILTER)}"
                    f" cb2={int(engine.CB2)}"
                    f" cantwin={int(engine.CANTWIN)}"
                    f" null_verify={int(engine.NULL_VERIFY)}"
                    f" lmr_hist={engine.LMR_HIST}"
                    f" tt_eval_sharpen={int(engine.TT_EVAL_SHARPEN)}"
                    f" see_prune={int(engine.SEE_PRUNE)}"
                    f" root_order={int(engine.ROOT_ORDER)}"
                    f" qs_evict_max={engine.QS_EVICT_MAX}"
                    f" hist_prune={engine.HIST_PRUNE}"
                    f" qs_tt_sharpen={int(engine.QS_TT_SHARPEN)}"
                    f" qs_keep_move={int(engine.QS_KEEP_MOVE)}"
                    f" cycle={int(engine.CYCLE_DETECT)}"
                    f" qs_beta_narrow={int(engine.QS_BETA_NARROW)}"
                    f" qs_ttm_exempt={int(engine.QS_TTM_EXEMPT)}"
                    f" qs_chk_d1={int(engine.QS_CHK_D1)}"
                    f" tt_keep_exact={engine.TT_KEEP_EXACT}"
                    f" tt_fh_tight={int(engine.TT_FH_TIGHT)}"
                    f" tt_r50={int(engine.TT_R50)}"
                    f" term_store={int(engine.TERM_STORE)}"
                    f" tt_mate_cut={int(engine.TT_MATE_CUT)}"
                    f" root_lmr={int(engine.ROOT_LMR)}"
                    f" iir_weak={int(engine.IIR_WEAK)}"
                    f" lmr_badcap={int(engine.LMR_BADCAP)}"
                    f" null_nodouble={int(engine.NULL_NODOUBLE)}"
                    f" null_evalr={int(engine.NULL_EVALR)}"
                    f" qs_evasion_cap={engine.QS_EVASION_CAP}"
                    f" singular={int(engine.SINGULAR)}"
                    f" se={engine.SE_MIN_DEPTH}/{engine.SE_MARGIN}"
                    f" killer_inherit={int(engine.KILLER_INHERIT)}"
                    f" quiet_malus_all={int(engine.QUIET_MALUS_ALL)}"
                    f" use_nnue={int(engine.USE_NNUE)}"
                    f" king_shelter={int(engine.USE_KING_SHELTER)}"
                    f" tt_keep_warm={int(engine.TT_KEEP_WARM)}"
                    # FI-115. This line is the ONLY way to observe the tag
                    # from outside: the bench and the d14 ladder both reset
                    # the table per search, so it never fills, nothing is
                    # evicted and the rule never fires -- they are byte
                    # identical whether it is on or off. Without this field
                    # a v61 build and a v60 build are indistinguishable to
                    # anyone who cannot read the source.
                    f" deadtag={int(getattr(engine, 'TT_DEADTAG', False))}"
                    f" deadsig={int(engine.TT_DEADSIG)}"
                    f" corr_start={int(engine.CORR_START)}"
                    f" r50_check_draw={int(engine.R50_CHECK_DRAW)}"
                    f" deadtag_pc_fix={int(engine.DEADTAG_PC_FIX)}"
                    f" probcut_sentinel_fix={int(engine.PROBCUT_SENTINEL_FIX)}"
                    f" abort_faillow_keep={int(engine.ABORT_FAILLOW_KEEP)}"
                    f" probcut_mate_fix={int(engine.PROBCUT_MATE_FIX)}"
                    f" tt_mate_r50={int(engine.TT_MATE_R50)}"
                    f" null_r50_gate={int(engine.NULL_R50_GATE)}"
                    f" tb_zeroing_fix={int(engine.TB_ZEROING_FIX)}"
                    f" simplify_threshold={engine.SIMPLIFY_THRESHOLD}"
                    f" contempt={engine.contempt}"
                    f" hash_bits={engine.TT_BITS}"
                    f" threads={engine.smp_workers}")
                out("uciok")
            elif cmd == "isready":
                out("readyok")
            elif cmd == "setoption" and len(tokens) >= 3 and tokens[1] == "name":
                # FB-13a: UCI option names may be MULTI-WORD ("Move Overhead")
                # -- parse name as everything up to the `value` keyword and
                # normalize by dropping spaces, so single-word names keep
                # matching exactly as before.
                if "value" in tokens:
                    vi = tokens.index("value")
                    name = "".join(tokens[2:vi]).lower()
                    value = " ".join(tokens[vi + 1:])
                else:
                    name = "".join(tokens[2:]).lower()
                    value = ""
                if name == "threads":
                    # 512 = csearch.c's CS_MAX_THREADS; keep the three
                    # clamps (here, cengine, battle_worker) in step with it.
                    v = max(1, min(512, int(value)))
                    if searching():
                        pending_opts["smp_workers"] = v
                    else:
                        engine.smp_workers = v
                        if v == 1:       # FB-51: no parked helpers left over
                            engine._lib.cs_pool_shutdown()
                    # Confirm it, Stockfish-style. Silence here cost a real
                    # measurement: `setoption name Threads 4` (no `value`
                    # keyword) parses as the option NAME "threads4", matches
                    # nothing, and was dropped without a word -- so a 112-
                    # thread benchmark ran single-threaded and read 1.8M nps.
                    out(f"info string Using {v} threads")
                elif name == "multipv":
                    engine.multipv = max(1, min(20, int(value)))
                elif name == "ponder":
                    engine.ponder_ok = value.lower() == "true"   # FI-13e:
                    # informational -- go-ponder is honored whenever it
                    # arrives; the option exists so GUIs enable pondering
                elif name == "ownbook":
                    if searching():
                        pending_opts["use_book"] = value.lower() == "true"
                    else:
                        engine.use_book = value.lower() == "true"
                elif name == "bookfile":
                    # Point at a custom Polyglot .bin; empty/<empty> restores
                    # the auto-discovered bundled book (Perfect2023.bin ...).
                    engine.book_path = None if value in ("", "<empty>") else value
                elif name == "usetb":
                    if searching():     # MultiPV/Skill restore it at the end
                        pending_opts["use_tb"] = value.lower() == "true"
                    else:
                        engine.use_tb = value.lower() == "true"   # local <=5,
                                                              # else Lichess
                elif name == "skilllevel":
                    try:
                        lv = max(0, min(SKILL_MAX, int(value)))
                    except ValueError:
                        lv = SKILL_MAX
                    engine.skill_level = lv
                    if lv < SKILL_MAX:
                        out(f"info string Skill Level {lv}/{SKILL_MAX} "
                            f"(weakness {120 - lv}, depth cap "
                            f"{1 + lv // 2}) -- NOT an Elo scale")
                elif name in ("uci_elo", "uci_limitstrength"):
                    # Refusing beats lying: UCI_Elo promises a calibrated
                    # number in Elo units and no campaign has fitted one for
                    # this engine. Stockfish's curve is fitted to Stockfish.
                    out("info string UCI_Elo/UCI_LimitStrength are not "
                        "implemented: they would assert an uncalibrated Elo. "
                        "Use `setoption name Skill Level value 0..40`.")
                elif name == "syzygypath":
                    # <=5 men are answered from these files; 6-7 still go to
                    # Lichess. Forwarded to the embedded engine because that is
                    # where both probes live. "<empty>" is the UCI idiom for
                    # unset and must not become a literal directory name.
                    p = "" if value.strip() in ("", "<empty>") else value.strip()
                    engine.syzygy_path = p or None
                    if getattr(engine, "_py", None) is not None:
                        engine._py.syzygy_path = p or None
                        old_tb = getattr(engine._py, "_syzygy", None)
                        if old_tb is not None and hasattr(old_tb, "close"):
                            old_tb.close()                 # was leaked before
                        engine._py._syzygy = None          # drop a cached handle
                        # The piece-count cap is detected from the OLD folder
                        # and cengine gates the local probe on it, so moving
                        # from a 3-man to a 5-man set kept skipping 4-5 piece
                        # positions until a 3-piece one re-triggered detection.
                        engine._py.TB_LOCAL_MAX_PIECES = None
                    if p and not os.path.isdir(p):
                        out(f"info string SyzygyPath {p!r} is not a directory "
                            f"-- local probing stays OFF")
                    elif p:
                        n = len([f for f in os.listdir(p) if f.endswith(".rtbw")])
                        out(f"info string SyzygyPath {p!r} ({n} WDL tables)")
                        if getattr(engine, "_py", None) is not None:
                            # open the folder now, not on the clock of the
                            # first move that needs it
                            engine._py._tb_probe_local(
                                chess.Board("8/8/8/4k3/8/8/4K2R/8 w - - 0 1"))
                                                              # Syzygy; no path
                # P-26 tuning knobs. C-side setters take effect on the next
                # search; Python-side ones are plain instance attributes.
                elif name == "rfpmargin":
                    engine._lib.set_rfp(int(value), engine._rfp_depth)
                    engine._rfp_margin = int(value)
                elif name == "rfpdepth":
                    engine._lib.set_rfp(engine._rfp_margin, int(value))
                    engine._rfp_depth = int(value)
                elif name == "futmargin":
                    engine._lib.set_fut_margin(int(value))
                elif name == "deltamargin":
                    engine._lib.set_delta_margin(int(value))
                elif name == "lmpscale":   # no effect while LMP_FORMULA is on
                    s = int(value)
                    engine._lib.set_lmp(round(6 * s / 100), round(10 * s / 100),
                                        round(14 * s / 100))
                elif name == "lmrdiv":
                    engine._lib.set_lmr_div(int(value))
                elif name == "nullbase":
                    engine.retune("NULL_BASE", float(value))
                elif name == "nulldiv":
                    engine.retune("NULL_DIV", float(value))
                elif name == "aspdelta":
                    engine.ASPIRATION_DELTA = int(value)
                elif name == "softstable":
                    engine.SOFT_STOP_STABLE_FRAC = int(value) / 100.0
                elif name == "softunstable":
                    engine.SOFT_STOP_UNSTABLE_FRAC = int(value) / 100.0
                elif name == "premove":                 # PM-01
                    engine.premove_on = value.lower() == "true"
                elif name == "uci_chess960":
                    chess960 = value.lower() == "true"
                    if not searching():          # GUIs send `position` next;
                        board.chess960 = chess960   # keep the idle board in step
                elif name == "uci_showwdl":             # FI-45: some arenas
                    engine.show_wdl = value.lower() == "true"   # reject
                                                        # unknown info fields
                elif name == "clearhash":               # FI-45: standard GUI
                    end_premove_check()
                    if not searching():                 # button; ignored
                        engine._lib.cs_tt_reset()       # mid-search
                        engine.new_game()               # and the kept tables
                elif name == "contempt":                # FI-45: C support
                    v = max(-100, min(100, int(value)))  # FB-34: the margin
                    if not searching():                 # stays authoritative
                        apply_contempt(v)               # in engine.py
                        pending_contempt = None
                    else:                               # defer: a change now
                        pending_contempt = v            # clears the TT
                elif name == "moveoverhead":            # FI-13b
                    engine.move_overhead_ms = max(0, int(value))
                elif name == "softstop":                # P-35 base fraction;
                    v = max(0, min(100, int(value)))    # 0 = spend the whole
                    SOFT_BASE = None if v == 0 else v / 100.0   # budget
                elif name == "softstopstable":          # U-06 neighbourhood
                    engine.SOFT_STOP_STABLE_FRAC = max(0, min(100, int(value))) / 100.0
                elif name == "softstopunstable":
                    engine.SOFT_STOP_UNSTABLE_FRAC = max(0, min(100, int(value))) / 100.0
                elif name == "softstopstableiters":
                    engine.SOFT_STOP_STABLE_ITERS = max(1, min(20, int(value)))
                elif name == "hash":                    # FI-10: MB -> bits
                    if not searching():                 # resize = realloc;
                        apply_hash(engine, value)        # never mid-search
                        pending_hash_mb = None
                    else:                               # FB-25: defer, don't
                        pending_hash_mb = int(value)    # silently drop
                else:
                    # UCI says ignore unknown options, and this chain did --
                    # in TOTAL silence, which is how a malformed setoption
                    # looks exactly like a working one. The overwhelmingly
                    # common cause is a missing `value` keyword, so say that.
                    out(f"info string ignored unknown option {name!r}"
                        + (" -- UCI syntax is `setoption name <X> value <Y>`;"
                           " the `value` keyword is required"
                           if not value else ""))
            elif cmd == "bench":                        # FI-13c: OpenBench
                end_premove_check()
                if not searching():                     # FB-32: depth arg
                    apply_pending_opts()                # sent during the check
                    if pending_hash_mb is not None:
                        apply_hash(engine, pending_hash_mb)
                        pending_hash_mb = None
                    d = (int(tokens[1]) if len(tokens) > 1
                         and tokens[1].isdigit() else 11)
                    run_bench(engine, depth=d)
            elif cmd == "ucinewgame":
                if searching():
                    engine.stop()
                    # FB-01: a HELD search (go infinite / bare go) blocks on
                    # stop_evt after unwinding -- joining without releasing
                    # it deadlocked the whole host on GUIs that send
                    # ucinewgame mid-analysis.
                    search_thread.stop_evt.set()
                    search_thread.join()
                if pending_hash_mb is not None:      # FB-32: resize BEFORE the
                    apply_hash(engine, pending_hash_mb)   # reset, so the new
                    pending_hash_mb = None                # game starts at the
                                                          # requested size
                if pending_contempt is not None:
                    apply_contempt(pending_contempt)
                    pending_contempt = None
                engine._lib.cs_tt_reset()
                if hasattr(engine, "new_game"):
                    engine.new_game()        # HIST_KEEP_ALL: wipe kept tables
                engine.last_score = 0        # reset the TB difficulty gate
                board = chess.Board(chess960=chess960)
                board_rejected = False
            elif cmd == "position":
                # BUG-02 + B-08: ALL-OR-NOTHING. Build on a scratch board;
                # a bad FEN or an unparseable/illegal move token rejects the
                # whole command (stderr note) and keeps the previous board --
                # never a half-applied prefix that the next `go` silently
                # searches, and never a stale board pretending to be the new
                # position: until the next good `position` or `ucinewgame`,
                # go answers `bestmove 0000` instead of searching it.
                try:
                    if "fen" in tokens:
                        i = tokens.index("fen")
                        j = tokens.index("moves") if "moves" in tokens else len(tokens)
                        nb = chess.Board(" ".join(tokens[i + 1:j]),
                                         chess960=chess960)
                    elif tokens[1:2] != ["startpos"]:
                        # anything else took the startpos branch and set
                        # the start position with no word
                        raise ValueError("expected startpos or fen")
                    else:                    # startpos
                        nb = chess.Board(chess960=chess960)
                    # FB-36: trust-boundary gate -- python-chess parses
                    # structurally-legal-but-illegal FENs (opponent in check,
                    # missing king); csearch.c ctzll's the king bitboard, so
                    # a kingless board is UB. Reject via the existing
                    # all-or-nothing path; nb.status() names the reason.
                    # Castling rights without their rook are dropped first,
                    # as Stockfish does: GUIs send FENs like that, and
                    # rejecting them used to answer for the previous board.
                    nb.castling_rights = nb.clean_castling_rights()
                    # The same for an en-passant square no pawn has passed.
                    if nb.status() & chess.STATUS_INVALID_EP_SQUARE:
                        nb.ep_square = None
                    if not nb.is_valid():
                        raise ValueError(f"invalid position: {nb.status()!r}")
                    if "moves" in tokens:
                        for u in tokens[tokens.index("moves") + 1:]:
                            mv = chess.Move.from_uci(u)   # raises on garbage
                            if mv not in nb.legal_moves:
                                raise ValueError(f"illegal move {u!r}")
                            nb.push(mv)
                    board = nb
                    board_rejected = False
                except Exception as ex:
                    print(f"cuci: position command rejected ({ex})",
                          file=sys.stderr)
                    # The kept board is NOT the GUI's position: a search of
                    # it played moves that are illegal in the real game.
                    board_rejected = True
            elif cmd == "go":
                if searching():
                    # FB-14: a self-terminated `go infinite` (mate break /
                    # depth cap) leaves its thread HOLDING the bestmove --
                    # dropping this go would mean no bestmove for it, ever
                    # (silent host hang on GUIs that skip the `stop`).
                    # Holding-only thread: implicit stop -- release the held
                    # bestmove, join, proceed. Genuinely live search: keep
                    # the old behavior (UCI says the GUI must stop first).
                    if (search_thread.holding.is_set()
                            or (search_thread.ponder["active"]
                                and not search_thread.ponder["hit"])):
                        # A go during an un-hit ponder = ponder miss from a
                        # GUI that skips `stop`: abort the ponder (its held
                        # bestmove is emitted and ignored), then proceed.
                        search_thread.stop_evt.set()
                        engine.stop()    # FB-32: a PM-01 certification
                                         # sub-search polls stop_evt only
                                         # BETWEEN searches -- abort the
                                         # in-flight one or this join blocks
                                         # up to a full d9/d10 search. The
                                         # stray _abort is cleared by go()
                                         # before the next search (FB-21).
                        search_thread.join()
                    else:
                        continue             # actively searching; ignore
                if pending_opts:                     # Threads/OwnBook sent
                    apply_pending_opts()             # during the held search:
                                                     # the loop top skipped them
                if pending_contempt is not None:     # idle here, as below
                    apply_contempt(pending_contempt)
                    pending_contempt = None
                if pending_hash_mb is not None:      # FB-25/FB-35: apply the
                    apply_hash(engine, pending_hash_mb)   # deferred Hash AFTER
                    pending_hash_mb = None                # the holding release
                                                      # above -- idle is
                                                      # guaranteed here (joined
                                                      # or bailed), so the
                                                      # FB-32 next-go promise
                                                      # holds on FB-14 too
                if board_rejected:
                    out("info string position rejected, not searching")
                    out("bestmove 0000")
                    continue
                with swap_lock:              # FB-44: go() clears _abort, so
                    search_thread = go(tokens[1:])   # an old ponder watcher
                    search_thread.start()    # must not fire across this swap

            elif cmd == "stop":
                if searching():
                    engine.stop()
                    search_thread.stop_evt.set()   # B-03: release the hold
                    search_thread.join(timeout=30)   # FI-27: a wedged C
                    if search_thread.is_alive():     # search must not brick
                        print("cuci: search thread failed to stop in 30s",
                              file=sys.stderr)       # the whole host slot
            elif cmd == "debug":                 # FI-45: spec conformance;
                dbg["on"] = (len(tokens) > 1     # gates the ebf channel
                             and tokens[1] == "on")
            elif cmd == "ponderhit":
                # FI-13e: the predicted move was played -- convert the
                # ponder search into a timed one. The time already spent
                # pondering was the OPPONENT'S (free); the budget runs from
                # NOW, enforced by a watcher that stops the search when the
                # budget expires -- or releases immediately if the search
                # already self-finished (mate break / depth cap) while
                # holding. v1 deviation (documented): the depth-mode ponder
                # search has no soft-stop machinery, so a ponderhit move
                # spends its full calculated budget instead of the P-35/
                # U-06 early-stop fraction.
                if (searching() and search_thread.ponder["active"]
                        and not search_thread.ponder["hit"]):
                    search_thread.ponder["hit"] = True
                    p = search_thread.ponder["params"]
                    pb = search_thread.ponder["board"]
                    if "movetime" in p:
                        pbudget = max(1, p["movetime"]) / 1000.0
                    elif "wtime" in p or "btime" in p:
                        my = p.get("wtime" if pb.turn else "btime", 0)
                        opp = p.get("btime" if pb.turn else "wtime", 0)
                        inc = p.get("winc" if pb.turn else "binc", 0)
                        pbudget = engine.clock_budget_ms(
                            pb, my, opp, inc,
                            overhead_ms=engine.move_overhead_ms,
                            movestogo=p.get("movestogo")) / 1000.0
                    else:
                        pbudget = None   # clockless go ponder: hold to stop
                        if ("infinite" not in p and any(
                                x in p for x in ("depth", "nodes", "mate"))):
                            pbudget = float("inf")   # the search's own limit
                                                     # ends it; then release
                    if pbudget is not None:
                        def _release(th=search_thread, budget=pbudget):
                            # HOST-01: apply the P-35/U-06 soft-stop that the
                            # depth-mode ponder search cannot apply itself. A
                            # ponderhit arrives with the search ALREADY warm --
                            # often with the same best move for several
                            # iterations -- and spending the whole fresh budget
                            # re-confirming that is the v1 deviation this
                            # closes. Same constants as cengine's ID loop, so
                            # a pondered move and a normal one stop on the same
                            # rule. Poll rather than one long wait: stability
                            # changes DURING the budget.
                            t0 = time.perf_counter()
                            while not th.holding.wait(timeout=0.02):
                                el = time.perf_counter() - t0
                                if el >= budget:
                                    break
                                soft = engine.soft_stop_frac
                                if soft is not None and engine.use_stability_time:
                                    if th.stab["changed"]:
                                        soft = engine.SOFT_STOP_UNSTABLE_FRAC
                                    elif (th.stab["iters"]
                                          >= engine.SOFT_STOP_STABLE_ITERS):
                                        soft = engine.SOFT_STOP_STABLE_FRAC
                                if soft is not None and el >= soft * budget:
                                    break
                            with swap_lock:    # FB-44: only stop the search
                                if search_thread is not th:   # this watcher
                                    return     # was armed for -- a newer go
                                engine.stop()  # owns the process-wide _abort
                                th.stop_evt.set()   # now, and stopping it
                        threading.Thread(           # would truncate a search
                            target=_release, daemon=True).start()   # that
                                                    # never asked to be timed
            elif cmd == "quit":
                if searching():
                    engine.stop()
                    search_thread.stop_evt.set()
                    search_thread.join()
                if hf_ring:                  # FI-45: saturation evidence for
                    out("info string hashfull trajectory (last "
                        f"{len(hf_ring)} moves): "
                        + " ".join(str(v) for v in hf_ring))   # the FI-20 gate
                break
        except Exception:
            err = traceback.format_exc().splitlines()[-1]
            out(f"info string error: {err}")
    else:
        # End of input without `quit` is a quit, as in Stockfish. The search
        # thread is a daemon, so returning here killed a running search
        # before it printed its bestmove (`go depth 12` piped in: nothing).
        if searching():
            engine.stop()
            search_thread.stop_evt.set()
            search_thread.join()


if __name__ == "__main__":
    main()
