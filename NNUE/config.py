"""NNUE/config.py -- the frozen Phase-1 constants (DESIGN_nnue.md is the
contract; change anything here and you are re-freezing the spec + bumping
the affected format version). Shared by gen_data.py, train.py, nnue_ref.py
and the verification harnesses; NNUE/nnue.c hard-codes the same values and
the loader cross-checks them against every .nnue header.
"""

import os

NNUE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(NNUE_DIR)

# --- feature set ----------------------------------------------------------
FEATURE_SET = 1          # 1 = KA8T (advanced, the shipped config); 0 = plain768
KING_BUCKETS = 8 if FEATURE_SET == 1 else 1
THREAT_DIM = 16 if FEATURE_SET == 1 else 0     # T16: 8 int8 per side
IN_DIM = KING_BUCKETS * 768

# QK_MAP[rank][file//2] over the oriented+mirrored own-king square
# (files a-d after the mirror). Must match NN_QK_MAP in nnue.c.
QK_MAP = [
    [0, 1], [2, 3], [4, 5], [6, 6], [7, 7], [7, 7], [7, 7], [7, 7],
]

# --- net shape ------------------------------------------------------------
HIDDEN = 256             # accumulator width H (per perspective); the default.
                         # A net carries its own H in the .nnue header, so a
                         # wider one (train.py --hidden) needs no re-freeze.
HIDDEN_MAX = 512         # widest H the engine accepts: nnue.c's NN_H_MAX as
                         # the live csearch.c sets it (snapshots stay at 256)
D2 = 32                  # tail hidden 1
D3 = 32                  # tail hidden 2

# --- quantization (locked integer semantics) ------------------------------
QA = 127                 # activation scale: float 1.0 == int 127
QB = 64                  # tail weight scale
OUT_CP = 400             # float output unit in centipawns (model predicts cp/400)
ACT_MAX = QA * QB        # 8128: clamp bound before >> 6

# trainer weight clips (guarantee the C loader's int16-overflow bound)
FT_WEIGHT_CLIP = 2.0     # |w1| <= 2.0  -> int16 |w| <= 254
FT_BIAS_CLIP = 4.0       # |b1| <= 4.0  -> int16 |b| <= 508;  33*254+508 << 32767
TAIL_WEIGHT_CLIP = QA / QB   # 1.984375 -> int8 range

# --- N8 pawn-pair inputs (feature set 2 = KA8T + pairs, 21.12.2026) -------
# One feature per pair of pawns on the same or adjacent files, in the
# oriented+mirrored frame of the piece features, not king-bucketed. The rows
# follow the IN_DIM piece rows in w1, so a pairs net has IN_DIM + PAIR_DIM
# rows and writes FEATURE_SET_PAIRS in its header. nnue.c (NN_PAIR_DIM,
# NN_PAIR_MAX) hard-codes the same values. Off unless train.py --pawn-pairs.
FEATURE_SET_PAIRS = 2
PAIR_DIM = 1536          # 8 x C(12,2) same-file + 7 x 12 x 12 adjacent-file
PAIR_MAX = 96            # most pairs one perspective can hold (6/6/4 pawns
                         # over three adjacent files)
PAIR_WEIGHT_CLIP = 1.9   # int 241: 33*254 + 96*241 + 508 = 32,026 <= 32,767
                         # (2.0 would give 33,274 and overflow int16)

# --- file formats ---------------------------------------------------------
NNUE_MAGIC = b"PYGINNUE"
NNUE_VERSION = 1
DATA_MAGIC = b"PYGNDATA"
DATA_VERSION = 1
RECORD_SIZE = 88
THREAT_VER = 1           # bump when the T16 formulas change (forces regen)

# --- label rules (Phase 2) ------------------------------------------------
LABEL_NODES = 5000       # fixed node budget per labeling search
# CALIBRATED 2026-08-28 -- 5,000 is too shallow, and ~25,000 is the knee.
# label_teacher_probe.py ranks labels against the GAME RESULT (scale-free,
# so it works across eval families). Spearman rho, uho5k, 4,000 hmc==0
# positions, paired within each seed:
#
#            5,000n    25,000n    50,000n   100,000n
#   seed 0   +0.6387   +0.6473    +0.6500   +0.6501
#   seed 1   +0.6270   +0.6375       --     +0.6385
#
# Both seeds: nearly the whole gain arrives by 25,000 (+0.0086 / +0.0105),
# and 25,000 -> 100,000 adds almost nothing (+0.0028 / +0.0010). Deeper
# labels keep MOVING past that -- label_depth_probe.py has the median |delta|
# flat at 9-10cp per doubling out to 100,000 with ~21% of labels shifting
# more than 25cp -- but the movement stops making them better predictors of
# the outcome. Past ~25,000 nodes it is churn, not information.
#
# So the corpus to generate is ~25,000 nodes, 5x this. At the CPU gen200m
# cost that is ~40M positions, and volume is measured as NOT the constraint
# (a 28.9M-position run beat v4 on twice the data), so the trade is right.
# What is NOT the lever: the eval family. Swapping the labeller to the armed
# net moves rho by +0.002 to +0.005, i.e. nothing (see label_teacher_probe).
LABEL_TT_BITS = 16       # 2^16 x 24B = 1.5 MB TT for LABELING only (the
                         # engine's own default is 21 = 48 MB). Labels are
                         # made with a cold TT per move, so the table is
                         # memset once per move; at 5000 nodes a 48 MB wipe
                         # is ~500x the memory traffic of the search it
                         # serves. gen_data and verify_labels MUST agree on
                         # this -- it is part of what the hard gate replays.
LABEL_MAX_ABS_CP = 2000  # drop positions with |search score| above this
LABEL_MAX_HMC = 40       # drop rule-50-window shuffle states (F5-19 rider)
LABEL_MIN_RANDOM_PLIES = 6   # opening randomization band (uniform legal).
                             # 6, not 4: there are only perft(4)=197,281
                             # distinct 4-ply lines, so a 750k-game random
                             # slice collides ~17.5k times (~2% of games are
                             # a byte-identical replay of another -- the
                             # search is deterministic at fixed nodes, so an
                             # identical opening yields an identical game).
                             # perft(6)=119,060,324 makes that ~0.
LABEL_MAX_RANDOM_PLIES = 12
LABEL_MAX_PLIES = 300    # game cap -> adjudicated draw
LABEL_ADJ_CP = 1500      # early win adjudication: |score| >= this ...
LABEL_ADJ_STREAK = 6     # ... for this many consecutive plies


def engine_fingerprint(eng):
    """One-line build+config fingerprint of a constructed engine.

    gen_data prints it once at generation, verify_labels once at audit.
    The hmc==0 reproduction gate only holds when the two MATCH: a git pull,
    a rebuild, or a different toggle between generating and auditing makes
    the search a different function, and the gate then reports mismatches
    that look like corruption but are just version skew. Printing it turns
    that failure from mysterious into obvious.
    """
    import subprocess
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_DIR,
            capture_output=True, text=True, timeout=5).stdout.strip() or "?"
    except Exception:
        head = "?"
    return (f"engine fp: git={head} abi={eng._lib.csearch_abi()} "
            f"cycle={int(eng.CYCLE_DETECT)} root_lmr={int(eng.ROOT_LMR)} "
            f"nnue={int(eng.USE_NNUE)} tt={int(eng.TT_BITS)}")


# --- default paths --------------------------------------------------------
DATASETS_DIR = os.path.join(NNUE_DIR, "datasets")
NETS_DIR = os.path.join(NNUE_DIR, "nets")
CHECKPOINTS_DIR = os.path.join(NNUE_DIR, "checkpoints")
TOY_NET = os.path.join(NETS_DIR, "toy.nnue")

# --- net naming -----------------------------------------------------------
NET_HASH_CHARS = 12      # Stockfish's nn-<12 hex>.nnue convention


def stamp_net_hash(path):
    """Rename a just-written .nnue to `<stem>_<first 12 of sha256>.nnue`
    and return the new path. Ours reads `nnue_v1_52724f038139.nnue`.

    Why the content hash is IN the name (Stockfish's reason): a net is an
    opaque 3 MB blob, so two different nets under one filename are
    undetectable by eye, and that is exactly the mistake that silently
    invalidates an A/B -- you think you screened v2 and you screened v1.
    With the hash in the name, a mismatched net is a wrong FILENAME, which
    is impossible to miss. The version prefix stays because the hash alone
    says nothing about ORDER; `v2` before `v3` is the part a human reads.

    `toy.nnue` is exempt: it is the plumbing-test artifact, not a version,
    and selftest_nnue.py / selfplay_smoke.py open it by fixed path.
    Re-stamping is idempotent -- an existing hash suffix is replaced, not
    appended, so re-running the trainer on its own output is safe.
    """
    import hashlib
    import re
    stem = os.path.basename(path)
    if stem == os.path.basename(TOY_NET):
        return path
    with open(path, "rb") as fh:
        h = hashlib.sha256(fh.read()).hexdigest()[:NET_HASH_CHARS]
    stem = re.sub(r"\.nnue$", "", stem)
    stem = re.sub(r"_[0-9a-f]{%d}$" % NET_HASH_CHARS, "", stem)
    new = os.path.join(os.path.dirname(path), f"{stem}_{h}.nnue")
    os.replace(path, new)
    return new


def cgroup_cores():
    """Cores this process may actually use, not what ``nproc`` reports.

    Inside a container ``nproc`` shows the HOST's core count while the
    cgroup enforces a much smaller quota. torch sizes its thread pool from
    the former, so every parallel region oversubscribes, blows the quota
    inside its 100ms period, and the kernel freezes the whole cgroup until
    the period rolls over. MEASURED on the rented Blackwell box
    2026-08-21: quota 15.36 cores while nproc reported 128, torch
    defaulting to 64 threads, and 108 SECONDS of aggregate throttled
    thread-time per 20s of wall clock. Also measured, on that same box:
    8.2 min/chunk for one net against 1.9 min/chunk for an earlier one.
    That the throttling explains the whole gap is INFERRED, not measured
    -- the earlier run's own throttle rate was never sampled. Either way
    correctness is untouched; oversubscription costs wall clock only.

    Returns None whenever the answer is not certain -- no quota (bare
    metal), an unreadable file, a malformed value, a nonsense result --
    which leaves torch's own default untouched. The broad excepts are
    deliberate: this runs at IMPORT time and is only ever a speed
    optimisation, so there is no failure of it that should be allowed to
    stop a training run. An earlier version let five different malformed
    /sys states (missing cfs_period_us, empty cpu.max, non-numeric quota,
    zero period) raise straight out of module import -- which on a rented
    box means dying after the dataset download, hours into a queue."""
    def _v2():
        with open("/sys/fs/cgroup/cpu.max") as f:
            quota, period = f.read().split()[:2]
        return None if quota == "max" else float(quota) / float(period)

    def _v1():
        with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us") as f:
            quota = float(f.read().strip())
        if quota <= 0:                      # -1 = unlimited
            return None
        with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us") as f:
            return quota / float(f.read().strip())

    for probe in (_v2, _v1):
        try:
            n = probe()
        except Exception:
            continue
        # A quota under one core tells us nothing useful and would cap
        # torch to a single thread on a misread; prefer torch's default.
        if n is not None and n >= 1.0:
            return n
    return None
