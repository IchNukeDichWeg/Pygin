"""NNUE/nnue_ref.py -- the Python-side NNUE truth (numpy, no torch):

  * KA8T feature extraction from .pygdata record rows (must match
    nnue.c's nn_osq/nn_plane/nn_view/QK_MAP exactly -- the Phase-4 gate
    proves it empirically on random positions), and the N8 pawn-pair
    features of feature set 2 (extract_pairs, nnue.c's nn_pairs_cols);
  * .nnue format v1 reader/writer (CRC32, header cross-checks);
  * the QUANTIZED reference forward pass: pure int32 numpy with the frozen
    integer semantics (clamp-then-shift activations, trunc-division
    output). nnue.c's scalar and NEON paths must match this EXACTLY.

Everything here is importable from both the system python (verification
harnesses) and the training venv (dataloader).
"""

import struct
import zlib

import numpy as np

from config import (FEATURE_SET, IN_DIM, HIDDEN, HIDDEN_MAX, THREAT_DIM,
                    KING_BUCKETS,
                    D2, D3, QA, QB, OUT_CP, ACT_MAX, QK_MAP,
                    NNUE_MAGIC, NNUE_VERSION,
                    FT_WEIGHT_CLIP, FT_BIAS_CLIP, TAIL_WEIGHT_CLIP,
                    FEATURE_SET_PAIRS, PAIR_DIM, PAIR_MAX, PAIR_WEIGHT_CLIP)

PAD_IDX = IN_DIM                     # Embedding padding row (trainer side)
PAIR_PAD = PAIR_DIM                  # pair Embedding padding row


def _pair_table():
    """Compact pair rows, the order nnue.c's nn_pairs_init uses: (hi, lo)
    triangular over the 96 pawn ids, kept when |file(hi) - file(lo)| <= 1.
    Returns (row [96, 96] int, -1 = no feature; ids_a, ids_b per row)."""
    row = np.full((96, 96), -1, dtype=np.int64)
    a, b = [], []
    for hi in range(96):
        for lo in range(hi):
            if abs((hi & 7) - (lo & 7)) <= 1:
                row[hi, lo] = row[lo, hi] = len(a)
                a.append(hi)
                b.append(lo)
    assert len(a) == PAIR_DIM
    return row, np.asarray(a), np.asarray(b)


PAIR_ROW, _PAIR_A, _PAIR_B = _pair_table()

_QK = np.asarray(QK_MAP, dtype=np.int64)          # [rank][file//2]
_PT_BBS = ("pawns", "knights", "bishops", "rooks", "queens", "kings")


def _bits(bb):
    """uint64 array [B] -> bool array [B, 64] (bit i = square i)."""
    b = np.ascontiguousarray(bb, dtype="<u8")
    return np.unpackbits(b.view(np.uint8).reshape(-1, 8),
                         axis=1, bitorder="little").astype(bool)


def _views(recs):
    """Per-record view state of both perspectives, the nnue.c nn_view math:
    occupancy per colour, king-bucket row base, and the square xor (rank
    flip for Black, ^7 file mirror when the oriented own king is on e-h)."""
    B = len(recs)
    union = np.zeros(B, dtype=np.uint64)
    for f in _PT_BBS:
        union |= recs[f]
    occ = {1: recs["occ_w"].astype(np.uint64),
           0: (union & ~recs["occ_w"]).astype(np.uint64)}
    base, xor_row = {}, {}
    for persp in (1, 0):                                   # WHITE=1, BLACK=0
        kb = _bits(recs["kings"] & occ[persp])
        ksq = np.argmax(kb, axis=1)                        # kingless -> 0
        has_k = kb.any(axis=1)
        oks = np.where(persp == 1, ksq, ksq ^ 56)
        if FEATURE_SET == 1:
            mirror = np.where(has_k, (oks & 7) >= 4, False)
            oks = np.where(mirror, oks ^ 7, oks)
            bucket = np.where(has_k, _QK[oks >> 3, (oks & 7) >> 1], 0)
        else:
            mirror = np.zeros(B, dtype=bool)
            bucket = np.zeros(B, dtype=np.int64)
        base[persp] = bucket * 768
        xor_row[persp] = (0 if persp == 1 else 56) ^ np.where(mirror, 7, 0)
    return occ, base, xor_row


def extract_features(recs):
    """Record rows -> (idx_w, idx_b) int64 [B, 32], padded with PAD_IDX.

    idx_w = active KA8T features of the WHITE perspective, idx_b BLACK.
    Mirrors nnue.c exactly: orientation sq^56 for Black, horizontal mirror
    ^7 when the oriented own-king file >= e, QK_MAP bucket, planes 0..5 own
    P..K / 6..11 opponent P..K. plain-768 config: no mirror, bucket 0.
    """
    recs = np.atleast_1d(recs)
    B = len(recs)
    # King bucket, mirror and orientation per perspective first; the piece
    # scan then writes both perspectives' features directly.
    occ, base, xor_row = _views(recs)

    # Pop the lowest set bit of every still-nonzero row per piece class:
    # no [B, 64] unpack or nonzero scan, no argsort. Slots fill class-major
    # (White P..K, Black P..K), ascending square, the same order the old
    # stable-argsort version produced (outputs bit-identical, 2M records).
    # Measured 21.11.2026 on a loaded Mac (arm64): 4.6-4.8 s -> 1.3-1.4 s per 1M
    # records. The per-pair Python loop before the argsort version cost 17 s.
    out = {1: np.full((B, 32), PAD_IDX, dtype=np.int64),
           0: np.full((B, 32), PAD_IDX, dtype=np.int64)}
    cnt = np.zeros(B, dtype=np.int64)
    one = np.uint64(1)
    for color in (1, 0):
        for pt_i, f in enumerate(_PT_BBS):
            plane_w = (0 if color == 1 else 6) + pt_i
            plane_b = (plane_w + 6) % 12   # the same piece from BLACK's side
            bb = (recs[f] & occ[color]).astype(np.uint64)
            rows = np.flatnonzero(bb)
            bb = bb[rows]
            while len(rows):
                lsb = bb & (~bb + one)                     # lowest set bit
                # frexp of an exact power of two 2^k is (0.5, k+1): exact
                sq = np.frexp(lsb.astype(np.float64))[1].astype(np.int64) - 1
                slot = cnt[rows]
                ok = slot < 32     # >32 men is impossible; belt-and-braces
                r, sq, sl = rows[ok], sq[ok], slot[ok]
                out[1][r, sl] = base[1][r] + plane_w * 64 + (sq ^ xor_row[1][r])
                out[0][r, sl] = base[0][r] + plane_b * 64 + (sq ^ xor_row[0][r])
                cnt[rows] += 1
                bb = bb & (bb - one)
                nz = bb != 0
                rows, bb = rows[nz], bb[nz]
    return out[1], out[0]


PAIR_SUB = 100_000          # rows per dense [rows, 1536] pass: three bool
                            # temporaries of ~150 MB each, x8 prepare threads


def extract_pairs(recs, dtype=np.int16):
    """Record rows -> (pair_w, pair_b) [B, W] compact pair rows (0..1535),
    padded with PAIR_PAD; W = the most pairs any row of either perspective
    holds (>= 1), the same for both arrays.

    nnue.c's nn_pairs_cols in numpy: pawn id = (colour != persp) * 48 +
    oriented square - 8, one row per id pair on the same or adjacent files
    (PAIR_ROW). Row order within a record is ascending pair row; nnue.c sums
    in another order, which is exact for integer weights. Add IN_DIM to get
    the global w1 row QuantNet.forward and nnue_features_oracle use.
    """
    recs = np.atleast_1d(recs)
    B = len(recs)
    if B == 0:      # an all-val chunk under --chunk (gen200m hit one)
        return (np.full((0, 1), PAIR_PAD, dtype=dtype),
                np.full((0, 1), PAIR_PAD, dtype=dtype))
    occ, _, xor_row = _views(recs)
    pawns = {c: _bits(recs["pawns"] & occ[c]) for c in (1, 0)}
    sq = np.arange(64)
    res, width = {}, 1
    for persp in (1, 0):
        parts = []
        for lo in range(0, B, PAIR_SUB):
            hi = min(B, lo + PAIR_SUB)
            perm = sq[None, :] ^ xor_row[persp][lo:hi, None]   # self-inverse
            own = np.take_along_axis(pawns[persp][lo:hi], perm, axis=1)
            opp = np.take_along_axis(pawns[1 - persp][lo:hi], perm, axis=1)
            ids = np.concatenate([own[:, 8:56], opp[:, 8:56]], axis=1)
            act = ids[:, _PAIR_A] & ids[:, _PAIR_B]            # [n, 1536]
            r, c = np.nonzero(act)                             # row-major
            cnt = np.bincount(r, minlength=hi - lo)
            start = np.concatenate([[0], np.cumsum(cnt)[:-1]])
            pos = np.arange(len(r)) - start[r]
            w = max(1, int(cnt.max()) if len(cnt) else 1)
            out = np.full((hi - lo, w), PAIR_PAD, dtype=dtype)
            out[r, pos] = c
            parts.append(out)
            width = max(width, w)
        res[persp] = parts
    # both perspectives at one width, so callers can np.where between them
    return tuple(np.concatenate(
        [np.pad(o, ((0, 0), (0, width - o.shape[1])),
                constant_values=PAIR_PAD) for o in res[p]]) for p in (1, 0))


# --------------------------- .nnue I/O ------------------------------------
_HDR = struct.Struct("<8s12IQ")
assert _HDR.size == 64


class QuantNet:
    """Quantized tensors, exactly as stored on disk (unpadded rows)."""

    def __init__(self, w1, b1, w2, b2, w3, b3, w4, b4, qb2=QB):
        if qb2 not in (QB, 2 * QB):
            raise ValueError(f"layer-1 scale {qb2}: only {QB} or {2 * QB}")
        self.qb2 = int(qb2)      # weight scale of the first tail layer
        self.w1 = np.asarray(w1, dtype=np.int16)     # [IN][H]
        # feature set 2 (N8): IN_DIM piece rows, then PAIR_DIM pair rows
        if len(self.w1) not in (IN_DIM, IN_DIM + PAIR_DIM):
            raise ValueError(f"w1 has {len(self.w1)} rows")
        self.pairs = len(self.w1) == IN_DIM + PAIR_DIM
        self.b1 = np.asarray(b1, dtype=np.int16)     # [H]
        self.w2 = np.asarray(w2, dtype=np.int8)      # [D2][2H+T]
        self.b2 = np.asarray(b2, dtype=np.int32)
        self.w3 = np.asarray(w3, dtype=np.int8)      # [D3][D2]
        self.b3 = np.asarray(b3, dtype=np.int32)
        self.w4 = np.asarray(w4, dtype=np.int8)      # [D3]
        self.b4 = int(b4)

    @classmethod
    def from_float(cls, w1, b1, w2, b2, w3, b3, w4, b4, qb2=QB):
        """Float tensors (trainer layout) -> quantized (with the frozen
        clips applied, so export == what training simulated). w1 may carry
        PAIR_DIM pair rows after the IN_DIM piece rows (feature set 2).
        qb2 = 128 stores the first tail layer on the finer grid."""
        w1 = np.array(w1)    # copy, KEEP the dtype: float32 * QA rounds
                             # differently from float64 at .5 ties, and a
                             # float64 export of v15 moved w1 bytes
        w1[:IN_DIM] = np.clip(w1[:IN_DIM], -FT_WEIGHT_CLIP, FT_WEIGHT_CLIP)
        w1[IN_DIM:] = np.clip(w1[IN_DIM:], -PAIR_WEIGHT_CLIP, PAIR_WEIGHT_CLIP)
        q = cls(
            np.round(w1 * QA),
            np.round(np.clip(b1, -FT_BIAS_CLIP, FT_BIAS_CLIP) * QA),
            np.round(np.clip(w2, -QA / qb2, QA / qb2) * qb2),
            np.round(np.asarray(b2) * QA * qb2),
            np.round(np.clip(w3, -TAIL_WEIGHT_CLIP, TAIL_WEIGHT_CLIP) * QB),
            np.round(np.asarray(b3) * QA * QB),
            np.round(np.clip(w4, -TAIL_WEIGHT_CLIP, TAIL_WEIGHT_CLIP) * QB),
            round(float(b4) * QA * QB), qb2,
        )
        a = np.abs(q.w1.astype(np.int32))
        maxw = int(a[:IN_DIM].max())
        maxp = int(a[IN_DIM:].max()) if q.pairs else 0
        maxb = int(np.abs(q.b1.astype(np.int32)).max())
        assert 33 * maxw + PAIR_MAX * maxp + maxb <= 32767, \
            "FT int16 overflow bound violated"
        return q

    def save(self, path):
        payload = b"".join([
            self.w1.astype("<i2").tobytes(), self.b1.astype("<i2").tobytes(),
            self.w2.astype("i1").tobytes(), self.b2.astype("<i4").tobytes(),
            self.w3.astype("i1").tobytes(), self.b3.astype("<i4").tobytes(),
            self.w4.astype("i1").tobytes(),
            np.int32(self.b4).astype("<i4").tobytes(),
        ])
        hdr = _HDR.pack(NNUE_MAGIC, NNUE_VERSION,
                        FEATURE_SET_PAIRS if self.pairs else FEATURE_SET,
                        len(self.w1),
                        self.w1.shape[1], THREAT_DIM, KING_BUCKETS,
                        self.w2.shape[0], self.w3.shape[0],   # actual, not config
                        QA, QB | (0 if self.qb2 == QB else self.qb2 << 16),
                        OUT_CP, zlib.crc32(payload), len(payload))
        with open(path, "wb") as f:
            f.write(hdr)
            f.write(payload)

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            (magic, ver, fs, ind, h, td, kb, d2, d3, qa, qb, ocp,
             crc, psz) = _HDR.unpack(f.read(64))
            payload = f.read()
        if qb >> 16 not in (0, 128):             # as nnue.c
            raise ValueError("unknown layer-1 weight scale")
        qb2, qb = (qb >> 16) or QB, qb & 0xFFFF
        if magic != NNUE_MAGIC or ver != NNUE_VERSION:
            raise ValueError("bad magic/version")
        # d2/d3 are read from the FILE, not required to equal config's --
        # nnue.c validates them as 1..NN_D2_MAX and sizes itself from the
        # header, so insisting on equality here would be stricter than the
        # engine and would block the narrow-tail experiment for no reason.
        # Everything that genuinely must match still does. The accumulator
        # width h is read from the file the same way (the wide-net
        # experiment), bounded by what nnue.c's NN_H_MAX accepts.
        if (fs, ind) not in ((FEATURE_SET, IN_DIM),
                             (FEATURE_SET_PAIRS, IN_DIM + PAIR_DIM)) or \
           (td, kb, qa, qb, ocp) != (THREAT_DIM, KING_BUCKETS,
                                     QA, QB, OUT_CP):
            raise ValueError("arch mismatch vs config.py")
        if not 8 <= h <= HIDDEN_MAX:
            raise ValueError(f"accumulator width out of range: h={h}")
        if not (1 <= d2 <= 32 and 1 <= d3 <= 32):
            raise ValueError(f"tail dims out of range: d2={d2} d3={d3}")
        if len(payload) != psz or zlib.crc32(payload) != crc:
            raise ValueError("payload size/CRC mismatch")
        in2 = 2 * h + td
        o = 0
        def take(dt, n):
            nonlocal o
            a = np.frombuffer(payload, dtype=dt, count=n, offset=o)
            o += a.nbytes
            return a
        w1 = take("<i2", ind * h).reshape(ind, h)
        b1 = take("<i2", h)
        w2 = take("i1", d2 * in2).reshape(d2, in2)
        b2 = take("<i4", d2)
        w3 = take("i1", d3 * d2).reshape(d3, d2)
        b3 = take("<i4", d3)
        w4 = take("i1", d3)
        b4 = int(take("<i4", 1)[0])
        return cls(w1, b1, w2, b2, w3, b3, w4, b4, qb2)

    # ------------------ the quantized reference forward ------------------
    def forward(self, idx_w, idx_b, threat, stm):
        """EXACT integer forward, one position.

        idx_w/idx_b: active features per perspective (ints, no padding;
        for a pairs net, the pair rows as IN_DIM + compact row);
        threat: 16 uint8 (White vec then Black vec, dataset layout);
        stm: 1 = White to move. Returns stm-POV cp (int) -- must equal
        nnue.c's nn_forward / nnue_eval_oracle bit for bit.
        """
        w1 = self.w1.astype(np.int32)
        acc_w = self.b1.astype(np.int32) + w1[list(idx_w)].sum(axis=0)
        acc_b = self.b1.astype(np.int32) + w1[list(idx_b)].sum(axis=0)
        assert np.abs(acc_w).max() <= 32767 and np.abs(acc_b).max() <= 32767
        us, them = (acc_w, acc_b) if stm else (acc_b, acc_w)
        t = np.asarray(threat, dtype=np.int32)
        tus, tthem = (t[:8], t[8:]) if stm else (t[8:], t[:8])
        x = np.concatenate([np.clip(us, 0, QA), np.clip(them, 0, QA),
                            tus, tthem]) if THREAT_DIM else \
            np.concatenate([np.clip(us, 0, QA), np.clip(them, 0, QA)])

        def act(v, s=6):
            return np.minimum(np.maximum(v, 0), QA << s) >> s

        h1 = act(self.b2 + self.w2.astype(np.int32) @ x,
                 7 if self.qb2 == 128 else 6)
        h2 = act(self.b3 + self.w3.astype(np.int32) @ h1)
        out = int(self.b4 + self.w4.astype(np.int32) @ h2)
        q = abs(out) * OUT_CP // ACT_MAX           # trunc toward zero,
        return q if out >= 0 else -q               # matching C division


if __name__ == "__main__":            # ponytail: smallest runnable check
    rng = np.random.default_rng(0)
    q = QuantNet.from_float(
        rng.normal(0, 0.05, (IN_DIM, HIDDEN)),
        rng.normal(0, 0.1, HIDDEN),
        rng.normal(0, 0.1, (D2, 2 * HIDDEN + THREAT_DIM)),
        rng.normal(0, 0.1, D2),
        rng.normal(0, 0.1, (D3, D2)), rng.normal(0, 0.1, D3),
        rng.normal(0, 0.1, D3), 0.01)
    import tempfile, os
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.nnue")
        q.save(p)
        q2 = QuantNet.load(p)
        assert (q.w1 == q2.w1).all() and q.b4 == q2.b4
        v1 = q.forward([3, 700, 4000], [5, 900, 5000],
                       list(range(16)), 1)
        v2 = q2.forward([3, 700, 4000], [5, 900, 5000],
                        list(range(16)), 1)
        assert v1 == v2
    print("nnue_ref self-check OK (roundtrip + forward", v1, ")")
