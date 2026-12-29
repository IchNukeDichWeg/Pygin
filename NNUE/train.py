#!/usr/bin/env python3
"""NNUE/train.py -- FI-15 Phase 3: PyTorch trainer + quantized export.

    NNUE/venv/bin/python NNUE/train.py NNUE/datasets/smoke100k.pygdata \
        --epochs 40 --out NNUE/nets/toy.nnue

Loads a .pygdata dataset, extracts KA8T features (nnue_ref.extract_features,
the same index math the C side implements), trains the float model with
QAT-style weight clipping (model.py), tracks train/val loss, checkpoints
per epoch, and exports the best-val model to the .nnue quantized format.
After export it cross-checks: quantized-reference forward vs the float
model on a sample (reports MAE in cp -- quantization noise, expected small).

NAMING: the exported file is renamed to carry the first 12 hex of its own
sha256 (config.stamp_net_hash), Stockfish-style -- pass
`--out NNUE/nets/nnue_v1.nnue` and you get `nnue_v1_52724f038139.nnue`.
The printed "exported ... -> PATH" line is the real name; use THAT in
--net flags and in cengine.NNUE_FILE. `toy.nnue` is exempt (not a version).

Label: u = LAMBDA * clamp(score, +/-2000)/400
         + (1-LAMBDA) * result * RESULT_CP/400        (White POV, then
flipped to stm POV to match the net's output convention).

--loss wdl (PENDING: screen not run, built 25.12.2026; default cp, and cp
is the same computation as before: two test nets came out byte-identical)
moves the loss to win-probability space:

    mse(sigmoid(K * out), LAMBDA * sigmoid(score / S)
                          + (1 - LAMBDA) * (result + 1) / 2)

with S = --wdl-scale (default 174 cp) and K = OUT_CP / S, everything from the
side to move. Why: on a cp scale a position at +1500 that the net calls
+1200 costs as much as a level position it calls +300, and the first of
those is already won. See WDL_SCALE below for the measured loss shares. The
net still outputs cp/OUT_CP, so the export, nnue.c and the engine are
unchanged. The losses of the two modes are in different units and must
never be compared; every printed loss names its space, and the loss curve
of a wdl run has its own column names so --resume refuses to mix them.

Every export also prints the net's side-to-move offset
(NNUE/tools/stm_offset.py) and the tool command that measures the shipped
net on the same positions. A candidate net is a fair test against the
shipped one only when offset + NNUE_TEMPO is the same for both.

The dataloader pre-extracts features ONCE into memory (int64 [N,32] x 2 +
threat bytes): 100k positions ~ 50 MB. For the 50M real run pass
--chunk 2000000: each epoch streams the mmap'd records in chunks (chunk
order + within-chunk order shuffled per epoch -- the standard approximate
shuffle; generation already interleaves games across worker shards), and
features are re-extracted per chunk (~0.7 s per 2M chunk on 8 threads,
measured on an arm64 Mac 21.11.2026; ~20 s before that) instead of held
in RAM (50M in-memory would need ~25 GB of index tensors).
"""

import argparse
import copy
import math
import csv
import os
import shutil
import sys
import time

import numpy as np

NNUE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, NNUE_DIR)

import torch

from config import (OUT_CP, THREAT_DIM, QA, CHECKPOINTS_DIR, TOY_NET, D2,
                    HIDDEN, HIDDEN_MAX,
                    LABEL_MAX_ABS_CP, stamp_net_hash, cgroup_cores)

# Size torch's pool BEFORE any tensor work: on a container it otherwise
# builds a pool from the HOST's core count and throttles against the
# cgroup quota. See config.cgroup_cores for the measurement.
_quota = cgroup_cores()
if _quota is not None:
    # Leave a core of headroom: the dataloader/main thread and CUDA's own
    # helpers also draw on the same quota.
    _n = max(1, int(_quota) - 1)
    _was = torch.get_num_threads()
    if _n < _was:
        torch.set_num_threads(_n)
        print(f"cgroup quota {_quota:.2f} cores -> torch threads {_n} "
              f"(default was {_was})", flush=True)
from data_format import read_pygdata
from model import NNUEModel
from nnue_ref import extract_features, extract_pairs, QuantNet, PAIR_PAD
from config import IN_DIM

VAL_BLOCK = 5000       # records per held-out block (see val_block_mask)
LAMBDA = 0.75          # search-score vs game-WDL blend
RESULT_CP = 300        # a won game pulls the label by this many cp
LOSS = "cp"            # --loss sets it; prepare() and loss_of() read it.
                       # "cp" = MSE on cp/OUT_CP (every net so far), "wdl" =
                       # MSE in win-probability space (PENDING: screen not run)
WDL_SCALE = 174.0      # --wdl-scale: cp per logit in --loss wdl. 174 is the
                       # 400-point logistic scale, 400/ln(10) = 173.7, so
                       # sigmoid(cp/174) = 1/(1 + 10^(-cp/400)); not tuned.
                       # The reason for the option is ONE measurement, on
                       # 4,383 quiet searched boards that pass the training
                       # filter. It was not repeated. The note it comes from
                       # does not name the net whose error was measured, and
                       # the script is not in the repo. So the figures show
                       # a direction and nothing finer: the boards above
                       # 1000 cp were 13.5% of the set and 53.6% of the cp
                       # loss, against 4.2% of the loss at this scale; the
                       # boards under 300 cp were 55.9% of the set, 13.8% of
                       # the cp loss and 60.8% at this scale.


def loss_space():
    """Name of the units the printed losses are in. Goes on every line that
    shows a loss (epoch lines, the per-chunk heartbeat, --resume's best
    value, the export line, --eval-net's MSE and baseline lines, the
    startup banner): a cp/OUT_CP MSE and a win-probability MSE look alike
    (both a small decimal) and mean different things."""
    return "cp/%d" % OUT_CP if LOSS == "cp" else f"wdl S={WDL_SCALE:g}"


def curve_cols():
    """loss_curve.csv column names for (train, val). A wdl run names the
    space and the scale in them, so --resume with another --loss or
    --wdl-scale finds no such column and stops, instead of comparing a new
    epoch's loss with a best value in other units."""
    if LOSS == "cp":
        return "train_mse", "val_mse"
    return f"train_wdl{WDL_SCALE:g}_mse", f"val_wdl{WDL_SCALE:g}_mse"


def loss_of(pred, y, reduction="mean"):
    """The loss of model outputs `pred` (cp/OUT_CP, stm POV) against the
    prepared target y. cp: plain MSE, the call every earlier run made.
    wdl: the output goes through sigmoid(cp / WDL_SCALE) first and y is
    already a win probability (_prepare_into)."""
    if LOSS == "wdl":
        pred = torch.sigmoid(pred * (OUT_CP / WDL_SCALE))
    return torch.nn.functional.mse_loss(pred, y, reduction=reduction)


def save_atomic(obj, path):
    """torch.save via a temp file and os.replace. A 19-75 MB last.pt written
    in place and cut short (Ctrl-C, which the epoch loop catches and goes on
    from, a kill, ENOSPC) left a truncated file that --resume died on."""
    tmp = path + ".tmp"
    torch.save(obj, tmp)
    os.replace(tmp, path)


# prepare() splits the records over this many threads (numpy releases the
# GIL in the bulk work). Rows are independent and each thread writes its own
# slice of the preallocated outputs, so the tensors are bit-identical to the
# single-threaded path and peak memory does not grow. 1 = single-threaded.
# Measured 21.11.2026 on a loaded Mac (arm64), see the commit message.
PREP_THREADS = 8
PREP_MIN_ROWS = 50_000          # below this per thread, threads only cost


def _prepare_into(recs, out):
    """Fill out = (idx_us, idx_th, thr, target) numpy views for recs.
    The index arrays are int16 (PAD_IDX 6144 fits): a quarter of int64's
    RAM, which is what lets a cached 50M-position run with pawn pairs fit
    in 64 GB. NNUEModel.forward widens them; no value changes."""
    idx_w, idx_b = extract_features(recs)
    stm = recs["stm"].astype(bool)
    score = np.clip(recs["score"].astype(np.float32),
                    -LABEL_MAX_ABS_CP, LABEL_MAX_ABS_CP)
    if LOSS == "wdl":
        # win probability from the side to move, in [0, 1]: the score
        # through the same sigmoid the loss puts on the net's output,
        # blended with the game result as 1 / 0.5 / 0
        s_stm = np.where(stm, score, -score).astype(np.float64)
        r_stm = np.where(stm, recs["result"], -recs["result"])
        out[3][:] = (LAMBDA / (1.0 + np.exp(-s_stm / WDL_SCALE))
                     + (1 - LAMBDA) * (r_stm + 1.0) / 2.0)
    else:
        target_w = (LAMBDA * score / OUT_CP
                    + (1 - LAMBDA) * recs["result"].astype(np.float32)
                    * RESULT_CP / OUT_CP)
        out[3][:] = np.where(stm, target_w, -target_w)       # stm POV
    thr = recs["threat"].astype(np.float32) / QA         # [N,16] W-vec,B-vec
    # stm-ordered threat: [us vec, them vec]
    out[2][:, :8] = np.where(stm[:, None], thr[:, :8], thr[:, 8:])
    out[2][:, 8:] = np.where(stm[:, None], thr[:, 8:], thr[:, :8])
    out[0][:] = np.where(stm[:, None], idx_w, idx_b)
    out[1][:] = np.where(stm[:, None], idx_b, idx_w)


PAIRS = False          # --pawn-pairs sets it; prepare() reads it


def _pairs_part(recs):
    pw, pb = extract_pairs(recs)                 # one width for both
    stm = recs["stm"].astype(bool)[:, None]
    return np.where(stm, pw, pb), np.where(stm, pb, pw)


def prepare(recs, log=print):
    """Record rows -> tensors (idx_us, idx_th, thr, [pair_us, pair_th,]
    target). The target is always LAST; the pair arrays exist only under
    --pawn-pairs (int16, PAIR_PAD-padded to the widest row of this call)."""
    t0 = time.time()
    n = len(recs)
    out = (np.empty((n, 32), dtype=np.int16), np.empty((n, 32), dtype=np.int16),
           np.empty((n, 16), dtype=np.float32), np.empty(n, dtype=np.float32))
    k = max(1, min(PREP_THREADS, os.cpu_count() or 1, n // PREP_MIN_ROWS))
    bounds = np.linspace(0, n, k + 1).astype(np.int64)
    parts = [(recs[lo:hi], tuple(a[lo:hi] for a in out))
             for lo, hi in zip(bounds[:-1], bounds[1:])]
    pair_parts = []
    if k == 1:
        _prepare_into(*parts[0])
        if PAIRS:
            pair_parts = [_pairs_part(parts[0][0])]
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(k) as ex:
            for f in [ex.submit(_prepare_into, *p) for p in parts]:
                f.result()                                 # re-raise errors
            if PAIRS:
                pair_parts = [f.result() for f in
                              [ex.submit(_pairs_part, p[0]) for p in parts]]
    res = list(out[:3])
    if PAIRS:
        w = max(a.shape[1] for pp in pair_parts for a in pp)
        for side in (0, 1):
            res.append(np.concatenate(
                [np.pad(pp[side], ((0, 0), (0, w - pp[side].shape[1])),
                        constant_values=PAIR_PAD) for pp in pair_parts]))
    res.append(out[3])
    log(f"  prepared {n} positions in {time.time()-t0:.1f}s")
    return tuple(torch.from_numpy(a) for a in res)


DEVICE = torch.device("cpu")    # set once in main() from --device; the
                                # tensors prepare() builds stay on the CPU
                                # (they are the whole train split -- far too
                                # big for GPU memory) and each BATCH is moved
                                # as it is drawn, which is the standard
                                # host-side-dataset pattern.


def batches(tensors, bs, shuffle=True, seed=0):
    n = len(tensors[-1])
    order = np.random.default_rng(seed).permutation(n) if shuffle \
        else np.arange(n)
    for i in range(0, n, bs):
        sel = torch.from_numpy(order[i:i + bs])
        yield tuple(t[sel].to(DEVICE, non_blocking=True) for t in tensors)


def evaluate(model, tensors, bs):
    model.eval()
    tot, n = 0.0, 0
    with torch.no_grad():
        for *x, y in batches(tensors, bs, shuffle=False):
            pred = model(*x)
            tot += loss_of(pred, y, reduction="sum").item()
            n += len(y)
    return tot / max(1, n)


def lr_at(args, ep):
    """Learning rate for epoch `ep`.

    One warmup epoch, then cosine down to the floor. The warmup exists
    because round 1's very first epoch spiked hardest: Adam's second-moment
    estimate is still cold, so the effective step is largest exactly when
    the weights are worst."""
    if args.lr_schedule == "none":
        return args.lr
    lo = args.lr_final if args.lr_final > 0 else args.lr / 100.0
    if args.epochs <= 1:
        return args.lr
    if ep == 0:
        return args.lr * 0.3                      # warmup
    t = (ep - 1) / max(1, args.epochs - 2)        # 0..1 over the rest
    return lo + 0.5 * (args.lr - lo) * (1.0 + math.cos(math.pi * t))


def val_block_mask(idx, stride, block):
    """True where record index `idx` belongs to the held-out set: every
    `stride`-th CONTIGUOUS BLOCK of `block` records.

    Why blocks and not `recs[::stride]`: gen_data writes each game's
    positions contiguously (~65 per game) and RECORD_DTYPE's `result` is the
    GAME's WDL, shared by every record of that game. Taking every 20th record
    therefore puts 3-4 positions of every game in val and the other ~62 in
    train -- measured 100.0% of val games also present in train. Adjacent
    plies differ by one move, so the model can read a val position's answer
    off its own siblings, and val stops measuring generalisation. It is
    record-disjoint but not GAME-disjoint, and the label is per-game.

    Contiguous blocks make the split game-granular: only the two games
    straddling each block boundary leak. Measured over the first 4M records
    at 5% held out -- every-20th-record 100.0%, 500-blocks 33.7%,
    2000-blocks 9.9%, 5000-blocks 3.9%, 20000-blocks 1.0%. 5000 is the
    default: near-clean, and still ~30 blocks inside the smallest merged
    slice (endgame_b, 3.0M) so val stays spread over all six sources."""
    return ((idx // block) % stride) == 0


def val_indices(n, stride, block):
    """The held-out indices, built without materialising arange(n) -- at 82M
    records that alone would be 660 MB."""
    return np.concatenate([np.arange(s, min(s + block, n))
                           for s in range(0, n, block * stride)])


def eval_net(args, recs):
    """Score an exported .nnue on the GAME-GRANULAR holdout and report.

    Scores the quantized net through nnue_ref's exact integer forward -- the
    artifact that actually ships, not the float model -- so the number needs
    no trust in the export. Reports against a predict-the-mean baseline,
    because an MSE in cp/400 units means nothing on its own."""
    from nnue_ref import QuantNet, extract_features
    stride = max(2, int(round(1.0 / max(args.val_frac, 1e-9))))
    idx = val_indices(len(recs), stride, args.val_block)
    if len(idx) > args.eval_sample:
        # linspace, NOT idx[::len//sample]: integer division collapses the
        # stride to 1 whenever the ratio is under 2, and the slice then just
        # truncates to the head of the file -- which is one slice
        # (random_a), not a sample of the merged set.
        idx = idx[np.linspace(0, len(idx) - 1,
                              args.eval_sample).astype(np.int64)]
    val = np.asarray(recs[idx])
    print(f"{args.eval_net}: scoring {len(val):,} held-out positions "
          f"(every {stride}th block of {args.val_block:,} records)",
          flush=True)

    q = QuantNet.load(args.eval_net)
    idx_w, idx_b = extract_features(val)
    if q.pairs:
        idx_w, idx_b = _with_pairs(val, idx_w, idx_b)
    target = prepare(val, log=lambda *a: None)[-1].numpy()
    pad = len(q.w1)
    pred = np.empty(len(val), dtype=np.float32)
    for i in range(len(val)):
        pred[i] = q.forward([x for x in idx_w[i] if x != pad],
                            [x for x in idx_b[i] if x != pad],
                            val["threat"][i], int(val["stm"][i])) / OUT_CP
        if (i + 1) % 10_000 == 0:
            print(f"  {i + 1:,}/{len(val):,}", flush=True)

    if LOSS == "wdl":
        # the target is a win probability here, so the net's cp goes through
        # the loss's own sigmoid and the error is in probability, not cp
        pred = 1.0 / (1.0 + np.exp(-pred.astype(np.float64)
                                   * OUT_CP / WDL_SCALE))
        mse = float(((pred - target) ** 2).mean())
        base = float(target.var())
        print(f"\n  [{loss_space()}: win-probability space, not comparable "
              f"with a cp loss]")
        print(f"  held-out MSE   {mse:.6f}   RMSE {mse ** 0.5 * 100:5.2f} "
              f"points of win probability   [{loss_space()}]")
        print(f"  baseline       {base:.6f}   RMSE {base ** 0.5 * 100:5.2f} "
              f"points   (predict the mean)   [{loss_space()}]")
        print(f"  R^2            {1 - mse / base:+.4f}")
        return
    mse = float(((pred - target) ** 2).mean())
    base = float(target.var())
    print(f"\n  held-out MSE   {mse:.6f}   RMSE {mse ** 0.5 * OUT_CP:6.1f} cp"
          f"   [{loss_space()}]")
    print(f"  baseline       {base:.6f}   RMSE {base ** 0.5 * OUT_CP:6.1f} cp"
          f"   (predict the mean)   [{loss_space()}]")
    print(f"  R^2            {1 - mse / base:+.4f}")


def _with_pairs(recs, idx_w, idx_b):
    """Append the pair rows (global w1 index IN_DIM + row) to the piece
    index arrays, padded with the QuantNet pad (len(w1) = IN_DIM + PAIR_DIM)
    -- the eval/quant-check paths drop that pad value."""
    pw, pb = extract_pairs(recs)
    pad = IN_DIM + PAIR_PAD
    gw = np.where(pw == PAIR_PAD, pad, pw.astype(np.int64) + IN_DIM)
    gb = np.where(pb == PAIR_PAD, pad, pb.astype(np.int64) + IN_DIM)
    iw = np.where(idx_w == IN_DIM, pad, idx_w)
    ib = np.where(idx_b == IN_DIM, pad, idx_b)
    return np.concatenate([iw, gw], 1), np.concatenate([ib, gb], 1)


def offset_tool_cmd(args, net_path):
    """The stm_offset.py command that measures the shipped net and
    `net_path` on the positions this run's offset line used. --val-frac and
    --val-block are always written out and --limit when the run had one:
    each of the three changes which records are held out, and a number from
    other positions does not compare."""
    cmd = (f"NNUE/venv/bin/python NNUE/tools/stm_offset.py SHIPPED.nnue "
           f"{net_path} --data {args.dataset} --val-frac {args.val_frac!r} "
           f"--val-block {args.val_block}")
    return cmd + (f" --limit {args.limit}" if args.limit else "")


def print_stm_offset(q, model, recs, name, tool_cmd):
    """Print the side-to-move offset of the net just exported, measured on
    an even sample of `recs` (the run's held-out records) by
    NNUE/tools/stm_offset.py, with its split into the float model's part
    and the int-float bias. tool_cmd (offset_tool_cmd) is printed after it:
    the command that puts the shipped net on the same positions.

    Why at every export: the rounding of an export moves this number by tens
    of cp between two runs of one recipe, it acts as a tempo term in play,
    and a net screened at another offset than the shipped net's mostly
    measures that tempo (the tool's docstring has the numbers). Printing it
    here means no candidate reaches a screen with the offset unknown.

    Never fatal: the net is already on disk, and a multi-hour run must not
    end in a traceback over a report line."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "stm_offset", os.path.join(NNUE_DIR, "tools", "stm_offset.py"))
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        sample = tool.even_sample(recs)
        r = tool.measure(q, sample, {k: v.detach().cpu().numpy()
                                     for k, v in model.state_dict().items()})
        print(f"side-to-move offset over {len(sample):,} held-out positions "
              f"(NNUE/tools/stm_offset.py):")
        for line in tool.report_lines(name, q, r):
            print(line)
        print("  before a screen, bring offset + NNUE_TEMPO to the shipped "
              "net's. This measures both nets on the positions above (put "
              "the shipped net for SHIPPED.nnue) and prints the value to "
              f"set:\n    {tool_cmd}", flush=True)
    except Exception as ex:
        print(f"side-to-move offset: NOT measured ({type(ex).__name__}: "
              f"{ex}); measure it with\n    {tool_cmd}", flush=True)


def export_nnue(model, path):
    sd = {k: v.detach().cpu().numpy() for k, v in model.state_dict().items()}
    w1 = sd["ft.weight"][:-1]                    # drop the PAD row
    if "pp.weight" in sd:                        # feature set 2: pair rows
        w1 = np.concatenate([w1, sd["pp.weight"][:-1]])
    q = QuantNet.from_float(
        w1, sd["ft_bias"],
        sd["l2.weight"], sd["l2.bias"],
        sd["l3.weight"], sd["l3.bias"],
        sd["out.weight"][0], sd["out.bias"][0], qb2=model.l1_grid)
    q.save(path)
    return q


def _resolve_l1_grid(args):
    """The layer-1 weight scale of this run. The checkpoints hold weights
    only, so the scale lies next to them in l1_grid.txt (no file = 64, every
    checkpoint before 29.12.2026). A --resume or --export-only that names
    another scale stops: it would clip or re-round layer 1 without a word."""
    kept = 64
    p = os.path.join(args.checkpoint_dir, "l1_grid.txt")
    if args.resume or args.export_only:
        if os.path.isfile(p):
            with open(p) as f:
                kept = int(f.read())
        if args.l1_grid not in (None, kept):
            sys.exit(f"train: --l1-grid {args.l1_grid}, but the checkpoints "
                     f"in {args.checkpoint_dir} were trained at {kept}")
    grid = kept if args.l1_grid is None else args.l1_grid
    if args.pairs_only and grid != 64:
        sys.exit("train --pairs-only: the frozen base must keep its own "
                 "layer-1 grid, so only --l1-grid 64 works")
    return grid


def _ckpt_has_pairs(args):
    """True when --init or a --resume checkpoint already carries pair rows.
    Also stops a --resume of a --pairs-only run that forgot the flag, before
    the dataset prepare rather than at the optimiser load after it."""
    paths = [args.init] if args.init else []
    if args.resume:
        paths += [os.path.join(args.checkpoint_dir, n)
                  for n in ("last.pt", "best.pt")]
    found = False
    for p in paths:
        if p and os.path.isfile(p):
            try:
                sd = torch.load(p, weights_only=True, map_location="cpu")
            except Exception:
                continue
            found |= "pp.weight" in sd.get("model", sd)
            opt = sd.get("opt")
            if (args.resume and opt and not args.pairs_only
                    and sum(len(g["params"]) for g in opt["param_groups"]) == 1):
                sys.exit(f"train --resume: {p} is from a --pairs-only run; "
                         f"resume it with --pairs-only and its --init")
    return found


def main():
    global LAMBDA              # --lambda rebinds it; prepare() reads it.
    global PAIRS               # --pawn-pairs, same reason
    global LOSS, WDL_SCALE     # --loss / --wdl-scale, same reason
                               # Must be declared before the first read of
                               # LAMBDA below (argparse's default=), or
                               # Python rejects the function at compile time.
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--out", default=TOY_NET)
    ap.add_argument("--export-only", action="store_true",
                    help="skip training: export <checkpoint-dir>/best.pt to "
                         "--out and exit. Recovery for a run that died after "
                         "some epochs and will not be continued (--resume "
                         "continues one instead).")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--batch", type=int, default=8192)
    ap.add_argument("--lambda", dest="lam", type=float, default=LAMBDA,
                    metavar="L",
                    help="search-score vs game-result blend for the label: "
                         "L*cp + (1-L)*result. Default %(default)s. Use "
                         "L=1.0 to train on search scores ALONE, which is "
                         "the only correct setting for a corpus whose game "
                         "results are untrustworthy -- ab_logs carries "
                         "pre-fix phantom-repetition draws (measured W/D/L "
                         "39.0/41.9/19.1 against a clean corpus's "
                         "41.7/18.6/39.7), so its cp labels are sound while "
                         "its result column is both inflated and skewed")
    ap.add_argument("--loss", choices=("cp", "wdl"), default=LOSS,
                    help="cp (default): MSE on cp/%d, every net so far. "
                         "wdl: MSE in win-probability space, "
                         "mse(sigmoid(cp/S), L*sigmoid(score/S) + "
                         "(1-L)*(result+1)/2) with S = --wdl-scale and L = "
                         "--lambda. Decided positions stop carrying most of "
                         "the loss. PENDING: no net trained this way has "
                         "been screened. Its loss values are NOT comparable "
                         "with a cp run's." % OUT_CP)
    ap.add_argument("--wdl-scale", type=float, default=WDL_SCALE, metavar="S",
                    help="cp per logit for --loss wdl (default %%(default)g, "
                         "the 400-point logistic scale; not tuned). The "
                         "net's output is scaled by K = %d/S inside the "
                         "loss." % OUT_CP)
    ap.add_argument("--d2", type=int, default=None,
                    help="width of the FIRST tail layer (default 32). This is "
                         "94%% of the tail's MACs and the tail is ~96%% of an "
                         "evaluation, so 16 roughly halves eval cost -- at "
                         "some cost in capacity, which only a screen can "
                         "price. The engine needs no change: nnue.c reads d2 "
                         "from the .nnue header.")
    ap.add_argument("--hidden", type=int, default=None,
                    help="accumulator width H per perspective (default %d, "
                         "max %d). The feature transformer and the first "
                         "tail layer both scale with it, so 512 roughly "
                         "doubles training time and the accumulator and "
                         "layer-1 cost of an evaluation. The engine needs no "
                         "change: nnue.c reads H from the .nnue header."
                         % (HIDDEN, HIDDEN_MAX))
    ap.add_argument("--l1-grid", type=int, choices=(64, 128), default=None,
                    help="integer weight scale of the first tail layer "
                         "(default 64). 128 halves its rounding step; its "
                         "weights are then clipped at 0.99 instead of 1.98. "
                         "On the v71 net it wins back about half of what the "
                         "export rounding costs. Kept in l1_grid.txt next to "
                         "the checkpoints, so --resume and --export-only "
                         "take the right one. Needs an engine from "
                         "29.12.2026 or later; older ones refuse the net.")
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--wd", type=float, default=0.0,
                    help="AdamW decoupled weight decay (0 = plain Adam, "
                         "identical to the old path). Anti-saturation lever: "
                         "the gen200m nets pinned 7.3%% of w1 at the int8 "
                         "clip; decay pulls weights off the boundary.")
    ap.add_argument("--lr-schedule", choices=["none", "cosine"], default="none",
                    help="none (default) reproduces earlier runs. cosine "
                         "decays lr to --lr-final over --epochs, with one "
                         "warmup epoch -- round 1 showed ~75%% val spikes at "
                         "a constant 1e-3 that fully recovered, i.e. the step "
                         "was too large late, not divergence.")
    ap.add_argument("--lr-final", type=float, default=0.0,
                    help="cosine floor; 0 (default) means --lr / 100")
    ap.add_argument("--patience", type=int, default=0,
                    help="stop after N epochs with no val improvement; 0 "
                         "(default) disables. Size it against the SPIKES, not "
                         "the trend: on round 1's curve patience 1 would have "
                         "stopped at epoch 1 and shipped a net 50%% worse on "
                         "val, and patience 2 survived only because the epoch-5 "
                         "spike happened to recover immediately. 4 is the "
                         "smallest value with real margin.")
    ap.add_argument("--val-frac", type=float, default=0.05)
    ap.add_argument("--val-block", type=int, default=VAL_BLOCK,
                    help="records per held-out block (default %d). Blocks, "
                         "not strided records, so the holdout is GAME-"
                         "granular -- see val_block_mask()." % VAL_BLOCK)
    ap.add_argument("--device", default="cpu",
                    choices=("cpu", "cuda", "mps"),
                    help="where the training math runs. 'cuda' for a rented "
                         "GPU box, 'mps' for Apple-silicon Macs, default "
                         "cpu. Changes RUN-TO-RUN DETERMINISM: GPU reductions "
                         "are not bit-reproducible, so two identical GPU runs "
                         "differ in the last digits -- fine, the A/B judges "
                         "nets, but do not expect byte-identical loss curves. "
                         "The recipe (data, dims, schedule, epochs) is "
                         "unchanged.")
    ap.add_argument("--cache-chunks", action="store_true",
                    help="in --chunk mode, keep each chunk's PREPARED tensors "
                         "in RAM after their first use, so epochs 2..N skip "
                         "the re-prepare entirely. Identical math -- prepare "
                         "is deterministic per chunk and only the batch "
                         "shuffle differs per epoch; measured 47%% of epoch "
                         "time on an M2 before prepare got several times faster "
                         "(21.11.2026), so it buys far less now. Costs the "
                         "prepared-tensor footprint of the WHOLE train split "
                         "in RAM (196 bytes/record: 2x int16[32] indices + "
                         "16 float32 threat + target, so ~12.5 GB at 64M "
                         "records; --pawn-pairs adds 4 bytes per pair slot, "
                         "~41 slots on real data) -- for the "
                         "96-core boxes, not the 16 GB Mac.")
    ap.add_argument("--init", metavar="CHECKPOINT.pt",
                    help="WARM START: begin from an existing net's float "
                         "weights instead of random init (LLM-style "
                         "post-training). Takes a checkpoint written by an "
                         "earlier run, e.g. "
                         "NNUE/checkpoints/nnue_v12_<hash>_best.pt -- NOT a "
                         ".nnue, which is quantized and would come back lossy. "
                         "Pair it with a LOW --lr: the point is to nudge a net "
                         "that already plays, not to overwrite it. Distinct "
                         "from --resume, which continues an interrupted run of "
                         "THIS recipe and restores the optimiser state and the "
                         "LR schedule position; --init takes weights only and "
                         "starts a fresh schedule.")
    ap.add_argument("--resume", action="store_true",
                    help="continue an interrupted run instead of starting "
                         "over. Reads how many epochs finished from "
                         "loss_curve.csv, restores the weights, and re-enters "
                         "the cosine schedule at that epoch -- restarting "
                         "plain would reset the LR to its peak and undo the "
                         "annealing. Exact when last.pt is present (Adam "
                         "moments included); weights-only from best.pt when "
                         "it is not, which costs a few hundred steps of "
                         "re-warming and nothing else.")
    ap.add_argument("--checkpoint-dir", default=CHECKPOINTS_DIR,
                    help="where best.pt / loss_curve.csv go (default %s). "
                         "Point a concurrent or throwaway run somewhere else "
                         "-- two runs sharing this directory overwrite each "
                         "other's only surviving artifact." % CHECKPOINTS_DIR)
    ap.add_argument("--eval-net", metavar="NET",
                    help="score an exported .nnue on the held-out split and "
                         "exit -- no training. Gives the honest val number "
                         "for a net whose run used a leaky split.")
    ap.add_argument("--eval-sample", type=int, default=50_000,
                    help="positions to score in --eval-net (default 50,000; "
                         "the reference forward is one position at a time)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--pairs-only", action="store_true",
                    help="with --pawn-pairs and --init: train ONLY the pair "
                         "rows, the rest of the net stays the --init net "
                         "exactly. Pass it and the same --init again on "
                         "--resume.")
    ap.add_argument("--pawn-pairs", action="store_true",
                    help="N8: add the pawn-pair input rows (feature set 2, "
                         "1,536 rows, zero-initialised). With --init from a "
                         "plain checkpoint the run starts as exactly that "
                         "net. Implied when --init/--resume/--export-only "
                         "reads a checkpoint that already has them.")
    ap.add_argument("--limit", type=int, help="use only the first N records")
    ap.add_argument("--chunk", type=int, default=0,
                    help="stream the train split in chunks of N records "
                         "(0 = all in memory; use ~2000000 for 50M-scale)")
    args = ap.parse_args()

    LAMBDA = args.lam          # prepare() reads the module global
    if args.loss != "wdl" and args.wdl_scale != WDL_SCALE:
        # a scale that is silently ignored would look like a wdl run
        sys.exit("train: --wdl-scale does nothing without --loss wdl")
    if not args.wdl_scale > 0:
        sys.exit("train: --wdl-scale must be positive")
    LOSS, WDL_SCALE = args.loss, args.wdl_scale
    # A checkpoint that already carries pair rows implies --pawn-pairs:
    # resuming a pairs run without the flag would otherwise die on a shape
    # mismatch after the dataset read. Decided here because prepare() needs it.
    PAIRS = _ckpt_has_pairs(args) or args.pawn_pairs   # always run the check

    args.l1_grid = _resolve_l1_grid(args)

    torch.manual_seed(args.seed)
    if args.export_only:
        # Recovery path. best.pt is written every time val improves, but only
        # the export turns it into a .nnue -- so a run that dies at epoch 15
        # (crash, OOM, machine sleep, closed terminal) leaves hours of work on
        # disk in a form nothing can load. --resume continues such a run;
        # this exports it as it stands.
        ck = os.path.join(args.checkpoint_dir, "best.pt")
        if not os.path.exists(ck):
            sys.exit(f"train --export-only: no {ck} to export")
        sd = torch.load(ck, weights_only=True, map_location="cpu")
        # Infer the tail width FROM THE CHECKPOINT, never from --d2. The run
        # being recovered may have used a non-default width, and re-supplying
        # the right flag is exactly what someone recovering a dead run will
        # get wrong -- and getting it wrong is a shape mismatch at best.
        model = NNUEModel(d2=sd["l2.weight"].shape[0],
                          d3=sd["l3.weight"].shape[0],
                          hidden=sd["ft.weight"].shape[1],
                          pairs="pp.weight" in sd, l1_grid=args.l1_grid)
        model.load_state_dict(sd)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        q = export_nnue(model, args.out)
        out = stamp_net_hash(args.out)
        print(f"exported {ck} (RECOVERED, epoch unknown -- read "
              f"{os.path.join(args.checkpoint_dir, 'loss_curve.csv')} for "
              f"the val curve) -> {out}")
        try:                     # the dataset may be gone on a recovery box
            recs = read_pygdata(args.dataset)
            if args.limit:
                recs = recs[:args.limit]
            _stride = max(2, int(round(1.0 / max(args.val_frac, 1e-9))))
            held = np.asarray(
                recs[val_indices(len(recs), _stride, args.val_block)])
        except Exception as ex:
            print(f"side-to-move offset: NOT measured ({args.dataset}: "
                  f"{type(ex).__name__}); measure it with\n    "
                  f"{offset_tool_cmd(args, out)}", flush=True)
        else:
            print_stm_offset(q, model, held, os.path.basename(out),
                             offset_tool_cmd(args, out))
        return
    recs = read_pygdata(args.dataset)              # mmap, read-only
    if args.limit:
        recs = recs[:args.limit]
    if args.eval_net:
        eval_net(args, recs)
        return
    rng = np.random.default_rng(args.seed)
    val_stride = max(2, int(round(1.0 / max(args.val_frac, 1e-9))))
    val = np.asarray(recs[val_indices(len(recs), val_stride, args.val_block)])
    ntrain = len(recs) - len(val)
    val_mask_note = (f"{ntrain} train / {len(val)} val (every "
                     f"{val_stride}th block of {args.val_block:,} records, "
                     f"game-granular)")
    if args.chunk:
        train_view = recs
    else:
        keep = ~val_block_mask(np.arange(len(recs)), val_stride,
                               args.val_block)
        train = np.asarray(recs[keep])
    print(f"dataset {args.dataset}: {val_mask_note}")
    if LAMBDA >= 1.0:
        _lab = "search score ONLY, game result unused"
    elif LOSS == "wdl":
        _lab = (f"{LAMBDA:g}*sigmoid(cp/{WDL_SCALE:g}) + "
                f"{1 - LAMBDA:g}*(result+1)/2")
    else:
        _lab = f"{LAMBDA:g}*cp + {1 - LAMBDA:g}*result"
    print(f"label: lambda {LAMBDA:g} ({_lab})", flush=True)
    if LOSS == "wdl":
        print(f"loss: wdl, MSE of sigmoid(cp/{WDL_SCALE:g}) in "
              f"win-probability space. Every loss below is tagged "
              f"[{loss_space()}] and is NOT comparable with a cp run's.",
              flush=True)
    else:
        print(f"loss: cp, MSE on cp/{OUT_CP}. Every loss below is tagged "
              f"[{loss_space()}].", flush=True)
    if not args.chunk:
        train_t = prepare(train)
    val_t = prepare(val)

    global DEVICE
    DEVICE = torch.device(args.device)
    _init_sd = None
    if args.init:
        # The checkpoint's own tail width wins unless --d2 says otherwise: v12
        # ships d2=16 while the current default is 32, and loading one into the
        # other dies on a shape mismatch. Inferring it means --init works on any
        # net this repo ever exported, and it keeps the warm-started net
        # ARCHITECTURALLY identical to the one it started from -- which a
        # comparison against that net needs.
        # map_location: a cuda/mps run saves the Adam moments on its device,
        # and loading that last.pt on a box without it raised.
        _init_sd = torch.load(args.init, weights_only=True,
                              map_location="cpu")
        _init_sd = _init_sd.get("model", _init_sd)   # last.pt wraps, best.pt does not
        if args.d2 is None:
            args.d2 = int(_init_sd["l2.weight"].shape[0])
            print(f"warm start: tail width d2={args.d2} taken from the checkpoint",
                  flush=True)
        if args.hidden is None:
            args.hidden = int(_init_sd["ft.weight"].shape[1])
    if args.resume and (args.hidden is None or args.d2 is None):
        # Same inference for --resume: a --hidden 512 run resumed without
        # the flag died on a shape mismatch, and only after the dataset read.
        for _name in ("last.pt", "best.pt"):
            _p = os.path.join(args.checkpoint_dir, _name)
            if os.path.isfile(_p):
                try:
                    _sd = torch.load(_p, weights_only=True,
                                     map_location="cpu")
                except Exception:        # unreadable: the resume falls back
                    continue
                _sd = _sd.get("model", _sd)
                if args.d2 is None:
                    args.d2 = int(_sd["l2.weight"].shape[0])
                if args.hidden is None:
                    args.hidden = int(_sd["ft.weight"].shape[1])
                break
    model = NNUEModel(d2=args.d2 or D2, hidden=args.hidden or HIDDEN,
                      pairs=PAIRS, l1_grid=args.l1_grid).to(DEVICE)
    print(f"net: H={model.hidden} x2 + T{THREAT_DIM} -> {model.d2} -> "
          f"{model.d3} -> 1{' + pawn pairs' if PAIRS else ''}", flush=True)
    if args.init:
        # Weights only, no optimiser state: a warm start is a new run with a
        # head start, not the continuation of an old one. Loud about what it
        # loaded -- a silently-ignored --init would look exactly like a
        # from-scratch run and quietly answer a different question.
        if PAIRS and "pp.weight" not in _init_sd:
            # plain checkpoint into a pairs model: the pair rows stay at
            # their zero init, so the run starts as exactly that net
            missing, unexpected = model.load_state_dict(_init_sd,
                                                        strict=False)
            assert missing == ["pp.weight"] and not unexpected, \
                (missing, unexpected)
            print("warm start: pawn-pair rows start at zero", flush=True)
        else:
            model.load_state_dict(_init_sd)
        print(f"warm start: loaded weights from {args.init}", flush=True)
        _over = int((model.l2.weight.abs() > QA / args.l1_grid).sum())
        if _over:
            print(f"warm start: {_over} layer-1 weights lie outside the "
                  f"--l1-grid {args.l1_grid} range and get clipped",
                  flush=True)
    # --wd: decoupled weight decay (AdamW) to fight int8 saturation. Measured
    # on the gen200m nets 2026-08-26: 7.3% of feature-transformer weights
    # pinned at the int8 clip against v12's 0.02% -- clip_weights() pins
    # growing weights at the boundary every step, and a pinned weight has
    # lost its gradient. Decay pulls them back inside the representable
    # range. 0 (the default) is byte-identical to the old Adam path.
    if args.pairs_only:
        # Only the pair rows learn; every other weight stays the --init net
        # bit for bit (checked again before export). The screen then
        # measures the pairs alone, with no seed noise from a retrained base.
        if not (PAIRS and args.init):
            sys.exit("train --pairs-only needs --pawn-pairs and --init")
        for name, prm in model.named_parameters():
            prm.requires_grad_(name == "pp.weight")
        _frozen = {k: v.detach().cpu().clone()
                   for k, v in model.state_dict().items() if k != "pp.weight"}
        print("pairs only: every weight but the pair rows is frozen",
              flush=True)
    params = [prm for prm in model.parameters() if prm.requires_grad]
    opt = (torch.optim.AdamW(params, lr=args.lr, weight_decay=args.wd)
           if args.wd > 0 else
           torch.optim.Adam(params, lr=args.lr))
    if args.device != "cpu":
        print(f"training on {args.device}", flush=True)
    # Only the directories this run writes: the default checkpoints dir was
    # created even under --checkpoint-dir elsewhere, and a bare --out name
    # made dirname() "" and makedirs("") raise.
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    os.makedirs(args.checkpoint_dir, exist_ok=True)
    ckpt_path = os.path.join(args.checkpoint_dir, "best.pt")
    curve_path = os.path.join(args.checkpoint_dir, "loss_curve.csv")
    best_val, best_epoch = float("inf"), -1
    chunk_cache = {} if getattr(args, "cache_chunks", False) else None
    last_path = os.path.join(args.checkpoint_dir, "last.pt")
    start_ep = 0
    bad_start = 0       # --patience streak carried over a --resume

    if args.resume:
        # How far the interrupted run got is read from the CURVE, not from a
        # counter inside a checkpoint: the curve is flushed every epoch, so it
        # is the one artifact that survives a SIGHUP mid-epoch.
        rows = []
        if os.path.isfile(curve_path):
            with open(curve_path, newline="") as cf:
                rows = list(csv.DictReader(cf))
        if not rows:
            sys.exit(f"train --resume: {curve_path} has no completed epochs; "
                     f"drop --resume and start the run")
        _vcol = curve_cols()[1]
        if _vcol not in rows[0]:
            # the curve is in another loss space (or another --wdl-scale):
            # its best value cannot be compared with this run's epochs
            sys.exit(f"train --resume: {curve_path} has the columns "
                     f"{', '.join(rows[0].keys())} but this run's loss is "
                     f"[{loss_space()}] ({_vcol}); pass the --loss and "
                     f"--wdl-scale the run was started with")
        ck = None
        if os.path.isfile(last_path):
            try:
                ck = torch.load(last_path, weights_only=True,
                                map_location="cpu")
            except Exception as ex:      # truncated by an older, in-place save
                print(f"resume: {last_path} unreadable ({ex.__class__.__name__}"
                      f"); falling back to best.pt", flush=True)
        if ck is not None:
            ck_ep = ck.get("epoch")
            if ck_ep is not None and ck_ep < int(rows[-1]["epoch"]):
                # Killed between the curve flush and the checkpoint writes:
                # last.pt (and maybe best.pt) lag the curve. Resuming from
                # the curve skipped those epochs while claiming "exact", and
                # could export an older best.pt under a newer epoch's label.
                # Drop the rows the checkpoint never saw; they re-run.
                print(f"resume: last.pt is from epoch {ck_ep} but the curve "
                      f"ends at {rows[-1]['epoch']}; re-running from epoch "
                      f"{ck_ep + 1}", flush=True)
                rows = [r for r in rows if int(r["epoch"]) <= ck_ep]
                with open(curve_path, "w", newline="") as cf:
                    cw = csv.DictWriter(cf, fieldnames=list(rows[0].keys()))
                    cw.writeheader()
                    cw.writerows(rows)
        done = [(int(r["epoch"]), float(r[_vcol])) for r in rows]
        start_ep = done[-1][0] + 1
        best_epoch, best_val = min(done, key=lambda r: r[1])
        # Epochs since the best already count toward --patience: restarting
        # the streak at 0 let a resumed run train `patience` extra epochs.
        bad_start = sum(1 for e, _ in done if e > best_epoch)
        if start_ep >= args.epochs:
            sys.exit(f"train --resume: {start_ep} epochs already finished and "
                     f"--epochs is {args.epochs}; use --export-only to write "
                     f"the net from best.pt")
        if ck is not None:
            model.load_state_dict(ck["model"])
            opt.load_state_dict(ck["opt"])
            how = "exact (weights + Adam state)"
        elif os.path.isfile(ckpt_path):
            model.load_state_dict(torch.load(ckpt_path, weights_only=True,
                                             map_location="cpu"))
            how = "weights-only from best.pt (Adam moments re-warm)"
        else:
            sys.exit(f"train --resume: neither {last_path} nor {ckpt_path} "
                     f"exists; nothing to resume from")
        print(f"resuming at epoch {start_ep}/{args.epochs}: {how}; "
              f"best so far epoch {best_epoch} val {best_val:.6f} "
              f"[{loss_space()}]", flush=True)

    def train_one_epoch(ep):
        model.train()
        tot, n = 0.0, 0
        if args.chunk:
            erng = np.random.default_rng(args.seed * 7919 + ep)
            starts = np.arange(0, len(train_view), args.chunk)
            erng.shuffle(starts)

            def _chunk(st):
                if chunk_cache is not None and st in chunk_cache:
                    return chunk_cache[st]
                sub = np.asarray(train_view[st:st + args.chunk])
                keep = ~val_block_mask(np.arange(st, st + len(sub)),
                                       val_stride, args.val_block)
                out = prepare(sub[keep], log=lambda *a: None)
                if chunk_cache is not None:
                    chunk_cache[st] = out
                return out

            sources = ((_chunk(st), int(erng.integers(1 << 30)))
                       for st in starts)
        else:
            sources = ((train_t, args.seed + ep),)
        # Per-chunk heartbeat: an epoch over 82M records is ~40 chunks and
        # many minutes, and prepare()'s own logging is suppressed in chunk
        # mode, so without this the run prints NOTHING between epoch lines --
        # indistinguishable from a hang on an overnight run. Plain lines, not
        # an in-place bar, so they survive redirection to a log.
        nchunk = len(starts) if args.chunk else 1
        t_ep = time.time()
        for ci, (tensors, bseed) in enumerate(sources, 1):
            for *x, y in batches(tensors, args.batch, seed=bseed):
                opt.zero_grad()
                loss = loss_of(model(*x), y)
                loss.backward()
                opt.step()
                model.clip_weights()          # QAT: stay in-range always
                tot += loss.item() * len(y)
                n += len(y)
            if nchunk > 1:
                el = time.time() - t_ep
                # A chunk can hold ZERO training rows: the val split takes
                # every VAL_BLOCK-th block of 5,000, so a corpus whose final
                # partial chunk lands entirely on a val block contributes
                # nothing. Chunk order is shuffled per epoch, so that chunk
                # only lands FIRST occasionally -- which is why this crashed
                # at epoch 36 of 40 on gen200m (200,000,080 records: the last
                # 80 sit in block 40,000, a val block) after 35 clean epochs.
                # Never divide by n here, and never print nothing either.
                avg = f"{tot / n:.6f}" if n else "     n/a"
                print(f"  epoch {ep:3d}  chunk {ci:3d}/{nchunk}  "
                      f"train {avg}  {el / 60:.1f}m elapsed  "
                      f"epoch ETA {el / ci * (nchunk - ci) / 60:.1f}m  "
                      f"[{loss_space()}]", flush=True)
        return tot / n if n else float("nan")

    # The best weights are held IN MEMORY as well as on disk. best.pt is the
    # only artifact a multi-hour run produces before the final export, and a
    # single unlink of it -- a stray cleanup, a full disk, another process
    # sharing the checkpoint dir -- destroyed a completed 20-epoch run once.
    # Nothing about the export needs the file to still be there.
    with open(os.path.join(args.checkpoint_dir, "l1_grid.txt"), "w") as f:
        f.write(f"{args.l1_grid}\n")
    best_state = None
    stopped = False
    last_done = start_ep - 1               # newest epoch with a curve row
    with open(curve_path, "a" if start_ep else "w", newline="") as cf:
        cw = csv.writer(cf)
        if not start_ep:                  # resuming must not re-header or
            cw.writerow(["epoch", *curve_cols()])            # truncate
        try:
            bad = bad_start
            for ep in range(start_ep, args.epochs):
                t0 = time.time()
                cur_lr = lr_at(args, ep)
                for g in opt.param_groups:
                    g["lr"] = cur_lr
                tr = train_one_epoch(ep)
                va = evaluate(model, val_t, args.batch)
                cw.writerow([ep, f"{tr:.6f}", f"{va:.6f}"])
                cf.flush()
                last_done = ep
                marker = ""
                if va < best_val:
                    best_val, best_epoch = va, ep
                    best_state = {k: v.detach().cpu().clone()
                                  for k, v in model.state_dict().items()}
                    save_atomic(best_state, ckpt_path)
                    marker = "  *best"
                print(f"epoch {ep:3d}  train {tr:.6f}  val {va:.6f}  "
                      f"lr {cur_lr:.2e}  ({time.time()-t0:.1f}s)  "
                      f"[{loss_space()}]{marker}", flush=True)
                # Every epoch, not just on improvement: best.pt alone
                # cannot resume, because the Adam moments and the epoch
                # counter live nowhere else. Written after the curve flush so
                # a kill between the two loses the checkpoint, never the
                # record of what was done.
                save_atomic({"model": {k: v.detach().cpu().clone()
                                       for k, v in model.state_dict().items()},
                             "opt": opt.state_dict(),
                             "epoch": ep}, last_path)
                bad = 0 if marker else bad + 1
                if args.patience and bad >= args.patience:
                    print(f"early stop: {bad} epochs without a val "
                          f"improvement (--patience {args.patience})",
                          flush=True)
                    stopped = True
                    break
        except KeyboardInterrupt:
            # A full run is hours, so stopping early has to be a normal exit,
            # not a traceback: the export below is the ONLY thing that turns
            # best.pt into a usable .nnue, and skipping it would throw away
            # every completed epoch. Val loss flattens well before the epoch
            # budget, so "watch it and stop when it plateaus" is the expected
            # way to use this -- it must produce a net.
            stopped = True
            # epochs are 0-based; best_epoch + 1 understated it whenever the
            # best was not the newest epoch (36 printed after 40)
            print(f"\ntraining interrupted after {last_done + 1} completed "
                  f"epoch(s) -- exporting the best one", flush=True)

    if best_epoch < 0:
        sys.exit(f"train: interrupted before the first epoch finished; no net "
                 f"written ({ckpt_path} is from an earlier run and is NOT "
                 f"this dataset's -- exporting it would be a silent lie)")
    model = model.cpu()                        # export + quant check on CPU
    if best_state is not None:                 # in-memory: cannot be deleted
        model.load_state_dict(best_state)
    else:                                      # --export-only path
        model.load_state_dict(torch.load(ckpt_path, weights_only=True,
                                         map_location="cpu"))
    if args.pairs_only:
        for k, v in model.state_dict().items():
            if k != "pp.weight" and not torch.equal(v, _frozen[k]):
                sys.exit(f"train --pairs-only: {k} moved; not exporting")
    q = export_nnue(model, args.out)
    args.out = stamp_net_hash(args.out)     # -> nnue_v1_<12 hex>.nnue
    print(f"exported best (epoch {best_epoch}, val {best_val:.6f} "
          f"[{loss_space()}]"
          f"{', STOPPED EARLY' if stopped else ''}) -> {args.out}")

    # Pair the artifacts to the NET by its own sha, so a later run in the
    # same checkpoint dir cannot orphan them. best.pt / loss_curve.csv are
    # fixed names: two trainings sharing a directory silently left the
    # second run's curve sitting next to the first run's net, with nothing
    # on disk saying they did not belong together. The stamped copies are
    # self-identifying; the plain names stay for --resume, which needs
    # them where it left them.
    stem = os.path.splitext(os.path.basename(args.out))[0]
    for src, suffix in ((ckpt_path, "_best.pt"), (curve_path, "_loss_curve.csv")):
        if os.path.isfile(src):
            dst = os.path.join(args.checkpoint_dir, stem + suffix)
            shutil.copy2(src, dst)
            print(f"  paired artifact -> {os.path.basename(dst)}")

    # quantization sanity: float vs quantized-reference on a sample (cp MAE)
    model.eval()
    sample = val[:256]
    *x, _ = prepare(sample, log=lambda *a: None)
    with torch.no_grad():
        fl = model(*x).numpy() * OUT_CP
    idx_w, idx_b = extract_features(sample)
    if q.pairs:
        idx_w, idx_b = _with_pairs(sample, idx_w, idx_b)
    qs = []
    for i, r in enumerate(sample):
        iw = [x for x in idx_w[i] if x != len(q.w1)]
        ib = [x for x in idx_b[i] if x != len(q.w1)]
        qs.append(q.forward(iw, ib, r["threat"], int(r["stm"])))
    mae = float(np.mean(np.abs(fl - np.asarray(qs))))
    print(f"quantization check: float-vs-int MAE {mae:.2f} cp over "
          f"{len(sample)} positions (expected ~10-20 cp: three layers of "
          "QA=127/QB=64 rounding noise; the C side matches the INT pipeline "
          "exactly, this number is float-model drift only)")
    print_stm_offset(q, model, val, os.path.basename(args.out),
                     offset_tool_cmd(args, args.out))


if __name__ == "__main__":
    main()
