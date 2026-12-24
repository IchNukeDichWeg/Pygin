#!/usr/bin/env python3
"""
tuning/eval_bench.py
====================
A fixed set of positions scored once by Stockfish, so any later net can be
checked against it in minutes instead of a 6-hour A/B.

    # once: build the reference (slow, reusable forever)
    python3 tuning/eval_bench.py build --positions 10000 --depth 14 --workers 0

    # per net: score a random sample against it (fast)
    python3 tuning/eval_bench.py test NNUE/shims/engine_nnue_v10.py --sample 1000 --depth 10

WHAT THIS IS FOR, AND WHAT IT IS NOT
------------------------------------
It is a REGRESSION / SANITY instrument. It answers "is this net broken, or
broken in one particular phase" cheaply and repeatably.

It is NOT a strength predictor, and nothing here should be used to choose
what ships. Every cheap proxy tried on this project has failed to predict
Elo: held-out val was an inverted signal six times running (v8 and v6 held
the two best val numbers and both lost their A/Bs; v10 sat 4th of 5 on val
and won by ~40 Elo), holdout R^2 ranked v10 LAST of four nets immediately
before v10 accepted, and the float-vs-int quantization MAE flagged v10 at
62.64 cp against a ~17 norm for what turned out to be a healthy net. Assume
this one is no better until somebody CALIBRATES it against measured Elo
across several nets. Until then: a big move here means look; a small move
here means nothing either way.

Agreement with Stockfish is also not the same thing as playing well. The
two engines have different search and different eval scales -- a net can
track SF more closely and still lose games. That is why the headline number
is SPEARMAN correlation (scale-free, ordering only) rather than raw cp
error, with a fitted linear scale reported alongside so the cp figures are
comparable at all.

POSITIONS come from this repo's own PGNs -- real game positions from real
A/B campaigns, so the phase and material distribution matches what the
engine actually meets. Positions in check are skipped (their eval is
dominated by the tactic, not the net) and each FEN appears once.
"""

import argparse
import json
import math
import os
import random
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import chess
import chess.pgn

# The project's fitted WDL model, read straight from data/. There is no
# shared reader to route through: lib/wdl.py resolved the path relative to
# lib/ itself and so returned None for every call from the 2026-07-24
# reshuffle until it was deleted. These nets are the NNUE family, so the
# _nnue fit is the right one; the hce model is the no-SIMD fallback and a
# different cp scale.
_WDL_PATH = os.path.join(REPO, "data", "wdl_model_nnue.json")


def load_wdl_model():
    with open(_WDL_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def p_win(cp, phase, m):
    x = max(m["phase_clamp_min"], min(m["phase_max"], phase)) / m["phase_max"]
    # np.polyfit order, HIGHEST power first (as cuci.py and match.py read
    # it). Summing it lowest-first gave 41.7% at phase 12 / cp 0, not 9.0%.
    a = b = 0.0
    for ca, cb in zip(m["as"], m["bs"]):
        a, b = a * x + ca, b * x + cb
    return 1.0 / (1.0 + math.exp((a - cp) / b))


def _fmt(sec):
    sec = int(max(0, sec))
    if sec >= 3600:
        return f"{sec//3600}h{(sec%3600)//60:02d}m"
    if sec >= 60:
        return f"{sec//60}m{sec%60:02d}s"
    return f"{sec}s"


class Progress:
    """Live bar + ETA on a tty; one plain line every `every` items otherwise.

    The isatty guard is not optional. A \r-drawn bar redirected into a file
    or through `tee` becomes an unreadable smear -- and silence is worse: a
    job with no output is indistinguishable from a hung one, which has cost
    this project real hours. So: bar when interactive, periodic lines when
    not, never nothing.
    """

    def __init__(self, total, label="", every=200, width=32):
        self.total, self.label, self.every, self.width = total, label, every, width
        self.t0, self.n, self.last = time.time(), 0, 0
        self.tty = sys.stdout.isatty()

    def step(self, k=1):
        self.n += k
        el = time.time() - self.t0
        rate = self.n / el if el > 0 else 0
        eta = (self.total - self.n) / rate if rate > 0 else 0
        if self.tty:
            frac = self.n / self.total if self.total else 1.0
            fill = int(self.width * frac)
            bar = "#" * fill + "." * (self.width - fill)
            sys.stdout.write(
                f"\r  {self.label}[{bar}] {self.n:,}/{self.total:,} "
                f"{frac*100:5.1f}%  {rate:6.1f}/s  elapsed {_fmt(el)}  ETA {_fmt(eta)}   ")
            sys.stdout.flush()
        elif self.n - self.last >= self.every or self.n == self.total:
            self.last = self.n
            print(f"  {self.label}{self.n:,}/{self.total:,} "
                  f"({self.n/self.total*100:.1f}%)  {rate:.1f}/s  "
                  f"elapsed {_fmt(el)}  ETA {_fmt(eta)}", flush=True)

    def done(self):
        el = time.time() - self.t0
        if self.tty:
            sys.stdout.write("\r" + " " * 110 + "\r")
            sys.stdout.flush()
        print(f"  {self.label}{self.n:,} in {_fmt(el)} "
              f"({el/max(1,self.n):.3f}s each)", flush=True)


DEFAULT_REF = os.path.join(REPO, "data", "eval_bench.json")

# Both engines report a forced mate as a huge pseudo-cp (~1,000,000), so a
# handful of them swamp any cp-space statistic: 103 of 10,000 reference
# positions (1.03%) sat at |cp| >= 900,000 and pushed the residual MAE to
# 3,070 cp, 6,175 in endgames where mates live, while openings read a sane
# 66. The measured distribution has a clean gap -- real evals stop below
# 5,000, mates start above 900,000 -- so anything past this cut is a mate,
# not an evaluation. They are scored separately (did the two engines AGREE
# it is a forced mate, and for whom) rather than averaged into a cp error.
MATE_CUT = 10_000

# engine.py's phase weights, so buckets line up with the WDL model's
PHASE_W = {chess.PAWN: 0, chess.KNIGHT: 1, chess.BISHOP: 1,
           chess.ROOK: 2, chess.QUEEN: 4, chess.KING: 0}
PHASE_MAX = 24


def phase_of(board):
    p = sum(PHASE_W[pc.piece_type] for pc in board.piece_map().values())
    return min(p, PHASE_MAX)


# --------------------------------------------------------------------------- #
# build
# --------------------------------------------------------------------------- #
def harvest(pgn_paths, want, skip_plies, seed):
    """Collect unique, non-check FENs from real games."""
    rng = random.Random(seed)
    seen, out = set(), []
    for path in pgn_paths:
        with open(path, encoding="utf-8", errors="replace") as fh:
            while len(out) < want * 3:            # oversample, trim later
                game = chess.pgn.read_game(fh)
                if game is None:
                    break
                board = game.board()
                for i, mv in enumerate(game.mainline_moves()):
                    board.push(mv)
                    if i < skip_plies or board.is_check():
                        continue
                    if board.is_game_over():
                        break
                    if rng.random() > 0.06:       # thin within a game
                        continue
                    fen = board.fen()
                    if fen in seen:
                        continue
                    seen.add(fen)
                    out.append(fen)
        if len(out) >= want * 3:
            break
    rng.shuffle(out)
    return out[:want]


def _score_chunk(args):
    fens, depth = args
    import stockfish_engine
    eng = stockfish_engine.Engine()
    rows = []
    for fen in fens:
        b = chess.Board(fen)
        eng.get_best_move(b, depth)
        row = {"fen": fen, "cp": int(eng.last_score),
               "depth": int(eng.last_depth), "phase": phase_of(b)}
        # SF prints wdl SIDE-TO-MOVE POV while last_score is already converted
        # to WHITE POV. Store both in White POV or the two disagree on sign for
        # every black-to-move position -- half the set, silently.
        if eng.last_wdl:
            w, d, l = eng.last_wdl
            row["wdl"] = [w, d, l] if b.turn == chess.WHITE else [l, d, w]
        rows.append(row)
    return rows


def cmd_build(args):
    import multiprocessing as mp
    import glob
    pgns = sorted(glob.glob(os.path.join(REPO, "logs", "*.pgn"))) + \
           sorted(glob.glob(os.path.join(REPO, "New logs", "*.pgn")))
    if not pgns:
        print("no PGNs under logs/ or 'New logs/' to sample from")
        return 1
    print(f"harvesting {args.positions:,} positions from {len(pgns)} PGN files...")
    fens = harvest(pgns, args.positions, args.skip_plies, args.seed)
    print(f"  got {len(fens):,} unique non-check positions")
    if not fens:
        return 1

    n_workers = args.workers or max(1, mp.cpu_count() - 1)
    # Small chunks so progress ticks often. Pool.map() returns only when
    # EVERYTHING is done and so cannot report progress at all; imap_unordered
    # yields per chunk.
    per = max(1, min(50, len(fens) // (n_workers * 8) or 1))
    chunks = [(fens[i:i + per], args.depth) for i in range(0, len(fens), per)]
    print(f"scoring with Stockfish at depth {args.depth} on {n_workers} workers...")
    bar = Progress(len(fens), every=500)
    rows = []
    with mp.Pool(n_workers) as pool:
        for part in pool.imap_unordered(_score_chunk, chunks):
            rows.extend(part)
            bar.step(len(part))
    bar.done()

    # `or "."`: a bare file name has no folder part, and makedirs("") raised
    # here, after all the scoring was done
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump({"built": time.strftime("%Y-%m-%d"),
                   "sf_depth": args.depth, "n": len(rows),
                   "seed": args.seed, "positions": rows}, fh)
    print(f"wrote {args.out}")
    return 0


# --------------------------------------------------------------------------- #
# test
# --------------------------------------------------------------------------- #
def spearman(a, b):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r
    ra, rb = rank(a), rank(b)
    n = len(a)
    ma, mb = sum(ra) / n, sum(rb) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    da = sum((x - ma) ** 2 for x in ra) ** 0.5
    db = sum((y - mb) ** 2 for y in rb) ** 0.5
    return num / (da * db) if da and db else float("nan")



def histogram(vals, width=46, bins=17, lo=-400, hi=400):
    """Horizontal ASCII histogram of the signed residuals.

    Signed, not absolute: the shape is the point. A symmetric pile centred on
    zero means the net simply disagrees noisily; a pile that sits off-centre
    means it is systematically optimistic or pessimistic against Stockfish,
    which is a different (and more actionable) fault. Outer bins are
    open-ended so the tails cannot be hidden by the axis range.
    """
    step = (hi - lo) / (bins - 2)
    counts = [0] * bins
    for v in vals:
        if v < lo:
            counts[0] += 1
        elif v >= hi:
            counts[-1] += 1
        else:
            counts[1 + int((v - lo) / step)] += 1
    peak = max(counts) or 1
    n = len(vals)
    out = []
    for i, c in enumerate(counts):
        if i == 0:
            lab = f"< {lo:+.0f}"
        elif i == bins - 1:
            lab = f">= {hi:+.0f}"
        else:
            a = lo + (i - 1) * step
            lab = f"{a:+.0f}..{a+step:+.0f}"
        lab = f"{lab:>15}"          # one width for every row, overflow included
        bar = "#" * int(round(width * c / peak))
        pct = c / n * 100 if n else 0
        mid = (i == bins // 2)
        out.append(f"  {lab} {'|' if not mid else '+'}{bar:<{width}} {c:>5} ({pct:4.1f}%)")
    return "\n".join(out)


def _test_chunk(job):
    """(indices, fens, engine_path, depth) -> [(index, cp), ...].

    Indices travel WITH the work: imap_unordered returns chunks in whatever
    order they finish, so results have to carry their own position or they
    get silently paired with the wrong reference row.
    """
    idxs, fens, engine_path, depth = job
    import importlib.util
    spec = importlib.util.spec_from_file_location("cand", engine_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    eng = mod.Engine()
    eng.use_book = False
    out = []
    for i, fen in zip(idxs, fens):
        b = chess.Board(fen)
        eng.get_best_move(b, depth)
        out.append((i, float(eng.last_score)))
    return out


def cmd_test(args):
    with open(args.ref) as fh:
        ref = json.load(fh)
    rows = ref["positions"]
    rng = random.Random(args.seed)
    if args.sample and args.sample < len(rows):
        rows = rng.sample(rows, args.sample)
    print(f"reference: {ref['n']:,} positions @ SF depth {ref['sf_depth']} "
          f"(built {ref['built']}); sampling {len(rows):,}")

    import multiprocessing as mp
    # 0 = all cores, matching --workers 0 everywhere else in this repo
    # (match.py, gen_data.py). Treating 0 as "zero workers" silently ran
    # serial and looked like the parallel path simply did not help.
    n_workers = args.workers or max(1, mp.cpu_count() - 1)
    n_workers = max(1, min(n_workers, len(rows)))

    scored = [0.0] * len(rows)
    bar = Progress(len(rows), label=f"depth {args.depth}  ")
    if n_workers == 1:
        for i, (idx, cp) in enumerate(
                _test_chunk((list(range(len(rows))),
                             [r["fen"] for r in rows], args.engine, args.depth))):
            scored[idx] = cp
            bar.step()
    else:
        per = max(1, min(25, len(rows) // (n_workers * 8) or 1))
        jobs = [(list(range(i, min(i + per, len(rows)))),
                 [r["fen"] for r in rows[i:i + per]], args.engine, args.depth)
                for i in range(0, len(rows), per)]
        print(f"  scoring on {n_workers} workers")
        with mp.Pool(n_workers) as pool:
            for part in pool.imap_unordered(_test_chunk, jobs):
                for idx, cp in part:
                    scored[idx] = cp
                bar.step(len(part))
    bar.done()

    ours = scored
    theirs = [float(r["cp"]) for r in rows]
    phases = [r["phase"] for r in rows]
    print()

    # Mate scores are not evaluations -- split them out before any cp maths.
    keep = [i for i in range(len(ours))
            if abs(ours[i]) < MATE_CUT and abs(theirs[i]) < MATE_CUT]
    mate_idx = [i for i in range(len(ours)) if i not in set(keep)]
    n_mate = len(mate_idx)
    if n_mate:
        both = sum(1 for i in mate_idx
                   if abs(ours[i]) >= MATE_CUT and abs(theirs[i]) >= MATE_CUT)
        same = sum(1 for i in mate_idx
                   if abs(ours[i]) >= MATE_CUT and abs(theirs[i]) >= MATE_CUT
                   and (ours[i] > 0) == (theirs[i] > 0))
        print(f"  mate positions   {n_mate} of {len(ours)} excluded from cp stats "
              f"-- both saw a mate in {both}, same side in {same}")
    kept = [rows[i] for i in keep]
    ours = [ours[i] for i in keep]
    theirs = [theirs[i] for i in keep]
    phases = [phases[i] for i in keep]
    if len(ours) < 20:
        print("  too few non-mate positions to score"); return 1

    # scale-free first: a different cp scale must not look like disagreement
    rho = spearman(ours, theirs)
    n = len(ours)
    mo, mt = sum(ours) / n, sum(theirs) / n
    cov = sum((o - mo) * (t - mt) for o, t in zip(ours, theirs))
    var = sum((t - mt) ** 2 for t in theirs)
    slope = cov / var if var else float("nan")
    resid = [o - slope * t for o, t in zip(ours, theirs)]
    mae = sum(abs(x - sum(resid) / n) for x in resid) / n
    agree = sum(1 for o, t in zip(ours, theirs)
                if (o > 25) == (t > 25) and (o < -25) == (t < -25)) / n

    print(f"  Spearman rho     {rho:+.4f}   (ordering agreement; scale-free)")
    print(f"  fitted scale     {slope:.3f}   (ours = {slope:.3f} x SF)")
    print(f"  residual MAE     {mae:6.1f} cp  (after removing that scale)")
    print(f"  sign agreement   {agree*100:5.1f}%  (+/-25cp deadband)")
    print()
    print(f"  {'phase':>10}  {'n':>6}  {'rho':>7}  {'MAE':>7}")
    for lo, hi, name in ((0, 6, "endgame"), (7, 14, "middle"), (15, 24, "opening")):
        idx = [i for i, p in enumerate(phases) if lo <= p <= hi]
        if len(idx) < 20:
            print(f"  {name:>10}  {len(idx):>6}  {'-':>7}  {'-':>7}")
            continue
        o = [ours[i] for i in idx]
        t = [theirs[i] for i in idx]
        rr = [o[k] - slope * t[k] for k in range(len(idx))]
        m = sum(abs(x - sum(rr) / len(rr)) for x in rr) / len(rr)
        print(f"  {name:>10}  {len(idx):>6}  {spearman(o, t):+7.4f}  {m:7.1f}")
    # distribution of the disagreement itself
    resid_c = sorted(x - sum(resid) / n for x in resid)
    def pct(q):
        return resid_c[min(len(resid_c) - 1, int(q * len(resid_c)))]
    absr = sorted(abs(x) for x in resid_c)
    def apct(q):
        return absr[min(len(absr) - 1, int(q * len(absr)))]
    print(f"\n  cp difference (ours - {slope:.3f} x SF), {n:,} positions")
    print(f"  median {pct(0.50):+.0f}   p10 {pct(0.10):+.0f}   p90 {pct(0.90):+.0f}"
          f"   |diff| p50 {apct(0.50):.0f}  p90 {apct(0.90):.0f}  p99 {apct(0.99):.0f}")
    print(histogram(resid_c))

    # --- WDL space: does the cp gap actually MATTER? ----------------------
    # A 1000cp disagreement at +1500 is worth ~0 win probability; a 700cp one
    # at +50 decides the game. SF's cp is put into OUR units with the fitted
    # scale first, then both go through the project's own WDL model, so the
    # comparison is like-for-like.
    dw = []
    try:
        wm = load_wdl_model()
    except Exception as ex:
        wm = None
        print(f"\n  !! WDL model unavailable ({ex}) -- skipping win-probability "
              f"comparison. It is NOT zero disagreement, it is no measurement.")
    native = sum(1 for r in kept if r.get("wdl"))
    if wm is not None:
        for i in range(n):
            ph = phases[i]
            ours_p = p_win(ours[i], ph, wm) * 100.0
            ref = kept[i].get("wdl")
            if ref:                       # SF's OWN calibration, White POV
                sf_p = ref[0] / 10.0
            else:                         # fall back to our model on its cp
                sf_p = p_win(slope * theirs[i], ph, wm) * 100.0
            dw.append(abs(ours_p - sf_p))
        src = ("Stockfish's own UCI_ShowWDL" if native == n else
               f"SF native for {native}/{n}, our model for the rest"
               if native else "our model applied to both (reference has no wdl)")
        print(f"\n  WDL win-probability gap (percentage points) -- vs {src}")
        sw = sorted(dw)
        def wp(q):
            return sw[min(len(sw) - 1, int(q * len(sw)))]
        print(f"  mean {sum(dw)/len(dw):5.1f}pp   median {wp(0.50):5.1f}   "
              f"p90 {wp(0.90):5.1f}   p99 {wp(0.99):5.1f}   max {sw[-1]:5.1f}")
        for thr in (5, 10, 25):
            k2 = sum(1 for x in dw if x > thr)
            print(f"    > {thr:>2}pp apart: {k2:>4} of {n:,} ({k2/n*100:4.1f}%)")

    # The worst disagreements, named so they can actually be looked at.
    # A distribution says HOW MUCH the two evals differ; only the positions
    # themselves say WHY, and the tail is where a real fault would sit.
    centre = sum(resid) / n
    by_wdl = bool(dw)
    ranked = (sorted(range(n), key=lambda i: -dw[i]) if by_wdl
              else sorted(range(n), key=lambda i: -abs(resid[i] - centre)))
    k = args.worst if args.worst is not None else max(5, round(n * 0.01))
    k = min(k, n)
    how = "by WDL impact" if by_wdl else "by cp"
    print(f"\n  worst {k} disagreements {how} ({k/n*100:.1f}% of {n:,}) "
          f"-- paste a FEN into a board to see what the net is missing")
    print(f"  {'dWDL':>6} {'diff':>7} {'SF':>7} {'ours':>7} {'ph':>3}  fen")
    for i in ranked[:k]:
        d = resid[i] - centre
        w = f"{dw[i]:5.1f}pp" if by_wdl else "     -"
        print(f"  {w:>6} {d:+7.0f} {theirs[i]:+7.0f} {ours[i]:+7.0f} "
              f"{phases[i]:>3}  {kept[i]['fen']}")

    print("\n  Regression instrument only -- NOT calibrated against Elo. "
          "A big move means look; a small one means nothing.")
    return 0



def _load_ref(path):
    with open(path) as fh:
        return json.load(fh)


# --------------------------------------------------------------------------- #
# rank -- static-eval nets against the reference, no games
# --------------------------------------------------------------------------- #
# CALIBRATED NEGATIVE 2026-08-24 over 12 nets with real Elo, in two
# UNCONNECTED groups (8 seed nets vs v12 @10+0.1, and v9-v12 vs engine59
# @50+0.5). Spearman of MAE against measured Elo:
#
#     bucket     8 seed nets    v9-v12
#     opening      +0.000       +0.600
#     middle       -0.214       +0.800
#     endgame      +0.048       +1.000
#     all          -0.071       +1.000
#
# Flat in one group, POSITIVE (wrong direction) in the other. **This does NOT
# predict Elo and must never be used to pick a net.** A first pass read -0.95
# on opening MAE; that was an artifact of comparing side-to-move net evals
# against the WHITE-POV reference -- see the sign flip in _rank_eval_one.
# Val loss is also 0-for-8 here, so nets still have to be measured by playing
# games.
#
# What it IS good for: a fast REGRESSION check. Two nets that should be
# related (a retrain, a requantisation, a format change) should land close
# together; a net that moves 30 cp when it should not has changed in a way
# worth explaining before it costs 5,000 games.
def _rank_eval_one(net_path, ref_path):
    """Static-eval one net over the reference. Runs in its OWN process: the C
    side keeps a single global g_net, and two nets in one process is the .so
    cross-contamination trap."""
    sys.path.insert(0, os.path.join(REPO, "NNUE"))
    from verify_c import load_lib, bargs
    lib = load_lib()
    rc = lib.nnue_load(net_path.encode())
    if rc != 0:                      # nnue_load returns 0 = OK, else an errno
        raise SystemExit(f"nnue_load rc={rc} for {net_path}")
    rows = _load_ref(ref_path)["positions"]
    out = []
    for r in rows:
        b = chess.Board(r["fen"])
        # oracle is side-to-move POV; the reference stores WHITE POV
        sign = 1 if b.turn == chess.WHITE else -1
        out.append(int(lib.nnue_eval_oracle(*bargs(b))) * sign)
    return out


def cmd_rank(args):
    ref = _load_ref(args.ref)
    rows = ref["positions"]
    if args._eval_one:
        json.dump(_rank_eval_one(args._eval_one, args.ref), sys.stdout)
        return 0
    nets = args.nets
    print(f"reference: {ref['n']:,} positions @ SF depth {ref['sf_depth']}"
          f"  ({len(nets)} net(s))")
    ph = [phase_of(chess.Board(r["fen"])) for r in rows]
    bucket = ["endgame" if p <= 8 else ("middle" if p <= 18 else "opening")
              for p in ph]
    evals, t0 = {}, time.time()
    tty = sys.stdout.isatty()
    for i, n in enumerate(nets):
        cp = subprocess.run([sys.executable, os.path.abspath(__file__), "rank",
                             "--ref", args.ref, "--_eval-one", n],
                            capture_output=True, text=True, cwd=REPO)
        if cp.returncode != 0:
            print(f"  {os.path.basename(n)}: FAILED  {cp.stderr.strip()[:120]}")
            continue
        evals[n] = json.loads(cp.stdout)
        el = time.time() - t0
        eta = el / (i + 1) * (len(nets) - i - 1)
        msg = (f"  scored {i+1}/{len(nets)} ({(i+1)/len(nets)*100:5.1f}%)  "
               f"elapsed {_fmt(int(el))}  ETA {_fmt(int(eta))}")
        print(("\r" + msg + "    ") if tty else msg, end="" if tty else "\n",
              flush=True)
    if tty:
        print()
    if not evals:
        print("no nets scored"); return 1

    def mae(cps, bk=None):
        v = [abs(cps[i] - rows[i]["cp"]) for i in range(len(rows))
             if abs(rows[i]["cp"]) < MATE_CUT and abs(cps[i]) < MATE_CUT
             and (bk is None or bucket[i] == bk)]
        return sum(v) / len(v) if v else float("nan")

    scored = [(n, mae(c, "opening"), mae(c, "middle"), mae(c, "endgame"),
               mae(c)) for n, c in evals.items()]
    scored.sort(key=lambda r: r[4])          # overall MAE; no bucket is special
    print(f"\n{'net':34s} {'all':>8s} {'opening':>8s} {'middle':>8s} "
          f"{'endgame':>8s}")
    for n, op, mid, eg, allb in scored:
        print(f"{os.path.basename(n)[:34]:34s} {allb:8.1f} {op:8.1f} "
              f"{mid:8.1f} {eg:8.1f}")
    print("\n  REGRESSION CHECK ONLY -- this does NOT predict Elo "
          "(calibrated negative over 12 nets, see the note above).")
    print("  A net that sits far from its siblings has changed; that is the "
          "signal. Ordering here says nothing about strength.")
    if len(scored) > 1:
        print(f"  spread best->worst: {scored[-1][4] - scored[0][4]:.1f} cp")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="score a fixed position set with Stockfish")
    b.add_argument("--positions", type=int, default=10000)
    b.add_argument("--depth", type=int, default=14)
    b.add_argument("--workers", type=int, default=0, help="0 = cpu_count-1")
    b.add_argument("--skip-plies", type=int, default=8,
                   help="ignore the first N plies of each game (book territory)")
    b.add_argument("--seed", type=int, default=59)
    b.add_argument("--out", default=DEFAULT_REF)
    b.set_defaults(func=cmd_build)

    t = sub.add_parser("test", help="score an engine/net against the reference")
    t.add_argument("engine", help="engine .py (e.g. NNUE/shims/engine_nnue_v10.py)")
    t.add_argument("--sample", type=int, default=1000)
    t.add_argument("--depth", type=int, default=10)
    t.add_argument("--seed", type=int, default=59)
    t.add_argument("--ref", default=DEFAULT_REF)
    t.add_argument("--workers", type=int, default=None,
                   help="parallel scoring processes; 0 or omitted = all "
                        "cores (repo convention), 1 = serial")
    t.add_argument("--worst", type=int, default=None,
                   help="how many of the largest disagreements to list "
                        "(default: the top 1%%, minimum 5)")
    t.set_defaults(func=cmd_test)

    r = sub.add_parser("rank", help="static-eval nets against the reference "
                                    "(no games; kill filter)")
    r.add_argument("nets", nargs="*", help="one or more .nnue files")
    r.add_argument("--ref", default=DEFAULT_REF)
    r.add_argument("--_eval-one", dest="_eval_one", default=None,
                   help=argparse.SUPPRESS)   # internal: one net, one process
    r.set_defaults(func=cmd_rank)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
