#!/usr/bin/env python3
"""NNUE/tools/stm_offset.py -- the side-to-move offset of a .nnue net.

    python3 NNUE/tools/stm_offset.py NET [NET ...] --data FILE.pygdata
    NNUE/venv/bin/python NNUE/tools/stm_offset.py NET --data FILE.pygdata \
        --float NET_best.pt

WHAT IT MEASURES. The net scores a position for the side to move. Score the
same board twice, once for each side to move, and add the two numbers: the
value of the position cancels (it is +v for one side and -v for the other)
and what is left is twice the bonus the net pays for having the move.

    offset = mean over a sample of (eval(side to move) + eval(other side)) / 2

It is the net's own number, in centipawns. The engine adds NNUE_TEMPO on top.

WHY IT MATTERS. An export rounds the first tail layer to steps of 1/64, and
that rounding moves the offset by tens of centipawns between two exports of
one recipe. In play the offset works as a tempo term, and a tempo term is
worth Elo: the v15 export carries about +29 cp from the rounding alone, and
the same net with that part removed read +5.80 against +60.46 at 10+0.1
(cengine.py, the NNUE_TEMPO comment). So a net test is fair only when the
candidate and the shipped net have the same offset + NNUE_TEMPO. Measure both
nets on the SAME positions with this tool, the reference net first, then
close the gap in the candidate. Two ways, use one of them:

  * NNUE_TEMPO in the candidate's shim. The summary prints the value to
    SET, which is the reference's NNUE_TEMPO plus the gap. It is not the
    gap itself: with a gap of +7 and the reference at 15 the shim needs
    NNUE_TEMPO = 22. The reference's value is read from cengine.py (the
    Engine class attribute). Pass --ref-tempo when the reference runs with
    another value.
  * b4 of the candidate net. The summary prints the b4 to set, the net's
    own b4 plus the shift (one b4 unit is OUT_CP/ACT_MAX = 0.0492 cp). This
    tool does not write the shifted net.

--float adds the split. With the float checkpoint the net was exported from:

    offset(int net) = offset(float model) + int-float bias

where the int-float bias is the mean of (int eval - float eval) over the
same positions and both sides to move. The identity is exact, the three
means run over the same numbers. The float part is what training learned as
the value of the move. The bias is what the rounding added. A constant error
in a side-to-move score IS a side-to-move offset, so the "quantization
check" MAE that train.py prints is mostly this bias when the bias is large.
The bias line also prints a second form, the record's own side to move over
all boards. That is what a plain int-minus-float check reads, and it is the
form of the +29 above. For the v15 net on 4,000 held-out positions
(25.12.2026) the two forms read +31.11 and +29.09.

The identity holds for ANY checkpoint of the same shape, so a wrong file would
print a split that adds up and means nothing. --float therefore exports the
checkpoint again in memory (QuantNet.from_float, the call train.py's export
makes) and stops unless the result equals the net tensor for tensor. The file
to pass is the <net>_best.pt that train.py writes into the run's
--checkpoint-dir (default NNUE/checkpoints). After --export-only there is no
such copy: pass best.pt from that folder. last.pt holds the last epoch, so it
passes only when that epoch was also the best one. --allow-float-mismatch
prints the split anyway, with a warning and the list of tensors that differ,
for a net that was edited after its export (a shifted b4, for example).

SAMPLE. The offset depends on the positions, so only numbers from the same
sample compare. Default: 4,000 positions evenly spaced over the held-out
blocks of the file, the blocks train.py holds out with its default
--val-frac and --val-block. train.py prints this number at every export for
its own held-out positions. Its line for a new net and this tool's line for
the shipped net compare directly only when the tool gets the same file and
the run's --limit, --val-frac and --val-block. Each of the three changes
which positions are held out. train.py prints the tool command with the
values the run used.

Only boards with |value| < 600 cp count (BALANCE_CP), the rule the first
measurement of this number used: in a decided position the output is far
from linear and the two scores no longer cancel. Positions in check are not
tested for. gen_data.py drops them at generation; a file from another source
may hold some, and the board with the other side to move is then illegal.

The threat bytes of a record do not depend on the side to move (nnue.c
nn_threat_vec reads attacks per colour), so the second score needs no
engine: it is the same integer forward with the two perspectives swapped.
The forward here is a batched copy of nnue_ref.QuantNet.forward and every
run checks it against that reference on CHECK_N positions, both sides.
"""

import argparse
import os
import re
import sys

import numpy as np

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
NNUE_DIR = os.path.dirname(TOOLS_DIR)
if NNUE_DIR not in sys.path:
    sys.path.insert(0, NNUE_DIR)

from config import IN_DIM, QA, OUT_CP, ACT_MAX  # noqa: E402
from nnue_ref import (QuantNet, extract_features, extract_pairs,  # noqa: E402
                      PAD_IDX, PAIR_PAD)

SAMPLE_N = 4000        # positions per measurement. The per-position offset
                       # had an sd of 17 to 42 cp on the six nets measured
                       # 25.12.2026, so the mean of 4,000 is good to 0.3 to
                       # 0.7 cp (1 se, printed with every number). Two nets
                       # differ by up to 70 cp, so that is fine enough.
BALANCE_CP = 600       # keep |position value| below this (see the docstring)
CHECK_N = 16           # positions re-scored with QuantNet.forward per run
VAL_FRAC = 0.05        # train.py's defaults, so the sample is its holdout
VAL_BLOCK = 5000
_ROWS = 1000           # rows per gather: 1000 x 128 x 512 int32 = 262 MB peak
                       # for the widest net with pair rows, 33 MB for H=256


CENGINE_PY = os.path.join(os.path.dirname(NNUE_DIR), "cengine.py")


def shipped_tempo(path=None):
    """NNUE_TEMPO of the shipped engine: the class attribute in cengine.py,
    read as text (importing cengine loads the C library). Returns None when
    the file does not hold exactly one such assignment, so a second one
    added later cannot be picked up by accident."""
    try:
        with open(path or CENGINE_PY) as f:
            hits = re.findall(
                r"^[ \t]+NNUE_TEMPO[ \t]*=[ \t]*(-?\d+)[ \t]*(?:#.*)?$",
                f.read(), re.M)
    except OSError:
        return None
    return int(hits[0]) if len(hits) == 1 else None


def holdout_sample(recs, n=SAMPLE_N, val_frac=VAL_FRAC, block=VAL_BLOCK):
    """n records evenly spaced over the held-out blocks of a .pygdata array:
    every stride-th block of `block` records, as train.py's val_indices.
    Returns a plain array (a copy, the input may be a memmap)."""
    stride = max(2, int(round(1.0 / max(val_frac, 1e-9))))
    idx = np.concatenate([np.arange(s, min(s + block, len(recs)))
                          for s in range(0, len(recs), block * stride)])
    # pick the indices first: the held-out rows of a 50M file are 220 MB
    return np.asarray(recs[even_sample(idx, n)])


def even_sample(recs, n=SAMPLE_N):
    """n records evenly spaced over recs (all of them when it has fewer)."""
    if len(recs) <= n:
        return np.asarray(recs)
    return np.asarray(recs[np.linspace(0, len(recs) - 1, n).astype(np.int64)])


def _feature_rows(recs, pairs, pad):
    """Active w1 rows of both perspectives, [N, W] int64 padded with `pad`
    (the row after the last real one). A pairs net gets its pair rows
    appended as IN_DIM + compact row, the layout QuantNet.forward takes."""
    idx_w, idx_b = extract_features(recs)
    idx_w = np.where(idx_w == PAD_IDX, pad, idx_w)
    idx_b = np.where(idx_b == PAD_IDX, pad, idx_b)
    if pairs:
        pw, pb = extract_pairs(recs)
        idx_w = np.concatenate(
            [idx_w, np.where(pw == PAIR_PAD, pad, pw.astype(np.int64) + IN_DIM)], 1)
        idx_b = np.concatenate(
            [idx_b, np.where(pb == PAIR_PAD, pad, pb.astype(np.int64) + IN_DIM)], 1)
    return idx_w, idx_b


def _both_sides(ev_white, ev_black, recs):
    """(eval with the record's side to move, eval with the other side)."""
    stm = recs["stm"].astype(bool)
    return np.where(stm, ev_white, ev_black), np.where(stm, ev_black, ev_white)


def int_evals(q, recs):
    """The exact integer forward of every record for BOTH sides to move.
    Returns (ev_stm, ev_other): int64 cp from the mover's point of view, the
    record's own side to move and the other one. Same numbers as
    QuantNet.forward (and so as nnue.c); check_against_reference proves it
    on a few rows every run."""
    recs = np.atleast_1d(recs)
    pad = len(q.w1)
    idx_w, idx_b = _feature_rows(recs, q.pairs, pad)
    w1 = np.concatenate([q.w1.astype(np.int32),
                         np.zeros((1, q.w1.shape[1]), np.int32)])
    b1 = q.b1.astype(np.int32)
    w2, w3 = q.w2.astype(np.int64), q.w3.astype(np.int64)
    w4 = q.w4.astype(np.int64)
    thr = recs["threat"].astype(np.int64)            # White vec, Black vec
    out = {1: np.empty(len(recs), np.int64), 0: np.empty(len(recs), np.int64)}

    def act(v, s=6):
        return np.clip(v, 0, QA << s) >> s

    s2 = 7 if q.qb2 == 128 else 6            # layer-1 grid, as nnue.c

    for lo in range(0, len(recs), _ROWS):
        hi = min(len(recs), lo + _ROWS)
        acc_w = b1 + w1[idx_w[lo:hi]].sum(axis=1)
        acc_b = b1 + w1[idx_b[lo:hi]].sum(axis=1)
        if max(np.abs(acc_w).max(), np.abs(acc_b).max()) > 32767:
            raise ValueError("accumulator outside int16: not a legal net")
        cw = np.clip(acc_w, 0, QA).astype(np.int64)
        cb = np.clip(acc_b, 0, QA).astype(np.int64)
        tw, tb = thr[lo:hi, :8], thr[lo:hi, 8:]
        for stm, x in ((1, np.concatenate([cw, cb, tw, tb], 1)),
                       (0, np.concatenate([cb, cw, tb, tw], 1))):
            h1 = act(q.b2.astype(np.int64) + x @ w2.T, s2)
            h2 = act(q.b3.astype(np.int64) + h1 @ w3.T)
            o = q.b4 + h2 @ w4
            # trunc toward zero, as the C division
            out[stm][lo:hi] = np.sign(o) * (np.abs(o) * OUT_CP // ACT_MAX)
    return _both_sides(out[1], out[0], recs)


def check_against_reference(q, recs, ev_stm, ev_other, n=CHECK_N):
    """Re-score n rows with QuantNet.forward, both sides. Raises on any
    difference: a wrong batched forward would print a wrong offset with
    nothing else to show it."""
    rows = np.linspace(0, len(recs) - 1, min(n, len(recs))).astype(np.int64)
    pad = len(q.w1)
    idx_w, idx_b = _feature_rows(recs[rows], q.pairs, pad)
    for k, i in enumerate(rows):
        iw = [int(v) for v in idx_w[k] if v != pad]
        ib = [int(v) for v in idx_b[k] if v != pad]
        stm = int(recs["stm"][i])
        ref = (q.forward(iw, ib, recs["threat"][i], stm),
               q.forward(iw, ib, recs["threat"][i], 1 - stm))
        if ref != (int(ev_stm[i]), int(ev_other[i])):
            raise AssertionError(
                f"batched forward differs from QuantNet.forward on sample "
                f"row {i}: {(int(ev_stm[i]), int(ev_other[i]))} vs {ref}")
    return len(rows)


def float_evals(sd, recs):
    """The float model's cp for both sides to move, from a state dict of
    numpy arrays (train.py's model.state_dict(), or a best.pt). model.py's
    forward in float64 numpy, so no torch is needed here.
    Returns (ev_stm, ev_other)."""
    recs = np.atleast_1d(recs)
    f = {k: np.asarray(v, dtype=np.float64) for k, v in sd.items()}
    pairs = "pp.weight" in f
    idx_w, idx_b = extract_features(recs)            # PAD_IDX = the zero row
    out = {1: np.empty(len(recs)), 0: np.empty(len(recs))}
    thr = recs["threat"].astype(np.float64) / QA
    if pairs:
        pw, pb = extract_pairs(recs, dtype=np.int64)
    for lo in range(0, len(recs), _ROWS):
        hi = min(len(recs), lo + _ROWS)
        acc_w = f["ft.weight"][idx_w[lo:hi]].sum(axis=1) + f["ft_bias"]
        acc_b = f["ft.weight"][idx_b[lo:hi]].sum(axis=1) + f["ft_bias"]
        if pairs:
            acc_w = acc_w + f["pp.weight"][pw[lo:hi]].sum(axis=1)
            acc_b = acc_b + f["pp.weight"][pb[lo:hi]].sum(axis=1)
        cw, cb = np.clip(acc_w, 0, 1), np.clip(acc_b, 0, 1)
        tw, tb = thr[lo:hi, :8], thr[lo:hi, 8:]
        for stm, x in ((1, np.concatenate([cw, cb, tw, tb], 1)),
                       (0, np.concatenate([cb, cw, tb, tw], 1))):
            h = np.clip(x @ f["l2.weight"].T + f["l2.bias"], 0, 1)
            h = np.clip(h @ f["l3.weight"].T + f["l3.bias"], 0, 1)
            out[stm][lo:hi] = (h @ f["out.weight"].T
                               + f["out.bias"]).reshape(-1) * OUT_CP
    return _both_sides(out[1], out[0], recs)


def measure(q, recs, float_sd=None):
    """Offset statistics of one net over recs. Returns a dict:
    n (records given), kept (boards under BALANCE_CP), offset, median, sd,
    se, offset_all (no balance filter), checked (rows re-scored with the
    reference), and with float_sd also float_offset, bias (both over the
    kept boards, both sides) and bias_stm (the record's own side to move
    only, every board: the number a plain int-minus-float check reads)."""
    recs = np.atleast_1d(recs)
    a, c = int_evals(q, recs)
    checked = check_against_reference(q, recs, a, c)
    per = (a + c) / 2.0
    keep = np.abs(a - c) < 2 * BALANCE_CP
    if not keep.any():
        raise ValueError(f"no board under {BALANCE_CP} cp in the sample")
    k = per[keep]
    r = {"n": len(recs), "kept": int(keep.sum()), "checked": checked,
         "offset": float(k.mean()), "median": float(np.median(k)),
         "sd": float(k.std()), "se": float(k.std() / np.sqrt(len(k))),
         "offset_all": float(per.mean())}
    if float_sd is not None:
        fa, fc = float_evals(float_sd, recs)
        r["float_offset"] = float(((fa + fc) / 2.0)[keep].mean())
        r["bias"] = float((((a - fa) + (c - fc)) / 2.0)[keep].mean())
        r["bias_stm"] = float((a - fa).mean())
    return r


def report_lines(name, q, r, split_note=""):
    """The printed block for one net (a list of lines). split_note goes on
    the float/bias line (main marks a split from an unmatched checkpoint)."""
    shape = (f"H={q.w1.shape[1]} d2={q.w2.shape[0]}"
             f"{' + pawn pairs' if q.pairs else ''}  b4={q.b4}")
    lines = [f"{name}  {shape}",
             f"  side-to-move offset {r['offset']:+.2f} cp  (se {r['se']:.2f}, "
             f"median {r['median']:+.1f}, sd {r['sd']:.1f}; {r['kept']:,} of "
             f"{r['n']:,} sampled boards under {BALANCE_CP} cp; all boards "
             f"{r['offset_all']:+.2f}; NNUE_TEMPO not included)"]
    if "bias" in r:
        lines.append(
            f"  = float model {r['float_offset']:+.2f} cp + int-float bias "
            f"{r['bias']:+.2f} cp  (bias on the records' own side to move, "
            f"all boards: {r['bias_stm']:+.2f}){split_note}")
    return lines


def quant_of_float(sd, qb2=64):
    """The QuantNet a float state dict exports to (qb2: layer-1 scale). The same tensors in the
    same order as train.py's export_nnue, and float32 as the checkpoint
    holds them (from_float rounds float64 differently at .5 ties)."""
    w1 = sd["ft.weight"][:-1]                    # drop the PAD row
    if "pp.weight" in sd:                        # feature set 2: pair rows
        w1 = np.concatenate([w1, sd["pp.weight"][:-1]])
    return QuantNet.from_float(
        w1, sd["ft_bias"],
        sd["l2.weight"], sd["l2.bias"],
        sd["l3.weight"], sd["l3.bias"],
        sd["out.weight"][0], sd["out.bias"][0], qb2=qb2)


def float_mismatch(q, sd):
    """Is `sd` the float checkpoint the net q was exported from? Exports sd
    again and compares every tensor with q. Returns a list of differences,
    one line each; an empty list means the two are identical. Without this
    check a wrong checkpoint gives a float/bias split that still adds up to
    the offset and says nothing about q."""
    try:
        e = quant_of_float(sd, q.qb2)
    except Exception as ex:                      # wrong keys, overflow assert
        return [f"the checkpoint does not export: {type(ex).__name__}: {ex}"]
    diffs = []
    for name in ("w1", "b1", "w2", "b2", "w3", "b3", "w4"):
        a, b = getattr(q, name), getattr(e, name)
        if a.shape != b.shape:
            diffs.append(f"{name}: shape {a.shape} in the net, {b.shape} "
                         f"from the checkpoint")
        elif not np.array_equal(a, b):
            diffs.append(f"{name}: {int((a != b).sum()):,} of {a.size:,} "
                         f"entries differ")
    if q.b4 != e.b4:
        diffs.append(f"b4: {q.b4} in the net, {e.b4} from the checkpoint")
    return diffs


def advice_lines(rows, ref_tempo, tempo_src):
    """What to set so that each later net plays at the first net's offset +
    NNUE_TEMPO. rows: (name, offset, b4) per net, the reference first.
    The lines give VALUES TO SET, each with the sum behind it. A bare gap
    such as "NNUE_TEMPO +7" reads as NNUE_TEMPO = 7, and that is 15 cp
    wrong when the reference runs at 15."""
    ref_name, ref, _ = rows[0]
    lines = ["",
             f"reference {ref_name}: offset {ref:+.2f} cp, runs with "
             f"NNUE_TEMPO {ref_tempo} ({tempo_src}), together "
             f"{ref + ref_tempo:+.2f} cp",
             "to screen another net at the same offset + NNUE_TEMPO, do ONE "
             "of the two. Both numbers are the value to SET, not an amount "
             "to add:"]
    for name, off, b4 in rows[1:]:
        gap = ref - off
        dt = round(gap)
        db = round(gap * ACT_MAX / OUT_CP)
        lines.append(
            f"  {name}: offset {off:+.2f} cp, gap {gap:+.2f} cp")
        if dt == 0:
            lines.append(
                f"    already within 0.5 cp: NNUE_TEMPO = {ref_tempo} as "
                f"the reference, b4 stays {b4}")
            continue
        rest = gap - dt              # reference minus candidate afterwards
        lines.append(
            f"    set NNUE_TEMPO = {ref_tempo + dt} in its shim  "
            f"({ref_tempo} {'+' if dt >= 0 else '-'} {abs(dt)}; whole cp "
            f"only, so it ends {abs(rest):.2f} cp "
            f"{'below' if rest > 0 else 'above'} the reference)")
        lines.append(
            f"    or set its b4 = {b4 + db}  ({b4} {'+' if db >= 0 else '-'} "
            f"{abs(db)} units) and leave NNUE_TEMPO at {ref_tempo}")
    return lines


def load_float_sd(path):
    """A best.pt or last.pt as numpy arrays. Needs torch (the venv)."""
    import torch
    sd = torch.load(path, weights_only=True, map_location="cpu")
    sd = sd.get("model", sd)                  # last.pt wraps, best.pt does not
    return {k: v.numpy() for k, v in sd.items()}


def main():
    ap = argparse.ArgumentParser(
        description="Side-to-move offset of .nnue nets on one position "
                    "sample (see the module docstring).")
    ap.add_argument("nets", nargs="+", metavar="NET.nnue")
    ap.add_argument("--data", required=True, metavar="FILE.pygdata",
                    help="positions to measure on; every net gets the same "
                         "sample")
    ap.add_argument("--n", type=int, default=SAMPLE_N,
                    help="sample size (default %(default)s)")
    ap.add_argument("--limit", type=int,
                    help="use only the first N records, as train.py --limit")
    ap.add_argument("--val-frac", type=float, default=VAL_FRAC,
                    help="as train.py (default %(default)s)")
    ap.add_argument("--val-block", type=int, default=VAL_BLOCK,
                    help="as train.py (default %(default)s)")
    ap.add_argument("--whole-file", action="store_true",
                    help="sample evenly over ALL records instead of the "
                         "held-out blocks, for a position file that was "
                         "never a training set")
    ap.add_argument("--float", dest="float_ckpt", metavar="CHECKPOINT.pt",
                    help="the float checkpoint the net was exported from "
                         "(<net>_best.pt): adds the float offset and the "
                         "int-float bias. Stops when the checkpoint does not "
                         "export to exactly this net. One net only. Needs "
                         "torch (NNUE/venv/bin/python).")
    ap.add_argument("--allow-float-mismatch", action="store_true",
                    help="with --float: print the split even when the "
                         "checkpoint does not export to this net (a net "
                         "edited after its export). The split then compares "
                         "two different nets and is marked so.")
    ap.add_argument("--ref-tempo", type=int, metavar="CP",
                    help="the NNUE_TEMPO the FIRST net (the reference) runs "
                         "with. Default: the value in cengine.py. Used for "
                         "the NNUE_TEMPO to set for the other nets.")
    args = ap.parse_args()
    if args.float_ckpt and len(args.nets) != 1:
        sys.exit("stm_offset: --float describes ONE net; pass a single net")
    if args.allow_float_mismatch and not args.float_ckpt:
        sys.exit("stm_offset: --allow-float-mismatch does nothing without "
                 "--float")
    ref_tempo, tempo_src = args.ref_tempo, "--ref-tempo"
    if ref_tempo is None and len(args.nets) > 1:
        # before the measurement: the advice at the end needs it
        ref_tempo, tempo_src = shipped_tempo(), "read from cengine.py"
        if ref_tempo is None:
            sys.exit(f"stm_offset: no single NNUE_TEMPO assignment found in "
                     f"{os.path.relpath(CENGINE_PY)}; pass --ref-tempo with "
                     f"the value the first net runs with")

    from data_format import read_pygdata
    recs = read_pygdata(args.data)
    if args.limit:
        recs = recs[:args.limit]
    if args.whole_file:
        sample = even_sample(recs, args.n)
    else:
        sample = holdout_sample(recs, args.n, args.val_frac, args.val_block)
    print(f"{os.path.basename(args.data)}: {len(sample):,} positions evenly "
          f"spaced over {'all' if args.whole_file else 'the held-out blocks of'}"
          f" {len(recs):,} records")
    float_sd = load_float_sd(args.float_ckpt) if args.float_ckpt else None

    rows = []
    for path in args.nets:
        q = QuantNet.load(path)
        note = ""
        if float_sd is not None:
            diffs = float_mismatch(q, float_sd)
            if diffs and not args.allow_float_mismatch:
                sys.exit(
                    f"stm_offset: {args.float_ckpt} is not the checkpoint "
                    f"{path} was exported from:\n  " + "\n  ".join(diffs)
                    + "\n  The float/bias split of another checkpoint adds "
                    "up and means nothing. Pass the <net>_best.pt from the "
                    "run's --checkpoint-dir, or --allow-float-mismatch for a net "
                    "edited after its export.")
            if diffs:
                print(f"WARNING: {args.float_ckpt} does not export to "
                      f"{os.path.basename(path)} (--allow-float-mismatch):")
                for d in diffs:
                    print(f"  {d}")
                note = ("  [checkpoint does NOT match this net: not the "
                        "split of its export]")
        r = measure(q, sample, float_sd)
        for line in report_lines(os.path.basename(path), q, r, note):
            print(line)
        rows.append((os.path.basename(path), r["offset"], q.b4))
    print(f"  (batched forward checked against QuantNet.forward on "
          f"{r['checked']} boards per net, both sides: equal)")

    if len(rows) > 1:
        for line in advice_lines(rows, ref_tempo, tempo_src):
            print(line)


if __name__ == "__main__":
    main()
