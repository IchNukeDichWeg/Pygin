#!/usr/bin/env python3
"""
selftest.py -- one-command install health check.

    python3 selftest.py            # ~5 seconds, exit 0 = everything OK

Verifies the things that silently go wrong on a fresh clone / new machine:
python-chess present, both C libraries compiled and ABI-matched (a missing
or stale .so would otherwise drop the engine into a ~2x-slower pure-Python
fallback), move generation correct (perft spot check), the Python search
reproducing the canonical reference position node-for-node, the timed path
working, and the C search core (cengine) running a fixed-depth ladder to
depth 12 with pinned per-depth node+score values plus a 2s throughput
(NPS) probe. Also reports which Old Engine snapshots are ready for A/B
matches (missing snapshot .so files are built by ./setup.sh, not an error).

Exit code 0 = all checks pass, 1 = something failed (chainable:
``python3 selftest.py && python3 match.py ...``).

REF_NODES pins the reference search's exact node count. It is stable across
speed-only versions but changes when the SEARCH intentionally changes --
update it together with any confirmed search-behaviour change (the engine.py
docstring's version history records the current reference).
"""

import glob
import importlib.util
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

REF_FEN = "r3k2r/8/8/8/8/8/8/R2QK2R w KQkq - 0 1"
REF_DEPTH = 6
REF_MOVE = "h1h8"
REF_NODES = 2874          # update on confirmed search changes (see docstring)

# The reference node count pins the CONFIRMED (latest vN) search. A default-ON
# search feature that is still under A/B legitimately changes the tree, so a
# strict reference would false-FAIL a routine install check mid-experiment.
# Disable such toggles here so the reference tracks the confirmed baseline.
# When a feature's A/B confirms it into a version: remove it from this tuple
# AND re-measure REF_NODES with it on. (Time-policy toggles never appear here
# -- they don't change fixed-depth node counts.)
BASELINE_OFF = ()   # (none pending; P-42 was here, A/B'd -16.4 and reverted)

_failed = []


# Colour, so a 1,400-line run is readable at a glance: the whole PASS line
# green, the whole FAIL line red, and the verdict block the same. Guarded on
# isatty for the same reason the progress bars are -- redirected to a file or
# piped into grep, raw escape codes are noise, and CI logs keep them forever.
# NO_COLOR is honoured (https://no-color.org) so it can be turned off without
# an edit.
_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
_GREEN, _RED, _YELLOW, _OFF = (
    ("\033[32m", "\033[31m", "\033[33m", "\033[0m") if _COLOR else ("",) * 4)


def _paint(text, colour):
    return f"{colour}{text}{_OFF}" if _COLOR else text


def skip(text):
    """A skipped check is neither pass nor fail -- yellow, and never counted."""
    print(_paint(f"  skip  {text}", _YELLOW))


def check(label, ok, detail=""):
    line = f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else "")
    print(_paint(line, _GREEN if ok else _RED))
    if not ok:
        _failed.append(label)
    return ok


print("== Pygin selftest ==\n")

# --- 1. Python + dependencies ------------------------------------------ #
print(f"python {sys.version.split()[0]}")
try:
    import chess
    check("python-chess importable", True, f"v{chess.__version__}")
except ImportError:
    check("python-chess importable", False, "pip install -r requirements.txt")
    print("\n== FAILED (cannot continue without python-chess) ==")
    sys.exit(1)

# --- 2. engine import: .so loading + ABI handshake ---------------------- #
# engine.py performs the ABI handshake itself at import; a missing/stale
# eval_c.so leaves _USE_C_EVAL False (loud stderr warning, Python fallback).
import engine  # noqa: E402

check("eval_c.so loaded (C eval active)", engine._USE_C_EVAL,
      "rebuild: python3 scripts/eval_build.py" if not engine._USE_C_EVAL else
      f"ABI {engine._eval_lib.abi_version()}")
check("movegen.so loaded (C movegen active)", engine._USE_C_MOVEGEN,
      "rebuild: python3 scripts/movegen_build.py" if not engine._USE_C_MOVEGEN else "")

# --- 3. move generation correct (perft spot check via perft.py) --------- #
r = subprocess.run([sys.executable, os.path.join("testing", "perft.py")],
                   capture_output=True, text=True)
check("perft quick suite", r.returncode == 0,
      "run `python3 testing/perft.py` to see the failing position" if r.returncode else "all positions exact")

# --- 4. reference search: node-exact + correct move --------------------- #
random.seed(42)
e = engine.Engine()
e.use_book = False
e.use_tb = False
e.smp_workers = 1
for _tog in BASELINE_OFF:          # pin the reference to the confirmed search
    setattr(e, _tog, False)
mv = e.get_best_move(chess.Board(REF_FEN), REF_DEPTH)
check("reference search move", str(mv) == REF_MOVE, f"{mv} (expected {REF_MOVE})")
check("reference search node-exact", e.nodes_searched == REF_NODES,
      f"{e.nodes_searched:,} nodes (expected {REF_NODES:,}; see REF_NODES note)")

# --- 4b. engine.py Chess960: incremental Zobrist + accumulator ---------- #
# The Python engine's 960 castle (king takes own rook) has its own branch in
# _zob_delta and _move_delta, and nothing else reaches them: perft counts
# moves, the reference search is standard chess. Every move of castling-biased
# 960 playouts is made and unmade against the from-scratch oracles. Deleting
# the rook terms fails it: 53 bad of 32,482 in _zob_delta, 58 in _move_delta.
if engine._USE_C_MOVEGEN:
    e960 = engine.Engine()
    rng960 = random.Random(960)
    py960_bad, py960_n, py960_castles = [], 0, 0
    try:
        engine._mg_lib.set_chess960(1)
        for _g in range(40):
            bd = chess.Board.from_chess960_pos(rng960.randrange(960))
            for _p in range(30):
                if bd.is_game_over():
                    break
                mvs, raws = engine._c_legal_moves(bd)
                if mvs is None:                       # in check: no castles
                    bd.push(rng960.choice(list(bd.legal_moves)))
                    continue
                e960._acc = list(e960._compute_acc(bd))
                e960._zob = e960._compute_zobrist(bd)
                e960._acc_stack, e960._zob_stack = [], []
                for m, raw in zip(mvs, raws):
                    e960._make_zob(bd, m, raw)
                    py960_n += 1
                    if (e960._zob != e960._compute_zobrist(bd)
                            or list(e960._acc) != list(e960._compute_acc(bd))):
                        py960_bad.append(f"{m.uci()} from {bd.root().fen()}")
                    e960._unmake_zob(bd)
                cm = [m for m in mvs if bd.is_castling(m)]
                py960_castles += len(cm)
                bd.push(rng960.choice(cm) if cm and rng960.random() < 0.7
                        else rng960.choice(mvs))
    finally:
        engine._mg_lib.set_chess960(0)
    check("engine.py Chess960: incremental Zobrist + accumulator exact",
          not py960_bad and py960_castles > 30,
          f"{py960_n:,} make/unmakes, {py960_castles} castles"
          if not py960_bad else f"{len(py960_bad)} bad, e.g. {py960_bad[0]}")

# --- 5. timed path (time_manager + soft-stop machinery) ------------------ #
# FB-58: this header claimed coverage the suite did not have -- until
# 2026-07-26, calculate_move_time had NO assertion anywhere in the tree, while
# every timed campaign, every SPRT confirm and the whole PM-01 premove chain
# stand on it. The table below is the deliverable, not a formality.
from time_manager import calculate_move_time as _cmt              # noqa: E402
_tm_board = chess.Board()
_tm_bad = []
# (label, my_ms, opp_ms, inc_ms, movestogo)
_TM_CASES = [
    ("classical 40/90+30", 90 * 60_000, 90 * 60_000, 30_000, 40),
    ("campaign 50+0.20",   50_000,      50_000,      200,     None),
    ("bullet 60+0",        60_000,      60_000,      0,       None),
    ("increment-only 1+2", 1_000,       60_000,      2_000,   None),
    ("low-time panic",     300,         30_000,      0,       None),
    ("movestogo 5",        30_000,      30_000,      0,       5),
]
_tm_budgets = {}
for _lbl, _my, _opp, _inc, _mtg in _TM_CASES:
    _b = _cmt(_tm_board, _my, _opp, _inc, movestogo=_mtg)
    _tm_budgets[_lbl] = _b
    if _b <= 0:
        _tm_bad.append(f"{_lbl}: non-positive budget {_b}")
    # NEVER spend more than the clock we actually have.
    if _b > _my:
        _tm_bad.append(f"{_lbl}: budget {_b:.0f} > clock {_my}")
# Monotonic in remaining time: more clock must never mean less thinking.
_mono = [_cmt(_tm_board, ms, 60_000, 0) for ms in
         (1_000, 5_000, 20_000, 60_000, 300_000)]
if any(b < a - 1e-9 for a, b in zip(_mono, _mono[1:])):
    _tm_bad.append(f"not monotonic in remaining time: "
                   + " ".join(f"{v:.0f}" for v in _mono))
check("FB-58: calculate_move_time budgets are sane and monotonic",
      not _tm_bad,
      "; ".join(_tm_bad) if _tm_bad else
      f"50+0.20 -> {_tm_budgets['campaign 50+0.20']:.0f} ms, "
      f"panic(300ms) -> {_tm_budgets['low-time panic']:.0f} ms, "
      f"monotonic over 1s..300s")

# CLOCK_V2: the engine's own clock rule, which matches and cuci.py both ask.
# Checked on a bare instance, so no search state is built here.
import cengine as _ce_clk                                         # noqa: E402
_ck = _ce_clk.Engine.__new__(_ce_clk.Engine)
_ck_bad = []
for _my, _opp, _inc, _mtg in [c[1:] for c in _TM_CASES] + [(41, 9_000, 100, None)]:
    _ck.CLOCK_V2 = False
    if _ck.clock_budget_ms(_tm_board, _my, _opp, _inc, movestogo=_mtg) != _cmt(
            _tm_board, _my, _opp, _inc, movestogo=_mtg):
        _ck_bad.append(f"CLOCK_V2 off is not the old rule at {_my} ms")
    _ck.CLOCK_V2 = True
    _b = _ck.clock_budget_ms(_tm_board, _my, _opp, _inc, movestogo=_mtg)
    if not 0 < _b <= _my - 40 + 1e-9:
        _ck_bad.append(f"budget {_b:.1f} ms on a clock of {_my} ms")
    if (_mtg or not _inc) and _b != _cmt(_tm_board, _my, _opp, _inc,
                                         movestogo=_mtg):
        _ck_bad.append("movestogo or no increment: not the old rule")
_mono = [_ck.clock_budget_ms(_tm_board, ms, 60_000, 500) for ms in
         (100, 1_000, 5_000, 20_000, 60_000, 300_000)]
if _mono != sorted(_mono):
    _ck_bad.append("not monotonic in remaining time")
# The hook a match calls must read the mover's own clock and increment.
_ck.get_best_move_timed = lambda board, sec, depth: sec * 1000.0
_ck_black = chess.Board()
_ck_black.push_san("e4")
for _ckb, _own in ((_tm_board, (50_000, 9_000, 500)),
                   (_ck_black, (9_000, 50_000, 100))):
    _got = _ck.get_best_move_clock(_ckb, 50_000, 9_000, 500, 100)
    if abs(_got - _ck.clock_budget_ms(_ckb, *_own)) > 1e-6:
        _ck_bad.append("get_best_move_clock reads the wrong side's clock")
check("CLOCK_V2: inside the clock, monotonic, off = the old rule",
      not _ck_bad, "; ".join(_ck_bad) if _ck_bad else
      f"50+0.5 opening move -> {_ck.clock_budget_ms(_tm_board, 50_000, 50_000, 500):.0f} ms")

# CLOCK_FACTORS: a hard limit over the budget, inside the clock, and only where
# CLOCK_V2 rules. The stop itself runs on scripted iterations and a scripted
# clock (each ends 1.2 times as late as the one before, like a real search), so
# nothing here depends on the speed of the machine.
_ck_bad = []
_ck.soft_stop_frac = 0.55
for _on in (False, True):
    _ck.CLOCK_FACTORS = _on
    for _my, _opp, _inc, _mtg in [c[1:] for c in _TM_CASES] + [(41, 9_000, 100, None)]:
        _b = _ck.clock_budget_ms(_tm_board, _my, _opp, _inc, movestogo=_mtg)
        _h = _ck.clock_hard_s(_b, _my, _inc, movestogo=_mtg)
        if bool(not _on or not _inc or _mtg) != (_h is None):
            _ck_bad.append(f"hard limit {_h} at {_my}+{_inc}, on={_on}")
        if _h is not None and not _b - 1e-6 <= 1000 * _h <= max(_b, _my - 40) + 1e-6:
            _ck_bad.append(f"hard limit {_h} s, budget {_b} ms, clock {_my} ms")


def _clock_run(on, script, budget, hard, share=-1.0):
    """Seconds used by a search whose iterations return `script`, with the best
    move at `share` of the root nodes (-1: unknown). Also checks the deadline
    the C core gets: the hard limit when there is one, else the budget."""
    en = _ce_clk.Engine()
    en.use_book = en.use_tb = False
    en.CLOCK_FACTORS = on
    now, step = [0.0], iter(script)
    keep = _ce_clk.time

    class _T:                                  # the module's clock, scripted
        perf_counter = staticmethod(lambda: now[0])
        def __getattr__(self, n):
            return getattr(keep, n)

    def _iter(bargs, depth, best_key, prev, hmc):
        uci, score = next(step)
        now[0] = 0.001 * 1.2 ** depth
        m = chess.Move.from_uci(uci)
        return m.from_square | m.to_square << 6, score, 1000 * depth, 1, False, -30000
    lib, armed = en._lib, []

    class _L:                                  # the C core, two calls scripted
        def __getattr__(self, n):
            return getattr(lib, n)
        def cs_root_node_frac(self, key):
            return share
        def cs_search_begin(self, arr, n, limit):
            armed.append(limit)
            return lib.cs_search_begin(arr, n, limit)
    en._lib = _L()
    en._root_aspiration = _iter
    _ce_clk.time = _T()
    try:
        en.get_best_move_timed(chess.Board(), budget, 60, hard)
    finally:
        _ce_clk.time = keep
        en._lib = lib
    if armed[0] != (hard or budget):
        _ck_bad.append(f"C deadline {armed[0]}, not {hard or budget}")
    return round(now[0], 2)


_calm = [("e2e4", 20)] * 60
_wild = [(("e2e4", "d2d4")[i % 2], 20 - 30 * i) for i in range(60)]
_t = [_clock_run(False, _calm, 1.0, None), _clock_run(False, _wild, 1.0, None),
      _clock_run(True, _calm, 1.0, 2.2), _clock_run(True, _wild, 1.0, 2.2)]
if not (_t[2] < _t[0] < _t[1] <= 1.0 < _t[3] <= 2.2 * 1.2):
    _ck_bad.append("times out of order")
_n = [_clock_run(True, _calm, 1.0, 2.2, s) for s in (0.95, 0.1)]
if not _n[0] < _t[2] < _n[1]:                  # a clear best move is played sooner
    _ck_bad.append(f"node share 95% / 10%: {_n} s")
_ck.CLOCK_FACTORS = False
check("CLOCK_FACTORS: limits inside the clock, calm moves shorter, hard ones longer",
      not _ck_bad, "; ".join(_ck_bad + [str(_t)]) if _ck_bad else
      f"budget 1 s: calm {_t[0]} -> {_t[2]} s, hard {_t[1]} -> {_t[3]} s")

random.seed(42)
e2 = engine.Engine()
e2.use_book = False
e2.use_tb = False
e2.smp_workers = 1
t0 = time.perf_counter()
mv2 = e2.get_best_move_timed(chess.Board(), 1.0, max_depth=30)
dt = time.perf_counter() - t0
check("timed search returns in budget", mv2 is not None and dt < 2.0,
      f"depth {e2.last_depth} in {dt:.2f}s")

# --- 5b. C search core: fixed-depth ladder to depth 12 ------------------- #
# The whole cengine chain (csearch.so + ABI + eval params synced from
# engine.py) exercised as a real search, one iterative-deepening run per
# depth from a quiet middlegame position. The TT is reset COLD before each
# depth so the fixed-depth node count is reproducible (the process-global C
# TT is kept warm in normal play, which makes counts history-dependent).
#
# CE_LADDER pins (nodes, score) per depth for the CONFIRMED C search. Both
# are deterministic (integer eval, single thread, no root randomness) on ONE
# machine. Re-measure the whole table on any confirmed C-SEARCH change (same
# contract as REF_NODES) -- print it and paste back.
#
# THE PINS ARE MAC-ONLY. They are NOT machine-independent, which this comment
# claimed until 2026-08-05. setup.sh builds with -mcpu=native on arm64 and
# -march=native on x86, so float contraction in the HCE differs between hosts
# and a handful of near-equal orderings tie-break the other way. Measured
# drift on rented x86 servers, HCE era: +10 nodes at d10+ on the Intel Gold
# 6330, +6 at d14 (and +20 on the bench signature) on a 2x EPYC 7443, scores
# identical in both cases.
#
# SINCE THE NET IS ARMED (v58+) THE DRIFT IS NO LONGER SMALL. 2026-09-10, 2x
# EPYC 7443 at ff90148: exact through d7, -5 nodes at d8, then SCORES differ
# from d10 (d13 944,062 nodes against 1,328,657); the retained-TT pin reads
# 3,153,013 against the v12-era 2,479,366 and the fortress 4 against 0. That
# pin has since moved with the v14 net; the SHAPE is what this note is about.
# The net is NOT
# the cause -- NNUE/verify_c.py forward on the shipped v12 net gives 0
# mismatches in 5,000 positions on that box, same as here -- so it is floating
# point in the C search (the LMR log() table, HCE contraction), which the lazy
# NNUE threshold turns from a centipawn into a different eval at some nodes.
#
# So on a rented box these pins are NOT a regression detector, and a FAIL here
# is expected. What proves a server sound is ab_open1.sh's preflight A (both
# arms build the identical core) plus the verify_c forward gate (net kernel
# exact). An A/B stays valid: both arms share the core and its rounding. NEVER
# re-pin the table to a server -- that silently moves the reference off the
# machine every prior verdict was measured on. On the Mac, a score change or a
# drift of more than a few dozen nodes IS a real regression.
# The best move is printed and legality-checked but NOT pinned: near-equal
# quiet developing moves flip between depths without being a regression.
# Skipped (not failed) if csearch.c is absent (pre-phase-3 checkouts).
CE_LADDER_FEN = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 3"
CE_LADDER = {
    1: (86, 95),
    2: (176, 95),
    3: (807, 78),
    4: (1806, 105),
    5: (4068, 87),
    6: (5065, 113),
    7: (8045, 46),
    8: (11674, 89),
    9: (32436, 72),
    10: (52400, 107),
    11: (89589, 66),
    12: (141067, 63),
    13: (252701, 60),
    14: (303297, 66),
}
if os.path.exists("csearch.c"):
    try:
        import cengine  # noqa: E402
        # Outpost: NULL, OFF (A/B vs v37 2026-07-10: -0.90 +/-6.8) -- the
        # default already reproduces v37; belt-and-braces pin.
        cengine.Engine.USE_OUTPOST = False
        # TT_BITS: CONFIRMED into v47 at 23 (192 MB, +3.16 +/-6.8 @10k vs Old
        # Engine/46 -- the 96->192 MB increment; monotonic-low-risk lever,
        # net-positive at full load, RAM free). Diminishing (+5.94 then
        # +3.16) so memory-scaling CLOSES here -- no 24 probe. The CE_LADDER
        # above is the 23-bit measurement; 23 is the shipped default so this
        # pin is belt-and-braces. MultiPV (abi 10) is node-exact off (empty
        # exclusion list), so it needs no pin.
        cengine.Engine.TT_BITS = 23
        # CB-01 correctness batch: CONFIRMED into v38 (+1.36 null KEPT as
        # correctness), default ON -- part of the pinned reference search.
        # CB-02 correctness batch #4: CONFIRMED into v41 (-2.88 null KEPT
        # as correctness -- 50-move in qsearch, verified null, null-store
        # policy, fail-high adoption), default ON -- part of the pinned
        # reference search above.
        # CW-01 cannot-win eval clamp: CONFIRMED into v42 (+3.27 null KEPT
        # as correctness -- the eval no longer favors sides that cannot
        # force mate), default ON. The ladder is UNCHANGED by it (the clamp
        # cannot fire from this FEN's trees -- both sides keep pawns), so
        # the v41 pins carry over verbatim.
        # NV-01 verification isolation: RESOLVED into v43 (+5.18 vs Old
        # Engine/42, removal direction -- two independent reads priced
        # CB-02's deep-null verification at ~3-5 Elo of nodes-to-depth
        # cost, so v43 DROPS it; NULL_VERIFY=False is the confirmed
        # default, True = v42's verifying search).
        ce = cengine.Engine()
        ce.use_book = False
        ce.use_tb = False
        ce.smp_workers = 1
        # P-43 single-reply extension is DORMANT (default OFF after the 20k
        # A/B read kept-marginal +3.5); the default already reproduces v34,
        # so this pin is belt-and-braces against a future default flip.
        try:
            ce._lib.set_single_reply(0)
        except AttributeError:
            pass                       # pre-P-43 csearch.so: no such toggle
        # P-04 improving flag: ON since v68 (fixed for the net 13.12.2026,
        # confirmed inside the combined v68 run, +90.45 +/- 4.2 vs v67);
        # pinned to the shipped default.
        try:
            ce._lib.set_improving(1)
        except AttributeError:
            pass                       # pre-P-04 csearch.so: no such toggle
        # P-44 qsearch TT probe: CONFIRMED into v35 (+8.06 isolation A/B),
        # default ON -- part of the pinned reference search above.
        # P-23 staged ordering: CONFIRMED into v36 (+24.67 A/B vs v35),
        # default ON -- part of the pinned reference search above.
        # CONT_HIST (continuation history; Q-01's dead NULL vs v36 was
        # -0.87 +/-6.8, re-added 08.12.2026): ON since v68 (confirmed with
        # LMR_CHIST, +6.95 +/- 4.1, and inside the combined v68 run); pinned
        # to the shipped default.
        try:
            ce._lib.set_cont_hist(1)
        except AttributeError:
            pass                       # pre-Q-01 csearch.so: no such toggle
        try:
            ce._lib.set_pawn_hist(0)   # PAWN_HIST: default OFF, same pin
        except AttributeError:
            pass                       # pre-abi-49 csearch.so
        try:
            ce._lib.set_qs_nnue(1)     # QS_NNUE: ON since v69, pinned
        except AttributeError:
            pass                       # pre-abi-50 csearch.so
        try:
            ce._lib.set_capt_hist(0)   # CAPT_HIST: default OFF, same pin
        except AttributeError:
            pass                       # pre-abi-51 csearch.so
        try:
            ce._lib.set_rfp_blend(0)   # RFP_BLEND: default OFF, same pin
        except AttributeError:
            pass                       # pre-abi-52 csearch.so
        try:
            ce._lib.set_fh_blend(0)    # FH_BLEND: default OFF, same pin
        except AttributeError:
            pass                       # pre-abi-53 csearch.so
        try:
            ce._lib.set_nmp_cut(0)     # NMP_CUT: default OFF, same pin
        except AttributeError:
            pass                       # pre-abi-54 csearch.so
        try:
            ce._lib.set_hindsight(0)   # HINDSIGHT: default OFF, same pin
        except AttributeError:
            pass                       # pre-abi-55 csearch.so
        try:
            ce._lib.set_singular_ext(1)   # SINGULAR_EXT: ON since v68
        except AttributeError:
            pass                       # pre-abi-58 csearch.so
        try:
            ce._lib.set_se_double(0)   # SE_DOUBLE: default OFF
        except AttributeError:
            pass                       # pre-abi-59 csearch.so
        try:
            ce._lib.set_lmr_chist(1)   # LMR_CHIST: ON since v68
        except AttributeError:
            pass                       # pre-abi-61 csearch.so
        try:
            ce._lib.set_prior_cm(0)    # PRIOR_CM: default OFF
        except AttributeError:
            pass                       # pre-abi-62 csearch.so
        # EP-01 FIDE-exact ep hashing: CONFIRMED into v40 (+4.31 null KEPT as
        # correctness -- repetition detection now matches the FIDE arbiter),
        # default ON -- part of the pinned reference search above.
        # FI-08/Q-03 qsearch eviction guard: DORMANT (dead null +0.14
        # +/-6.8 @10k vs Old Engine/40, 2026-07-11; default -1 = off = v40
        # rule). The cold ladder never saw it either way (post-reset
        # old-gen entries are zeroed depth-0 slots).
        # FI-04 history-LMR is DORMANT (+2.15 null @10k vs Old Engine/43,
        # 2026-07-12; the finer-quiet-signal vein is 0-for-3); the default
        # already reproduces v43, so this pin is belt-and-braces.
        try:
            ce._lib.set_lmr_hist(0)
        except AttributeError:
            pass                       # pre-FI-04 csearch.so
        # FI-26a TT prefetch: CONFIRMED into v44 (+13.31 +/-6.8 @10k vs Old
        # Engine/43, 2026-07-12) -- NODE-IDENTICAL, the v43 pins carried
        # over verbatim.
        # FI-25 TT-value pruning-eval sharpener: CONFIRMED into v45 (+13.52
        # +/-6.8 @10k vs Old Engine/44, 2026-07-12), default ON -- part of
        # the pinned reference search above (ladder re-measured with it).
        # FI-18 SEE pruning of losing captures is DORMANT (-1.25 null @10k
        # vs Old Engine/45, 2026-07-13; not correctness => default False,
        # mechanism kept); the default already reproduces v45, so this pin
        # is belt-and-braces.
        try:
            ce._lib.set_see_prune(0)
        except AttributeError:
            pass                       # pre-FI-18 csearch.so
        # FI-23 history-driven quiet pruning is REJECTED (twenty-first
        # campaign vs Old Engine/47, 2026-07-16: -5.23 +/-7.1, SPRT ACCEPT
        # H0 -- a real negative; HIST_PRUNE=0, dormant, do-not-retry at this
        # TC; shallow-prune vein 0-for-2 with FI-18); the default already
        # reproduces v47, so this pin is belt-and-braces.
        try:
            ce._lib.set_hist_prune(0)
        except AttributeError:
            pass                       # pre-FI-23 csearch.so
        # FI-30 qsearch TT-quality batch: CONFIRMED into v48 2026-07-16
        # (+4.73 +/-3.19 pooled @21,605 games vs Old Engine/47, GSPRT[0,4]
        # LLR +3.475 ACCEPT -- the C era's first sequential-test accept).
        # ON is the shipped default; pinned 1 so the v48 ladder below
        # survives any future re-toggle experiment (load-bearing).
        try:
            ce._lib.set_qs_tt_sharpen(1)
            ce._lib.set_qs_keep_move(1)
        except AttributeError:
            pass                       # pre-FI-30 csearch.so
        # FI-29 cuckoo upcoming-repetition: KEPT-ON-NULL into v49
        # 2026-07-17 (+0.97 +/-6.8 @10k vs Old Engine/48, GSPRT LLR -0.19
        # -- the sixth correctness release of its class). ON is the
        # shipped default; pinned 1 so the v49 ladder below survives any
        # future re-toggle experiment (load-bearing).
        try:
            ce._lib.set_cycle(1)
        except AttributeError:
            pass                       # pre-FI-29 csearch.so
        # FI-50/51/52 qsearch-TT batch: NULL (twenty-fourth campaign vs Old
        # Engine/49, 2026-07-18: -0.28 +/-6.8 @10k, LLR -0.797 flat -- not
        # correctness-class => reverted to dormant, mechanisms kept). The
        # defaults already reproduce v49, so these pins are belt-and-braces.
        try:
            ce._lib.set_qs_beta_narrow(0)
            ce._lib.set_qs_ttm_exempt(0)
            ce._lib.set_qs_chk_d1(0)
        except AttributeError:
            pass                       # pre-FI-50/51/52 csearch.so
        # FI-48 flag-aware TT replacement: CLOSED AS DEAD GATE 2026-07-18
        # pre-A/B (instrumented engagement ~0.001% of nodes at both levels;
        # the probe-side EXACT cutoff structurally prevents the guarded
        # overwrites). Default is 0, so this pin is belt-and-braces.
        try:
            ce._lib.set_tt_keep_exact(0)
        except AttributeError:
            pass                       # pre-FI-48 csearch.so
        # FI-49 fail-high depth tightening: REJECTED (twenty-fifth campaign
        # vs Old Engine/49, 2026-07-18: -3.65 +/-6.8 @10k, LLR -2.403
        # reject-lean -- the +28% node cost never paid; dormant,
        # do-not-retry at this TC). Default False, so this pin is
        # belt-and-braces.
        try:
            ce._lib.set_tt_fh_tight(0)
        except AttributeError:
            pass                       # pre-FI-49 csearch.so
        # FI-53/FI-54 store/probe pair: KEPT-ON-NULL into v50 2026-07-18
        # (+1.60 +/-6.8 @10k vs Old Engine/49, GSPRT LLR +0.117 -- the
        # seventh+eighth correctness releases of the class). ON is the
        # shipped default; pinned 1 so the v50 ladder below survives any
        # future re-toggle experiment (load-bearing).
        try:
            ce._lib.set_tt_r50(1)
            ce._lib.set_term_store(1)
            ce._lib.set_tt_mate_cut(1)
        except AttributeError:
            pass                       # pre-FI-53/54 csearch.so
        # FI-56 root LMR: CONFIRMED into v51 2026-07-18 (pooled +11.12
        # +/-5.3 @9,343 games vs Old Engine/50, pooled GSPRT[0,4] LLR
        # +4.549 -- the C era's second SPRT accept). ON is the shipped
        # default; pinned 1 so the v51 ladder below survives any future
        # re-toggle experiment (load-bearing).
        try:
            ce._lib.set_root_lmr(1)
        except AttributeError:
            pass                       # pre-FI-56 csearch.so
        # FI-55 IIR weak-evidence trigger: SCREEN-KILLED 2026-07-19
        # (-9.04 +/-15.2 @2k vs Old Engine/51 -- negative lean on a +0-2
        # prior, no 10k spent; matetrack's +100-mate read did not predict
        # Elo). Default False, so this pin is belt-and-braces.
        try:
            ce._lib.set_iir_weak(0)
        except AttributeError:
            pass                       # pre-FI-55 csearch.so
        # FI-64 badcap LMR: SCREEN-KILLED 2026-07-21 (-10.95 +/-15.3 @2k
        # nodes@2M vs Old Engine/51; GCloud timed screen had read +2.78 --
        # combined null-to-negative, no 10k spent). Default False, so this
        # pin is belt-and-braces.
        try:
            ce._lib.set_lmr_badcap(0)
        except AttributeError:
            pass                       # pre-FI-64 csearch.so
        # Since v72 the ladder leaves the tuned constants alone (null move,
        # LMR_DIV, SINGEXT_MARGIN, CORR_FULL): it used to force the values of
        # v51 and v68, so it did not pin the engine that ships.
        # FI-24a/b null refinement batch: CONFIRMED into v52 2026-07-21
        # (pooled +6.63 +/-4.5 @12,000 games vs Old Engine/51, pooled
        # GSPRT[0,4] LLR +4.533 ACCEPT -- the third SPRT accept). ON is
        # the shipped default; pinned 1 so the v52 ladder below survives
        # any future re-toggle experiment (load-bearing).
        try:
            ce._lib.set_null_nodouble(1)
            ce._lib.set_null_evalr(1)
        except AttributeError:
            pass                       # pre-FI-24ab csearch.so
        # FI-12 history persistence: ARMED CANDIDATE 2026-07-22, not yet
        # confirmed. LOAD-BEARING -- cengine's class default carries the
        # armed value for match play, so the ladder must force it OFF or it
        # measures the candidate instead of v53. Re-pin CE_LADDER only if
        # FI-12 is CONFIRMED.
        try:
            ce._lib.set_hist_keep(0)
        except AttributeError:
            pass                       # pre-FI-12 csearch.so
        # FI-63 quiet check-evasion cap: CLOSED AS DEAD GATE 2026-07-21
        # pre-A/B (harmful at cap 2 -- +10.5% nodes + matetrack -18 mates;
        # vacuous at cap>=3). Default 0, so this pin is belt-and-braces.
        try:
            ce._lib.set_qs_evasion_cap(0)
        except AttributeError:
            pass                       # pre-FI-63 csearch.so
        # P-33 singular extensions: CLOSED 2026-07-21 pre-A/B on two
        # independent matetrack failures (-34 found mates both times, with
        # and without an independent extension budget). Default False, so
        # this pin is belt-and-braces.
        try:
            ce._lib.set_singular(0)
        except AttributeError:
            pass                       # pre-P-33 csearch.so
        # FI-59/FI-60 ordering-history batch: FI-59 SCREEN-KILLED
        # 2026-07-21 (-5.21 pooled @2k, no tranche spent); FI-60 parked
        # pre-arm (+27.3% nodes). Both default False -- belt-and-braces.
        try:
            ce._lib.set_killer_inherit(0)
            ce._lib.set_quiet_malus_all(0)
        except AttributeError:
            pass                       # pre-FI-59/60 csearch.so
        # FI-06 root-move ordering is DORMANT (+2.26 null @10k vs Old
        # Engine/45, 2026-07-13 -- positive lean but CI covers zero, not
        # correctness); the default already reproduces v45, so this pin is
        # belt-and-braces.
        try:
            ce._lib.set_root_order(0)
        except AttributeError:
            pass                       # pre-FI-06 csearch.so
        # PV-02 exact PV: CONFIRMED into v37 (+0.17 null = free correctness),
        # default ON -- part of the pinned reference search above.
        print("\nC core ladder (cold TT per depth):")
        ok_all, mv_final = True, None
        recompute = "--recompute-ladder" in sys.argv   # FI-45: paste-ready
        rows = []                                      # re-pin output
        for d in range(1, 15):
            ce.new_game()                  # wipes the correction history too (v72)
            ce._lib.cs_tt_reset()          # cold TT => reproducible count
            mv_final = ce.get_best_move(chess.Board(CE_LADDER_FEN), d)
            n, sc = ce.nodes_searched, ce.last_score
            exp = CE_LADDER.get(d)
            match = exp is not None and (n, sc) == exp
            ok_all = ok_all and match and mv_final in chess.Board(CE_LADDER_FEN).legal_moves
            flag = "  " if match else "!!"
            exp_s = "" if match else f"  != expected {exp}"
            print(f"  {flag} d{d:2d}  {str(mv_final):6s} score={sc:6d} "
                  f"nodes={n:>7,}{exp_s}")
            rows.append((d, n, sc))
        if recompute:
            # FI-45: every confirm re-pins the ladder by hand -- print the
            # block paste-ready instead. NOTE: values reflect the CURRENT
            # pin set above; only paste after a CONFIRMED tree change.
            print("\n# paste into CE_LADDER (selftest.py):")
            print("CE_LADDER = {")
            for d, n, sc in rows:
                print(f"    {d}: ({n}, {sc}),")
            print("}")
        check("C core ladder to depth 14 (nodes+score pinned)", ok_all,
              "search reached d14, all values match CE_LADDER"
              if ok_all else "a value changed -- confirmed C-search change? "
              "re-measure CE_LADDER; else regression")

        # --- 5b-tt. retained-TT pin: the ONLY check that sees a TT
        # REPLACEMENT rule ------------------------------------------------ #
        # Every check above resets the table (`cs_tt_reset()` per depth, and
        # the ladder comment says so out loud: "cold TT => reproducible
        # count"). A victim rule only ever runs when the table is FULL and
        # carried across moves, so from a cold table its code never executes
        # and the ladder, the bench signature and REF_NODES are all
        # structurally blind to it. That blindness shipped a rejected change:
        # the b05 FI-115 completion (bd101fd + 7c490f0) measured H0 at
        # LLR -5.98, was never reverted, and rode into v62 with bench
        # (1,203,792) and kiwipete d12 (670,778) IDENTICAL on both cores.
        # Playing a game with the table kept is what exposes it.
        #
        # Re-pin on any confirmed change to a TT store/replacement path, and
        # NOWHERE ELSE -- like CE_LADDER this is Mac-only, and a moved value
        # with no such change in the diff is the regression this exists for.
        # Old Engine/62 (the b05 core) reads 3,294,864 here; v61's core and
        # HEAD both read the pinned value.
        TT_RETAINED_NODES = 885_079
        # Measured with FI-38 OFF: this pin guards the TT store/replacement
        # path, and since K=50 became the default (2026-09-11) the shipped tree
        # reads 2,840,988 here. Isolating keeps the number the snapshot docs
        # quote and keeps the pin about the TT rule, not the SEE prune.
        # Re-pinned 2,197,716 -> 2,625,805 for v66's E-05 tempo default (+15),
        # which moves every searched tree, and 2,625,805 -> 1,908,847 for the
        # v68 defaults (SINGULAR_EXT, CONT_HIST, LMR_CHIST, IMPROVING), and
        # 1,908,847 -> 1,817,876 for v69's QS_NNUE default, and 1,817,876 ->
        # 2,825,682 for the v70 defaults (THREAT_HIST, TT_EVAL_EARLY, whose
        # eval-only stores are a TT store path, QS_LAZY_NNUE, no check ext),
        # and 2,825,682 -> 1,368,020 for the v71 defaults (v17 net, LMP_FORMULA,
        # TT_CUT_BONUS, KILLER_CLEAR, the tuned margins), and 1,368,020 ->
        # 885,079 for the v72 defaults (v18 net, history bonus, correction
        # history, TT_KEEP_MOVE, two tunes).
        ce._lib.set_see_scaled(0)
        ce._lib.set_tt_bits(19)            # 12 MiB: real replacement pressure
        ce.new_game(); ce._lib.cs_tt_reset()
        _b, _tot = chess.Board(), 0
        for _ in range(28):
            _b.push(ce.get_best_move(_b, 10))
            _tot += ce.nodes_searched
        ce._lib.set_tt_bits(int(ce.TT_BITS))   # restore, and it re-callocs
        ce._lib.set_see_scaled(int(getattr(ce, "SEE_SCALED_K", 0)))
        ce._lib.cs_tt_reset()
        print(f"\nC core retained-TT probe (28 plies, d10, 12 MiB kept): "
              f"{_tot:,} nodes")
        check("C core TT replacement rule pinned (retained-TT probe)",
              _tot == TT_RETAINED_NODES,
              f"{_tot:,} nodes"
              + ("" if _tot == TT_RETAINED_NODES else
                 f" != pinned {TT_RETAINED_NODES:,} -- a TT store/replacement "
                 "path changed; confirmed? re-pin. else regression"))

        # --- 5b-see. FI-38 engagement pin ------------------------------ #
        # K=0 is proven node-exact by every pin above: the ladder, bench and
        # retained-TT all run with it off. This proves the switch ENGAGES --
        # a build whose set_see_scaled is a silent no-op would pass all of
        # them and screen a null. K=25 kiwipete d12 reads 83,431 here (every
        # pin starts from a new game since v72; before that the history of the checks
        # above carried in: 159,218 on v71, 325,488 on v70, 356,670 on v69, 294,216 on v68, 353,215 on v67, 294,962 before
        # v66's tempo); in a
        # fresh process it reads 249,734 against 371,398 off (v15 net, 2026-10-14).
        _KIWI = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
        ce._lib.set_see_scaled(25)
        ce.new_game(); ce._lib.cs_tt_reset()
        ce.get_best_move(chess.Board(_KIWI), 12)
        _see_n = ce.nodes_searched
        ce._lib.set_see_scaled(int(getattr(ce, "SEE_SCALED_K", 0)))
        ce._lib.cs_tt_reset()
        check("FI-38 SEE_SCALED_K engages (K=25 kiwipete d12)",
              _see_n == 83_431,
              f"{_see_n:,} nodes" + ("" if _see_n == 83_431 else
                  " != 83,431 -- the setter did not engage, or the hunk changed"))

        # --- 5b-seeq. FI-38 quiets half: see_quiet oracle + engagement -- #
        # see() returns 0 for every non-capture by design, which is why the
        # quiets half needed its own SEE. Hand-computed cases: an undefended
        # knight onto a pawn-attacked square loses it (-320); a recapture
        # halves the damage (-320 + 100); a safe square costs nothing; a rook
        # onto a square its unanswered rival sees loses it outright (-500).
        import ctypes as _ct
        _L = ce._lib
        _L.see_quiet.argtypes = [_ct.c_uint64] * 8 + [_ct.c_int] * 3
        _L.see_quiet.restype = _ct.c_int
        def _seeq(fen, uci):
            _b = chess.Board(fen); _mv = chess.Move.from_uci(uci)
            _bb = lambda pt: int(_b.pieces_mask(pt, chess.WHITE)
                                 | _b.pieces_mask(pt, chess.BLACK))
            return _L.see_quiet(_bb(chess.PAWN), _bb(chess.KNIGHT),
                                _bb(chess.BISHOP), _bb(chess.ROOK),
                                _bb(chess.QUEEN), _bb(chess.KING),
                                int(_b.occupied_co[chess.WHITE]),
                                int(_b.occupied_co[chess.BLACK]),
                                1 if _b.turn == chess.WHITE else 0,
                                _mv.from_square, _mv.to_square)
        _seeq_cases = [
            ("4k3/8/8/8/4p3/8/8/4K1N1 w - - 0 1", "g1f3", -320),
            ("4k3/8/8/8/4p3/8/8/4K1N1 w - - 0 1", "g1h3", 0),
            ("4k3/8/8/8/4p3/8/6P1/4K1N1 w - - 0 1", "g1f3", -220),
            ("4k3/8/8/8/8/8/3n4/4K3 w - - 0 1", "e1f2", 0),
            ("r3k3/8/8/8/8/8/8/R3K3 b - - 0 1", "a8a2", -500),
        ]
        _bad = [(f, u, w, _seeq(f, u)) for f, u, w in _seeq_cases
                if _seeq(f, u) != w]
        check("FI-38 see_quiet: hand-computed quiet-move SEE (5 cases)",
              not _bad, "all match" if not _bad else
              "; ".join(f"{u} got {g} want {w}" for f, u, w, g in _bad))
        # Engagement: K2=24 kiwipete d12 reads 113,162 here (167,324 on v71, 501,400 on v70, 392,135 on
        # v69, 378,471 on v68, 389,971 on v67, 358,492 before v66's tempo); fresh process 331,861
        # against 371,398 off (v15 net, 2026-10-14).
        ce._lib.set_see_scaled(0)          # isolate: measured with captures off
        ce._lib.set_see_quiet(24)
        ce.new_game(); ce._lib.cs_tt_reset()
        ce.get_best_move(chess.Board(_KIWI), 12)
        _seeq_n = ce.nodes_searched
        ce._lib.set_see_quiet(int(getattr(ce, "SEE_QUIET_K2", 0)))
        ce._lib.set_see_scaled(int(getattr(ce, "SEE_SCALED_K", 0)))
        ce._lib.cs_tt_reset()
        check("FI-38 SEE_QUIET_K2 engages (K2=24 kiwipete d12)",
              _seeq_n == 113_162,
              f"{_seeq_n:,} nodes" + ("" if _seeq_n == 113_162 else
                  " != 113,162 -- the setter did not engage, or the hunk changed"))

        # --- 5b-e04. E-04 material-scaled net output: engagement pin ---- #
        # Off is proven node-exact by every pin above. On, kiwipete d12 reads
        # 88,565 here (193,453 on v71, 273,949 on v70, 346,518 on v69, 560,422 on v68, 487,334 on v67, 464,599 before v66's tempo); fresh process 460,322
        # against 371,398 off (v15 net, 2026-10-14). The v14-era 439,343 matched the audit's scratch build of
        # the same formula, with startpos, bench and the retained probe.
        ce._lib.set_see_scaled(0)          # isolate: measured with FI-38 off
        ce._lib.set_nn_matscale(1)
        ce.new_game(); ce._lib.cs_tt_reset()
        ce.get_best_move(chess.Board(_KIWI), 12)
        _ms_n = ce.nodes_searched
        ce._lib.set_nn_matscale(1 if getattr(ce, "NNUE_MATSCALE", False) else 0)
        ce._lib.set_see_scaled(int(getattr(ce, "SEE_SCALED_K", 0)))
        ce._lib.cs_tt_reset()
        check("E-04 NNUE_MATSCALE engages (kiwipete d12)", _ms_n == 88_565,
              f"{_ms_n:,} nodes" + ("" if _ms_n == 88_565 else
                  " != 88,565 -- the setter did not engage, or the scale changed"))

        # --- 5b-e05. E-05 NNUE tempo: engagement pin ---------------------- #
        # The term is on by default since v66 (15, 50 with the v17 net, 55 with v18), so
        # every pin above runs with it and setting it here would prove nothing. This proves the switch
        # still turns OFF: tempo 0 kiwipete d12 reads 77,916 in this suite
        # (268,339 on v71, 403,727 on v70, 298,084 on v69, 372,994 on v68, 520,980 on v67);
        # in a fresh process 371,398 off against 347,790 on (v15 net, 2026-11-05).
        ce._lib.set_see_scaled(0)          # isolate: measured with FI-38 off
        ce._lib.set_nn_tempo(0)
        ce.new_game(); ce._lib.cs_tt_reset()
        ce.get_best_move(chess.Board(_KIWI), 12)
        _tp_n = ce.nodes_searched
        ce._lib.set_nn_tempo(int(getattr(ce, "NNUE_TEMPO", 0)))
        ce._lib.set_see_scaled(int(getattr(ce, "SEE_SCALED_K", 0)))
        ce._lib.cs_tt_reset()
        check("E-05 NNUE_TEMPO turns off (tempo 0 kiwipete d12)", _tp_n == 77_916,
              f"{_tp_n:,} nodes" + ("" if _tp_n == 77_916 else
                  " != 77,916 -- the setter did not engage, or the term changed"))

        # --- 5c. NPS: 2s timed search, print throughput ------------------ #
        # Catches the two disasters a fixed-depth ladder can't: a slow/
        # unoptimized build and the pure-Python eval fallback. Absolute NPS
        # is machine-dependent, so the printed number is for eyeballing
        # "dramatically up or down"; the hard check is only the disaster
        # floor (this machine ~2.9M; a healthy build is well over 1M).
        ce.use_book = False
        t0 = time.perf_counter()
        ce.get_best_move_timed(chess.Board(), 2.0, max_depth=99)
        dt = time.perf_counter() - t0
        nps = ce.nodes_searched / dt if dt > 0 else 0
        print(f"\nC core 2s search (startpos): depth {ce.last_depth}, "
              f"{ce.nodes_searched:,} nodes in {dt:.2f}s = {nps:,.0f} nps")
        check("C core NPS above disaster floor", nps > 300_000,
              f"{nps:,.0f} nps (floor 300k; expected ~1M+; "
              "below floor = unoptimized build or Python eval fallback)")

        # --- 5d. determinism: cold-TT double run must be bit-identical --- #
        # Catches uninitialized memory, stray thread state, and any hidden
        # nondeterminism the pinned ladder would only see as a one-off.
        runs = []
        for _ in range(2):
            ce.new_game()              # the correction history persists too (v72)
            ce._lib.cs_tt_reset()
            ce.get_best_move(chess.Board(CE_LADDER_FEN), 10)
            runs.append((ce.nodes_searched, ce.last_score))
        check("C core deterministic (cold-TT d10 double run)",
              runs[0] == runs[1], f"{runs[0]} vs {runs[1]}")

        # --- 5e. mate minisuite: mate scores AND full PVs end in mate ---- #
        # PV-02 guarantees the exact line; a truncated or illegal mate PV
        # here means PV extraction or the mate-score plumbing regressed.
        MATES = [  # (fen, depth, max plies to mate)
            ("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", 4, 1),   # back rank
            ("r6k/5ppp/8/8/8/8/1R3PPP/1R4K1 w - - 0 1", 6, 3), # ladder M2
        ]
        mates_ok, mate_why = True, "scores mate and PV ends in checkmate"
        for fen, d, plies in MATES:
            ce._lib.cs_tt_reset()
            ce.get_best_move(chess.Board(fen), d)
            if ce.last_score < ce.MATE_THRESHOLD:
                mates_ok, mate_why = False, f"no mate score on {fen}"
                break
            bd = chess.Board(fen)
            for u in ce.last_pv.split()[:plies]:
                mvp = chess.Move.from_uci(u)
                if mvp not in bd.legal_moves:
                    mates_ok, mate_why = False, f"illegal PV move {u} on {fen}"
                    break
                bd.push(mvp)
            else:
                if not bd.is_checkmate():
                    mates_ok, mate_why = False, f"PV does not mate on {fen}"
            if not mates_ok:
                break
        check("C core mate minisuite (score + exact PV)", mates_ok, mate_why)

        # --- 5f. draw machinery: cycle bound + dead material ------------- #
        # Blocked pawn wall: only reversible shuffles exist, so the score must
        # stay next to 0. Up to v71 it was exactly 0; with the correction
        # history on (v72) it reads -8 at d12 to d20. An exact 0 never proved
        # that FI-29's cycle bound ran: with CYCLE_DETECT off it is 0 as well.
        # The node counts with it on and off are the engagement check.
        # KNvK: insufficient-material rule answers inside the contempt draw
        # band without a real search.
        _wall = []
        for _cy in (1, 0, 1):
            ce._lib.set_cycle(_cy)
            ce.new_game(); ce._lib.cs_tt_reset()
            ce.get_best_move(chess.Board("k7/8/8/p1p1p1p1/P1P1P1P1/8/8/K7 w - - 0 1"), 16)
            _wall.append((ce.last_score, ce.nodes_searched))
        check("draw machinery: blocked-wall fortress scores next to 0",
              all(abs(sc) <= 15 for sc, _ in _wall), f"{_wall}")
        check("draw machinery: the cycle bound changes the tree there",
              _wall[0] == _wall[2] and _wall[0][1] != _wall[1][1], f"{_wall}")
        ce._lib.cs_tt_reset()
        ce.get_best_move(chess.Board("8/8/8/4k3/8/2N5/8/4K3 w - - 0 1"), 8)
        check("draw machinery: KNvK inside the contempt draw band",
              abs(ce.last_score) <= 60 and ce.nodes_searched < 5000,
              f"score {ce.last_score}, {ce.nodes_searched} nodes")

        # --- 5g. SMP smoke: helper threads search without corruption ----- #
        # Lazy-SMP is opt-in for matches but load-bearing for GUI/analysis
        # use; a half-second 4-thread search catches crashes and garbage
        # moves (scores are nondeterministic under SMP -- only legality
        # and liveness are asserted).
        ce.smp_workers = 4
        mv_smp = ce.get_best_move_timed(chess.Board(), 0.5, max_depth=99)
        ce.smp_workers = 1
        check("C core SMP smoke (4 threads, 0.5s)",
              mv_smp is not None and mv_smp in chess.Board().legal_moves,
              f"depth {ce.last_depth}, move {mv_smp}")

        # --- 5f2. FB-56: the P-26 defaults agree across the three files -- #
        # csearch.c, cengine.py's class attributes and cuci.py each carried
        # their own copy. P-26's sweep put these on a PLATEAU, so a drift
        # would be invisible in play while meaning the A/B harness and the
        # UCI host ran different engines. The C table is the source of truth;
        # it is immutable (the setters move the globals, not the table), so
        # this reads the SHIPPED value even after construction pushed others.
        import ctypes as _ct                                # noqa: E402
        ce._lib.cs_p26_default.restype = _ct.c_int
        ce._lib.cs_p26_default.argtypes = [_ct.c_int]
        ce._lib.cs_p26_count.restype = _ct.c_int
        P26 = ["rfp_margin", "rfp_depth", "fut_margin", "delta_margin",
               "lmp1", "lmp2", "lmp3", "null_base_x100", "null_div_x100",
               "lmr_div_x100"]
        cdef = {P26[i]: ce._lib.cs_p26_default(i)
                for i in range(ce._lib.cs_p26_count())}
        import cuci as _cuci                                # noqa: E402
        p26_bad = []
        for name, pyval in (("rfp_margin", cengine.Engine.RFP_MARGIN),
                            ("rfp_depth", cengine.Engine.RFP_DEPTH),
                            ("fut_margin", cengine.Engine.FUT_MARGIN),
                            ("delta_margin", cengine.Engine.DELTA_MARGIN),
                            ("null_base_x100",
                             round(100 * cengine.Engine.NULL_BASE)),
                            ("null_div_x100",
                             round(100 * cengine.Engine.NULL_DIV)),
                            ("lmr_div_x100", cengine.Engine.LMR_DIV)):
            if cdef.get(name) != pyval:
                p26_bad.append(f"{name}: C {cdef.get(name)} vs cengine {pyval}")
        check("FB-56: P-26 defaults agree (C is the source of truth)",
              not p26_bad and len(cdef) == 10,
              "; ".join(p26_bad) if p26_bad else
              f"{len(cdef)} defaults, null={cdef['null_base_x100'] / 100:.2f}/{cdef['null_div_x100'] / 100:.2f}"
              f" lmr_div={cdef['lmr_div_x100'] / 100:.2f}"
              f" rfp={cdef['rfp_margin']}/{cdef['rfp_depth']}")

        # --- 5g0. FB-55: the construction guard covers EVAL, not just toggles #
        # csearch.so's eval params are process-wide, so two engines differing
        # only in a retuned scalar (a texel candidate vs the shipped eval --
        # this project's commonest same-process pairing) used to pass the
        # guard and silently share whichever was built first.
        # Comparing the fingerprint with itself proved nothing (dropping it
        # from the guard still passed): perturb one scalar from each push
        # path -- csearch_set_eval (TEMPO) and _sync_c_params
        # (KING_SHIELD_MG, MOBILITY_WEIGHT) -- and require the hash to move,
        # then to come back when the value is restored.
        _fp_eval = ce._eval_fingerprint()
        _moved = []
        for _attr in ("TEMPO", "KING_SHIELD_MG", "MOBILITY_WEIGHT"):
            _own = _attr in vars(ce._py)
            _old = getattr(ce._py, _attr)
            if isinstance(_old, dict):
                _new = dict(_old)
                _new[chess.KNIGHT] += 40
            else:
                _new = _old + 40
            setattr(ce._py, _attr, _new)
            _fp_new = ce._eval_fingerprint()
            if _own:
                setattr(ce._py, _attr, _old)
            else:
                delattr(ce._py, _attr)
            if _fp_new == _fp_eval:
                _moved.append(f"{_attr} not covered")
        if ce._eval_fingerprint() != _fp_eval:
            _moved.append("restore did not reproduce the hash")
        check("FB-55: construction guard hashes the eval payload",
              isinstance(_fp_eval, str) and len(_fp_eval) == 16
              and not _moved,
              "; ".join(_moved) or f"eval fingerprint {_fp_eval}")

        # --- 5g1. FI-42: eval accumulator vs the from-scratch oracle ----- #
        # apply_move maintains (mg, eg, phase) incrementally on the same
        # squares FI-01's Zobrist update touches. cs_acc_walk applies REAL
        # moves over the whole tree and recomputes from scratch at every
        # node; the castling / promotion / en-passant trees are the ones
        # that matter (FI-01's own bug was a castling case).
        import ctypes as _ct                                # noqa: E402
        ce._lib.cs_acc_walk.restype = _ct.c_uint64
        ce._lib.cs_acc_walk.argtypes = [_ct.c_uint64] * 8 + [
            _ct.c_int, _ct.c_int, _ct.c_uint64, _ct.c_int]
        acc_bad, acc_depth = 0, 4
        for fen_acc in (
                chess.STARTING_FEN,
                "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
                "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8"):
            bd_acc = chess.Board(fen_acc)
            acc_bad += ce._lib.cs_acc_walk(
                bd_acc.pawns, bd_acc.knights, bd_acc.bishops, bd_acc.rooks,
                bd_acc.queens, bd_acc.kings,
                bd_acc.occupied_co[chess.WHITE], bd_acc.occupied_co[chess.BLACK],
                1 if bd_acc.turn == chess.WHITE else 0,
                bd_acc.ep_square if bd_acc.ep_square is not None else -1,
                bd_acc.clean_castling_rights(), acc_depth)
        check("FI-42: eval accumulator matches the oracle on every node",
              acc_bad == 0,
              f"{acc_bad} mismatches over 3 trees at d{acc_depth}")

        # --- 5g1b. FI-16: movegen split consistency ----------------------- #
        # csearch.c carries FIVE generators that must agree by construction
        # (gen_legal, gen_noisy, gen_captures, gen_quiets, has_legal_quiet),
        # plus movegen.c's independent copy next door. perft.py drives
        # movegen.so and therefore cannot see csearch.c's generators at all;
        # the ladder and bench catch a divergence only INDIRECTLY, as a node
        # count change. Two direct gates instead:
        #   (a) the four split invariants at every node of a real tree walk
        #   (b) csearch's gen_legal vs movegen.so's, move for move
        MGC_WHY = {1: "captures+quiets != gen_legal", 2: "noisy not a subset",
                   4: "has_legal_quiet disagrees", 8: "move_from_key broke",
                   16: "a split is OUT OF gen_legal's order (FB-57)",
                   32: "gen_noisy != {victim||promo} exactly (FB-57)"}
        ce._lib.cs_movegen_walk.restype = _ct.c_uint64
        ce._lib.cs_movegen_walk.argtypes = [_ct.c_uint64] * 8 + [
            _ct.c_int, _ct.c_int, _ct.c_uint64, _ct.c_int]
        MGC_FENS = (
            chess.STARTING_FEN,
            "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
            "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
            "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
        )
        mgc_bad, mgc_flags = 0, 0
        for fen_mg in MGC_FENS:
            bd = chess.Board(fen_mg)
            r_mg = ce._lib.cs_movegen_walk(
                bd.pawns, bd.knights, bd.bishops, bd.rooks, bd.queens, bd.kings,
                bd.occupied_co[chess.WHITE], bd.occupied_co[chess.BLACK],
                1 if bd.turn == chess.WHITE else 0,
                bd.ep_square if bd.ep_square is not None else -1,
                bd.clean_castling_rights(), 3)
            mgc_bad += r_mg & 0xFFFFFFFF
            mgc_flags |= r_mg >> 32
        check("FI-16+FB-57: five generators agree, in order (split invariants)",
              mgc_bad == 0,
              f"{mgc_bad} bad nodes: "
              + ", ".join(v for k, v in MGC_WHY.items() if mgc_flags & k))

        # (b) the two INDEPENDENT gen_legal implementations must emit the same
        # move set. This is what makes perft's 1.5B nodes cover csearch too:
        # perft only ever exercised movegen.so's copy.
        mg_path = os.path.join(HERE, "movegen.so")
        if os.path.exists(mg_path):
            mgso = _ct.CDLL(mg_path)
            mgso.generate_legal.restype = _ct.c_int
            mgso.generate_legal.argtypes = [_ct.c_uint64] * 8 + [
                _ct.c_int, _ct.c_int, _ct.c_uint64,
                _ct.POINTER(_ct.c_uint32 * 256)]
            ce._lib.cs_gen_legal_list.restype = _ct.c_int
            ce._lib.cs_gen_legal_list.argtypes = [_ct.c_uint64] * 8 + [
                _ct.c_int, _ct.c_int, _ct.c_uint64,
                _ct.POINTER(_ct.c_uint32 * 256)]
            buf_a, buf_b = (_ct.c_uint32 * 256)(), (_ct.c_uint32 * 256)()
            random.seed(16)
            bd = chess.Board()
            split_ok, split_n, split_fen = True, 0, ""
            for _ in range(1500):
                if bd.is_game_over() or bd.fullmove_number > 120:
                    bd = chess.Board()
                    continue
                if not bd.is_check():          # movegen.so refuses in check
                    args = (bd.pawns, bd.knights, bd.bishops, bd.rooks,
                            bd.queens, bd.kings,
                            bd.occupied_co[chess.WHITE],
                            bd.occupied_co[chess.BLACK],
                            1 if bd.turn == chess.WHITE else 0,
                            bd.ep_square if bd.ep_square is not None else -1,
                            bd.clean_castling_rights())
                    n_a = mgso.generate_legal(*args, _ct.byref(buf_a))
                    n_b = ce._lib.cs_gen_legal_list(*args, _ct.byref(buf_b))
                    if n_a >= 0:
                        keys_a = sorted(buf_a[i] & 0x7FFF for i in range(n_a))
                        keys_b = sorted(buf_b[i] for i in range(n_b))
                        split_n += 1
                        if keys_a != keys_b:
                            split_ok, split_fen = False, bd.fen()
                            break
                bd.push(random.choice(list(bd.legal_moves)))
            check("FI-16: csearch and movegen.so generate the same moves",
                  split_ok and split_n > 800,
                  f"{split_n} positions agree" if split_ok
                  else f"DIVERGED on {split_fen}")

        # --- 5g1c. Chess960: castling as king-takes-rook ------------------ #
        # UCI_Chess960 reaches the C core as one process-wide flag
        # (cs_set_chess960), set per search from python-chess's
        # board.chess960. Everything here runs with it ON and puts it back
        # OFF -- the pinned checks are standard chess. testing/perft.py
        # counts the published 960 perft table on both generators; this
        # covers what perft cannot see: the incremental Zobrist, the FI-42
        # accumulator and the NNUE push under every castle SHAPE (king
        # stays, rook stays, the two swap, a two-file castle the standard
        # e1g1 test would misread), the five-generator split, and the case
        # where a castle is the ONLY quiet move, which breaks FI-87's
        # standard-chess subsumption argument outright.
        A960 = [_ct.c_uint64] * 8 + [_ct.c_int, _ct.c_int, _ct.c_uint64,
                                     _ct.c_int]
        for _fn in ("cs_perft", "cs_zkey_walk"):
            getattr(ce._lib, _fn).restype = _ct.c_uint64
            getattr(ce._lib, _fn).argtypes = A960
        ce._lib.cs_set_chess960.argtypes = [_ct.c_int]
        ce._lib.cs_gen_legal_list.restype = _ct.c_int
        ce._lib.cs_gen_legal_list.argtypes = [_ct.c_uint64] * 8 + [
            _ct.c_int, _ct.c_int, _ct.c_uint64, _ct.POINTER(_ct.c_uint32 * 256)]

        def _ba960(bd):
            return (bd.pawns, bd.knights, bd.bishops, bd.rooks, bd.queens,
                    bd.kings, bd.occupied_co[chess.WHITE],
                    bd.occupied_co[chess.BLACK],
                    1 if bd.turn == chess.WHITE else 0,
                    bd.ep_square if bd.ep_square is not None else -1,
                    bd.clean_castling_rights())

        def _pyperft(bd, d):
            if d == 1:
                return bd.legal_moves.count()
            n_p = 0
            for m_p in bd.legal_moves:
                bd.push(m_p)
                n_p += _pyperft(bd, d - 1)
                bd.pop()
            return n_p

        FENS_960 = (
            # chessprogramming Chess960 perft #1 (Shredder-FEN rights)
            "bqnb1rkr/pp3ppp/3ppn2/2p5/5P2/P2P4/NPP1P1PP/BQ1BNRKR w HFhf - 2 9",
            # Kc1/Ra1: c1a1 is a TWO-FILE king move -- the shape the
            # standard castle test misread in nn_push before it was fixed
            "r1kb1qbr/pppp1ppp/2nn4/4p3/4PP2/2NN4/PPPP2PP/R1KB1QBR w HAha - 2 5",
            "1r4kr/8/8/8/8/8/8/1R4KR w HBhb - 0 1",      # h-side: king stays
            "r4k2/8/8/8/8/8/8/R4KR1 w GAa - 0 1",        # h-side: K/R swap
            "4k1r1/8/8/8/8/8/8/R1K5 w Ag - 0 1",         # c1a1 / e8g8 at root
            "rk5r/8/8/8/8/8/8/RK5R w KQkq - 0 1",        # X-FEN rights
            "3rk3/8/8/8/8/8/8/4KR2 w Fd - 0 1",          # rook stays (f1, d8)
            # f1b1 is ILLEGAL: the rook leaving b1 opens a1-c1, so the king's
            # destination must be scanned with the rook already moved. Perft
            # --deep and every other fixture pass if it is scanned as-is.
            "4k3/8/8/8/8/8/8/rR3K2 w B - 0 1",
            "k7/8/b7/8/8/5ppp/5PPP/6KR w H - 0 1",       # castle = ONLY quiet
        )
        bad960 = []
        try:
            ce._lib.cs_set_chess960(1)
            zk960 = ac960 = mg960 = 0
            for f960 in FENS_960:
                bd = chess.Board(f960, chess960=True)
                a960 = _ba960(bd)
                if ce._lib.cs_perft(*a960, 3) != _pyperft(bd, 3):
                    bad960.append(f"perft {f960}")
                zk960 += ce._lib.cs_zkey_walk(*a960, 3)
                ac960 += ce._lib.cs_acc_walk(*a960, 3)
                mg960 += ce._lib.cs_movegen_walk(*a960, 3) & 0xFFFFFFFF
            if zk960 or ac960 or mg960:
                bad960.append(f"walks: zkey {zk960} acc {ac960} split {mg960}")
            # the "only quiet" position must really be that (else the
            # MGC_QUIET_FLAG walk above proves nothing)
            bq960 = chess.Board(FENS_960[-1], chess960=True)
            q960 = [m for m in bq960.legal_moves if not bq960.is_capture(m)]
            if len(q960) != 1 or not bq960.is_castling(q960[0]):
                bad960.append("only-quiet fixture drifted")
            # generated move SET vs python-chess over castling-biased 960
            # playouts (castles chosen whenever legal, most of the time)
            random.seed(960)
            buf960 = (_ct.c_uint32 * 256)()
            n960 = castles960 = 0
            for _g in range(40):
                bd = chess.Board.from_chess960_pos(random.randrange(960))
                for _p in range(30):
                    if bd.is_game_over():
                        break
                    n_c = ce._lib.cs_gen_legal_list(*_ba960(bd),
                                                    _ct.byref(buf960))
                    want = sorted(m.from_square | (m.to_square << 6)
                                  | ((m.promotion or 0) << 12)
                                  for m in bd.legal_moves)
                    if sorted(buf960[i] for i in range(n_c)) != want:
                        bad960.append(f"moveset {bd.fen()}")
                        break
                    n960 += 1
                    lm = list(bd.legal_moves)
                    cm = [m for m in lm if bd.is_castling(m)]
                    castles960 += len(cm)
                    bd.push(random.choice(cm) if cm and random.random() < 0.7
                            else random.choice(lm))
        finally:
            ce._lib.cs_set_chess960(0)
        check("Chess960: perft, Zobrist, accumulator, split + move set",
              not bad960 and n960 > 800 and castles960 > 30,
              f"{len(FENS_960)} castle shapes at d3, {n960} playout positions,"
              f" {castles960} legal castles" if not bad960
              else "; ".join(bad960[:3]))

        # The search end to end on 960 boards: a legal move every time, the
        # flag restored for the next standard search, and -- when the net is
        # armed -- every incremental NNUE push equal to a full refresh.
        ce._lib.nnue_verify_stats.argtypes = [_ct.POINTER(_ct.c_uint64)] * 2
        ce._lib.set_nnue_verify(1)
        p0, b0n = _ct.c_uint64(0), _ct.c_uint64(0)
        ce._lib.nnue_verify_stats(_ct.byref(p0), _ct.byref(b0n))
        # "legal" alone proves nothing: cengine swaps a missing or illegal
        # root key for legal[0], so the C core's OWN answer must have been
        # legal -- the safety net must not have fired.
        net0 = ce.safety_net_hits
        legal960 = True
        try:
            for f960 in FENS_960[:5]:
                ce._lib.cs_tt_reset()
                bd = chess.Board(f960, chess960=True)
                mv960 = ce.get_best_move(bd, 6)
                legal960 = legal960 and mv960 in bd.legal_moves
        finally:
            ce._lib.set_nnue_verify(0)
        p1, b1n = _ct.c_uint64(0), _ct.c_uint64(0)
        ce._lib.nnue_verify_stats(_ct.byref(p1), _ct.byref(b1n))
        ce._lib.cs_tt_reset()
        ce.get_best_move(chess.Board(), 1)          # flips the flag back off
        flag_off = ce._lib.cs_get_chess960() == 0
        net_fired = ce.safety_net_hits - net0
        pushes960 = p1.value - p0.value
        # An armed net must actually have been exercised: 0 pushes with 0
        # mismatches is a vacuous pass. Unarmed (no SIMD) is said out loud.
        nnue_ok = b1n.value == b0n.value and (pushes960 > 0
                                              or not ce.USE_NNUE)
        check("Chess960: searches play legal moves, NNUE pushes exact",
              legal960 and not net_fired and flag_off and nnue_ok,
              f"{pushes960:,} NNUE pushes, "
              f"{b1n.value - b0n.value} mismatches"
              + ("" if ce.USE_NNUE else " (net not armed: NNUE half NOT run)")
              + ("" if legal960 else ", ILLEGAL MOVE")
              + (f", C root move illegal {net_fired}x (safety net)"
                 if net_fired else "")
              + ("" if flag_off else ", flag left ON"))

        # --- 5g2. PM-01 certification honours its wall-clock contract ---- #
        # FB-45: PREMOVE_CAP_S only blocks NEW sub-searches, so the true
        # bound is CAP_S + one (now capped) sub-search. Assert the bound and
        # that every certified pair is legal -- a premove that is wrong or
        # late is worse than no premove at all.
        import cuci                                        # noqa: E402
        b0 = chess.Board()
        mv0 = ce.get_best_move_timed(b0, 1.0, max_depth=99)
        t_pm = time.perf_counter()
        chain = cuci.certify_premoves(ce, b0, mv0, threading.Event())
        dt_pm = time.perf_counter() - t_pm
        bound = cuci.PREMOVE_CAP_S + cuci.PREMOVE_SEARCH_CAP_S
        bb = b0.copy(); bb.push(mv0)
        chain_ok = True
        for r_pm, m_pm in chain:
            if r_pm not in bb.legal_moves:
                chain_ok = False; break
            bb.push(r_pm)
            if m_pm not in bb.legal_moves:
                chain_ok = False; break
            bb.push(m_pm)
        check("PM-01 certification inside its wall-clock bound (FB-45)",
              chain_ok and dt_pm <= bound + 0.1,
              f"{dt_pm * 1000:.0f} ms vs {bound * 1000:.0f} ms bound, "
              f"{len(chain)} pair(s){'' if chain_ok else ', ILLEGAL PAIR'}")
    except Exception as ex:
        check("C core (cengine) searches", False,
              f"{type(ex).__name__}: {ex} -- rebuild csearch.so via ./setup.sh")

# --- 5h. FI-87: has_legal_quiet's subsumption claim ---------------------- #
# csearch.c's has_legal_quiet (the qsearch stalemate scan that decides
# draw-vs-eval when gen_noisy is empty) deliberately skips castling and
# double pushes, on the asserted claim that both are SUBSUMED: castling legal
# => the K->f king step is legal, a legal double push => the single push is
# legal. The claim was only ever a comment. It is a property of chess, not of
# the C code, so python-chess is the oracle: if it ever goes false the scan
# starts calling live positions stalemate -- a silent scoring bug, not a crash.
#
# Corpus note (the coverage is deliberately lopsided, because the claim is):
#   * the DOUBLE-PUSH half is randomly stressed -- sparse endgame positions
#     reach "only a pawn push is quiet" often (negative control: excluding
#     single pushes instead makes this very check fire within 4k positions,
#     so the harness has teeth). Full-game playouts never get that tight.
#   * the CASTLING half is over-determined and cannot be stressed randomly:
#     O-O legal requires f1/g1 empty and f1 unattacked, so Kf1 AND Rf1/Rg1
#     are legal quiets too. Crafted positions pin it; the argument carries it.
#     STANDARD CHESS ONLY: in Chess960 the argument is false (Kg1/Rh1 castles
#     without the king stepping, and f1 is never checked), so has_legal_quiet
#     scans 960 castles explicitly -- pinned by the 5g1c Chess960 fixture.
random.seed(87)
pos_checked, subsumption_ok, bad_fen = 0, True, ""
CRAFTED = [
    "4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1",         # castling available
    "r3k2r/8/8/8/8/8/8/4K3 b kq - 0 1",
    "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1",          # double push available
    "7k/5K2/8/8/8/8/8/5R2 b - - 0 1",           # black nearly stalemated
    "k7/P7/K7/8/8/8/8/8 b - - 0 1",             # black IS stalemated
    "8/8/8/8/8/1r6/P7/K7 w - - 0 1",            # pinned pawn, king moves only
    "1r4k1/8/8/3P4/8/K7/2q5/8 w - - 0 1",       # only quiet IS the pawn push
]
boards = [chess.Board(f) for f in CRAFTED]
b_pl = chess.Board()
for _ in range(2000):                     # seeded playout sweep (broad)
    if b_pl.is_game_over() or b_pl.fullmove_number > 120:
        b_pl = chess.Board()
        continue
    boards.append(b_pl.copy())
    b_pl.push(random.choice(list(b_pl.legal_moves)))
while len(boards) < 6000:                 # sparse endgames (the tight ones)
    sb = chess.Board(None)
    sqs = random.sample(range(64), random.randint(3, 5))
    sb.set_piece_at(sqs[0], chess.Piece(chess.KING, chess.WHITE))
    sb.set_piece_at(sqs[1], chess.Piece(chess.KING, chess.BLACK))
    for s in sqs[2:]:
        pt = random.choice([chess.PAWN, chess.KNIGHT, chess.BISHOP,
                            chess.ROOK, chess.QUEEN])
        if pt == chess.PAWN and chess.square_rank(s) in (0, 7):
            pt = chess.QUEEN                   # no pawns on the back ranks
        sb.set_piece_at(s, chess.Piece(pt, random.choice([True, False])))
    sb.turn = random.choice([chess.WHITE, chess.BLACK])
    if sb.is_valid():
        boards.append(sb)
for bq in boards:
    if bq.is_check():                     # scan is only used out of check
        continue
    quiets = [m for m in bq.legal_moves if not bq.is_capture(m)]
    scanned = [m for m in quiets          # what has_legal_quiet actually looks at
               if not bq.is_castling(m)
               and not (bq.piece_type_at(m.from_square) == chess.PAWN
                        and abs(chess.square_rank(m.to_square)
                                - chess.square_rank(m.from_square)) == 2)]
    pos_checked += 1
    if bool(quiets) != bool(scanned):
        subsumption_ok, bad_fen = False, bq.fen()
        break
check("FI-87: castling/double-push subsumed by has_legal_quiet's scan",
      subsumption_ok and pos_checked > 4000,
      f"{pos_checked} positions" if subsumption_ok
      else f"COUNTEREXAMPLE: {bad_fen}")

# --- 5i. cuci UCI host: protocol round-trip ------------------------------ #
# The UCI host carries every external consumer (GUIs, Mephisto, matetrack,
# a future OpenBench); a broken handshake or a silent bestmove regression
# must fail here, not in the field.
if os.path.exists("cuci.py"):
    r = subprocess.run(
        [sys.executable, "cuci.py"],
        input="uci\nisready\nposition startpos moves e2e4\ngo depth 6\nquit\n",
        capture_output=True, text=True, timeout=120)
    out = r.stdout
    uci_ok = ("uciok" in out and "readyok" in out and "bestmove " in out)
    bm = next((l for l in out.splitlines() if l.startswith("bestmove ")), "")
    try:
        bmv = chess.Move.from_uci(bm.split()[1]) if bm else None
        bd = chess.Board(); bd.push_uci("e2e4")
        uci_ok = uci_ok and bmv in bd.legal_moves
    except Exception:
        uci_ok = False
    check("cuci UCI round-trip (uciok/readyok/legal bestmove)", uci_ok,
          bm if bm else "no bestmove line -- see `python3 cuci.py` by hand")

    # UCI_Chess960: the option is advertised, castles arrive from the GUI as
    # king-takes-rook (c1a1 here keeps the king on c1; e8h8 lands it on g8),
    # and the bestmove is legal on the 960 board.
    fen960 = "r3k2r/8/8/8/8/8/8/R1K4R w HAha - 0 1"
    r = subprocess.run(
        [sys.executable, "cuci.py"],
        input=("uci\nsetoption name UCI_Chess960 value true\nisready\n"
               f"position fen {fen960} moves c1a1 e8h8\ngo depth 6\nquit\n"),
        capture_output=True, text=True, timeout=120)
    out = r.stdout
    bm = next((l for l in out.splitlines() if l.startswith("bestmove ")), "")
    try:
        bd = chess.Board(fen960, chess960=True)
        bd.push_uci("c1a1"); bd.push_uci("e8h8")
        ok960 = ("option name UCI_Chess960" in out and bool(bm)
                 and chess.Move.from_uci(bm.split()[1]) in bd.legal_moves
                 and "rejected" not in r.stderr)
    except Exception:
        ok960 = False
    check("cuci UCI_Chess960 round-trip (king-takes-rook castles)", ok960,
          bm if bm else "no bestmove line")

    # UCI ADAPTERS (stockfish_engine / uci_engine) drive outside binaries this
    # box may not have, so they run here against testing/fake_uci_engine.py,
    # whose answers reveal whether the PROCESS has UCI_Chess960 armed. Pins a
    # real regression: 960 support once read a flag only stockfish_engine's
    # _spawn set, so every uci_engine anchor crashed on its first STANDARD
    # move. Every (re)spawn path must re-arm the rule set, and a binary that
    # never advertised UCI_Chess960 must not claim to support it.
    try:
        import uci_engine                                   # noqa: E402

        class _FakeUci(uci_engine.Engine):
            BINARY = os.path.join(HERE, "testing", "fake_uci_engine.py")
            THREADS, HASH_MB = 1, 16

        b_rk = chess.Board("rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w KQkq - 0 1",
                           chess960=True)
        fu = _FakeUci()
        got = [fu.get_best_move(chess.Board(), 1),      # standard: e2e4
               fu.get_best_move(b_rk, 1)]               # 960 castle: b1a1
        fu._proc.kill(); fu._proc.wait()                # crash -> respawn
        got.append(fu.get_best_move(b_rk, 1))
        fu._proc.kill(); fu._proc.wait()                # BrokenPipe retry
        fu._ensure_alive = lambda: None
        got.append(fu.get_best_move(b_rk, 1))
        del fu._ensure_alive
        got.append(fu.get_best_move(chess.Board(), 1))  # back to standard
        want = ["e2e4", "b1a1", "b1a1", "b1a1", "e2e4"]
        got = [m.uci() if m else None for m in got]
        adapter_ok = got == want and fu.SUPPORTS_CHESS960
        del fu
        os.environ["FAKE_UCI_NO960"] = "1"
        try:
            fu2 = _FakeUci()
            refused = False
            try:
                fu2.get_best_move(b_rk, 1)
            except RuntimeError:
                refused = True
            adapter_ok = (adapter_ok and not fu2.SUPPORTS_CHESS960 and refused
                          and fu2.get_best_move(chess.Board(), 1).uci()
                          == "e2e4")
            del fu2
        finally:
            os.environ.pop("FAKE_UCI_NO960", None)
        check("UCI adapters: 960 rule set follows the process (respawns)",
              adapter_ok, f"{got} (want {want})")
    except Exception as ex:
        check("UCI adapters: 960 rule set follows the process (respawns)",
              False, f"{type(ex).__name__}: {ex}")

    # A UCI opponent must get the game, not a bare FEN: with no move list it
    # cannot see a repetition that the match host then adjudicates.
    try:
        fu3 = _FakeUci()
        sent = []
        _raw_send = fu3._send
        fu3._send = lambda c: (sent.append(c), _raw_send(c))[1]
        b_hist = chess.Board()
        for _u in "g1f3 g8f6 f3g1 f6g8".split():
            b_hist.push_uci(_u)
        fu3.get_best_move(b_hist, 1)
        pos_cmds = [c for c in sent if c.startswith("position ")]
        check("UCI adapters: the position command carries the game's moves",
              pos_cmds == [f"position fen {chess.STARTING_FEN} "
                           "moves g1f3 g8f6 f3g1 f6g8"], str(pos_cmds))
        # start_new_game() is what a match calls before each game
        import battle_worker
        sent.clear()
        battle_worker.start_new_game(fu3)
        ng_ok = sent == ["ucinewgame", "isready"]
        fu3._proc.kill(); fu3._proc.wait()      # dies after the alive check
        fu3._ensure_alive = lambda: None
        battle_worker.start_new_game(fu3)
        del fu3._ensure_alive
        check("UCI adapters: a new game sends ucinewgame, and survives a crash",
              ng_ok and fu3.get_best_move(chess.Board(), 1) is not None,
              str(sent))
        del fu3._send, _raw_send          # they hold the engine alive
        del fu3
    except Exception as ex:
        check("UCI adapters: the position command carries the game's moves",
              False, f"{type(ex).__name__}: {ex}")

    # FB-44: real ponder round-trip, and the release watcher must leave the
    # NEXT search alone. Must be PACED (Popen, not run(input=...)): a batch
    # stdin hands the host `quit` while the search is still running, so every
    # bestmove comes back instantly and the check asserts nothing.
    # This is a regression guard, not a reproduction -- the window is
    # microseconds (the search sets `holding` on every exit path, so a
    # released watcher wakes while the host is still inside join()), which is
    # why the fix is by construction. A watcher that fires on the wrong search
    # -- or a swap_lock deadlock -- shows up here as a short/missing search.
    pp = subprocess.Popen([sys.executable, "cuci.py"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, bufsize=1)
    wd = threading.Timer(60, pp.kill); wd.start()   # readline() must not wedge

    def _send(s):
        pp.stdin.write(s + "\n"); pp.stdin.flush()

    def _bestmove():
        while True:
            ln = pp.stdout.readline()
            if not ln or ln.startswith("bestmove "):
                return ln.strip()

    _send("uci"); _send("setoption name Ponder value true")
    _send("setoption name OwnBook value false")   # a book hit is instant
    _send("position startpos moves e2e4")
    _send("go ponder wtime 300000 btime 300000")
    time.sleep(0.4)
    _send("ponderhit")
    time.sleep(0.1)
    _send("stop")
    bm_p = _bestmove()
    _send("position startpos moves e2e4 e7e5")
    t_pon = time.perf_counter()
    _send("go movetime 1200")
    bm_2 = _bestmove()
    dt_pon = time.perf_counter() - t_pon
    _send("quit"); pp.wait(timeout=20); wd.cancel()
    check("ponder round-trip + watcher leaves the next search alone (FB-44)",
          bm_p.startswith("bestmove ") and bm_2.startswith("bestmove ")
          and dt_pon >= 1.0,
          f"ponder -> {bm_p or 'NOTHING'}; next go took {dt_pon:.2f}s "
          f"of its 1.20s (short = truncated by a stale watcher)")

    # FB-46: Hash lands on a power-of-two ENTRY count, so 200 MB becomes 192.
    # The round-down must be announced and the fingerprint must show it (a
    # second `uci` reprints the fingerprint).
    r = subprocess.run(
        [sys.executable, "cuci.py"],
        input="uci\nsetoption name Hash value 200\nuci\nquit\n",
        capture_output=True, text=True, timeout=120)
    said = "info string Hash 200 MB rounded down to 192 MB" in r.stdout
    fps = [l for l in r.stdout.splitlines() if " hash_bits=" in l]
    check("cuci Hash round-down is reported (FB-46)",
          said and len(fps) == 2 and "hash_bits=23" in fps[1],
          "" if said else "no info string for Hash 200")

# --- 5i2. CONT/PAWN/CAPT_HIST: the ON path keeps the orderings identical   #
# Off is covered by the ladder pins. On, the staged stream and order_moves
# must add the same history scores; VERIFY mode (set_staged(2)) aborts the
# process at the first node where they differ. Planted bug checks
# (08.12.2026): dropping the 1-ply cont row, or the pawn row, from the stager
# alone aborted at startpos d10. Paced Popen: a batched `quit` would stop the
# search early.
def _cont_verify(attr, val=True):
    boot = ("import sys; sys.path.insert(0, '.'); import cengine\n"
            f"cengine.Engine.{attr} = {val}\n"
            "_o = cengine.Engine.__init__\n"
            "def _i(self, *a, **k):\n"
            "    _o(self, *a, **k); self._lib.set_staged(2)\n"
            "cengine.Engine.__init__ = _i\n"
            "import runpy; runpy.run_path('cuci.py', run_name='__main__')\n")
    pp = subprocess.Popen([sys.executable, "-c", boot], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True)
    wd = threading.Timer(120, pp.kill); wd.start()
    pp.stdin.write("uci\nisready\nposition startpos\ngo depth 10\n")
    pp.stdin.flush()
    nodes, bm = None, None
    for ln in pp.stdout:
        if ln.startswith("info depth 10 "):
            nodes = int(ln.split(" nodes ")[1].split()[0])
        if ln.startswith("bestmove "):
            bm = ln.split()[1]
            break
    try:                               # an aborted child closed the pipe
        pp.stdin.write("quit\n"); pp.stdin.close()
    except BrokenPipeError:
        pass
    pp.wait(timeout=30); wd.cancel()
    err = pp.stderr.read()
    return bm, nodes, err

for _attr, _val in (("CONT_HIST", True), ("PAWN_HIST", True),
                    ("CAPT_HIST", True), ("CAPT_HIST", 2),
                    ("CONT_HIST_46", True), ("THREAT_HIST", True)):
    _cbm, _cnodes, _cerr = _cont_verify(_attr, _val)
    check(f"{_attr} = {_val}: staged stream == order_moves at d10 (VERIFY mode)",
          _cbm is not None and _cnodes and "MISMATCH" not in _cerr,
          (_cerr.strip().splitlines() or ["no bestmove"])[-1] if _cbm is None
          or "MISMATCH" in _cerr else f"nodes {_cnodes}")

# --- 5i3. QS_NNUE: qsearch reads an exact accumulator --------------------- #
# Off is covered by the ladder pins. On, every qsearch child site must record
# its accumulator delta: nn_push's own verify only proves the deltas it was
# given, so qs_static also compares the slot it reads with a full refresh of
# the board (qs_nnue_verify_stats). A child site that forgot its nn_push
# leaves a sibling's state in the slot and shows up as a mismatch. The node
# count must move when armed (the stand-pat really changed) and the
# qsearch-eval counter must stay 0 when off. Fresh process per mode.
def _qs_nnue_run(on, extra=""):
    code = ("import sys, ctypes; sys.path.insert(0, '.'); import chess, cengine\n"
            f"cengine.Engine.QS_NNUE = {on}\n"
            + extra +
            "e = cengine.Engine(); lib = e._lib\n"
            "P = ctypes.POINTER(ctypes.c_uint64)\n"
            "lib.nnue_verify_stats.argtypes = [P, P]\n"
            "lib.qs_nnue_verify_stats.argtypes = [P, P]\n"
            "lib.set_nnue_verify(1); nodes = 0\n"
            "for f in ('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',\n"
            "          'r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 8',\n"
            "          '8/5k2/3p4/1p1Pp2p/pP2Pp1P/P4P1K/8/8 b - - 0 50'):\n"
            "    lib.cs_tt_reset(); e.get_best_move(chess.Board(f), 8)\n"
            "    nodes += e.nodes\n"
            "a, b = ctypes.c_uint64(0), ctypes.c_uint64(0)\n"
            "c, d = ctypes.c_uint64(0), ctypes.c_uint64(0)\n"
            "lib.qs_nnue_verify_stats(ctypes.byref(a), ctypes.byref(b))\n"
            "lib.nnue_verify_stats(ctypes.byref(c), ctypes.byref(d))\n"
            "print('QSV', int(e.USE_NNUE), nodes, a.value, b.value, c.value, d.value)\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=300)
    for ln in r.stdout.splitlines():
        if ln.startswith("QSV "):
            return [int(x) for x in ln.split()[1:]]
    return None

_qon, _qoff = _qs_nnue_run(True), _qs_nnue_run(False)
if _qon and _qoff and not _qon[0]:
    print("  skip  QS_NNUE: net not armed on this build (no SIMD)")
else:
    check("QS_NNUE on: qsearch accumulators exact, tree moves, off is inert",
          bool(_qon and _qoff) and _qon[2] > 0 and _qon[3] == 0
          and _qon[5] == 0 and _qoff[2] == 0 and _qon[1] != _qoff[1],
          f"on: {_qon[2]:,} qsearch evals, {_qon[3]} slot mismatches, "
          f"{_qon[4]:,} pushes, {_qon[5]} push mismatches, {_qon[1]:,} nodes;"
          f" off: {_qoff[1]:,} nodes" if _qon and _qoff else "run failed")
    # QS_LAZY_NNUE skips nn_eval at some qsearch nodes; their children still
    # push deltas onto a slot that was never computed, so the lazy
    # accumulator chain must stay exact, and the tree must move. v70 arms
    # it by default, so the comparison run turns it off explicitly.
    _qlz = _qs_nnue_run(True, "cengine.Engine.QS_LAZY_NNUE = True\n")
    _qnl = _qs_nnue_run(True, "cengine.Engine.QS_LAZY_NNUE = False\n")
    check("QS_LAZY_NNUE on: qsearch accumulators still exact, tree moves",
          bool(_qlz and _qnl) and _qlz[2] > 0 and _qlz[3] == 0
          and _qlz[5] == 0 and _qlz[1] != _qnl[1],
          f"{_qlz[2]:,} qsearch evals, {_qlz[3]} slot mismatches, "
          f"{_qlz[5]} push mismatches, {_qlz[1]:,} nodes vs {_qnl[1]:,} "
          "without the lazy bound" if _qlz and _qnl else "run failed")

# --- 5i3b. NNUE_FINNY: the refresh cache is bit-exact and used ---------- #
# The cache only changes HOW a refreshed accumulator is summed, so the tree
# must be node-identical to the scratch rebuild, nn_push's verify (a full
# refresh compared with every incremental slot) must stay clean, and the
# cache must actually serve refreshes. An endgame (king walks change the
# bucket often) plus Kiwipete, depth 9, verify on, fresh process per mode.
def _finny_run(on):
    code = ("import sys, ctypes; sys.path.insert(0, '.'); import chess, cengine\n"
            f"cengine.Engine.NNUE_FINNY = {on}\n"
            "e = cengine.Engine(); lib = e._lib; lib.set_nnue_verify(1)\n"
            "P = ctypes.POINTER(ctypes.c_uint64)\n"
            "lib.nn_finny_stats.argtypes = [P, P]\n"
            "lib.nnue_verify_stats.argtypes = [P, P]\n"
            "n = 0\n"
            "for f in ('8/5k2/3p4/1p1Pp2p/pP2Pp1P/P4P1K/8/8 b - - 0 50',\n"
            "          'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1'):\n"
            "    lib.cs_tt_reset(); e.get_best_move(chess.Board(f), 9); n += e.nodes\n"
            "a, b, c, d = (ctypes.c_uint64(0) for _ in range(4))\n"
            "lib.nn_finny_stats(ctypes.byref(a), ctypes.byref(b))\n"
            "lib.nnue_verify_stats(ctypes.byref(c), ctypes.byref(d))\n"
            "print('FNY', int(e.USE_NNUE), n, a.value, c.value, d.value)\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=300)
    for ln in r.stdout.splitlines():
        if ln.startswith("FNY "):
            return [int(x) for x in ln.split()[1:]]
    return None

_fon, _foff = _finny_run(True), _finny_run(False)
if _fon and _foff and not _fon[0]:
    print("  skip  NNUE_FINNY: net not armed on this build (no SIMD)")
else:
    check("NNUE_FINNY: node-identical to the scratch refresh, accumulators exact, cache used",
          bool(_fon and _foff) and _fon[1] == _foff[1] and _fon[2] > 0
          and _foff[2] == 0 and _fon[3] > 0 and _fon[4] == 0 and _foff[4] == 0,
          f"on {_fon[1]:,} nodes ({_fon[2]:,} cached refreshes, {_fon[4]} of "
          f"{_fon[3]:,} pushes bad) vs off {_foff[1]:,} nodes"
          if _fon and _foff else "run failed")

# --- 5i4. Search toggles from the engine survey engage when armed -------- #
# The shipped default is covered by the ladder pins. Flipped from that default
# (on for a dormant toggle, off for a v68/v69 default), each toggle must move the
# tree, or its screen would measure nothing: the node total over three
# positions at depth 10 must differ from the default run. Fresh process per run.
def _toggle_nodes(attr, val=None):
    # val None = the opposite of the shipped default (v68 turned SINGULAR_EXT
    # and IMPROVING on, so their engagement check now switches them OFF)
    if attr and val is None:
        import cengine as _ce
        val = "False" if getattr(_ce.Engine, attr) is True else "True"
    code = ("import sys; sys.path.insert(0, '.'); import chess, cengine\n"
            + (f"cengine.Engine.{attr} = {val}\n" if attr else "")
            + "e = cengine.Engine(); n = 0\n"
            "for f in ('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',\n"
            "          'r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 8',\n"
            "          'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1'):\n"
            "    e._lib.cs_tt_reset(); e.get_best_move(chess.Board(f), 10); n += e.nodes\n"
            "print('TGN', n)\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=300)
    for ln in r.stdout.splitlines():
        if ln.startswith("TGN "):
            return int(ln.split()[1])
    return None

_tg_off = _toggle_nodes(None)
for _attr in ("RFP_BLEND", "FH_BLEND", "NMP_CUT", "HINDSIGHT",
              "HIST_KEEP_ALL", "SINGULAR_EXT", "CORR_FULL",     # 2nd and 3rd search start warm
              "IMPROVING", "PRIOR_CM", "CONT_HIST", "QS_LAZY_NNUE",
              "CONT_HIST_46", "THREAT_HIST", "TT_CUT_BONUS",
              "KILLER_CLEAR", "MALUS_SHRINK", "TT_EVAL_EARLY", "FUT_BEST",
              "RESEARCH_ADJ", "ALPHA_RAISE", "MULTICUT_SCORE", "PROBCUT_STORE",
              "LMP_CHECK", "FUT_LMR", "LMP_FORMULA",
              "HIST_BONUS", "TT_KEEP_MOVE",
              "EVAL_SWING_HIST", "QS_LAZY_BOUND", "THREAT_HIST_QS"):
    _tg_on = _toggle_nodes(_attr)
    check(f"{_attr} flipped from its default: the tree moves (3 positions, d10)",
          _tg_off is not None and _tg_on is not None and _tg_on != _tg_off,
          f"flipped {_tg_on:,} vs default {_tg_off:,} nodes"
          if _tg_on is not None and _tg_off is not None else "run failed")

# The one-config-per-process guard is a hand-kept tuple. LAZY_NNUE and four
# others were pushed to the C side and missing from it, so a second Engine
# changed the first one's search without an error (21.12.2026). Every
# UPPERCASE attribute read after the guard must be in the tuple, or here.
_src = open("cengine.py", encoding="utf-8").read()
_i = _src.index("        fp = (self.")
_j = _src.index("        _SYNCED_FINGERPRINT = fp\n")
_k = _src.index("\n    def ", _j)
_names = lambda t: set(re.findall(r"self\.([A-Z][A-Z0-9_]+)\b", re.sub(r"#.*", "", t)))
_free = {"SMP_WORKERS",        # pushed again by every search
         "TB_DIFFICULT_CP"}    # Python side, one per instance
_gap = _names(_src[_j:_k]) - _names(_src[_i:_j]) - _free
check("config guard: every setting pushed after it is in its tuple",
      not _gap, "missing: " + ", ".join(sorted(_gap)))
# ... and a refused second config must leave the first engine's eval alone
_rf = subprocess.run([sys.executable, "-c",
    "import sys; sys.path.insert(0, '.'); import chess, cengine\n"
    "E = cengine.Engine; E.TT_BITS = 16; e = E()\n"
    "b = chess.Board('r2q1rk1/pp4pp/2p1b3/3pN3/3P4/4P3/PP3PPP/R2Q1RK1 w - - 0 1')\n"
    "class O(E): USE_OUTPOST = True; USE_KING_SHELTER = True\n"
    "v = e.evaluate_position(b)\n"
    "try: O(); print('RF accepted')\n"
    "except RuntimeError: print('RF', v == e.evaluate_position(b))\n"],
    capture_output=True, text=True, timeout=120).stdout.split()[-2:]
check("config guard: a refused second engine does not change the first one's eval",
      _rf == ["RF", "True"], str(_rf))

# TT_DEADSIG only judges entries of OLDER searches. On an empty table it must
# therefore change nothing (a root signature cut to 32 bits, or a signature
# that spills into the stored move, score or depth, fails here), and in a game
# through a small table it must change the tree. Each set is one process.
def _deadsig(on):
    code = ("import sys; sys.path.insert(0, '.'); import chess, cengine\n"
            f"cengine.Engine.TT_DEADSIG = {on}; cengine.Engine.TT_BITS = 16\n"
            "e = cengine.Engine(); e.use_book = e.use_tb = False; cold = []; game = 0\n"
            "for f in ('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',\n"
            "          'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1',\n"
            "          'n1n5/PPPk4/8/8/8/8/4Kppp/5N1N b - - 0 1'):\n"
            "    b = chess.Board(f); e.new_game(); e._lib.cs_tt_reset()\n"
            "    e.get_best_move(b, 10); cold.append(e.nodes_searched)\n"
            "    for _ in range(12):\n"
            "        b.push(e.get_best_move(b, 8)); game += e.nodes_searched\n"
            "        if b.is_game_over(): break\n"
            "print('DSG', *cold, game)\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=300)
    return next((ln.split()[1:] for ln in r.stdout.splitlines()
                 if ln.startswith("DSG ")), None)

_ds0, _ds1 = _deadsig(False), _deadsig(True)
check("TT_DEADSIG: exact on an empty table, engages over a game",
      bool(_ds0 and _ds1) and _ds0[0:3] == _ds1[0:3] and _ds0[3] != _ds1[3],
      f"off {_ds0}, on {_ds1}")

_ch = [_toggle_nodes("CAPT_HIST", v) for v in ("True", "2")]
check("CAPT_HIST = 2 (larger bonus): its own tree, not off and not mode 1",
      None not in _ch + [_tg_off] and len({*_ch, _tg_off}) == 3,
      f"mode 2 {_ch[1]:,} vs mode 1 {_ch[0]:,} vs off {_tg_off:,} nodes"
      if None not in _ch + [_tg_off] else "run failed")

_hs = [_toggle_nodes("HINDSIGHT", v) for v in ("True", "2")]
check("HINDSIGHT = 2 (centred): its own tree, not off and not mode 1",
      None not in _hs + [_tg_off] and len({*_hs, _tg_off}) == 3,
      f"mode 2 {_hs[1]:,} vs mode 1 {_hs[0]:,} vs off {_tg_off:,} nodes"
      if None not in _hs + [_tg_off] else "run failed")

_rd = _toggle_nodes("RFP_DEEP_STEP", str(cengine.Engine.RFP_MARGIN))
check("RFP_DEEP_STEP = RFP_MARGIN is the one-slope margin, node for node",
      _rd is not None and _rd == _tg_off, f"{_rd} vs default {_tg_off} nodes")
for _attr, _val in (("RFP_DEPTH", "8"), ("RFP_DEEP_STEP", "20"), ("RFP_MARGIN", "65"), ("RFP_MARGIN", "95"),
                    ("RAZOR_MARGIN", "400"), ("PROBCUT_MARGIN", "0")):
    _rd = _toggle_nodes(_attr, _val)
    check(f"{_attr} = {_val}: the tree moves", None not in (_rd, _tg_off) and _rd != _tg_off,
          f"{_rd:,} vs default {_tg_off:,} nodes" if None not in (_rd, _tg_off) else "run failed")

# CORR_FULL = 2 (the damped update) must be its own tree: neither the
# default nor mode 1. A mode switch that fell through to mode 1 passes the
# loop above but fails here.
_cf2 = _toggle_nodes("CORR_FULL", "2")
_cf1 = _toggle_nodes("CORR_FULL", "True")
check("CORR_FULL = 2 (damped): its own tree, not the default and not mode 1",
      None not in (_cf2, _cf1, _tg_off) and _cf2 not in (_cf1, _tg_off),
      f"mode 2 {_cf2:,} vs mode 1 {_cf1:,} vs default {_tg_off:,} nodes"
      if None not in (_cf2, _cf1, _tg_off) else "run failed")

_cf3 = _toggle_nodes("CORR_FULL", "3")     # 3 is the v72 default, so off is run too
_cf0 = _toggle_nodes("CORR_FULL", "False")
check("CORR_FULL = 3 (corrected first, residual target): its own tree",
      None not in (_cf3, _cf2, _cf1, _cf0)
      and _cf3 not in (_cf2, _cf1, _cf0),
      f"mode 3 {_cf3:,} vs mode 2 {_cf2:,} vs off {_cf0:,} nodes"
      if None not in (_cf3, _cf2, _cf0) else "run failed")

# CHECK_EXT_BUDGET must reach the C side. v70's default is 0 (no check
# extension), so v69's budget of 5 must give another tree.
_ce5 = _toggle_nodes("CHECK_EXT_BUDGET", "5")
check("CHECK_EXT_BUDGET = 5 (v69's check extension): the tree moves (3 positions, d10)",
      None not in (_ce5, _tg_off) and _ce5 != _tg_off,
      f"budget 5 {_ce5:,} vs default (0) {_tg_off:,} nodes"
      if None not in (_ce5, _tg_off) else "run failed")

# Under pressure (a 1.5 MiB table) the 2-way search must run and stay
# within 25% of direct-mapped over 16 UHO positions at depth 11 (measured
# 3,428,618 vs 3,263,598). Single positions swing 2x either way with the
# table policy, so fewer positions would read noise. This guards against a
# broken pair (out of range, crash, a probe that finds nothing) only; a
# subtle policy bug is left to the games.
def _tw_small(w):
    code = ("import sys, gzip; sys.path.insert(0, '.'); import chess, cengine\n"
            f"cengine.Engine.TT_WAYS = {w}; cengine.Engine.TT_BITS = 16\n"
            "e = cengine.Engine(); n = 0\n"
            "fens = [l.split(' c')[0].strip() for l in gzip.open("
            "'data/UHO_Lichess_4852_v1.epd.gz', 'rt')][:400:25]\n"
            "for f in fens:\n"
            "    e._lib.cs_tt_reset(); e.get_best_move(chess.Board(f), 11); n += e.nodes\n"
            "print('TWS', n)\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=600)
    for ln in r.stdout.splitlines():
        if ln.startswith("TWS "):
            return int(ln.split()[1])
    return None
_tws1, _tws2 = _tw_small(1), _tw_small(2)
check("TT_WAYS = 2 at a 1.5 MiB table: runs, its own tree, within 25% of direct-mapped (16 positions, d11)",
      None not in (_tws1, _tws2) and _tws1 != _tws2
      and abs(_tws2 - _tws1) <= _tws1 // 4,
      f"2-way {_tws2:,} vs direct-mapped {_tws1:,} nodes"
      if None not in (_tws1, _tws2) else "run failed")

# SE_DOUBLE only acts on top of SINGULAR_EXT: on-both must differ from SE
# alone, or the toggle is dead.
def _toggle_nodes2(attrs):
    code = ("import sys; sys.path.insert(0, '.'); import chess, cengine\n"
            + "".join(f"cengine.Engine.{a}\n" if "=" in a
                      else f"cengine.Engine.{a} = True\n" for a in attrs)
            + "e = cengine.Engine(); n = 0\n"
            "for f in ('r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 8',\n"
            "          'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1'):\n"
            "    e._lib.cs_tt_reset(); e.get_best_move(chess.Board(f), 12); n += e.nodes\n"
            "print('TGN', n)\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=300)
    for ln in r.stdout.splitlines():
        if ln.startswith("TGN "):
            return int(ln.split()[1])
    return None

# FUT_IMPROVING is only read while FUT_DECLINE is None (v72 tuned it to a number).
_fi = [_toggle_nodes2(["FUT_DECLINE = None", f"FUT_IMPROVING = {v}"]) for v in (0, 1, 2)]
check("FUT_IMPROVING = 1 and 2 with FUT_DECLINE None: two trees, both unlike off (2 positions, d12)",
      None not in _fi and len(set(_fi)) == 3,
      f"1: {_fi[1]:,}, 2: {_fi[2]:,}, off {_fi[0]:,} nodes"
      if None not in _fi else "run failed")

# TT_WAYS is an int (1 = v69 direct-mapped, 2 = pairs): 2 must move the tree.
# At depth 12, because v71's trees at depth 10 are too small for a collision.
_tw1, _tw2 = (_toggle_nodes2([f"TT_WAYS = {_w}"]) for _w in (1, 2))
check("TT_WAYS = 2 (2-way buckets): the tree moves (2 positions, d12)",
      None not in (_tw1, _tw2) and _tw1 != _tw2,
      f"2-way {_tw2:,} vs direct-mapped {_tw1:,} nodes"
      if None not in (_tw1, _tw2) else "run failed")
# LMP_DEEP is only read while LMP_FORMULA (v71 default) is off.
_ld1, _ld0 = (_toggle_nodes2(["LMP_FORMULA = False", f"LMP_DEEP = {_v}"])
              for _v in (True, False))
check("LMP_DEEP with LMP_FORMULA off: the tree moves (2 positions, d12)",
      None not in (_ld1, _ld0) and _ld1 != _ld0,
      f"on {_ld1:,} vs off {_ld0:,} nodes"
      if None not in (_ld1, _ld0) else "run failed")

_se1 = _toggle_nodes2(["SINGULAR_EXT"])
_se2 = _toggle_nodes2(["SINGULAR_EXT", "SE_DOUBLE"])
check("SE_DOUBLE on top of SINGULAR_EXT: the tree moves (2 positions, d12)",
      _se1 is not None and _se2 is not None and _se1 != _se2,
      f"SE {_se1:,} vs SE+double {_se2:,} nodes"
      if _se1 is not None and _se2 is not None else "run failed")
# SINGEXT_MIN_DEPTH / SINGEXT_MARGIN must reach the C side: each swept value
# gives its own tree on top of SINGULAR_EXT.
for _sp in ("SINGEXT_MARGIN = 1", "SINGEXT_MIN_DEPTH = 6"):
    _spn = _toggle_nodes2(["SINGULAR_EXT", _sp])
    check(f"{_sp} on top of SINGULAR_EXT: the tree moves (2 positions, d12)",
          _se1 is not None and _spn is not None and _spn != _se1,
          f"SE {_se1:,} vs {_sp} {_spn:,} nodes"
          if _se1 is not None and _spn is not None else "run failed")
# LMR_CHIST reads the continuation rows, so it is checked with CONT_HIST on
# (both are v68 defaults): CONT_HIST alone must differ from both on.
_lc1 = _toggle_nodes2(["CONT_HIST", "LMR_CHIST = False"])
_lc2 = _toggle_nodes2(["CONT_HIST", "LMR_CHIST"])
check("LMR_CHIST on top of CONT_HIST: the tree moves (2 positions, d12)",
      _lc1 is not None and _lc2 is not None and _lc1 != _lc2,
      f"CONT_HIST {_lc1:,} vs +LMR_CHIST {_lc2:,} nodes"
      if _lc1 is not None and _lc2 is not None else "run failed")
# ASP_DEPTH_CUT lives in the Python aspiration loop, not in the C setters
_adc, _adc0 = _toggle_nodes2(["ASP_DEPTH_CUT = True"]), _toggle_nodes2([])
check("ASP_DEPTH_CUT: the tree moves (2 positions, d12)",
      None not in (_adc, _adc0) and _adc != _adc0,
      f"{_adc:,} vs default {_adc0:,} nodes"
      if None not in (_adc, _adc0) else "run failed")

# TUNE CONSTANTS (30.12.2026): every one must move the tree on its own, and the
# default must come back afterwards. One process: push_tune() hands a changed
# attribute to the C side, new_game() and a TT reset clear what was learned.
# HIST_BONUS and CORR_FULL 3 are on, because four constants are read only there.
_tn_code = r"""
import sys; sys.path.insert(0, '.'); import chess, cengine
cengine.Engine.HIST_BONUS = True; cengine.Engine.CORR_FULL = 3
e = cengine.Engine()
def nodes():
    n = 0
    for f in ('r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 8',
              'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1',
              '8/5pk1/3p2p1/2pPp2p/2P1P2P/3K1PP1/8/4B3 w - - 0 1'):
        e.new_game(); e._lib.cs_tt_reset()
        e.get_best_move(chess.Board(f), 12); n += e.nodes
    return n
base = nodes(); still = []
for name, v in (('LMR_BASE', 0.4), ('HIST_BONUS_SLOPE', 90), ('HIST_BONUS_CAP', 700),
                ('FUT_DECLINE', 90), ('NULL_EVAL_DIV', 90), ('LMP_BASE', 5), ('LMP_SLOPE', 0.6),
                ('CORR_FULL_WEIGHT', 45), ('CORR_FULL_GAIN', 70), ('IIR_MIN_DEPTH', 2),
                ('NULL_BASE', 2.6), ('NULL_DIV', 3.3), ('SINGEXT_MARGIN', 1.2),
                ('ASP_BASE', 7), ('ASP_SCORE_DIV', 700), ('ASP_GROWTH', 1.5)):
    old = getattr(e, name); e.retune(name, v)
    if nodes() == base: still.append(name)
    e.retune(name, old)
back = nodes()
iir = e.IIR_MIN_DEPTH
try:
    e.retune('IIR_MIN_DEPTH', 99); refused = False
except ValueError:
    refused = e.IIR_MIN_DEPTH == iir
print('TNC', base, back, refused, ','.join(still) or '-')
"""
_tn = subprocess.run([sys.executable, "-c", _tn_code], capture_output=True, text=True, timeout=300)
_tnl = [ln.split() for ln in _tn.stdout.splitlines() if ln.startswith("TNC ")]
check("tune constants: each of the 16 moves the tree, the default comes back, a bad value raises",
      bool(_tnl) and _tnl[0][1] == _tnl[0][2] and _tnl[0][3:] == ["True", "-"],
      f"nodes {_tnl[0][1]} / {_tnl[0][2]} after, refused {_tnl[0][3]}, without effect: {_tnl[0][4]}"
      if _tnl else "run failed: " + _tn.stderr[-200:])

# The six quiet-move ideas of 30.12.2026: each must move the tree on top of
# HIST_BONUS (QUIET_HIST_PRUNE needs its larger history values).
_qi0 = _toggle_nodes2(["HIST_BONUS"])
_qi1 = _toggle_nodes2(["HIST_BONUS", "CUTNODE_LMR"])
_qi = {_v: _toggle_nodes2(["HIST_BONUS", _v]) for _v in
       ("LMR_TTCAP", "LMR_FAILHIGH", "LMR_CHECK", "CONT_LMR",
        "QUIET_HIST_PRUNE = 1000", "CUTNODE_LMR = 2")}
check("LMR_TTCAP, LMR_FAILHIGH, LMR_CHECK, CONT_LMR, QUIET_HIST_PRUNE, CUTNODE_LMR 2: each moves the tree (2 positions, d12)",
      None not in (_qi0, _qi1, *_qi.values())
      and _qi0 not in _qi.values() and _qi["CUTNODE_LMR = 2"] != _qi1,
      f"default {_qi0}, " + ", ".join(f"{_k} {_n}" for _k, _n in _qi.items()))

# HIST_BONUS_CHIST_DIV must reach the C side: on top of HIST_BONUS another
# divisor gives another tree. With HIST_BONUS off the divisor is not read, so
# the tree must not move.
_hb1 = _toggle_nodes2(["HIST_BONUS"])
_hb2 = _toggle_nodes2(["HIST_BONUS", "HIST_BONUS_CHIST_DIV = 6144"])
check("HIST_BONUS_CHIST_DIV = 6144 on top of HIST_BONUS: the tree moves (2 positions, d12)",
      _hb1 is not None and _hb2 is not None and _hb1 != _hb2,
      f"default {_hb1:,} vs 6144 {_hb2:,} nodes"
      if _hb1 is not None and _hb2 is not None else "run failed")
_hb3 = _toggle_nodes2(["HIST_BONUS = False"])
_hb4 = _toggle_nodes2(["HIST_BONUS = False", "HIST_BONUS_CHIST_DIV = 6144"])
check("HIST_BONUS_CHIST_DIV = 6144 with HIST_BONUS off: the tree does not move (2 positions, d12)",
      _hb3 is not None and _hb4 is not None and _hb3 == _hb4,
      f"default {_hb3:,} vs 6144 {_hb4:,} nodes"
      if _hb3 is not None and _hb4 is not None else "run failed")
# Pin: SINGULAR_EXT alone must stay the tree of 20bbe2d. A first SE_DOUBLE
# draft split its if/else chain and silently changed SE alone; the check
# above could not see it. Re-pin only on a deliberate SINGULAR_EXT change
# (or a change to the default search, which moves every tree).
# Since v68 the defaults add CONT_HIST, LMR_CHIST and IMPROVING, so "alone"
# switches those three off again: the v67 base plus SINGULAR_EXT. v69 adds
# QS_NNUE, which goes off too; v70 adds THREAT_HIST, TT_EVAL_EARLY,
# QS_LAZY_NNUE and CHECK_EXT_BUDGET 0, which go back to v69's values. v71 adds
# the v17 net, three search toggles and the tuned constants, and v72 the v18
# net, HIST_BONUS, CORR_FULL 3, TT_KEEP_MOVE and 23 more constants: all back too.
# (SEE_SCALED_K 75, LMR_DIV 170 and the v15 net are the values of the pin.)
_se1v67 = _toggle_nodes2(["SINGULAR_EXT", "CONT_HIST = False",
                          "LMR_CHIST = False", "IMPROVING = False",
                          "QS_NNUE = False", "THREAT_HIST = False",
                          "TT_EVAL_EARLY = False", "QS_LAZY_NNUE = False",
                          "CHECK_EXT_BUDGET = 5",
                          "NNUE_FILE = 'NNUE/nets/nnue_v15_4f85b4f247cd.nnue'",
                          "NNUE_TEMPO = 15", "TT_CUT_BONUS = False",
                          "KILLER_CLEAR = False", "LMP_FORMULA = False",
                          "LMP_DEEP = False", "RFP_MARGIN = 80",
                          "FUT_MARGIN = 150", "DELTA_MARGIN = 200",
                          "PROBCUT_MARGIN = 200", "SEE_SCALED_K = 75",
                          "LAZY_NNUE_MARGIN = 200", "LMR_DIV = 170",
                          "NULL_DIV = 6", "HIST_BONUS = False",
                          "CORR_FULL = False", "TT_KEEP_MOVE = False",
                          "QS_LAZY_MARGIN = 200", "SINGEXT_MARGIN = 2",
                          "LMR_BASE = 0.75", "FUT_DECLINE = None",
                          "NULL_BASE = 2", "NULL_EVAL_DIV = 200",
                          "IIR_MIN_DEPTH = 4", "ASP_BASE = 14",
                          "ASP_GROWTH = 0.5"])
check("SINGULAR_EXT alone: the committed tree (pin 873,213, 2 positions d12)",
      _se1v67 == 873213,
      f"{_se1v67:,} nodes" if _se1v67 is not None else "run failed")

# --- 5i4b. HIST_KEEP_ALL: kept across moves, wiped per game ------------- #
# Search B cold, then A then B (B starts warm: must differ), then A,
# new_game(), B (must equal the cold B exactly). TT reset before each search,
# so only the history tables carry over; CONT_HIST on so the continuation
# table is covered too. Fresh process.
_hk_code = (
    "import sys; sys.path.insert(0, '.'); import chess, cengine\n"
    "cengine.Engine.HIST_KEEP_ALL = True\n"
    "cengine.Engine.CONT_HIST = True\n"
    "e = cengine.Engine(); L = e._lib\n"
    "A = chess.Board('r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 8')\n"
    "B = chess.Board('r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1')\n"
    "def run(b):\n"
    "    L.cs_tt_reset(); e.get_best_move(b, 9); return e.nodes\n"
    "cold = run(B); run(A); warm = run(B); run(A); e.new_game(); fresh = run(B)\n"
    "print('HKA', cold, warm, fresh)\n")
try:
    _r = subprocess.run([sys.executable, "-c", _hk_code], capture_output=True,
                        text=True, timeout=120)
    _ln = [x for x in _r.stdout.splitlines() if x.startswith("HKA ")]
    _v = [int(x) for x in _ln[0].split()[1:]] if _ln else None
except subprocess.TimeoutExpired:
    _v = None
check("HIST_KEEP_ALL: tables kept across moves, wiped by new_game",
      bool(_v) and _v[1] != _v[0] and _v[2] == _v[0],
      f"cold {_v[0]:,}, warm {_v[1]:,}, after new_game {_v[2]:,}" if _v
      else "run failed")

# --- 5i4c. CORR_FULL: learned across moves, wiped per game -------------- #
# Same oracle as 5i4b for the correction tables: B cold, then A + B (warm,
# must differ), then A + new_game() + B (must equal cold B).
_cf_code = _hk_code.replace("cengine.Engine.HIST_KEEP_ALL = True\n"
                            "cengine.Engine.CONT_HIST = True\n",
                            "cengine.Engine.CORR_FULL = True\n")
try:
    _r = subprocess.run([sys.executable, "-c", _cf_code], capture_output=True,
                        text=True, timeout=120)
    _ln = [x for x in _r.stdout.splitlines() if x.startswith("HKA ")]
    _v = [int(x) for x in _ln[0].split()[1:]] if _ln else None
except subprocess.TimeoutExpired:
    _v = None
check("CORR_FULL: corrections kept across moves, wiped by new_game",
      bool(_v) and "CORR_FULL" in _cf_code and _v[1] != _v[0]
      and _v[2] == _v[0],
      f"cold {_v[0]:,}, warm {_v[1]:,}, after new_game {_v[2]:,}" if _v
      else "run failed")
_corr_code = _cf_code.replace("CORR_FULL = True", "CORR_HIST = True")
try:
    _r = subprocess.run([sys.executable, "-c", _corr_code], capture_output=True,
                        text=True, timeout=120)
    _ln = [x for x in _r.stdout.splitlines() if x.startswith("HKA ")]
    _v = [int(x) for x in _ln[0].split()[1:]] if _ln else None
except subprocess.TimeoutExpired:
    _v = None
check("CORR_HIST: kept across moves, wiped by new_game",
      bool(_v) and "CORR_HIST" in _corr_code and _v[1] != _v[0]
      and _v[2] == _v[0],
      f"cold {_v[0]:,}, warm {_v[1]:,}, after new_game {_v[2]:,}" if _v
      else "run failed")
_keep_code = _cf_code.replace("CORR_FULL = True", "HIST_KEEP = True")
try:
    _r = subprocess.run([sys.executable, "-c", _keep_code], capture_output=True,
                        text=True, timeout=120)
    _ln = [x for x in _r.stdout.splitlines() if x.startswith("HKA ")]
    _v = [int(x) for x in _ln[0].split()[1:]] if _ln else None
except subprocess.TimeoutExpired:
    _v = None
check("HIST_KEEP: kept across moves, wiped by new_game",
      bool(_v) and "HIST_KEEP" in _keep_code and _v[1] != _v[0]
      and _v[2] == _v[0],
      f"cold {_v[0]:,}, warm {_v[1]:,}, after new_game {_v[2]:,}" if _v
      else "run failed")
# Mode 2 learns into the same tables with another rule: the same wipe oracle.
_cf2_code = _cf_code.replace("CORR_FULL = True", "CORR_FULL = 2")
try:
    _r = subprocess.run([sys.executable, "-c", _cf2_code], capture_output=True,
                        text=True, timeout=120)
    _ln = [x for x in _r.stdout.splitlines() if x.startswith("HKA ")]
    _v = [int(x) for x in _ln[0].split()[1:]] if _ln else None
except subprocess.TimeoutExpired:
    _v = None
check("CORR_FULL = 2: corrections kept across moves, wiped by new_game",
      bool(_v) and "CORR_FULL = 2" in _cf2_code and _v[1] != _v[0]
      and _v[2] == _v[0],
      f"cold {_v[0]:,}, warm {_v[1]:,}, after new_game {_v[2]:,}" if _v
      else "run failed")
# The same over UCI: cuci.py must search every move on one thread, because the
# tables are per thread. With a new thread per `go` (until 31.12.2026) the
# second search of B was as cold as the first. ucinewgame and Clear Hash wipe.
def _uci_warm():
    a, b = ("position fen r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 8",
            "position fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1")
    p = subprocess.Popen([sys.executable, "cuci.py"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, bufsize=1)
    guard = threading.Timer(120, p.kill)
    guard.start()
    out = []
    try:
        p.stdin.write("setoption name OwnBook value false\n")
        for pre, pos in (("ucinewgame", b), ("ucinewgame", a), (None, b),
                         ("ucinewgame", b), (None, a),
                         ("setoption name Clear Hash", b)):
            p.stdin.write((pre + "\n" if pre else "") + pos + "\ngo depth 9\n")
            n = None
            for ln in p.stdout:
                if ln.startswith("info depth") and " nodes " in ln:
                    n = int(ln.split(" nodes ")[1].split()[0])
                elif ln.startswith("bestmove"):
                    break
            out.append(n)
        p.stdin.write("quit\n")
        p.stdin.flush()
        p.wait(timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        out = []
    finally:
        guard.cancel()
        p.kill()
    return out

_uw = _uci_warm()
check("cuci.py: learned tables kept between moves, wiped by ucinewgame and Clear Hash",
      len(_uw) == 6 and None not in _uw and _uw[2] != _uw[0]
      and _uw[3] == _uw[0] and _uw[5] == _uw[0],
      f"B cold {_uw[0]}, after A {_uw[2]}, ucinewgame {_uw[3]}, Clear Hash {_uw[5]}"
      if len(_uw) == 6 else "run failed")
# CORR_START: a new game loads the file. The file gives its own tree, new_game
# brings the start tables back, a table of zeros is node-exact with off, and a
# file of the wrong size stops the engine instead of loading a part of it.
def _corr_start(on, path=None):
    code = _cf_code.replace("CORR_FULL = True", f"CORR_START = {on}")
    if path:
        code = code.replace("e = cengine.Engine()", f"cengine.Engine.CORR_START_FILE = {path!r}\n"
                            "e = cengine.Engine()", 1)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, timeout=120)
    return next(([int(x) for x in ln.split()[1:]] for ln in r.stdout.splitlines()
                 if ln.startswith("HKA ")), "wrong size" if "wrong size" in r.stderr else None)

with tempfile.TemporaryDirectory() as _d:
    _zero, _short = os.path.join(_d, "zero"), os.path.join(_d, "short")
    with open(_zero, "wb") as _f:
        _f.write(bytes(196608))
    with open(_short, "wb") as _f:
        _f.write(bytes(196606))
    _cs = [_corr_start(False), _corr_start(True), _corr_start(True, _zero),
           _corr_start(True, _short)]
check("CORR_START: loads at a new game, zeros are node-exact, a short file raises",
      isinstance(_cs[0], list) and isinstance(_cs[1], list)
      and _cs[1][0] != _cs[0][0] and _cs[1][2] == _cs[1][0] != _cs[1][1]
      and _cs[2] == _cs[0] and _cs[3] == "wrong size",
      f"cold/warm/new game: off {_cs[0]}, on {_cs[1]}, zeros {_cs[2]}, short file: {_cs[3]}")

# --- 5i5. NODE_TM: the root node share the time manager reads ------------ #
# cs_root_node_frac must report the best move's share of this game move's
# root nodes: -1 before any search, in (0, 1] after one. Then a timed
# NODE_TM search must read the share (a spy counts the calls, so a removed
# factor fails) and still return a legal move inside its budget. Fresh
# process.
_ntm_code = (
    "import sys, time, ctypes; sys.path.insert(0, '.'); import chess, cengine\n"
    "cengine.Engine.NODE_TM = True\n"
    "e = cengine.Engine(); lib = e._lib\n"
    "b = chess.Board('r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 8')\n"
    "lib.cs_search_begin((ctypes.c_uint64 * 1)(0), 0, ctypes.c_double(0.0))\n"
    "pre = lib.cs_root_node_frac(0)\n"
    "m = e.get_best_move(b, 9)\n"
    "best = lib.cs_root_node_frac(e._lib.cs_tt_probe_move(*e._bargs(b)))\n"
    "real = lib.cs_root_node_frac; calls = []\n"
    "def spy(k):\n"
    "    v = real(k); calls.append(v); return v\n"
    "lib.cs_root_node_frac = spy\n"
    "t0 = time.perf_counter(); m2 = e.get_best_move_timed(b, 0.5)\n"
    "dt = time.perf_counter() - t0\n"
    "print('NTM', pre, best, int(m2 in b.legal_moves), dt, len(calls))\n")
try:
    _r = subprocess.run([sys.executable, "-c", _ntm_code], capture_output=True,
                        text=True, timeout=120)
    _ln = [x for x in _r.stdout.splitlines() if x.startswith("NTM ")]
    _v = _ln[0].split()[1:] if _ln else None
except subprocess.TimeoutExpired:
    _v = None
check("NODE_TM: root node share sane, timed search legal and in budget",
      bool(_v) and float(_v[0]) == -1.0 and 0.0 < float(_v[1]) <= 1.0
      and _v[2] == "1" and float(_v[3]) < 2.5 and int(_v[4]) > 0,
      f"before {_v[0]}, best-move share {float(_v[1]):.3f}, legal {_v[2]}, "
      f"0.5 s search took {float(_v[3]):.2f} s, share read {_v[4]}x" if _v
      else (_r.stderr.strip().splitlines() or ["no output"])[-1][:90])

# --- 5i6. Depth-1 rescue: a move without finishing, but never unbounded --- #
# A stop before any root move is done re-arms depth 1 (dc0bda9). Kiwipete's
# stop lands like cuci's `go`+`stop` race (stop() inside the go-pending
# window, so the ID loop breaks before depth 1; a 1e-6 s deadline would NOT
# reach the rescue: depth 1 is 687 nodes and the clock is polled every 4,096)
# and must still get a searched move (e2a6 since v69's QS_NNUE; c3b5 before
# it), not legal[0]'s hanging Nxf7. The
# mates2000 position whose depth 1 costs >2M nodes (eight promoting pawns)
# must answer a 0.25 s search in well under 2 s (uncapped: 585 s). Fresh
# process with a timeout, so a regression fails instead of hanging the suite.
_d1_code = (
    "import sys, time; sys.path.insert(0, '.'); import chess, cengine\n"
    "e = cengine.Engine()\n"
    "kp = chess.Board('r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1')\n"
    "e._lib.cs_tt_reset(); e._go_pending = True; e.stop()\n"
    "m1 = e.get_best_move_timed(kp, 5.0); d1 = e.last_depth\n"
    "net = e.safety_net_hits\n"
    "bad = chess.Board('N7/PPPPPPPP/K1k3rB/b1pnnb1p/8/1r6/pp3p2/7q w - - 0 1')\n"
    "e._lib.cs_tt_reset(); t0 = time.perf_counter()\n"
    "m2 = e.get_best_move_timed(bad, 0.25); dt = time.perf_counter() - t0\n"
    "print('D1R', m1, net, int(m2 in bad.legal_moves), dt, d1)\n")
try:
    _r = subprocess.run([sys.executable, "-c", _d1_code], capture_output=True,
                        text=True, timeout=60)
    _ln = [x for x in _r.stdout.splitlines() if x.startswith("D1R ")]
    _v = _ln[0].split()[1:] if _ln else None
    _why = (_r.stderr.strip().splitlines() or ["no output"])[-1][:90]
except subprocess.TimeoutExpired:
    _v, _why = None, "timed out after 60 s: the rescue is unbounded"
check("depth-1 rescue: Kiwipete gets a searched move, a 2M-node depth 1 "
      "stays in budget",
      bool(_v) and _v[0] == "e2a6" and _v[1] == "0" and _v[2] == "1"
      and float(_v[3]) < 2.0 and _v[4] == "1",
      f"Kiwipete {_v[0]} at depth {_v[4]} (net {_v[1]}), promotion storm "
      f"legal {_v[2]} in {float(_v[3]):.2f} s" if _v else _why)

# --- 5j. FI-82: SPRT tranche pooling (harness, no games played) ---------- #
# The pooled statistic decides campaigns; the two ways to corrupt it are
# pooling the wrong experiment and pooling overlapping shards. Subprocess so a
# match.py import cannot disturb anything above.
_t_sprt = os.path.join("testing", "test_sprt_resume.py")
if os.path.exists(_t_sprt):
    try:
        r = subprocess.run([sys.executable, _t_sprt],
                           capture_output=True, text=True, timeout=180)
        check("SPRT resume: pooling, fingerprint + offset refusals (FI-82)",
              r.returncode == 0,
              "" if r.returncode == 0
              else (r.stdout + r.stderr).strip().splitlines()[-1][:90])
    except subprocess.TimeoutExpired:
        check("SPRT resume: pooling, fingerprint + offset refusals (FI-82)",
              False, "timeout")

# --- 5j2. FI-100 / FI-101 / FI-102: the measurement readers --------------- #
# Each decides whether a campaign's or a bench's numbers are trustworthy --
# engagement, whether the calibration held, and whether the work actually
# fell -- so their own parsers need a gate. Each ships a --selftest with a
# control it must fail on; run them the same way as 5j. FI-102's real
# acceptance controls need Linux perf and are NOT covered here; its --selftest
# gates the parser and the one-sided rule only, and says so.
for _script, _label in ((os.path.join("testing", "pair_identity.py"),
                         "pair identity: mirror pairs + ptnml (FI-100)"),
                        (os.path.join("testing", "nodes_calibration.py"),
                         "nodes calibration: bench vs operating (FI-101)"),
                        (os.path.join("bench", "instr_bench.py"),
                         "instr_bench: perf parse + one-sided rule (FI-102)"),
                        (os.path.join("bench", "ebf.py"),
                         "ebf: ln(nodes)~depth fit + refusal control (FI-108)")):
    if not os.path.exists(_script):
        continue
    try:
        r = subprocess.run([sys.executable, _script, "--selftest"],
                           capture_output=True, text=True, timeout=120)
        check(_label, r.returncode == 0,
              "" if r.returncode == 0
              else (r.stdout + r.stderr).strip().splitlines()[-1][:90])
    except subprocess.TimeoutExpired:
        check(_label, False, "timeout")

# --- 5j3. FI-89: repetition semantics vs the ARBITER ---------------------- #
# Cross-checked against python-chess's can_claim_threefold_repetition(), not
# against a reading of the rule. Runs with REP_STRICT both ways: the OFF column
# must keep disagreeing with the arbiter (or the test measures nothing) and the
# in-tree case must draw on the first match in BOTH modes. Subprocess -- it
# loads csearch.so through its own ctypes handle.
_t_rep = os.path.join("testing", "test_rep_strict.py")
if os.path.exists(_t_rep):
    try:
        r = subprocess.run([sys.executable, _t_rep],
                           capture_output=True, text=True, timeout=180)
        check("FI-89: repetition rule agrees with the arbiter (REP_STRICT)",
              r.returncode == 0,
              "" if r.returncode == 0
              else (r.stdout + r.stderr).strip().splitlines()[-1][:90])
    except subprocess.TimeoutExpired:
        check("FI-89: repetition rule agrees with the arbiter (REP_STRICT)",
              False, "timeout")

# --- 5j3b. cuci.py's WDL constants match data/wdl_model.json ------------- #
# cuci hardcodes the model because the PyInstaller binary ships without data/.
# That is the right call and it has now drifted from the json THREE times,
# each caught by eye a release or more later. The curves happened to agree to
# 0.2pp the last time; that was luck, not a guarantee. Compare the numbers.
try:
    import json as _json
    with open(os.path.join("data", "wdl_model.json"), encoding="utf-8") as _f:
        _wm = _json.load(_f)
    import cuci as _cu
    _same = (_cu._WDL_AS == _wm["as"] and _cu._WDL_BS == _wm["bs"]
             and _cu._WDL_PHASE_MAX == _wm["phase_max"]
             and _cu._WDL_PHASE_CLAMP_MIN == _wm["phase_clamp_min"])
    check("cuci WDL constants match data/wdl_model.json", _same,
          "" if _same else
          f"cuci as={_cu._WDL_AS[:2]}... json as={_wm['as'][:2]}... "
          f"-- run `python3 tuning/fit_wdl_model.py --sync-only`")
    # The NNUE pair is DORMANT (nothing reads it while USE_NNUE is False) but
    # is still pinned: an unread constant that has silently drifted is worse
    # than one that was never there, because the switch-on looks safe.
    _np = os.path.join("data", "wdl_model_nnue.json")
    if os.path.exists(_np):
        with open(_np, encoding="utf-8") as _f:
            _wn = _json.load(_f)
        _nsame = (_cu._WDL_AS_NNUE == _wn["as"] and _cu._WDL_BS_NNUE == _wn["bs"])
        check("cuci NNUE WDL constants match data/wdl_model_nnue.json (dormant)",
              _nsame, "" if _nsame else
              "-- run `python3 tuning/fit_wdl_model.py --sync-only`")
except FileNotFoundError:
    pass                                  # no json in this checkout: not a failure
except Exception as _ex:                  # noqa: BLE001
    check("cuci WDL constants match data/wdl_model.json", False, repr(_ex))

# --- 5j4. WDL adjudication corpus + per-family model ---------------------- #
# Both of these pin SILENT failures, which is exactly what a selftest is for.
# The family guard exists because NNUE logs were dropped from the WDL fit with
# no message (their base names carry no version number), and the per-family
# consumer because an NNUE arm was being adjudicated on hand-crafted-eval
# thresholds -- neither shows up as an error, only as a drifted draw rate.
# No --selftest arg: these run their own checks and exit non-zero on failure.
for _wdl_t, _wdl_label in (
        (os.path.join("testing", "test_wdl_family.py"),
         "WDL corpus is gated by eval FAMILY, not just era"),
        (os.path.join("testing", "test_wdl_nnue_model.py"),
         "WDL: --nnue fits its own model and match.py loads it per side"),
        (os.path.join("testing", "test_avx2_kernel.py"),
         "FI-110: x86 NNUE dot kernel == scalar (skips off x86)"),
        (os.path.join("testing", "test_avx2_forward.py"),
         "x86 NNUE whole-net kernel == nn_tail (skips off x86)"),
        (os.path.join("testing", "test_see_ge.py"),
         "the search's own SEE == eval_c.c's see()"),
        (os.path.join("testing", "test_fast_search.py"),
         "FAST_SEARCH: shipped values run the fast instance, same tree")):
    if not os.path.exists(_wdl_t):
        skip(f"{_wdl_t} is not in this checkout: {_wdl_label}")
        continue
    try:
        r = subprocess.run([sys.executable, _wdl_t],
                           capture_output=True, text=True, timeout=180)
        check(_wdl_label, r.returncode == 0,
              "" if r.returncode == 0
              else (r.stdout + r.stderr).strip().splitlines()[-1][:90])
    except subprocess.TimeoutExpired:
        check(_wdl_label, False, "timeout")

# --- 5k. NNUE unit checks (FI-15, dormant build-out) --------------------- #
# Runs in a SUBPROCESS: cengine's FB-04 one-process-one-config rule forbids
# a second, differently-configured Engine in this process. Exit 42 = no net
# file on disk = SKIP (the build is dormant until a net is trained); the
# pinned ladder above is never touched (USE_NNUE stays False here).
if os.path.exists(os.path.join("NNUE", "selftest_nnue.py")):
    try:
        r = subprocess.run(
            [sys.executable, os.path.join("NNUE", "selftest_nnue.py")],
            capture_output=True, text=True, timeout=600)
        if r.returncode == 42:
            print(); skip("NNUE checks (no net file -- dormant FI-15 build)")
        else:
            tail = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
            check("NNUE unit checks (toy net, subprocess)",
                  r.returncode == 0, tail)
    except subprocess.TimeoutExpired:
        check("NNUE unit checks (toy net, subprocess)", False, "timeout")

# --- 5l. NNUE at the widest accumulator (H=512) -------------------------- #
# The shipped net is 256 wide and exercises none of the 512-lane paths, so a
# seeded random 512 net runs both Phase-4 gates: C forward == numpy reference
# exactly, and incremental pushes == full refresh. Subprocesses, for the same
# one-process-one-config reason as 5k.
if os.path.exists(os.path.join("NNUE", "verify_c.py")):
    for _gate, _extra, _label in (
            ("forward", ["--positions", "2000"],
             "NNUE H=512 forward == numpy reference (2,000 pos)"),
            ("increment", ["--pushes", "200000"],
             "NNUE H=512 incremental accumulator == full refresh"),
            # layer 1 on the 1/128 weight grid has its own activation shift, in
            # the general tail (d2 32) and in the arm64 kernel (d2 16)
            ("forward", ["--positions", "2000", "--l1-grid", "128"],
             "NNUE layer-1 grid 128: forward == numpy reference (2,000 pos)"),
            ("forward", ["--positions", "2000", "--l1-grid", "128", "--d2",
                         "16"],
             "NNUE layer-1 grid 128, d2 16: forward == numpy reference")):
        try:
            r = subprocess.run(
                [sys.executable, os.path.join("NNUE", "verify_c.py"), _gate,
                 "--hidden", "512"] + _extra,
                capture_output=True, text=True, timeout=300)
            tail = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
            check(_label, r.returncode == 0, tail[:90])
        except subprocess.TimeoutExpired:
            check(_label, False, "timeout")

# --- 5m. NNUE pawn-pair inputs (N8, feature set 2) ---------------------- #
# No shipped net has pair rows, so a seeded random pairs net runs both
# Phase-4 gates (C forward == numpy reference with the pair features,
# pawn-move pair deltas == full refresh), and the shipped net re-saved with
# ZERO pair rows must search the bench positions node-for-node like the
# original: every pair path runs and adds zeros. A dropped capture column in
# the pairs push path read 163,146 nodes against 280,180 (planted, 21.12.2026).
if os.path.exists(os.path.join("NNUE", "verify_c.py")):
    for _gate, _extra, _label in (
            ("forward", ["--pairs", "--positions", "2000"],
             "NNUE pawn pairs: forward == numpy reference (2,000 pos)"),
            ("increment", ["--pairs", "--pushes", "200000"],
             "NNUE pawn pairs: incremental == full refresh"),
            ("zeropairs", [],
             "NNUE pawn pairs: zero pair rows == shipped net, node-exact")):
        try:
            r = subprocess.run(
                [sys.executable, os.path.join("NNUE", "verify_c.py"), _gate]
                + _extra, capture_output=True, text=True, timeout=300)
            tail = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
            if r.returncode == 42:      # zeropairs on a net that has pairs
                skip(_label + " (shipped net has pair rows)")
                continue
            check(_label, r.returncode == 0, tail[:90])
        except subprocess.TimeoutExpired:
            check(_label, False, "timeout")

# --- 6. optional pieces: report, don't fail ------------------------------ #
print("\noptional:")
print(f"  {'ok  ' if os.path.exists('data/wdl_model.json') else 'none'}  data/wdl_model.json "
      "(match.py adjudication; tuning/fit_wdl_model.py writes it)")
for book in ("data/UHO_4060_v4.epd", "data/fen.txt"):
    print(f"  {'ok  ' if os.path.exists(book) else 'none'}  {book}")

# --- 7. Old Engine snapshots ready for A/B? ------------------------------ #
snaps_missing = []
if os.path.isdir("Old Engine"):
    for d in sorted(os.listdir("Old Engine"), key=lambda s: (len(s), s)):
        sdir = os.path.join("Old Engine", d)
        if not os.path.isdir(sdir):
            continue
        # every library setup.sh builds, not just eval_c: a snapshot with
        # eval_c.so but no csearch.so read "ok" and ran its search in Python
        if any(os.path.exists(os.path.join(sdir, f"{lib}.c"))
               and not os.path.exists(os.path.join(sdir, f"{lib}.so"))
               for lib in ("eval_c", "movegen", "csearch")):
            snaps_missing.append(d)
    if snaps_missing:
        print(f"  note  Old Engine snapshots without built .so: "
              f"{', '.join(snaps_missing)} -- run ./setup.sh before using them "
              "as A/B baselines (their engines would fall back to slow Python eval)")
    else:
        print("  ok    all Old Engine snapshots with C sources have built .so")

    # Snapshots 51+ single-TU-include the LIVE NNUE/nnue.c, so an edit there
    # that calls into the current csearch.c stops every one of them building.
    # setup.sh swallows that ("skip ... did not compile") and a machine with
    # stale .so files never notices -- only a fresh box does, at A/B load
    # time. Chess960 did exactly this. A syntax-only pass costs ~1s for all.
    # KNOWN broken: none. 51-54 failed from E-04 (683c2aa, 2026-09-11) until
    # nnue.c stopped reading Board.a_ph where the Board lacks it (e8072ee).
    # A snapshot listed here is expected to fail, so a NEW breakage fails the
    # check and so does a repair (drop it from the set then).
    _NN_SNAPS_KNOWN_BROKEN = set()
    import shutil
    _cc = shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
    _nn_snaps = []
    for d in sorted(os.listdir("Old Engine"), key=lambda s: (len(s), s)):
        _cs = os.path.join("Old Engine", d, "csearch.c")
        if os.path.isfile(_cs):
            with open(_cs, encoding="utf-8", errors="replace") as fh:
                if '#include "NNUE/nnue.c"' in fh.read():
                    _nn_snaps.append((d, _cs))
    if not _cc:
        skip("no C compiler -- snapshot vs live NNUE/nnue.c compile check")
    elif _nn_snaps:
        _broken = [d for d, _cs in _nn_snaps
                   if subprocess.run([_cc, "-fsyntax-only", "-I.", "-w", _cs],
                                     capture_output=True).returncode != 0]
        _new = [d for d in _broken if d not in _NN_SNAPS_KNOWN_BROKEN]
        _fixed = sorted(_NN_SNAPS_KNOWN_BROKEN
                        & {d for d, _cs in _nn_snaps} - set(_broken))
        check("Old Engine snapshots compile against the live NNUE/nnue.c",
              not _new and not _fixed,
              (f"{len(_nn_snaps) - len(_broken)} of {len(_nn_snaps)} build"
               + (f"; known broken: {', '.join(_broken)}" if _broken else ""))
              if not _new and not _fixed
              else (f"NEWLY BROKEN: {', '.join(_new)}" if _new
                    else f"now build, unpin: {', '.join(_fixed)}"))

    # uci/cuci_old.py drives a snapshot with the live UCI layer, which forwards
    # RFP_MARGIN into the C core. v71 tuned that default, and v35 to v70 then
    # searched with 62 instead of their own 80 until this was pinned.
    if os.path.isfile("Old Engine/70/csearch.so"):
        _b70 = subprocess.run([sys.executable, "uci/cuci_old.py", "70"],
                              input="bench\nquit\n", capture_output=True,
                              text=True).stdout.strip().split("\n")[-1]
        check("uci/cuci_old.py runs v70 with v70's own settings",
              _b70.startswith("683814 nodes"), _b70)
        # bench alone missed that every TIMED go answered 0000 or nothing:
        # cuci.py had begun to pass a 4th argument and to call clock methods
        # that no snapshot has.
        with tempfile.TemporaryDirectory() as _d70:
            _f70 = os.path.join(_d70, "out.txt")
            with open(_f70, "w") as _o70:
                _p70 = subprocess.Popen(
                    [sys.executable, "uci/cuci_old.py", "70"], text=True,
                    stdin=subprocess.PIPE, stdout=_o70,
                    stderr=subprocess.DEVNULL)
            _got70 = []
            try:
                for _i70, _go70 in enumerate(("go movetime 50",
                                              "go wtime 2000 btime 2000")):
                    _p70.stdin.write(f"position startpos\n{_go70}\n")
                    _p70.stdin.flush()
                    _end70 = time.time() + 20
                    while len(_got70) <= _i70 and time.time() < _end70:
                        time.sleep(0.05)
                        with open(_f70) as _r70:
                            _got70 = [x.strip() for x in _r70
                                      if x.startswith("bestmove")]
            finally:
                _p70.kill()
                _p70.wait()
        check("uci/cuci_old.py answers a timed go on v70 with a move",
              len(_got70) == 2
              and not any(x.startswith("bestmove 0000") for x in _got70),
              str(_got70))
    else:
        skip("Old Engine/70 is not built -- cuci_old bench check")

# --- no personal paths in a public repo ---------------------------------- #
# scripts/pygin_server.py shipped a hardcoded /Users/<name>/... for both the engine path and the
# working directory. It is a public repo, so that is a personal detail nobody meant to publish -- and
# it is also just wrong on any other checkout. Derive paths from __file__ instead. Checked over
# TRACKED files only, so a local scratch file or an untracked log never fails the ladder.
print("\n--- repo hygiene ---")
try:
    _tracked = subprocess.run(["git", "grep", "-Il", "-e", "/Users/", "-e", "/home/", "--",
                               ".", ":(exclude)selftest.py"],
                              capture_output=True, text=True,
                              cwd=os.path.dirname(os.path.abspath(__file__)))
    _hits = [ln for ln in _tracked.stdout.split("\n") if ln.strip()]
    check("no absolute home paths in tracked files", not _hits,
          detail=", ".join(_hits[:4]) if _hits else "")
except Exception as _e:                                   # no git, or not a checkout
    print(f"  note  could not run the path scan ({_e})")

# The NNUE trainer and its helpers are never imported by the engine, so
# nothing above would notice a syntax error in them -- and the place that
# finds out is a rented GPU box, hours into a queue, after the box has
# already been paid for. compile() rather than import: it catches the
# compile-time errors (a `global` declared after the name is read, say)
# without needing torch installed on the machine running the ladder.
print("\n--- NNUE tooling compiles ---")
_nnue_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "NNUE")
_bad = []
for _f in sorted(glob.glob(os.path.join(_nnue_dir, "*.py"))):
    try:
        compile(open(_f, encoding="utf-8").read(), _f, "exec")
    except SyntaxError as _e:
        _bad.append(f"{os.path.basename(_f)}:{_e.lineno} {_e.msg}")
check(f"{len(glob.glob(os.path.join(_nnue_dir, '*.py')))} NNUE/*.py compile",
      not _bad, detail="; ".join(_bad[:3]))

# config.cgroup_cores() decides torch's thread-pool size, and it runs at
# train.py IMPORT time -- so anything it raises kills a training run before
# it starts, on a rented box, after the dataset download. It is only ever a
# speed optimisation, so every malformed /sys state must yield None (leave
# torch alone), never an exception. Five of these crashed the first version.
print("\n--- cgroup quota probe ---")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "NNUE"))
try:
    import io as _io
    import builtins as _bi
    from config import cgroup_cores as _cg
    _real = _bi.open

    def _fake(files):
        def _o(path, *a, **k):
            if str(path).startswith("/sys/fs/cgroup"):
                if path in files:
                    return _io.StringIO(files[path])
                raise FileNotFoundError(path)
            return _real(path, *a, **k)
        return _o

    V2, Q1 = "/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/cpu/cpu.cfs_quota_us"
    P1 = "/sys/fs/cgroup/cpu/cpu.cfs_period_us"
    _cases = [
        ("v1 period missing",  {Q1: "150000"},                     None),
        ("v2 empty",           {V2: ""},                           None),
        ("v2 garbage",         {V2: "notanumber 100000"},          None),
        ("v1 garbage",         {Q1: "abc"},                        None),
        ("v1 zero period",     {Q1: "150000", P1: "0"},            None),
        ("bare metal",         {},                                 None),
        ("v2 unlimited",       {V2: "max 100000"},                 None),
        ("v2 sub-core",        {V2: "50000 100000"},               None),
        ("v2 real (15.36)",    {V2: "1536000 100000"},             15.36),
        ("v1 valid 8",         {Q1: "800000", P1: "100000"},       8.0),
        ("v2 bad -> v1 good",  {V2: "garbage", Q1: "400000", P1: "100000"}, 4.0),
    ]
    _bad = []
    for _name, _files, _want in _cases:
        _bi.open = _fake(_files)
        try:
            _got = _cg()
        except Exception as _e:
            _got = f"RAISED {type(_e).__name__}"
        finally:
            _bi.open = _real
        if _got != _want:
            _bad.append(f"{_name}: {_got} != {_want}")
    check(f"cgroup_cores over {len(_cases)} /sys states", not _bad,
          detail="; ".join(_bad[:3]))
except Exception as _e:
    # A FAIL, not a note: config.py imports only the stdlib, so this means
    # the probe or cgroup_cores itself is broken -- renaming cgroup_cores
    # (which train.py imports) printed a note and ALL CHECKS PASSED.
    check("cgroup quota probe ran", False, detail=str(_e))

def _has_syzygy_dtz(d="syzygy"):
    """True only if DTZ (.rtbz) tables are present. The engine's local probe
    selects moves BY DTZ and returns None without it, while the published
    syzygy-345 release is WDL-only on purpose (training never needs DTZ). So
    a correctly-provisioned TRAINING box has WDL and no DTZ, and gating the
    move-selection checks on WDL alone made such a box report a red suite."""
    try:
        return any(f.endswith(".rtbz") for f in os.listdir(d))
    except OSError:
        return False


def _has_syzygy(d="syzygy"):
    """True only if the directory actually holds WDL tables. Testing
    os.path.isdir alone made both tablebase gates FAIL on a fresh box where an
    interrupted fetch had left an empty syzygy/ behind -- a missing optional
    asset must skip, not fail."""
    try:
        return any(f.endswith(".rtbw") for f in os.listdir(d))
    except OSError:
        return False


# --- anomalous-worker chi-squared ------------------------------------------ #
# One sick core (thermal throttling, a stale .so, a starved engine child)
# biases only ITS games. At 48 workers that is ~2% of a campaign -- a couple
# of Elo, the size of the effects we are trying to measure -- and a
# campaign-wide average hides it completely. Deliberately CONSERVATIVE: the
# null variance uses mu(1-mu), an upper bound for 0/0.5/1 scores, so it
# under-flags rather than crying wolf on a healthy box.
print("\n--- anomalous-worker chi-squared ---")
try:
    import importlib.util as _ilu3, random as _rnd3
    _sp3 = _ilu3.spec_from_file_location("_m3", "match.py")
    _m3 = _ilu3.module_from_spec(_sp3)
    sys.modules["_m3"] = _m3
    try:
        _sp3.loader.exec_module(_m3)
    except SystemExit:
        pass

    def _sim(nw, each, pw, bad=None, seed=7):
        _rnd3.seed(seed)
        out = {}
        for w in range(nw):
            q = bad if (bad is not None and w == 0) else pw
            sc = sum(_rnd3.choices([0, 0.5, 1],
                                   weights=[max(1e-9, 1 - q - 0.4), 0.4, q])[0]
                     for _ in range(each))
            out[w] = {"n": each, "score": sc}
        return out

    _c_ok = _m3.worker_chi2(_sim(48, 200, 0.30))
    check("worker_chi2: a healthy fleet is NOT flagged",
          _c_ok is not None and _c_ok[2] >= 0.01,
          detail=f"p={_c_ok[2]:.3f}" if _c_ok else "None")

    _c_bad = _m3.worker_chi2(_sim(48, 200, 0.30, bad=0.05))
    check("worker_chi2: one sick worker IS flagged",
          _c_bad is not None and _c_bad[2] < 0.01,
          detail=f"p={_c_bad[2]:.4f}" if _c_bad else "None")
    check("worker_chi2: names the offending worker",
          _c_bad is not None and _c_bad[3][0] == 0,
          detail=f"worst={_c_bad[3][0]}" if _c_bad else "None")

    check("worker_chi2: too few workers -> None (no false verdict)",
          _m3.worker_chi2({0: {"n": 500, "score": 250.0}}) is None)
    check("worker_chi2: below min_games -> None",
          _m3.worker_chi2({w: {"n": 5, "score": 2.5} for w in range(10)}) is None)
except Exception as _e:
    check("anomalous-worker chi-squared", False, f"{type(_e).__name__}: {_e}")

# --- SPRT budgeting + book bias -------------------------------------------- #
# sprt.expected_pairs() answers "is this budget big enough?" BEFORE any games
# are played -- the job the sprt_calc draw-ratio/RMS-bias fields exist for.
# Pinned against campaigns whose outcome is already known: g2 at -4.20 Elo
# needed more pairs than its 5,000-pair budget and indeed reached no decision,
# while g1/g3 at ~-35 Elo needed ~950 and both tripped the reject bound.
print("\n--- SPRT budgeting + book bias ---")
try:
    import importlib.util as _ilu2
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "testing"))
    import sprt as _sp

    def _sc(elo):
        return 1.0 / (1.0 + 10 ** (-elo / 400.0))

    _n_g2 = _sp.expected_pairs(0.409, _sc(-4.20), elo0=0.0, elo1=4.0)
    _n_g1 = _sp.expected_pairs(0.409, _sc(-35.56), elo0=0.0, elo1=4.0)
    check("expected_pairs: g2 needs MORE than its 5,000-pair budget",
          _n_g2 is not None and _n_g2 > 5000,
          detail=f"{_n_g2:,.0f} pairs" if _n_g2 else "None")
    check("expected_pairs: a ~-35 Elo change resolves inside 1,500 pairs",
          _n_g1 is not None and _n_g1 < 1500,
          detail=f"{_n_g1:,.0f} pairs" if _n_g1 else "None")
    check("expected_pairs: a bigger effect needs fewer pairs",
          _n_g1 < _n_g2, detail=f"{_n_g1:,.0f} < {_n_g2:,.0f}")

    # book bias: pairing must REDUCE variance on a real campaign, and the
    # trinomial cannot be recovered from the pentanomial (middle bucket
    # merges DD with WL), so W/D/L is required and its absence must be caught.
    _bb = _ilu2.spec_from_file_location("_bb", "tuning/book_bias.py")
    _bbm = _ilu2.module_from_spec(_bb)
    sys.modules["_bb"] = _bbm
    _bb.loader.exec_module(_bbm)
    _r = _bbm.stats([324, 1248, 1957, 1167, 304], (2894, 4091, 3015))
    _ratio, _rms, _pd, _vp, _vi = _r
    check("book_bias: pairing reduces variance on a real campaign",
          0.80 < _ratio < 0.87, detail=f"ratio {_ratio:.3f} (expect ~0.834)")
    check("book_bias: draw rate read back from the trinomial",
          abs(_pd - 0.4091) < 0.001, detail=f"{_pd:.4f}")
except Exception as _e:
    check("SPRT budgeting + book bias", False, f"{type(_e).__name__}: {_e}")

# --- match.py Elo error bar ------------------------------------------------ #
# The margin must come from the OBSERVED variance, not a coin flip. It used
# se = 0.5/sqrt(n) (Bernoulli 0.25), true only if every game were win-or-lose
# with no draws. At our measured 41% draw rate the per-game variance is 0.148,
# and the pentanomial cuts it to 0.062 per pair -- so every margin this
# project ever printed was ~1.41x too WIDE. Nothing pinned it, which is how it
# survived. Values below are hand-computed from real campaign pentanomials.
print("\n--- match.py Elo error bar ---")
try:
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("_m", "match.py")
    _m = _ilu.module_from_spec(_spec)
    sys.modules["_m"] = _m
    try:
        _spec.loader.exec_module(_m)
    except SystemExit:
        pass

    def _score(penta):
        n = float(sum(penta))
        return sum((c / n) * v for c, v in zip(penta, (0.0, .25, .5, .75, 1.0)))

    # (label, pentanomial, games, expected margin) -- g2/g1/s1, real campaigns
    _cases = [("g2", [324, 1248, 1957, 1167, 304], 10000, 4.78),
              ("g1", [153, 421, 577, 280, 69], 3010, 8.96),
              ("s1", [232, 707, 951, 500, 110], 5000, 6.86)]
    _bad = []
    for _tag, _p, _ng, _want in _cases:
        _e, _mar = _m.elo(_score(_p), _ng, penta=_p)
        if abs(_mar - _want) > 0.05:
            _bad.append(f"{_tag}: {_mar:.2f} != {_want}")
    check("elo(): pentanomial margin matches hand-computed",
          not _bad, detail="; ".join(_bad))

    # the coin-flip fallback must still be reachable, and must be WIDER
    _e1, _m_penta = _m.elo(_score(_cases[0][1]), 10000, penta=_cases[0][1])
    _e2, _m_coin = _m.elo(_score(_cases[0][1]), 10000)
    check("elo(): coin-flip fallback is the conservative one",
          _m_coin > _m_penta, detail=f"coin {_m_coin:.2f} vs penta {_m_penta:.2f}")

    # trinomial path sits BETWEEN coin flip and pentanomial
    _e3, _m_tri = _m.elo(_score(_cases[0][1]), 10000, wdl=(2894, 4091, 3015))
    check("elo(): trinomial sits between pentanomial and coin flip",
          _m_penta < _m_tri < _m_coin,
          detail=f"penta {_m_penta:.2f} < tri {_m_tri:.2f} < coin {_m_coin:.2f}")
except Exception as _e:
    check("match.py Elo error bar", False, f"{type(_e).__name__}: {_e}")

# --- gen_data tablebase labelling ---------------------------------------- #
# --syzygy replaces the search label with tablebase truth for <=5-man
# positions. Measured 2026-08-24 on an endgame-harvest corpus: WITHOUT it
# 15.69% of <=5-man `result` labels and 41.63% of score signs contradict the
# tablebase; WITH it, 0.00%. The failure mode that matters is SILENT -- a
# path that opens nothing would leave the search labels in place and look
# exactly like success -- so an unusable path must RAISE.
print("\n--- gen_data tablebase labelling ---")
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "NNUE"))
    import tempfile as _tf
    from tablebase import Tablebase as _TB

    _raised = None
    try:
        _TB(os.path.join(_tf.gettempdir(), "pygin-no-such-syzygy-dir"))
    except Exception as _e:
        _raised = type(_e).__name__
    check("Tablebase: missing dir RAISES (never silent)",
          _raised == "FileNotFoundError", detail=str(_raised))

    with _tf.TemporaryDirectory() as _d:
        _raised = None
        try:
            _TB(_d)                       # exists, but holds no .rtbw
        except Exception as _e:
            _raised = type(_e).__name__
        check("Tablebase: dir without .rtbw RAISES",
              _raised == "FileNotFoundError", detail=str(_raised))

    check("Tablebase: None disables cleanly", _TB(None).enabled is False)

    if _has_syzygy():
        _tb = _TB("syzygy")
        _cases = [("6R1/8/8/3KB3/8/4r2k/8/8 w - - 0 1", 0, "R+B vs R drawn"),
                  ("6R1/3K4/8/3N4/8/r7/5k2/8 w - - 0 1", 0, "R+N vs R drawn"),
                  ("8/8/8/8/8/2k5/8/KQ6 w - - 0 1", 1, "KQvK white wins"),
                  ("8/8/8/8/8/2K5/8/kq6 b - - 0 1", -1, "KQvK black wins")]
        _bad = [w for f, want, w in _cases
                if _tb.probe(chess.Board(f)) != want]
        check("Tablebase: WHITE-POV verdicts correct (incl. black to move)",
              not _bad, detail="; ".join(_bad))
        # the shapes the corpus gets wrong must come back as dead draws
        _tb.close()
    else:
        skip("syzygy/ absent -- verdict check needs the tables")
except Exception as _e:
    check("gen_data tablebase labelling", False, f"{type(_e).__name__}: {_e}")

# --- streaming .pygdata writer ------------------------------------------- #
# gen_data's workers stream records to their shard instead of holding the run
# in RAM (17.6 GB for a 200M-position corpus). Two contracts matter: the
# streamed bytes must equal what the old one-shot write_pygdata produced, and
# the file must be a VALID .pygdata at every moment, so a killed worker keeps
# its flushed records instead of leaving an unreadable stub.
print("\n--- streaming .pygdata writer ---")
try:
    import tempfile
    import numpy as _np
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "NNUE"))
    from data_format import (RECORD_DTYPE as _RD, PygdataWriter as _PW,
                             write_pygdata as _wp, read_pygdata as _rp,
                             check_pygdata as _cp)
    _rng = _np.random.default_rng(4)
    _recs = _np.zeros(2500, dtype=_RD)
    _recs["score"] = _rng.integers(-2000, 2000, 2500)
    _recs["stm"] = _rng.integers(0, 2, 2500)
    _recs["pawns"] = _rng.integers(0, 2**63, 2500, dtype=_np.uint64)
    with tempfile.TemporaryDirectory() as _d:
        _a, _b = os.path.join(_d, "a.pygdata"), os.path.join(_d, "b.pygdata")
        _wp(_a, _recs)                       # one shot, the old path
        _w = _PW(_b)                         # streamed in three appends
        _w.append(_recs[:1000])
        _mid_n, _mid_ok, _ = _cp(_b)         # valid MID-STREAM?
        _mid_records = len(_rp(_b))
        _w.append(_recs[1000:2400])
        _w.append(_recs[2400:])
        _n = _w.close()
        check("PygdataWriter: streamed == one-shot bytes",
              open(_a, "rb").read() == open(_b, "rb").read())
        check("PygdataWriter: close() returns the record count", _n == 2500,
              detail=str(_n))
        check("PygdataWriter: valid mid-stream (survives kill -9)",
              _mid_ok and _mid_n == 1000 and _mid_records == 1000,
              detail=f"count={_mid_n} ok={_mid_ok} readable={_mid_records}")
        check("PygdataWriter: round-trips its records",
              bool((_rp(_b)["score"] == _recs["score"]).all()))
except Exception as _e:
    check("streaming .pygdata writer", False, f"{type(_e).__name__}: {_e}")

# --- local Syzygy probe (UseTB, <=5 men) --------------------------------- #
# The local probe is what answers <=5-man positions without a network round
# trip. Two properties matter and neither is visible by reading: it must
# REFUSE anything outside its range (so the Lichess path still gets 6-7 men),
# and its DTZ move choice must actually CONVERT -- a WDL-only mover keeps the
# win forever and draws by the 50-move rule. The conversion oracle needs the
# tables, which are gitignored (940MB), so it skips when they are absent.
print("\n--- local Syzygy probe ---")
try:
    import engine as _eng
    _e = _eng.Engine()

    # range + no-path guards: no tables needed
    _e.syzygy_path = None
    _e._syzygy = None
    _nopath = _e._tb_probe_local(chess.Board("7k/8/8/8/8/8/8/KR6 w - - 0 1"))
    check("local TB: no SyzygyPath -> None", _nopath is None, detail=repr(_nopath))

    if _has_syzygy():
        _e.syzygy_path = "syzygy"
        _e._syzygy = None
        # CONTRACT CHANGED 2026-08-29: the local cap is DETECTED from the
        # tables on disk, not pinned at 5. This box ships syzygy-345, so a
        # 6-man position must still return None here -- but for the right
        # reason. Drop 6-man tables into syzygy/ and the same probe answers
        # them locally instead of paying a network round-trip for something
        # already on the filesystem.
        _max_men = _e._local_tb_max_men("syzygy")
        check("local TB: piece cap detected from disk, not hardcoded",
              _max_men >= 3, detail=f"{_max_men} men present")
        _six = _e._tb_probe_local(
            chess.Board("8/8/8/3k4/8/8/2PPPP2/3K4 w - - 0 1"))    # 6 men
        check(f"local TB: 6 men -> {'answered' if _max_men >= 6 else 'None'} "
              f"(disk has {_max_men})",
              (_six is not None) if _max_men >= 6 else (_six is None),
              detail=repr(_six))

    # 66a53a8 regression pin: cengine's pre-gate read TB_LOCAL_MAX_PIECES
    # (None until first detection) with <= and raised TypeError, turning
    # EVERY UseTB search into bestmove 0000 -- tables present or not. The
    # contract: a fresh engine with use_tb on must SEARCH, not crash. The
    # online fallback is blocked via the difficulty gate (last_score high)
    # so this never touches the network.
    try:
        import cengine as _ce
        _c = _ce.Engine()
        _c.use_tb = True
        _c.last_score = 10 ** 5          # abs() >= TB_DIFFICULT_CP: no network
        _c._py.syzygy_path = "syzygy" if _has_syzygy() else None
        _c._py._syzygy = None
        _pmv = _c.get_best_move(chess.Board("7k/8/8/8/8/8/8/KR6 w - - 0 1"), 3)
        check("local TB: UseTB survives the undetected None cap (66a53a8 pin)",
              _pmv is not None, detail=f"mv={_pmv}")
    except Exception as _px:
        check("local TB: UseTB survives the undetected None cap (66a53a8 pin)",
              False, f"{type(_px).__name__}: {_px}")

    if _has_syzygy() and not _has_syzygy_dtz():
        skip("DTZ (.rtbz) absent -- move selection needs it; the "
              "syzygy-345 release is WDL-only by design")
    if _has_syzygy_dtz():
        _bad = []
        for _fen, _name, _wdl in [
                ("7k/8/8/8/8/8/8/KR6 w - - 0 1", "KRvK", 2),
                ("7k/8/8/8/8/8/8/KQ6 w - - 0 1", "KQvK", 2),
                ("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1", "KPvK", 0)]:
            _r = _e._tb_probe_local(chess.Board(_fen))
            if _r is None or _r[0] != _wdl:
                _bad.append(f"{_name}: {_r if _r is None else _r[0]} != {_wdl}")
        check("local TB: WDL verdicts correct (KRvK/KQvK win, KPvK draw)",
              not _bad, detail="; ".join(_bad))

        # the real oracle: does the mover MATE, or just shuffle?
        import random as _rnd
        _slow = []
        for _fen, _name in [("7k/8/8/8/8/8/8/KR6 w - - 0 1", "KRvK"),
                            ("7k/8/8/8/8/8/8/KQ6 w - - 0 1", "KQvK")]:
            _b = chess.Board(_fen)
            _rnd.seed(7)
            _plies = 0
            while not _b.is_game_over(claim_draw=True) and _plies < 120:
                if _b.turn == chess.WHITE:
                    _r = _e._tb_probe_local(_b)
                    if _r is None:
                        break
                    _b.push(_r[1])
                else:
                    _b.push(_rnd.choice(list(_b.legal_moves)))
                _plies += 1
            if not _b.is_checkmate():
                _slow.append(f"{_name}: {_b.result()} after {_plies} plies")
        check("local TB: DTZ mover converts to mate (not a 50-move shuffle)",
              not _slow, detail="; ".join(_slow))

        # TB_ZEROING_FIX: won pawn endings, BOTH sides on the tables. Before
        # the fix the mover never pushed the pawn and all three were drawn
        # by repetition (24, 30, 18 plies); with it they mate in 37, 3, 15.
        _drawn = []
        for _fen in ("8/8/1k6/8/8/8/4P3/4K3 w - - 0 1",
                     "8/8/8/8/8/2k5/2p5/K7 b - - 0 1",
                     "8/8/8/8/8/8/4P3/k3K2Q w - - 0 1"):
            _b = chess.Board(_fen)
            _plies = 0
            while not _b.is_game_over(claim_draw=True) and _plies < 120:
                _r = _e._tb_probe_local(_b)
                if _r is None:
                    break
                _b.push(_r[1])
                _plies += 1
            if not _b.is_checkmate():
                _drawn.append(f"{_fen.split()[0]}: {_b.result(claim_draw=True)}"
                              f" after {_plies} plies")
        check("local TB: won pawn endings are converted (TB_ZEROING_FIX)",
              not _drawn, detail="; ".join(_drawn))
        # a lost side with 90 or more on the 50-move clock holds the draw: a
        # capture resets the clock, and its DTZ alone looks like the longest
        # defence
        _lost = []
        for _fen, _best in (("8/4K3/4n3/8/8/8/8/3k2r1 w - - 95 1", "e7e8"),
                            ("8/8/8/4k3/1RK1N3/8/8/8 b - - 90 1", "e5e6"),
                            ("5R2/6kN/K7/8/8/8/8/8 b - - 90 1", "g7g6")):
            _r = _e._tb_probe_local(chess.Board(_fen))
            if _r is None or (_r[0], _r[1].uci()) != (-1, _best):
                _lost.append(f"{_fen}: {_r}")
        check("local TB: the 50-move clock counts for the losing side",
              not _lost, detail="; ".join(_lost))
    else:
        skip("syzygy/ absent -- conversion oracle needs the tables")
except Exception as _e:
    check("local Syzygy probe", False, f"{type(_e).__name__}: {_e}")

# --- 5n. Host, referee, rules and mates, at SHIPPED defaults -------------- #
# Mutation audit 21.12.2026: 73 bugs were planted, and 55 of them passed
# everything above -- 17 at once in cuci.py and match.py, one of them "the
# time forfeit goes to the wrong side". Own processes: check_core.py builds
# its engine per section, so the ladder's forced toggles never reach it.
print("\n--- host, referee, rules (testing/check_*.py) ---")
for _f in ("check_core.py", "check_uci.py", "check_match.py", "check_odds.py"):
    try:
        r = subprocess.run([sys.executable, os.path.join("testing", _f), "."],
                           capture_output=True, text=True, timeout=300)
        _bad = [ln[6:110] for ln in r.stdout.splitlines()
                if ln.startswith("FAIL")]
        check(f"testing/{_f}", r.returncode == 0,
              f"{r.stdout.count('PASS  ')} checks" if r.returncode == 0
              else "; ".join(_bad) or (r.stderr.strip().splitlines() or ["?"])[-1][:120])
    except subprocess.TimeoutExpired:
        check(f"testing/{_f}", False, "timeout")

# --- verdict ------------------------------------------------------------- #
if _failed:
    print(_paint(f"\n== FAILED: {len(_failed)} check(s): "
                 f"{', '.join(_failed)} ==", _RED))
    sys.exit(1)
print(_paint("\n== ALL CHECKS PASSED ==", _GREEN))
sys.exit(0)
