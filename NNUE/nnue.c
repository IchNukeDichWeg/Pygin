/* NNUE/nnue.c -- FI-15 NNUE evaluation: weight loading, feature extraction,
 * per-thread ply-indexed accumulator stack (F49-31), threat encoding (T16),
 * and the quantized forward pass (NEON + scalar, bit-exact by construction:
 * both paths are pure int16/int32 arithmetic with identical semantics).
 *
 * BUILD MODEL: this file is #included by csearch.c as part of its single
 * translation unit (right before qsearch) -- no build-script change, full
 * cross-inlining, and the Old Engine snapshots (whose csearch.c predates the
 * include) are untouched. It relies on csearch.c definitions that precede
 * the include point: Board, PT_*, MV_*, WHITE/BLACK, KNIGHT_ATT/KING_ATT,
 * PAWN_ATT, bishop_attacks/rook_attacks, board_piece_type_at, cantwin_clamp,
 * CS_MAXPLY, FILE_A/FILE_H.
 *
 * ARCHITECTURE (DESIGN_nnue.md "Phase 1 spec (FROZEN)" is the contract):
 *   feature set KA8T (id 1): per perspective, oriented (rank-flip for
 *   Black) + horizontally mirrored (own king to files a-d) board, 8 king
 *   buckets (QK_MAP), 12 piece planes x 64 squares -> IN = 6144;
 *   plain-768 (id 0) is the SAME code path at KB=1/no-mirror/no-threats.
 *   T16 threat encoding: 8 aggregate int8 scalars per side, recomputed per
 *   eval from one attack-union pass (full attack planes rejected: not
 *   incrementally updatable and ~5k extra accumulate ops per eval).
 *   Net: FT IN->H x2 persp (int16; H from the header, 256 shipped, up to
 *   NN_H_MAX), tail [2H+16]->d2->d3->1 (int8/int32,
 *   QA=127, QB=64, clamp-then-shift activations, trunc-division output,
 *   cp = out * 400 / 8128).
 *
 * ACCUMULATOR (F49-31): NOT on the copy-make Board -- a per-thread
 * ply-indexed stack g_nn_acc[CS_MAXPLY + 62] mirroring g_path. The negamax
 * and root child sites call nn_push (parent slot ply -> child slot ply+1,
 * one fused write, applied LAZILY -- see nn_materialize); a null-move child
 * copies the slot (no pieces moved);
 * qsearch never reads NOR writes the stack (Phase-5 hybrid: HCE stand-pat),
 * so the tree's most populous nodes pay nothing. King moves refresh the
 * mover's perspective from the child board (bucket/mirror may change); the
 * opponent perspective updates incrementally (kings are ordinary planes
 * there). Every g_use_nnue==0 path compiles to an untaken branch: toggle
 * off is byte-exact vs the same build without NNUE (verified at bench
 * 1,083,772/1,508,415 in the v50 era and 1,122,753 at v53; the signature
 * itself re-baselines per ship -- compare before/after, never to a
 * number quoted in a comment).
 */

/* Compile-time ceiling on the accumulator width; the file's H must be <= this
 * and the net sizes itself from its header. The live csearch.c raises it to
 * 512 before the include (the wide-net experiment). Every Old Engine snapshot
 * from 51 on also compiles this file, and they keep 256: a wider NNAccum
 * doubles the per-thread accumulator stack, which a snapshot measured as a
 * timed baseline must not pick up. */
#ifndef NN_H_MAX
#define NN_H_MAX   256
#endif
#define NN_T_MAX   16
#define NN_D2_MAX  32
#define NN_D3_MAX  32
#define NN_IN_MAX  (8 * 768)
#define NN_QA      127
#define NN_QB      64
#define NN_ACT_MAX (NN_QA * NN_QB)      /* 8128: clamp bound before >> 6 */

static int g_use_nnue = 0;              /* master toggle; 0 = v50 byte-exact */

typedef struct {
    int loaded;
    int feature_set;                    /* 1 = KA8T, 0 = plain768,
                                         * 2 = KA8T + pawn pairs (N8) */
    int has_pairs;                      /* feature_set 2: pair rows follow
                                         * the kb*768 piece rows in w1 */
    int pair_base;                      /* row of pair 0 (= kb * 768) */
    int in_dim, h, tdim, kb, d2, d3;
    int in2, in2p;                      /* tail input dim, padded to 16 */
    int16_t* w1;                        /* [in_dim][h], row per feature */
    int16_t* b1;                        /* [h] */
    int8_t*  w2;                        /* [d2][in2p] (zero-padded rows) */
    int32_t* b2;                        /* [d2] */
    int8_t*  w3;                        /* [d3][d2p] */
    int32_t* b3;
    int8_t*  w4;                        /* [d3p] */
    int32_t  b4;
    int      s2;                        /* layer-1 shift: 6 = weights in 1/64,
                                         * 7 = 1/128 (header, see nnue_load) */
    int      d2p, d3p;                  /* padded strides */
    int8_t*  w23;                       /* the fused kernel's weights, NULL =
                                         * nn_tail runs. NN_TAIL_NEON: w2 and
                                         * w3; NN_TAIL_AVX2: w2 by 4-byte
                                         * input chunk (the rest in g_nnx) */
} NNUENet;
static NNUENet g_net;                   /* process-wide, like the TT */

#if defined(NN_FAST_X86) && defined(__AVX2__)
/* 2,052 bytes unaligned put half of all vector loads across a cache line */
#define NN_ALIGN __attribute__((aligned(64)))
#else
#define NN_ALIGN
#endif
typedef struct {
    int16_t v[2][NN_H_MAX] NN_ALIGN;    /* [WHITE/BLACK perspective] */
    uint8_t mirror[2], bucket[2];       /* per-perspective view state */
} NNAccum;
#ifndef NN_LAZY_ACC
static __thread NNAccum g_nn_acc[CS_MAXPLY + 62];   /* mirrors g_path sizing */
#endif                                  /* else in g_nnt below */

/* LAZY ACCUMULATOR. nn_push / nn_push_null only RECORD how slot ply+1 derives
 * from slot ply; the delta is applied when something actually reads the slot
 * (nn_eval, which materialises every pending slot between it and the nearest
 * computed ancestor). Measured on the bench: 54% of eager pushes were never
 * read -- the child went straight to qsearch (which never touches the stack),
 * cut on the TT, hit a draw, took the lazy-eval bound or reused a TT eval --
 * and those writes now cost a 16-byte record instead of 2 x 512-byte streams.
 * Node-identical: the deltas applied are the same ones, just later and only
 * where needed. Instructions per node -8.0% (callgrind, bench); wall-clock
 * on a memory-bound x86 Linux VM was +1.8% +/- 2.2%, i.e. not resolved there,
 * since the saved work mostly ran in the shadow of TT misses.
 *
 * The recorded Board pointers stay valid by construction: every board on the
 * current path lives in an ancestor's stack frame while its descendants run,
 * and a slot is only ever read from the node that owns it or below. A slot is
 * always written (push/null/refresh) before anything below it reads it, so a
 * stale g_nn_ok flag above the current ply is never consulted. */
/* OPT-IN. Every Old Engine snapshot from 51 on also #includes THIS file (the
 * snapshots carry no NNUE/ copy, so "NNUE/nnue.c" resolves here), and their
 * csearch.c writes g_nn_acc[ply + 1] directly for a null move -- under the
 * lazy scheme that copy would read an unmaterialised slot and leave a stale
 * g_nn_ok flag. So the lazy path exists only where the including file asks
 * for it (the live csearch.c defines NN_LAZY_ACC); a snapshot gets the eager
 * nn_push it was built and measured with. */
#ifdef NN_LAZY_ACC
#define NN_PEND_NULL 0xFFFFFFFFu        /* null move: slot copies its parent */
typedef struct { const Board* parent; const Board* child; uint32_t m; } NNPend;
/* one __thread object = one resolver call per function (see SearchTLS);
 * acc mirrors g_path's sizing, ok: 1 = slot is computed */
typedef struct NNThread {
    uint8_t ok[CS_MAXPLY + 62];
    NNPend  pend[CS_MAXPLY + 62];
    NNAccum acc[CS_MAXPLY + 62];
} NNThread;
static __thread NNThread g_nnt[1];
#define g_nn_ok   (g_nnt->ok)
#define g_nn_pend (g_nnt->pend)
#define g_nn_acc  (g_nnt->acc)
/* NN_THREAD_ARG (the live csearch.c): the search passes its thread's state in
 * a parameter that hides the thread-local, see SearchTLS there. */
#ifdef NN_THREAD_ARG
#define NN_P NNThread* const g_nnt,
#define NN_A g_nnt,
#endif
#endif

#ifndef NN_P
#define NN_P
#define NN_A
#endif

/* verify mode (Phase-4 gate b): every nn_push re-derives the child slot by
 * full refresh and compares -- a mismatch is an accumulator desync. */
static int g_nnue_verify = 0;
static uint64_t g_nnv_pushes = 0, g_nnv_bad = 0;
void set_nnue_verify(int v) { g_nnue_verify = v ? 1 : 0; }

/* E-04 (2026-09-11): material-scaled NNUE output. The net's value is scaled
 * by game phase, (NN_MS_BASE + ph) / NN_MS_DIV: 1.0 with full material,
 * 0.8 in a bare endgame. Here the net shapes pruning decisions and TT evals,
 * not leaf values (qsearch stands pat on the HCE), so the prior is +0-3.
 * The constants were chosen to MOVE the tree, not tuned -- the retune is its
 * own item, which is why they are compile-time and have no setters.
 * 0 = off = node-exact. */
#define NN_MS_BASE 96
#define NN_MS_DIV  120
static int g_nn_matscale = 0;
void set_nn_matscale(int v) { g_nn_matscale = v ? 1 : 0; }

/* E-05 (2026-10-16): NNUE tempo, centipawns added to the net's stm-POV
 * value. The HCE paths add g_tempo; the net path added nothing. v15's
 * export carried a +29 cp stm offset from rounding l2.weight, and removing
 * it cost ~55 Elo (v15b +5.80 vs v15a +60.46 @10+0.1), so the offset acts as
 * a tempo term and its size is untuned. Same effect as shifting b4 by
 * cp*NN_ACT_MAX/400, without exporting a new net. 0 = off = node-exact. */
static int g_nn_tempo = 0;
void set_nn_tempo(int cp) { g_nn_tempo = cp; }
void nnue_verify_stats(uint64_t* pushes, uint64_t* bad)
{
    *pushes = g_nnv_pushes; *bad = g_nnv_bad;
}

/* ---------------- feature indexing (the KA8T contract) ------------------- */
/* QK_MAP[rank][file>>1] over the oriented+mirrored own-king square (file
 * a-d after the mirror). Castled-short king (g1 -> b1) = bucket 0. */
static const uint8_t NN_QK_MAP[8][2] = {
    {0, 1}, {2, 3}, {4, 5}, {6, 6}, {7, 7}, {7, 7}, {7, 7}, {7, 7}
};

static inline int nn_osq(int persp, int mirror, int sq)
{
    if (persp == BLACK) sq ^= 56;       /* rank flip */
    if (mirror) sq ^= 7;                /* file mirror */
    return sq;
}

/* plane 0..5 = perspective's own P..K, 6..11 = opponent's P..K */
static inline int nn_plane(int persp, int color, int pt)
{
    return (color == persp ? 0 : 6) + pt - 1;
}

static inline const int16_t* nn_col(int bucket, int plane, int osq)
{
    return g_net.w1
         + ((size_t)bucket * 768 + (size_t)plane * 64 + (size_t)osq)
           * (size_t)g_net.h;
}

/* view state (mirror flag + king bucket) of perspective P on board b.
 * Kingless side (test positions only): bucket 0, no mirror. */
static inline void nn_view(const Board* b, int persp, int* mirror, int* bucket)
{
    uint64_t kbb = b->kings & b->occ[persp];
    if (!kbb || g_net.feature_set == 0) { *mirror = 0; *bucket = 0; return; }
    int ksq = __builtin_ctzll(kbb);
    if (persp == BLACK) ksq ^= 56;
    *mirror = (ksq & 7) >= 4;
    if (*mirror) ksq ^= 7;
    *bucket = NN_QK_MAP[ksq >> 3][(ksq & 7) >> 1];
}

/* ------------- N8 pawn-pair inputs (feature set 2, 21.12.2026) ----------- */
/* Engine survey N8 (Alexandria, Integral, pawnocchio, Hobbes): one extra
 * feature per PAIR of pawns that stand on the same or adjacent files, so
 * the first layer sees pawn structure (chains, doubled, isolated, levers)
 * directly instead of building it from single pawns. Not king-bucketed, but
 * in the same oriented+mirrored frame as the piece features.
 *   pawn id  = (colour != persp) * 48 + osq - 8        (0..95; ranks 2-7)
 *   file(id) = id & 7                                   (48 is a multiple of 8)
 * Every unordered id pair with |file difference| <= 1 gets one compact row:
 * 8 files x C(12,2) same-file + 7 x 12 x 12 adjacent = 1,536 rows, taken in
 * (hi, lo) triangular order. nnue_ref.py builds the identical table.
 * At most 96 pairs are active at once (16 pawns over three adjacent files,
 * 6/6/4), so the loader's overflow bound becomes
 * 33*max|piece w| + 96*max|pair w| + max|b1| <= 32767; the trainer clips
 * pair weights to 1.9 (int 241) to keep it: 33*254 + 96*241 + 508 = 32,026.
 * OPT-IN like NN_LAZY_ACC: only the live csearch.c defines NN_PAIRS, so the
 * Old Engine snapshots compile none of it and reject a feature-set-2 net. */
#define NN_PAIR_DIM 1536
#define NN_PAIR_MAX 96
/* ranks 2-7: a pawn on rank 1 or 8 (illegal boards, e.g. through the oracle)
 * has no pawn id; dropped, as nnue_ref.py drops it, instead of indexing past
 * the table. More than 16 pawns stays undefined, like 33+ pieces. */
#define NN_PAWN_RANKS 0x00FFFFFFFFFFFF00ULL
#ifdef NN_PAIRS
static uint16_t g_nn_pair_row[96][96];  /* compact row, 0xFFFF = no feature */
static uint64_t g_nn_adj_files[64];     /* ranks 2-7 of the file +-1 */

static void nn_pairs_init(void)
{
    static int done = 0;
    if (done) return;
    int k = 0;
    memset(g_nn_pair_row, 0xFF, sizeof g_nn_pair_row);
    for (int hi = 0; hi < 96; hi++)
        for (int lo = 0; lo < hi; lo++) {
            int d = (hi & 7) - (lo & 7);
            if (d >= -1 && d <= 1) {
                g_nn_pair_row[hi][lo] = g_nn_pair_row[lo][hi] = (uint16_t)k;
                k++;
            }
        }
    for (int sq = 0; sq < 64; sq++) {
        uint64_t m = 0;
        for (int f = (sq & 7) - 1; f <= (sq & 7) + 1; f++)
            if (f >= 0 && f < 8) m |= 0x0101010101010101ULL << f;
        g_nn_adj_files[sq] = m & NN_PAWN_RANKS;
    }
    done = (k == NN_PAIR_DIM);
}

static inline int nn_pid(int persp, int mirror, int color, int sq)
{
    return (color != persp ? 48 : 0) + nn_osq(persp, mirror, sq) - 8;
}

static inline const int16_t* nn_pair_col(int a, int b)
{
    return g_net.w1 + (size_t)(g_net.pair_base + g_nn_pair_row[a][b])
                      * (size_t)g_net.h;
}

/* Fused update: d = s + sum(add) - sum(sub) in ONE pass, NN_TILE lanes at a
 * time held in registers. A pawn move changes ~10-30 pair rows per
 * perspective. Price of a pairs net, measured as v15 saved with zero pair
 * rows against v15 (nps13 d13, node-identical, Mac):
 *   one read-modify-write pass per pair            -18.7%
 *   fused, tile 64 (this code, out of line)         -10.6% to -11.1%
 *   tile 32 -13.0%, tile 128 -10.9%, width 256 fully unrolled -17.3%
 * Almost all of it is the pawn-move delta (without the pair columns on pawn
 * moves: +1.4%; without pairs in the refresh: -6.5%). Integer sums in any
 * order are exact (wrap-free by the loader's overflow bound). */
#define NN_COLS_MAX 160         /* 32 pieces + 96 pairs + slack */
#ifndef NN_TILE
#define NN_TILE 64              /* int16 lanes held in registers per pass */
#endif
#ifdef __AVX2__
#include <immintrin.h>
/* The same pass with the sums in eight named registers. gcc keeps the array
 * v[] of the portable loop below in memory, a load and a store per column.
 * On an EPYC 7R32 (gcc 13) a pairs net ran at 1.09M nps through that loop and
 * runs at 1.72M through this one; the shipped net without pairs, 1.87M. */
static inline void nn_apply_cols_avx2(int16_t* restrict d,
                                      const int16_t* restrict s,
                                      const int16_t* const* add, int na,
                                      const int16_t* const* sub, int ns, int h)
{
#define NN_V(p, j) _mm256_loadu_si256((const __m256i*)(p) + (j))
#define NN_EACH8(X) X(0) X(1) X(2) X(3) X(4) X(5) X(6) X(7)
#define NN_LD(j) __m256i v##j = NN_V(s + t, j);
#define NN_AD(j) v##j = _mm256_add_epi16(v##j, NN_V(c, j));
#define NN_SB(j) v##j = _mm256_sub_epi16(v##j, NN_V(c, j));
#define NN_ST(j) _mm256_storeu_si256((__m256i*)(d + t) + (j), v##j);
    for (int t = 0; t < h; t += 128) {
        NN_EACH8(NN_LD)
        for (int k = 0; k < na; k++) {
            const int16_t* c = add[k] + t;
            NN_EACH8(NN_AD)
        }
        for (int k = 0; k < ns; k++) {
            const int16_t* c = sub[k] + t;
            NN_EACH8(NN_SB)
        }
        NN_EACH8(NN_ST)
    }
#undef NN_ST
#undef NN_SB
#undef NN_AD
#undef NN_LD
#undef NN_EACH8
#undef NN_V
}
#endif
static void nn_apply_cols(int16_t* restrict d, const int16_t* restrict s,
                          const int16_t* const* add, int na,
                          const int16_t* const* sub, int ns, int h)
{
#ifdef __AVX2__
    if ((h & 127) == 0) {
        nn_apply_cols_avx2(d, s, add, na, sub, ns, h);
        return;
    }
#endif
    if ((h & (NN_TILE - 1)) == 0) {
        for (int t = 0; t < h; t += NN_TILE) {
            int16_t v[NN_TILE];
            for (int i = 0; i < NN_TILE; i++) v[i] = s[t + i];
            for (int k = 0; k < na; k++) {
                const int16_t* c = add[k] + t;
                for (int i = 0; i < NN_TILE; i++) v[i] += c[i];
            }
            for (int k = 0; k < ns; k++) {
                const int16_t* c = sub[k] + t;
                for (int i = 0; i < NN_TILE; i++) v[i] -= c[i];
            }
            for (int i = 0; i < NN_TILE; i++) d[t + i] = v[i];
        }
        return;
    }
    for (int i = 0; i < h; i++) {             /* odd widths: test nets only */
        int v = s[i];
        for (int k = 0; k < na; k++) v += add[k][i];
        for (int k = 0; k < ns; k++) v -= sub[k][i];
        d[i] = (int16_t)v;
    }
}

/* every active pair of the pawn sets (pw, pb), each listed once:
 * white-white with a higher square, every white-black, black-black higher.
 * Appends column pointers to cols[] and returns the new count. */
static int nn_pairs_cols(const int16_t** cols, int n, int persp, int mirror,
                         uint64_t pw, uint64_t pb)
{
    for (int c = 0; c < 2; c++) {
        uint64_t own = c ? pw : pb;
        int color = c ? WHITE : BLACK;
        for (uint64_t t = own; t; t &= t - 1) {
            int s = __builtin_ctzll(t);
            uint64_t adj = g_nn_adj_files[s], above = ~((2ULL << s) - 1);
            int a = nn_pid(persp, mirror, color, s);
            for (uint64_t u = own & adj & above; u; u &= u - 1)
                cols[n++] = nn_pair_col(a, nn_pid(persp, mirror, color,
                                                  __builtin_ctzll(u)));
            if (c)                                 /* W-B once, from White */
                for (uint64_t u = pb & adj; u; u &= u - 1)
                    cols[n++] = nn_pair_col(a, nn_pid(persp, mirror, BLACK,
                                                      __builtin_ctzll(u)));
        }
    }
    return n;
}

/* Full rebuild for a pairs net: one fused pass over pieces + pairs. Kept
 * out of line, like nn_push_pairs: with the column lists inlined into the
 * hot functions the shipped feature-set-1 net lost 2.83% NPS (nps13 d13,
 * node-identical) on code it never runs. */
static void nn_refresh_pairs_net(const Board* b, int16_t* acc, int persp,
                                 int mirror, int bucket, int h)
    __attribute__((noinline));
static void nn_refresh_pairs_net(const Board* b, int16_t* acc, int persp,
                                 int mirror, int bucket, int h)
{
    const uint64_t* bbs[7] = {0, &b->pawns, &b->knights, &b->bishops,
                              &b->rooks, &b->queens, &b->kings};
    const int16_t* cols[NN_COLS_MAX];
    int n = 0;
    for (int c = 0; c < 2; c++)
        for (int pt = 1; pt <= 6; pt++) {
            int plane = nn_plane(persp, c, pt);
            for (uint64_t t = *bbs[pt] & b->occ[c]; t && n < 32; t &= t - 1)
                cols[n++] = nn_col(bucket, plane,
                                   nn_osq(persp, mirror, __builtin_ctzll(t)));
        }
    n = nn_pairs_cols(cols, n, persp, mirror,
                      b->pawns & b->occ[WHITE] & NN_PAWN_RANKS,
                      b->pawns & b->occ[BLACK] & NN_PAWN_RANKS);
    nn_apply_cols(acc, g_net.b1, cols, n, NULL, 0, h);
}

/* incremental: pawn sets (ow, ob) -> (nw, nb). Each removed pawn leaves the
 * working set first and then lists its pairs with what is still there (to
 * subtract); each added pawn lists its pairs with the working set (to add)
 * and then joins it. Every changed pair is listed exactly once. */
static void nn_pairs_delta_cols(const int16_t** add, int* na,
                                const int16_t** sub, int* ns,
                                int persp, int mirror, uint64_t ow,
                                uint64_t ob, uint64_t nw, uint64_t nb)
{
    uint64_t set[2];
    set[WHITE] = ow; set[BLACK] = ob;
    for (int pass = 0; pass < 2; pass++)          /* 0: removals, 1: adds */
        for (int color = 0; color < 2; color++) {
            uint64_t o = color == WHITE ? ow : ob, n = color == WHITE ? nw : nb;
            for (uint64_t t = pass ? (n & ~o) : (o & ~n); t; t &= t - 1) {
                int s = __builtin_ctzll(t);
                if (!pass) set[color] &= ~(1ULL << s);
                int a = nn_pid(persp, mirror, color, s);
                uint64_t adj = g_nn_adj_files[s];
                for (int c2 = 0; c2 < 2; c2++)
                    for (uint64_t u = set[c2] & adj; u; u &= u - 1) {
                        const int16_t* col = nn_pair_col(
                            a, nn_pid(persp, mirror, c2, __builtin_ctzll(u)));
                        if (pass) add[(*na)++] = col;
                        else      sub[(*ns)++] = col;
                    }
                if (pass) set[color] |= 1ULL << s;
            }
        }
}

/* a pawn-changing move on a pairs net: piece delta + every changed pair in
 * one fused pass (out of line, see nn_refresh_pairs_net) */
static void nn_push_pairs(int16_t* d, const int16_t* s, const int16_t* a1,
                          const int16_t* s1, const int16_t* s2, int persp,
                          int mir, uint64_t ow, uint64_t ob, uint64_t nw,
                          uint64_t nb, int h) __attribute__((noinline));
static void nn_push_pairs(int16_t* d, const int16_t* s, const int16_t* a1,
                          const int16_t* s1, const int16_t* s2, int persp,
                          int mir, uint64_t ow, uint64_t ob, uint64_t nw,
                          uint64_t nb, int h)
{
    const int16_t* add[NN_COLS_MAX];
    const int16_t* sub[NN_COLS_MAX];
    int na = 0, ns = 0;
    add[na++] = a1;
    sub[ns++] = s1;
    if (s2) sub[ns++] = s2;
    nn_pairs_delta_cols(add, &na, sub, &ns, persp, mir, ow, ob, nw, nb);
    nn_apply_cols(d, s, add, na, sub, ns, h);
}
#endif

/* -------------- T16 threat encoding (shared C truth) --------------------- */
/* One attack-union pass per side; 8 scalars per side, already in activation
 * units (int8 0..127 == float 0..1). Formulas are frozen in DESIGN_nnue.md;
 * a change bumps the dataset header's threat_ver and forces regeneration. */
static void nn_attack_union(const Board* b, int side,
                            uint64_t* out_all, uint64_t* out_pawn)
{
    uint64_t occ = b->occ[0] | b->occ[1], own = b->occ[side];
    uint64_t p = b->pawns & own;
    uint64_t pa = (side == WHITE)
        ? (((p << 9) & ~FILE_A) | ((p << 7) & ~FILE_H))
        : (((p >> 7) & ~FILE_A) | ((p >> 9) & ~FILE_H));
    uint64_t all = pa;
    for (uint64_t t = b->knights & own; t; t &= t - 1)
        all |= KNIGHT_ATT[__builtin_ctzll(t)];
    for (uint64_t t = (b->bishops | b->queens) & own; t; t &= t - 1)
        all |= bishop_attacks(__builtin_ctzll(t), occ);
    for (uint64_t t = (b->rooks | b->queens) & own; t; t &= t - 1)
        all |= rook_attacks(__builtin_ctzll(t), occ);
    uint64_t k = b->kings & own;
    if (k) all |= KING_ATT[__builtin_ctzll(k)];
    *out_all = all; *out_pawn = pa;
}

#define NN_CENTER4 0x0000001818000000ULL          /* d4 e4 d5 e5 */
static inline uint8_t nn_t8(int v) { return (uint8_t)(v > 127 ? 127 : v); }

static void nn_threat_vec(const Board* b, uint8_t out_w[8], uint8_t out_b[8])
{
    uint64_t aw, pw, ab, pb;
    nn_attack_union(b, WHITE, &aw, &pw);
    nn_attack_union(b, BLACK, &ab, &pb);
    uint64_t occ_w = b->occ[WHITE], occ_b = b->occ[BLACK];
    uint64_t kw = b->kings & occ_w, kb = b->kings & occ_b;
    uint64_t ring_w = kw ? KING_ATT[__builtin_ctzll(kw)] : 0;
    uint64_t ring_b = kb ? KING_ATT[__builtin_ctzll(kb)] : 0;
    uint64_t mm_w = (b->knights | b->bishops | b->rooks | b->queens) & occ_w;
    uint64_t mm_b = (b->knights | b->bishops | b->rooks | b->queens) & occ_b;
    for (int s = 0; s < 2; s++) {
        uint8_t* o     = s ? out_w : out_b;     /* s=1 -> WHITE vec */
        uint64_t a_s   = s ? aw : ab,   a_o  = s ? ab : aw;
        uint64_t pa_s  = s ? pw : pb,   pa_o = s ? pb : pw;
        uint64_t own   = s ? occ_w : occ_b, opp = s ? occ_b : occ_w;
        uint64_t mm_s  = s ? mm_w : mm_b;
        uint64_t ring_o = s ? ring_b : ring_w;
        o[0] = nn_t8(2  * __builtin_popcountll(a_s));
        o[1] = nn_t8(16 * __builtin_popcountll(a_s & ring_o));
        o[2] = nn_t8(32 * __builtin_popcountll(mm_s & pa_o));
        o[3] = nn_t8(32 * __builtin_popcountll(own & a_o & ~a_s));
        o[4] = nn_t8(32 * __builtin_popcountll(opp & a_s & ~a_o));
        o[5] = nn_t8(16 * __builtin_popcountll(own & a_o));
        o[6] = nn_t8(16 * __builtin_popcountll(own & ~b->pawns & pa_s));
        o[7] = nn_t8(32 * __builtin_popcountll(a_s & NN_CENTER4));
    }
}

/* ------------------- accumulator refresh + push -------------------------- */
static void nn_acc_refresh_persp(const Board* b, NNAccum* a, int persp)
{
    int mirror, bucket;
    nn_view(b, persp, &mirror, &bucket);
    a->mirror[persp] = (uint8_t)mirror;
    a->bucket[persp] = (uint8_t)bucket;
    int16_t* acc = a->v[persp];
    const int h = g_net.h;
    const uint64_t* bbs[7] = {0, &b->pawns, &b->knights, &b->bishops,
                              &b->rooks, &b->queens, &b->kings};
#ifdef NN_PAIRS
    if (__builtin_expect(g_net.has_pairs, 0)) {
        nn_refresh_pairs_net(b, acc, persp, mirror, bucket, h);
        return;
    }
#if defined(__aarch64__) || defined(__AVX2__)
    /* one fused pass over all pieces: the sums stay in registers, so each
     * piece costs one load per vector instead of load + load + store.
     * x86 needs nn_apply_cols_avx2 for that: through the portable loop this
     * pass cost about 9% of the whole NPS on an EPYC 7R32 (gcc 13). With it,
     * +1.8% +/- 0.6 against the piece-by-piece loop below (12 pairs, bench 13,
     * same CPU, other jobs running). */
    const int16_t* cols[32];       /* a legal board has at most 32 pieces;
                                    * a direct caller's extra ones are not
                                    * summed (cuci rejects such a position) */
    int n = 0;
    for (int c = 0; c < 2; c++)
        for (int pt = 1; pt <= 6; pt++) {
            const int16_t* base = nn_col(bucket, nn_plane(persp, c, pt), 0);
            for (uint64_t t = *bbs[pt] & b->occ[c]; t && n < 32; t &= t - 1)
                cols[n++] = base + (size_t)nn_osq(persp, mirror,
                                                  __builtin_ctzll(t)) * h;
        }
    nn_apply_cols(acc, g_net.b1, cols, n, NULL, 0, h);
    return;
#endif
#endif
    memcpy(acc, g_net.b1, (size_t)h * sizeof(int16_t));
    for (int c = 0; c < 2; c++)
        for (int pt = 1; pt <= 6; pt++) {
            int plane = nn_plane(persp, c, pt);
            for (uint64_t t = *bbs[pt] & b->occ[c]; t; t &= t - 1) {
                const int16_t* col = nn_col(bucket, plane,
                                            nn_osq(persp, mirror,
                                                   __builtin_ctzll(t)));
                for (int i = 0; i < h; i++) acc[i] += col[i];
            }
        }
}

/* FINNY (18.12.2026, NULL 20.12.2026: +1.11 +/- 4.3 at 10+0.1 vs v69, null
 * bundle list 2; engine survey N4): an
 * accumulator refresh cache. A king move that changes a perspective's view
 * (bucket or mirror) used to rebuild that perspective from the bias plus
 * every piece (~1 us). Each thread keeps one cached accumulator per
 * [perspective][bucket][mirror] together with the piece sets it was built
 * from; a refresh diffs the board against the entry, applies only the
 * pieces that changed since that view was last used, and copies the entry
 * out. Integer sums in a different order, so the accumulator is bit-exact:
 * node-identical, a pure speed change (Ethereal +8.60 STC, Seer +10.67 /
 * +5.79). Removals are applied before additions, so no intermediate holds
 * more features than the loader's 33-feature overflow bound covers.
 * Entries carry the net generation; nnue_load bumps it, which empties every
 * thread's table lazily. Off = the scratch rebuild = v69 byte-exact, and
 * the Old Engine snapshots that compile this file never call the setter.
 * Cost: 2 x 8 x 2 entries of NN_H_MAX int16 + 12 bitboards per thread. */
static int g_nn_finny = 0;
void set_nn_finny(int v) { g_nn_finny = v ? 1 : 0; }
static uint32_t g_nn_net_gen = 1;       /* bumped by nnue_load; 0 = empty */
typedef struct {
    int16_t  v[NN_H_MAX];
    uint64_t bb[2][6];                  /* [colour][pt-1] the entry holds */
    uint32_t gen;
} NNFinny;
static __thread NNFinny g_nn_finny_tab[2][8][2];   /* [persp][bucket][mirror] */
static uint64_t g_nnf_refresh = 0, g_nnf_delta = 0;   /* stats: verify mode
                                                        * only, never on the
                                                        * play path (shared
                                                        * lines under SMP) */
void nn_finny_stats(uint64_t* refreshes, uint64_t* deltas)
{
    *refreshes = g_nnf_refresh; *deltas = g_nnf_delta;
}
static void nn_acc_refresh_finny(const Board* b, NNAccum* a, int persp)
{
    int mirror, bucket;
    nn_view(b, persp, &mirror, &bucket);
    a->mirror[persp] = (uint8_t)mirror;
    a->bucket[persp] = (uint8_t)bucket;
    NNFinny* e = &g_nn_finny_tab[persp][bucket][mirror];
    const int h = g_net.h;
    if (e->gen != g_nn_net_gen) {       /* first use, or a new net */
        memcpy(e->v, g_net.b1, (size_t)h * sizeof(int16_t));
        memset(e->bb, 0, sizeof e->bb);
        e->gen = g_nn_net_gen;
    }
    const uint64_t* bbs[7] = {0, &b->pawns, &b->knights, &b->bishops,
                              &b->rooks, &b->queens, &b->kings};
    int16_t* acc = e->v;
    int nd = 0;
    for (int pass = 0; pass < 2; pass++)          /* 0: removals, 1: adds */
        for (int c = 0; c < 2; c++)
            for (int pt = 1; pt <= 6; pt++) {
                uint64_t cur = *bbs[pt] & b->occ[c], old = e->bb[c][pt - 1];
                uint64_t t = pass ? (cur & ~old) : (old & ~cur);
                int plane = nn_plane(persp, c, pt);
                for (; t; t &= t - 1) {
                    const int16_t* col = nn_col(bucket, plane,
                                                nn_osq(persp, mirror,
                                                       __builtin_ctzll(t)));
                    if (pass) for (int i = 0; i < h; i++) acc[i] += col[i];
                    else      for (int i = 0; i < h; i++) acc[i] -= col[i];
                    nd++;
                }
                if (pass) e->bb[c][pt - 1] = cur;
            }
    memcpy(a->v[persp], acc, (size_t)h * sizeof(int16_t));
    if (g_nnue_verify) { g_nnf_refresh++; g_nnf_delta += (uint64_t)nd; }
}

static void nn_refresh(const Board* b, int ply)
{
#ifdef NN_LAZY_ACC
    g_nn_ok[ply] = 1;
#endif
    nn_acc_refresh_persp(b, &g_nn_acc[ply], WHITE);
    nn_acc_refresh_persp(b, &g_nn_acc[ply], BLACK);
}

/* fused copy+delta writes (the F49-31 point: one streaming write per child,
 * never a separate memcpy). Plain C -- clang auto-vectorizes these int16
 * loops; exactness is trivial (wrap-free by the loader's overflow bound). */
static void nn_apply2(int16_t* restrict d, const int16_t* restrict s,
                      const int16_t* restrict a1, const int16_t* restrict s1,
                      int h)
{
    for (int i = 0; i < h; i++) d[i] = (int16_t)(s[i] + a1[i] - s1[i]);
}
static void nn_apply3(int16_t* restrict d, const int16_t* restrict s,
                      const int16_t* restrict a1, const int16_t* restrict s1,
                      const int16_t* restrict s2, int h)
{
    for (int i = 0; i < h; i++)
        d[i] = (int16_t)(s[i] + a1[i] - s1[i] - s2[i]);
}
static void nn_apply4(int16_t* restrict d, const int16_t* restrict s,
                      const int16_t* restrict a1, const int16_t* restrict s1,
                      const int16_t* restrict a2, const int16_t* restrict s2,
                      int h)
{
    for (int i = 0; i < h; i++)
        d[i] = (int16_t)(s[i] + a1[i] - s1[i] + a2[i] - s2[i]);
}

/* parent slot ply + move word -> child slot ply+1. `parent`/`child` are the
 * boards before/after apply_move(m). Mover/victim PTs ride in the packed
 * move word (FI-02.2); ep and castling are derived exactly like apply_move.
 * King move => full refresh of the mover's perspective (bucket/mirror).
 * This is the EAGER apply; the search calls nn_push, which defers it. */
static void nn_push_apply(NN_P int ply, const Board* parent, const Board* child,
                          uint32_t m)
{
    const int from = m & 63, to = (m >> 6) & 63, promo = (m >> 12) & 7;
    const int mover = (m >> MV_SHIFT_MOVER) & 7;
    const int victim = (m >> MV_SHIFT_VICTIM) & 7;
    const int us = parent->turn, them = us ^ 1;
    const int finalpt = promo ? promo : mover;
    const int h = g_net.h;
    int capsq = to;
    if (m & MV_BIT_EP) capsq = (us == WHITE) ? to - 8 : to + 8;
    int castle = 0, rf = 0, rt = 0;
    int kto = to;                 /* where the king really lands */
    if (mover == PT_KING && (parent->occ[us] & (1ULL << to))) {
        /* Chess960 castle, king takes own rook: `to` is the ROOK's square.
         * Tested FIRST, as apply_move does: Kc1/Ra1 and Ke1/Rg1 are two-file
         * king moves that the standard test below would misread as e1c1 /
         * e1g1 with a corner rook. The four terms are additive, so
         * coinciding squares (king or rook standing still, or the two
         * swapping) cancel on their own.
         * King to c/g, rook to d/f, computed HERE rather than through
         * csearch.c's castle960_dest: every Old Engine snapshot from 51 on
         * compiles this file into its own csearch.c, which has no such
         * helper (selftest section 7 syntax-checks all of them). */
        castle = 1;
        rf = to;
        int r0 = (us == WHITE) ? 0 : 56;
        kto = r0 + (to < from ? 2 : 6);
        rt  = r0 + (to < from ? 3 : 5);
    } else if (mover == PT_KING && (to - from == 2 || from - to == 2)) {
        castle = 1;
        if (to > from) { rf = (us == WHITE) ? 7 : 63; rt = (us == WHITE) ? 5 : 61; }
        else           { rf = (us == WHITE) ? 0 : 56; rt = (us == WHITE) ? 3 : 59; }
    }
    NNAccum* pa = &g_nn_acc[ply];
    NNAccum* ca = &g_nn_acc[ply + 1];
#ifdef NN_PAIRS
    /* pawn sets before and after; pairs change only when these do */
    uint64_t pp_ow = 0, pp_ob = 0, pp_nw = 0, pp_nb = 0;
    int pp_moved = 0;
    if (g_net.has_pairs) {
        pp_ow = parent->pawns & parent->occ[WHITE] & NN_PAWN_RANKS;
        pp_ob = parent->pawns & parent->occ[BLACK] & NN_PAWN_RANKS;
        pp_nw = child->pawns & child->occ[WHITE] & NN_PAWN_RANKS;
        pp_nb = child->pawns & child->occ[BLACK] & NN_PAWN_RANKS;
        pp_moved = ((pp_ow ^ pp_nw) | (pp_ob ^ pp_nb)) != 0;
    }
#endif
    for (int persp = 0; persp < 2; persp++) {
        if (mover == PT_KING && persp == us) {
            /* Own-king move: the bucket/mirror CAN change, and this used to
             * refresh unconditionally because of it. Measured: only ~68% of
             * king moves actually change the view (the QK map is fine-grained
             * on the back ranks and the mirror flips across the d/e file), so
             * a third of these refreshes rebuilt an accumulator identical to
             * what the incremental path produces -- 1007ns where 91ns would
             * do. Check first; on a match fall through and treat the king as
             * any other piece, which is exactly what it is when the view is
             * unchanged. Verified by the g_nnue_verify differential below. */
            int cmir, cbkt;
            nn_view(child, persp, &cmir, &cbkt);
            if (cmir != pa->mirror[persp] || cbkt != pa->bucket[persp]) {
                /* the FINNY cache holds piece sets only, not pairs */
                if (g_nn_finny && !g_net.has_pairs)
                    nn_acc_refresh_finny(child, ca, persp);
                else nn_acc_refresh_persp(child, ca, persp);    /* FINNY off */
                continue;
            }
        }
        int mir = pa->mirror[persp], bkt = pa->bucket[persp];
        ca->mirror[persp] = (uint8_t)mir;
        ca->bucket[persp] = (uint8_t)bkt;
        const int16_t* s1 = nn_col(bkt, nn_plane(persp, us, mover),
                                   nn_osq(persp, mir, from));
        const int16_t* a1 = nn_col(bkt, nn_plane(persp, us, finalpt),
                                   nn_osq(persp, mir, kto));
#ifdef NN_PAIRS
        if (__builtin_expect(pp_moved, 0)) {   /* pawn move or pawn capture */
            nn_push_pairs(ca->v[persp], pa->v[persp], a1, s1,
                          victim ? nn_col(bkt, nn_plane(persp, them, victim),
                                          nn_osq(persp, mir, capsq)) : NULL,
                          persp, mir, pp_ow, pp_ob, pp_nw, pp_nb, h);
            continue;
        }
#endif
        if (castle) {
            const int16_t* s2 = nn_col(bkt, nn_plane(persp, us, PT_ROOK),
                                       nn_osq(persp, mir, rf));
            const int16_t* a2 = nn_col(bkt, nn_plane(persp, us, PT_ROOK),
                                       nn_osq(persp, mir, rt));
            nn_apply4(ca->v[persp], pa->v[persp], a1, s1, a2, s2, h);
        } else if (victim) {
            const int16_t* s2 = nn_col(bkt, nn_plane(persp, them, victim),
                                       nn_osq(persp, mir, capsq));
            nn_apply3(ca->v[persp], pa->v[persp], a1, s1, s2, h);
        } else {
            nn_apply2(ca->v[persp], pa->v[persp], a1, s1, h);
        }
    }
    if (g_nnue_verify) {                 /* gate (b): incremental vs scratch */
        NNAccum ref;
        nn_acc_refresh_persp(child, &ref, WHITE);
        nn_acc_refresh_persp(child, &ref, BLACK);
        g_nnv_pushes++;
        if (memcmp(ref.v[0], ca->v[0], (size_t)h * sizeof(int16_t))
            || memcmp(ref.v[1], ca->v[1], (size_t)h * sizeof(int16_t))
            || ref.mirror[0] != ca->mirror[0] || ref.mirror[1] != ca->mirror[1]
            || ref.bucket[0] != ca->bucket[0] || ref.bucket[1] != ca->bucket[1])
            g_nnv_bad++;
    }
}

#ifdef NN_LAZY_ACC
/* The search's entry points: record the delta, apply it on first read. */
static inline void nn_push(NN_P int ply, const Board* parent,
                           const Board* child, uint32_t m)
{
    NNPend* p = &g_nn_pend[ply + 1];
    p->parent = parent;
    p->child = child;
    p->m = m;
    g_nn_ok[ply + 1] = 0;
}
static inline void nn_push_null(NN_P int ply)
{
    g_nn_pend[ply + 1].m = NN_PEND_NULL;
    g_nn_ok[ply + 1] = 0;
}
static void nn_materialize(NN_P int ply)
{
    int k = ply;
    while (k > 0 && !g_nn_ok[k]) k--;   /* slot 0 is refreshed per root */
    for (int j = k + 1; j <= ply; j++) {
        const NNPend* p = &g_nn_pend[j];
        if (p->m == NN_PEND_NULL) g_nn_acc[j] = g_nn_acc[j - 1];
        else nn_push_apply(NN_A j - 1, p->parent, p->child, p->m);
        g_nn_ok[j] = 1;
    }
}
static inline void nn_ensure(NN_P int ply)
{
    if (!g_nn_ok[ply]) nn_materialize(NN_A ply);
}
#else
/* snapshot builds: the eager push they were measured with */
static inline void nn_push(NN_P int ply, const Board* parent,
                           const Board* child, uint32_t m)
{
    nn_push_apply(NN_A ply, parent, child, m);
}
static inline void nn_ensure(NN_P int ply) { (void)ply; }
#endif

/* --------------------------- forward pass -------------------------------- */
/* int8 dot over a padded row (pads are zero on both sides). NEON and scalar
 * are both exact integer pipelines -- bit-identical by construction; the
 * Phase-4 gate additionally proves it empirically vs the numpy reference. */
#if defined(__ARM_NEON)
#include <arm_neon.h>
/* FOUR independent accumulators, not one. The single-accumulator version this
 * replaces was latency-bound, not throughput-bound: every vdotq depended on
 * the previous one's result, so the core could not keep more than one in
 * flight however many units it had. Measured on the real layer shape
 * (32 rows x 528 inputs, the tail's first and by far largest matmul):
 *
 *     single accumulator   305.9 ns    55.2 MACs/ns
 *     four accumulators    157.2 ns   107.5 MACs/ns   +95%
 *
 * Bit-identical, not merely close: these are int32 sums of int8xint8 products,
 * so reassociating them is exact, and the range cannot overflow (528 terms of
 * at most 127*127 is ~8.5M against int32's 2.1G). The Phase-4 forward gate
 * proves it empirically anyway.
 *
 * i8mm was tried here and REJECTED on measurement -- 1179.1 ns, 74% SLOWER.
 * SMMLA computes a 2x2 output block, but a matrix-VECTOR product has only one
 * input column, so half of every result is discarded, and it consumes 8
 * elements per row where SDOT takes 16. Do not retry it for this shape; it
 * would only pay if several positions were evaluated at once. */
static inline int32_t nn_dot_row(const int8_t* w, const int8_t* x, int n)
{
    int32x4_t a0 = vdupq_n_s32(0), a1 = a0, a2 = a0, a3 = a0;
    int i = 0;
#if defined(__ARM_FEATURE_DOTPROD)
    for (; i + 64 <= n; i += 64) {
        a0 = vdotq_s32(a0, vld1q_s8(x + i),      vld1q_s8(w + i));
        a1 = vdotq_s32(a1, vld1q_s8(x + i + 16), vld1q_s8(w + i + 16));
        a2 = vdotq_s32(a2, vld1q_s8(x + i + 32), vld1q_s8(w + i + 32));
        a3 = vdotq_s32(a3, vld1q_s8(x + i + 48), vld1q_s8(w + i + 48));
    }
    for (; i < n; i += 16)
        a0 = vdotq_s32(a0, vld1q_s8(x + i), vld1q_s8(w + i));
#else
    for (; i < n; i += 16) {
        int8x16_t xv = vld1q_s8(x + i);
        int8x16_t wv = vld1q_s8(w + i);
        int16x8_t lo = vmull_s8(vget_low_s8(xv), vget_low_s8(wv));
        int16x8_t hi = vmull_s8(vget_high_s8(xv), vget_high_s8(wv));
        a0 = vpadalq_s16(a0, lo);
        a1 = vpadalq_s16(a1, hi);
    }
#endif
    return vaddvq_s32(vaddq_s32(vaddq_s32(a0, a1), vaddq_s32(a2, a3)));
}

/* FI-110 on NEON (2026-09-26). The old comment here said NEON had "nothing
 * to amortise" because vaddvq_s32 already reduces a row in one instruction.
 * That covered the reduction and missed the loads: four separate row calls
 * reload the whole activation vector x four times, so every SDOT paid two
 * 16-byte loads and the kernel was load-bound. This loads each 16-byte slice
 * of x ONCE and feeds it to four weight rows, with two accumulators per row
 * so the SDOT latency stays covered, then reduces all four rows into one
 * vector with a vpaddq tree.
 *
 * Priced before it was built: running the whole tail twice (node-identical)
 * added 8.2% cycles to a depth-13 bench, i.e. the tail is ~10% of search.
 *
 * Bit-identical by construction: int32 sums of int8 x int8 products, so the
 * regrouping is exact and 528 x 127 x 128 cannot overflow int32. The bench
 * signature proves it on every build. Same n % 16 == 0 contract as
 * nn_dot_row's remainder loop. */
static inline void nn_dot_row_x4(const int8_t* w, size_t stride,
                                 const int8_t* x, int n, int32_t out[4])
{
#if defined(__ARM_FEATURE_DOTPROD)
    const int8_t *w0 = w, *w1 = w + stride, *w2 = w + 2 * stride,
                 *w3 = w + 3 * stride;
    int32x4_t a0 = vdupq_n_s32(0), a1 = a0, a2 = a0, a3 = a0;
    int32x4_t b0 = a0, b1 = a0, b2 = a0, b3 = a0;
    int i = 0;
    for (; i + 32 <= n; i += 32) {
        int8x16_t x0 = vld1q_s8(x + i), x1 = vld1q_s8(x + i + 16);
        a0 = vdotq_s32(a0, x0, vld1q_s8(w0 + i));
        b0 = vdotq_s32(b0, x1, vld1q_s8(w0 + i + 16));
        a1 = vdotq_s32(a1, x0, vld1q_s8(w1 + i));
        b1 = vdotq_s32(b1, x1, vld1q_s8(w1 + i + 16));
        a2 = vdotq_s32(a2, x0, vld1q_s8(w2 + i));
        b2 = vdotq_s32(b2, x1, vld1q_s8(w2 + i + 16));
        a3 = vdotq_s32(a3, x0, vld1q_s8(w3 + i));
        b3 = vdotq_s32(b3, x1, vld1q_s8(w3 + i + 16));
    }
    for (; i < n; i += 16) {
        int8x16_t x0 = vld1q_s8(x + i);
        a0 = vdotq_s32(a0, x0, vld1q_s8(w0 + i));
        a1 = vdotq_s32(a1, x0, vld1q_s8(w1 + i));
        a2 = vdotq_s32(a2, x0, vld1q_s8(w2 + i));
        a3 = vdotq_s32(a3, x0, vld1q_s8(w3 + i));
    }
    int32x4_t r0 = vaddq_s32(a0, b0), r1 = vaddq_s32(a1, b1);
    int32x4_t r2 = vaddq_s32(a2, b2), r3 = vaddq_s32(a3, b3);
    vst1q_s32(out, vpaddq_s32(vpaddq_s32(r0, r1), vpaddq_s32(r2, r3)));
#else
    for (int k = 0; k < 4; k++)
        out[k] = nn_dot_row(w + (size_t)k * stride, x, n);
#endif
}

#elif defined(__AVX2__)
#include <immintrin.h>
/* x86 path (FI-92). Without this, every non-Apple box -- which is every
 * rented A/B box -- fell through to the scalar loop below, and the tail is
 * ~96% of an evaluation. Measured proxy on arm64: dropping the dedicated
 * int8 dot costs 3.1x, which would have made a screen on the server measure
 * the missing kernel rather than the net.
 *
 * The activation vector x is UNSIGNED by construction -- accumulator lanes
 * are clamp(v, 0, QA=127), threat bytes are nn_t8()-clamped to <=127, and
 * pads are 0 -- while the weights are signed. That is exactly the operand
 * split VPDPBUSD wants, and on AVX2 alone _mm256_maddubs_epi16 wants the
 * same. maddubs saturates at int16, which CANNOT trigger here: two products
 * of |x|<=127 and |w|<=127 reach at most 32,258 against int16's 32,767.
 *
 * Four accumulators, for the same reason the NEON path has them: one
 * accumulator makes the loop latency-bound rather than throughput-bound
 * (measured +95% on arm64 from that change alone).
 *
 * Bit-identical to the scalar loop: these are exact integer sums, so
 * reassociating them changes nothing, and the Phase-4 forward gate proves
 * it empirically on the target machine before any campaign runs. */
static inline int32_t nn_dot_row(const int8_t* w, const int8_t* x, int n)
{
    __m256i a0 = _mm256_setzero_si256(), a1 = a0, a2 = a0, a3 = a0;
    int i = 0;
#if defined(__AVX512VNNI__) || defined(__AVXVNNI__)
    for (; i + 128 <= n; i += 128) {
        a0 = _mm256_dpbusd_epi32(a0, _mm256_loadu_si256((const __m256i*)(x + i)),
                                     _mm256_loadu_si256((const __m256i*)(w + i)));
        a1 = _mm256_dpbusd_epi32(a1, _mm256_loadu_si256((const __m256i*)(x + i + 32)),
                                     _mm256_loadu_si256((const __m256i*)(w + i + 32)));
        a2 = _mm256_dpbusd_epi32(a2, _mm256_loadu_si256((const __m256i*)(x + i + 64)),
                                     _mm256_loadu_si256((const __m256i*)(w + i + 64)));
        a3 = _mm256_dpbusd_epi32(a3, _mm256_loadu_si256((const __m256i*)(x + i + 96)),
                                     _mm256_loadu_si256((const __m256i*)(w + i + 96)));
    }
    for (; i + 32 <= n; i += 32)
        a0 = _mm256_dpbusd_epi32(a0, _mm256_loadu_si256((const __m256i*)(x + i)),
                                     _mm256_loadu_si256((const __m256i*)(w + i)));
#else
    const __m256i ones = _mm256_set1_epi16(1);
    for (; i + 128 <= n; i += 128) {
        a0 = _mm256_add_epi32(a0, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                _mm256_loadu_si256((const __m256i*)(x + i)),
                _mm256_loadu_si256((const __m256i*)(w + i)))));
        a1 = _mm256_add_epi32(a1, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                _mm256_loadu_si256((const __m256i*)(x + i + 32)),
                _mm256_loadu_si256((const __m256i*)(w + i + 32)))));
        a2 = _mm256_add_epi32(a2, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                _mm256_loadu_si256((const __m256i*)(x + i + 64)),
                _mm256_loadu_si256((const __m256i*)(w + i + 64)))));
        a3 = _mm256_add_epi32(a3, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                _mm256_loadu_si256((const __m256i*)(x + i + 96)),
                _mm256_loadu_si256((const __m256i*)(w + i + 96)))));
    }
    for (; i + 32 <= n; i += 32)
        a0 = _mm256_add_epi32(a0, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                _mm256_loadu_si256((const __m256i*)(x + i)),
                _mm256_loadu_si256((const __m256i*)(w + i)))));
#endif
    a0 = _mm256_add_epi32(_mm256_add_epi32(a0, a1), _mm256_add_epi32(a2, a3));
    __m128i q = _mm_add_epi32(_mm256_castsi256_si128(a0),
                              _mm256_extracti128_si256(a0, 1));
    /* The 16-byte remainder gets a VECTOR op, not a scalar loop. in2p is a
     * multiple of 16 but not of 32, so at the real width (528 = 4x128 + 16)
     * exactly 16 elements were falling through -- 512 dependent scalar MACs
     * per tail evaluation, once per row. That single omission is why an
     * avx2+vnni build profiled a 767 ns tail against arm64's 172 ns on a
     * machine only 2.1x slower. The ARM path never had the bug: its
     * remainder loop is a 16-wide vdotq. Over-reading into the next row to
     * avoid this is NOT an option -- w2's rows are exactly in2p apart. */
    for (; i + 16 <= n; i += 16) {
        __m128i xv = _mm_loadu_si128((const __m128i*)(x + i));
        __m128i wv = _mm_loadu_si128((const __m128i*)(w + i));
#if defined(__AVX512VNNI__) || defined(__AVXVNNI__)
        q = _mm_dpbusd_epi32(q, xv, wv);
#else
        q = _mm_add_epi32(q, _mm_madd_epi16(_mm_set1_epi16(1),
                                            _mm_maddubs_epi16(xv, wv)));
#endif
    }
    q = _mm_add_epi32(q, _mm_shuffle_epi32(q, 0x4E));
    q = _mm_add_epi32(q, _mm_shuffle_epi32(q, 0xB1));
    int32_t s = _mm_cvtsi128_si32(q);
    for (; i < n; i++) s += (int32_t)w[i] * (int32_t)x[i];   /* <16 leftover */
    return s;
}

/* FI-110: four rows at once -- the fix for a 27% x86 shortfall.
 *
 * MEASURED SYMPTOM: profiled on both machines with the same net, every stage
 * ran 2.48-2.57x slower on a Xeon Gold 6330 than on the reference Mac -- the
 * machine -- except the tail, which ran 3.21x. 27% off its own CPU's pace.
 *
 * CAUSE: the per-row horizontal reduction. nn_dot_row ends with extract, two
 * shuffles, two adds and a move-to-scalar; NEON does the same job in ONE
 * instruction (vaddvq_s32). At layer 1's shape -- d2=16 rows of in2p=528 --
 * that is ~8 high-latency ops against 16.5 VPDPBUSD of actual work, per row,
 * sixteen times. The AVX2 kernel was never slow at multiplying; it was slow
 * at finishing.
 *
 * FIX: accumulate FOUR rows in four independent chains and reduce them
 * together (the hadd tree below yields four sums in ~5 ops instead of ~32).
 * The ILP is unchanged -- four independent chains either way -- and the
 * activation vector is now loaded ONCE for four rows instead of four times,
 * which also cuts load traffic on the hot layer by 4x.
 *
 * Bit-identical: exact integer sums, so grouping them differently cannot
 * change a result. verify_c.py forward is the empirical gate on the target. */
static inline __m128i nn_haddx4(__m256i a0, __m256i a1,
                                __m256i a2, __m256i a3)
{
    a0 = _mm256_hadd_epi32(a0, a1);
    a2 = _mm256_hadd_epi32(a2, a3);
    a0 = _mm256_hadd_epi32(a0, a2);
    return _mm_add_epi32(_mm256_castsi256_si128(a0),
                         _mm256_extracti128_si256(a0, 1));
}

static inline void nn_dot_row_x4(const int8_t* w, size_t stride,
                                 const int8_t* x, int n, int32_t out[4])
{
    const int8_t* w0 = w;
    const int8_t* w1 = w + stride;
    const int8_t* w2 = w + 2 * stride;
    const int8_t* w3 = w + 3 * stride;
    __m256i a0 = _mm256_setzero_si256(), a1 = a0, a2 = a0, a3 = a0;
    __m128i q0 = _mm_setzero_si128(), q1 = q0, q2 = q0, q3 = q0;
    int i = 0;
    for (; i + 32 <= n; i += 32) {
        const __m256i xv = _mm256_loadu_si256((const __m256i*)(x + i));
#if defined(__AVX512VNNI__) || defined(__AVXVNNI__)
        a0 = _mm256_dpbusd_epi32(a0, xv, _mm256_loadu_si256((const __m256i*)(w0 + i)));
        a1 = _mm256_dpbusd_epi32(a1, xv, _mm256_loadu_si256((const __m256i*)(w1 + i)));
        a2 = _mm256_dpbusd_epi32(a2, xv, _mm256_loadu_si256((const __m256i*)(w2 + i)));
        a3 = _mm256_dpbusd_epi32(a3, xv, _mm256_loadu_si256((const __m256i*)(w3 + i)));
#else
        const __m256i ones = _mm256_set1_epi16(1);
        a0 = _mm256_add_epi32(a0, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                xv, _mm256_loadu_si256((const __m256i*)(w0 + i)))));
        a1 = _mm256_add_epi32(a1, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                xv, _mm256_loadu_si256((const __m256i*)(w1 + i)))));
        a2 = _mm256_add_epi32(a2, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                xv, _mm256_loadu_si256((const __m256i*)(w2 + i)))));
        a3 = _mm256_add_epi32(a3, _mm256_madd_epi16(ones, _mm256_maddubs_epi16(
                xv, _mm256_loadu_si256((const __m256i*)(w3 + i)))));
#endif
    }
    /* Same 16-element tail nn_dot_row needs, for the same reason: the padded
     * widths are multiples of 16, not of 32. Four 128-bit accumulators, then
     * one hadd tree -- never a scalar loop (that omission is what made this
     * kernel profile at 767 ns once already). */
    for (; i + 16 <= n; i += 16) {
        const __m128i xv = _mm_loadu_si128((const __m128i*)(x + i));
#if defined(__AVX512VNNI__) || defined(__AVXVNNI__)
        q0 = _mm_dpbusd_epi32(q0, xv, _mm_loadu_si128((const __m128i*)(w0 + i)));
        q1 = _mm_dpbusd_epi32(q1, xv, _mm_loadu_si128((const __m128i*)(w1 + i)));
        q2 = _mm_dpbusd_epi32(q2, xv, _mm_loadu_si128((const __m128i*)(w2 + i)));
        q3 = _mm_dpbusd_epi32(q3, xv, _mm_loadu_si128((const __m128i*)(w3 + i)));
#else
        const __m128i ones = _mm_set1_epi16(1);
        q0 = _mm_add_epi32(q0, _mm_madd_epi16(ones, _mm_maddubs_epi16(
                xv, _mm_loadu_si128((const __m128i*)(w0 + i)))));
        q1 = _mm_add_epi32(q1, _mm_madd_epi16(ones, _mm_maddubs_epi16(
                xv, _mm_loadu_si128((const __m128i*)(w1 + i)))));
        q2 = _mm_add_epi32(q2, _mm_madd_epi16(ones, _mm_maddubs_epi16(
                xv, _mm_loadu_si128((const __m128i*)(w2 + i)))));
        q3 = _mm_add_epi32(q3, _mm_madd_epi16(ones, _mm_maddubs_epi16(
                xv, _mm_loadu_si128((const __m128i*)(w3 + i)))));
#endif
    }
    __m128i r = _mm_add_epi32(nn_haddx4(a0, a1, a2, a3),
                              _mm_hadd_epi32(_mm_hadd_epi32(q0, q1),
                                             _mm_hadd_epi32(q2, q3)));
    _mm_storeu_si128((__m128i*)out, r);
    if (i < n) {                       /* <16 leftover; padding makes it dead */
        for (int k = 0; k < 4; k++) {
            const int8_t* wk = w + (size_t)k * stride;
            for (int j = i; j < n; j++) out[k] += (int32_t)wk[j] * (int32_t)x[j];
        }
    }
}
#else
static inline int32_t nn_dot_row(const int8_t* w, const int8_t* x, int n)
{
    int32_t s = 0;
    for (int i = 0; i < n; i++) s += (int32_t)w[i] * (int32_t)x[i];
    return s;
}

/* FI-110: the x4 entry point exists on every path so the layer loops below
 * are uniform. This scalar fallback is four plain row calls. The claim that
 * used to sit here -- NEON has nothing to amortise because it reduces a row in
 * one vaddvq_s32 -- was REFUTED by 31337b8: reusing each 16-byte slice of x
 * across four rows cut search cycles 4.5% on arm64, and NEON+dotprod now has
 * its own x4 kernel above. */
static inline void nn_dot_row_x4(const int8_t* w, size_t stride,
                                 const int8_t* x, int n, int32_t out[4])
{
    for (int k = 0; k < 4; k++)
        out[k] = nn_dot_row(w + (size_t)k * stride, x, n);
}
#endif

/* clamp-then-shift activation: a' = min(max(v,0), 127 << s) >> s (exact, and
 * identical in the numpy reference -- see DESIGN_nnue.md quantization). s is
 * 6 (bound 8128) everywhere but in layer 1 of a net with the finer grid. */
static inline int8_t nn_act_s(int32_t v, int s)
{
    if (v < 0) v = 0;
    if (v > (NN_QA << s)) v = NN_QA << s;
    return (int8_t)(v >> s);
}
static inline int8_t nn_act(int32_t v) { return nn_act_s(v, 6); }

/* FI-110: THE tail, except where NN_TAIL_NEON's nn_net_neon runs the whole
 * pass for the shipped net shape. One definition, called by nn_forward and by nnue_profile
 * alike -- nnue_profile used to carry its own copy of these loops, so after
 * the x4 rework the profiler's "tail" stage was timing the OLD kernel while
 * "forward" timed the new one. The giveaway was arithmetic that cannot hold:
 * a mean forward of 554n against a tail of 546n plus threats of 46n. A
 * measurement tool with a private copy of the thing it measures reports on a
 * program nobody runs.
 *
 * Rows go four at a time (see nn_dot_row_x4): on x86 that trades four
 * horizontal reductions for one and loads the activation vector once instead
 * of four times; on arm64 it compiles to what the per-row loop already did.
 * Any rows past the last full group fall back per row. */
static inline int nn_tail(const int8_t* x)
{
    int32_t acc4[4];
    int8_t h1[NN_D2_MAX + 16] __attribute__((aligned(16)));
    int j = 0;
    for (; j + 4 <= g_net.d2; j += 4) {
        nn_dot_row_x4(g_net.w2 + (size_t)j * g_net.in2p, g_net.in2p, x,
                      g_net.in2p, acc4);
        for (int k = 0; k < 4; k++) h1[j + k] = nn_act_s(g_net.b2[j + k] + acc4[k],
                                                      g_net.s2);
    }
    for (; j < g_net.d2; j++)
        h1[j] = nn_act_s(g_net.b2[j]
                         + nn_dot_row(g_net.w2 + (size_t)j * g_net.in2p, x,
                                      g_net.in2p), g_net.s2);
    for (j = g_net.d2; j < g_net.d2p; j++) h1[j] = 0;

    int8_t h2[NN_D3_MAX + 16] __attribute__((aligned(16)));
    for (j = 0; j + 4 <= g_net.d3; j += 4) {
        nn_dot_row_x4(g_net.w3 + (size_t)j * g_net.d2p, g_net.d2p, h1,
                      g_net.d2p, acc4);
        for (int k = 0; k < 4; k++) h2[j + k] = nn_act(g_net.b3[j + k] + acc4[k]);
    }
    for (; j < g_net.d3; j++)
        h2[j] = nn_act(g_net.b3[j]
                       + nn_dot_row(g_net.w3 + (size_t)j * g_net.d2p, h1,
                                    g_net.d2p));
    for (j = g_net.d3; j < g_net.d3p; j++) h2[j] = 0;

    int32_t out = g_net.b4 + nn_dot_row(g_net.w4, h2, g_net.d3p);
    return (int)((int64_t)out * 400 / NN_ACT_MAX);   /* trunc division */
}

/* OPT-IN like NN_LAZY_ACC: the Old Engine snapshots compile this file too and
 * keep the forward kernel they were measured with. (Snapshots 66 to 70 define
 * NN_LAZY_ACC and do get the g_nnt layout, so a rebuilt one can be slightly
 * faster than on its release day.) */
#if defined(NN_FAST_FWD) && defined(__ARM_NEON) && defined(__ARM_FEATURE_DOTPROD)
#define NN_TAIL_NEON 1
/* The whole forward pass for the shipped tail shape (d2 = 16, d3 = 32,
 * tdim = 16) in registers. Layer 1 is load-bound, not multiply-bound: the
 * row kernel loads x once per four rows, this one once for all sixteen, with
 * the weights re-ordered at load time so that the 16 rows' slices for one
 * 16-byte slice of x lie next to each other. Layer 2 runs column-major (one
 * 4-byte input group broadcast by lane), so it needs no horizontal sums.
 * nn_act is a saturating shift-narrow: max(v,0) >> 6 capped at 127 is
 * min(sqshrun(v, 6), 127), the same value as clamp-then-shift.
 * Same exact int32 sums as nn_tail in another order: bit-identical. */
static int8_t* nn_tail_neon_pack(const int8_t* w2, int in2p, const int8_t* w3)
{
    int8_t* p = (int8_t*)malloc((size_t)16 * in2p + 32 * 16);
    if (!p) return NULL;
    for (int i = 0; i < in2p; i++)
        for (int k = 0; k < 16; k++)
            p[(i >> 4) * 256 + k * 16 + (i & 15)] = w2[(size_t)k * in2p + i];
    int8_t* q = p + (size_t)16 * in2p;
    for (int i = 0; i < 16; i++)
        for (int k = 0; k < 32; k++)
            q[(i >> 2) * 128 + k * 4 + (i & 3)] = w3[k * 16 + i];
    return p;
}

static inline int8x16_t nn_clamp16(const int16_t* a)     /* clamp(v,0,127) */
{
    return vmaxq_s8(vqmovn_high_s16(vqmovn_s16(vld1q_s16(a)),
                                    vld1q_s16(a + 8)), vdupq_n_s8(0));
}
static inline int8x16_t nn_act16(int32x4_t a, int32x4_t b,
                                 int32x4_t c, int32x4_t d)
{
    uint16x8_t lo = vqshrun_high_n_s32(vqshrun_n_s32(a, 6), b, 6);
    uint16x8_t hi = vqshrun_high_n_s32(vqshrun_n_s32(c, 6), d, 6);
    return vreinterpretq_s8_u8(vminq_u8(
        vqmovn_high_u16(vqmovn_u16(lo), hi), vdupq_n_u8(NN_QA)));
}

/* T16 for the forward pass: nn_threat_vec's sixteen numbers with both sides
 * computed at once (lane 0 = side to move, lane 1 = opponent) and all the
 * population counts in one pairwise tree, already in tail order (stm vec,
 * opponent vec). Each scalar popcount costs a round trip into the vector
 * unit on arm64. The saturating shift is nn_t8(count << s). */
/* One sliding direction for both sides at once (Kogge-Stone occluded fill):
 * g = sliders, e = empty squares the ray may enter (wrap file removed), m =
 * the wrap mask for the last step. SL/SR shift towards higher/lower squares. */
#define NN_FILL(SH, s, g0, m, out) do {                                       \
        uint64x2_t g = (g0), p = vandq_u64(empty, (m));                       \
        g = vorrq_u64(g, vandq_u64(p, SH(g, s)));                             \
        p = vandq_u64(p, SH(p, s));                                           \
        g = vorrq_u64(g, vandq_u64(p, SH(g, 2 * (s))));                       \
        p = vandq_u64(p, SH(p, 2 * (s)));                                     \
        g = vorrq_u64(g, vandq_u64(p, SH(g, 4 * (s))));                       \
        out = vorrq_u64(out, vandq_u64(SH(g, s), (m)));                       \
    } while (0)

/* attack unions of both sides, lane 0 = side to move: nn_attack_union
 * without its five data-dependent loops per side and without the magic
 * tables. Same squares: a ray stops ON the first blocker in both. */
static inline uint64x2_t nn_attack_union2(const Board* b, uint64x2_t O,
                                          uint64x2_t K, uint64x2_t* pawn)
{
    const uint64x2_t nA = vdupq_n_u64(~FILE_A), nH = vdupq_n_u64(~FILE_H);
    const uint64x2_t all1 = vdupq_n_u64(~0ULL);
    const uint64x2_t empty = vdupq_n_u64(~(b->occ[0] | b->occ[1]));
    const uint64_t wp = b->pawns & b->occ[WHITE], bp = b->pawns & b->occ[BLACK];
    const uint64_t wa = ((wp << 9) & ~FILE_A) | ((wp << 7) & ~FILE_H);
    const uint64_t ba = ((bp >> 7) & ~FILE_A) | ((bp >> 9) & ~FILE_H);
    const uint64x2_t P = b->turn == WHITE
        ? vcombine_u64(vcreate_u64(wa), vcreate_u64(ba))
        : vcombine_u64(vcreate_u64(ba), vcreate_u64(wa));
    *pawn = P;
    const uint64x2_t D = vandq_u64(O, vdupq_n_u64(b->bishops | b->queens));
    const uint64x2_t R = vandq_u64(O, vdupq_n_u64(b->rooks | b->queens));
    const uint64x2_t N = vandq_u64(O, vdupq_n_u64(b->knights));
    uint64x2_t a = P;
    NN_FILL(vshlq_n_u64, 8, R, all1, a);
    NN_FILL(vshrq_n_u64, 8, R, all1, a);
    NN_FILL(vshlq_n_u64, 1, R, nA, a);
    NN_FILL(vshrq_n_u64, 1, R, nH, a);
    NN_FILL(vshlq_n_u64, 9, D, nA, a);
    NN_FILL(vshrq_n_u64, 9, D, nH, a);
    NN_FILL(vshlq_n_u64, 7, D, nH, a);
    NN_FILL(vshrq_n_u64, 7, D, nA, a);
    /* knights: one file over then two ranks, two files over then one rank */
    const uint64x2_t e1 = vandq_u64(vshlq_n_u64(N, 1), nA);
    const uint64x2_t w1 = vandq_u64(vshrq_n_u64(N, 1), nH);
    const uint64x2_t e2 = vandq_u64(vshlq_n_u64(e1, 1), nA);
    const uint64x2_t w2 = vandq_u64(vshrq_n_u64(w1, 1), nH);
    const uint64x2_t h1 = vorrq_u64(e1, w1), h2 = vorrq_u64(e2, w2);
    a = vorrq_u64(a, vorrq_u64(vshlq_n_u64(h1, 16), vshrq_n_u64(h1, 16)));
    a = vorrq_u64(a, vorrq_u64(vshlq_n_u64(h2, 8), vshrq_n_u64(h2, 8)));
    return vorrq_u64(a, K);
}
#undef NN_FILL

static inline int8x16_t nn_threat16(const Board* b)
{
    const int us = b->turn, them = us ^ 1;
    const uint64_t ou = b->occ[us], ot = b->occ[them];
    const uint64_t ku = b->kings & ou, kt = b->kings & ot;
#define NN_V2(x, y) vcombine_u64(vcreate_u64(x), vcreate_u64(y))
    const uint64x2_t O = NN_V2(ou, ot), Oo = vextq_u64(O, O, 1);
    const uint64x2_t K = NN_V2(ku ? KING_ATT[__builtin_ctzll(ku)] : 0,
                               kt ? KING_ATT[__builtin_ctzll(kt)] : 0);
    uint64x2_t P;
    const uint64x2_t A = nn_attack_union2(b, O, K, &P);
    const uint64x2_t Ao = vextq_u64(A, A, 1), Po = vextq_u64(P, P, 1);
    const uint64x2_t ring_o = vextq_u64(K, K, 1);
    const uint64x2_t mm = vandq_u64(O, vdupq_n_u64(b->knights | b->bishops
                                                   | b->rooks | b->queens));
#undef NN_V2
    const uint64x2_t hit = vandq_u64(O, Ao);        /* own, attacked */
#define NN_C(x) vcntq_u8(vreinterpretq_u8_u64(x))
    uint8x16_t c01 = vpaddq_u8(NN_C(A), NN_C(vandq_u64(A, ring_o)));
    uint8x16_t c23 = vpaddq_u8(NN_C(vandq_u64(mm, Po)),
                               NN_C(vbicq_u64(hit, A)));
    uint8x16_t c45 = vpaddq_u8(NN_C(vbicq_u64(vandq_u64(Oo, A), Ao)),
                               NN_C(hit));
    uint8x16_t c67 = vpaddq_u8(
        NN_C(vandq_u64(vbicq_u64(O, vdupq_n_u64(b->pawns)), P)),
        NN_C(vandq_u64(A, vdupq_n_u64(NN_CENTER4))));
#undef NN_C
    uint8x16_t c = vpaddq_u8(vpaddq_u8(c01, c23), vpaddq_u8(c45, c67));
    /* c = o0 stm, o0 opp, o1 stm, o1 opp, ... -> stm 0..7, opp 0..7 */
    c = vcombine_u8(vget_low_u8(vuzp1q_u8(c, c)), vget_low_u8(vuzp2q_u8(c, c)));
    static const int8_t sh[16] = {1, 4, 5, 5, 5, 4, 4, 5,
                                  1, 4, 5, 5, 5, 4, 4, 5};
    return vreinterpretq_s8_u8(vminq_u8(vqshlq_u8(c, vld1q_s8(sh)),
                                        vdupq_n_u8(127)));
}

/* t = the 16 threat bytes in tail order (side to move first) */
static inline int nn_net_neon(const NNAccum* acc, int us, int8x16_t t)
{
    const int h = g_net.h;
    const int8_t* w = g_net.w23;
    int32x4_t a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13,
              a14, a15;
    a0 = a1 = a2 = a3 = a4 = a5 = a6 = a7 = a8 = a9 = a10 = a11 = a12 = a13
       = a14 = a15 = vdupq_n_s32(0);
#define NN_S(k) a##k = vdotq_s32(a##k, x, vld1q_s8(w + 16 * k));
#define NN_SLICE do { NN_S(0) NN_S(1) NN_S(2) NN_S(3) NN_S(4) NN_S(5)        \
        NN_S(6) NN_S(7) NN_S(8) NN_S(9) NN_S(10) NN_S(11) NN_S(12) NN_S(13)  \
        NN_S(14) NN_S(15) w += 256; } while (0)
    for (int s = 0; s < 2; s++) {
        const int16_t* v = acc->v[s ? us ^ 1 : us];
        for (int i = 0; i < h; i += 16) {
            int8x16_t x = nn_clamp16(v + i);
            NN_SLICE;
        }
    }
    {
        int8x16_t x = t;
        NN_SLICE;
    }
#undef NN_SLICE
#undef NN_S
#define NN_R4(a, b, c, d, k) vaddq_s32(vld1q_s32(g_net.b2 + k),              \
        vpaddq_s32(vpaddq_s32(a, b), vpaddq_s32(c, d)))
    /* the narrowing shift takes an immediate, so the layer-1 shift goes in
     * front of it: v >> (s2 - 6) >> 6 = v >> s2, negative v clamp to 0 */
    const int32x4_t pre = vdupq_n_s32(6 - g_net.s2);
    int8x16_t y = nn_act16(
        vshlq_s32(NN_R4(a0, a1, a2, a3, 0), pre),
        vshlq_s32(NN_R4(a4, a5, a6, a7, 4), pre),
        vshlq_s32(NN_R4(a8, a9, a10, a11, 8), pre),
        vshlq_s32(NN_R4(a12, a13, a14, a15, 12), pre));
#undef NN_R4
    int32x4_t z[8];
    for (int k = 0; k < 8; k++) {
        const int8_t* c = w + 16 * k;
        int32x4_t v = vld1q_s32(g_net.b3 + 4 * k);
        v = vdotq_laneq_s32(v, vld1q_s8(c),       y, 0);
        v = vdotq_laneq_s32(v, vld1q_s8(c + 128), y, 1);
        v = vdotq_laneq_s32(v, vld1q_s8(c + 256), y, 2);
        z[k] = vdotq_laneq_s32(v, vld1q_s8(c + 384), y, 3);
    }
    int32x4_t o = vdotq_s32(
        vdotq_s32(vdupq_n_s32(0), nn_act16(z[0], z[1], z[2], z[3]),
                  vld1q_s8(g_net.w4)),
        nn_act16(z[4], z[5], z[6], z[7]), vld1q_s8(g_net.w4 + 16));
    int32_t out = g_net.b4 + vaddvq_s32(o);
    return (int)((int64_t)out * 400 / NN_ACT_MAX);   /* trunc division */
}
#endif

#if defined(NN_FAST_X86) && defined(__AVX2__)
#define NN_TAIL_AVX2 1
/* The x86 counterpart of nn_net_neon: threats, clamp and all three layers for
 * the shipped tail shape (d2 = 16, d3 = 32, tdim = 16), nothing stored but
 * the clamped input. It differs from the arm64 kernel in one idea: layer 1
 * SKIPS the zero inputs. On the 384-wide net 78% of the clamped accumulator
 * bytes are 0 (335,164 perspectives sampled from fixed-depth games), and once
 * co-zero neurons share a 4-byte chunk (nn_avx2_arm) half of all chunks are
 * all-zero. The old 256-wide net had 12%, which is why the audit of 11/2026
 * priced this idea and did not build it.
 *
 * One chunk is broadcast against the 16 outputs' weights for it (64 bytes),
 * so there is no horizontal sum. Without VNNI, maddubs gives int16 pair sums
 * and four chunks are added BEFORE the widening madd: Zen 2 has one vector
 * multiplier port for both instructions, so madds are not free there. The
 * sum of four cannot wrap for any input: nn_avx2_arm bounds every int16 lane
 * by its four largest chunks and moves the chunks that break the bound into
 * the first `hr` 32-byte rows of each perspective, which are widened one by
 * one. A net with only large weights gets hr = every row and stays exact.
 *
 * Same int32 sums as nn_tail in another order: bit-identical. */
typedef struct {
    int8_t  w3[4 * 128] NN_ALIGN;       /* [chunk of y][output][4] */
    int8_t  w4[32] NN_ALIGN;
    int32_t b2[16] NN_ALIGN, b3[32] NN_ALIGN;
    int     hr;                         /* leading rows widened one by one */
} NNFastX;
static NNFastX g_nnx;
static uint64_t g_nn_nz8[256];          /* mask -> its set bits, one per byte */

/* The threat bytes of nn_threat_vec: the attack unions as four parallel
 * Kogge-Stone fills instead of up to ten data-dependent loops, the sixteen
 * popcounts and the saturation in vectors. Byte order o0 o2 o4 o6 o1 o3 o5 o7,
 * side to move first; nn_avx2_arm orders the weights to match. */
static inline __m128i nn_threat_avx2(const Board* b)
{
    const int us = b->turn;
    const uint64_t ou = b->occ[us], ot = b->occ[us ^ 1];
    const uint64_t ku = b->kings & ou, kt = b->kings & ot;
#define NN_SET1(v) _mm256_set1_epi64x((long long)(v))
#define NN_AND _mm256_and_si256
#define NN_OR  _mm256_or_si256
    /* lanes: rook-like us, rook-like them, bishop-like us, bishop-like them */
    const __m128i O2 = _mm_set_epi64x((long long)ot, (long long)ou);
    const __m256i O = _mm256_broadcastsi128_si256(O2);
    const uint64_t rq = b->rooks | b->queens, bq = b->bishops | b->queens;
    const __m256i S = NN_AND(O, _mm256_set_epi64x((long long)bq, (long long)bq,
                                                  (long long)rq, (long long)rq));
    const __m256i E = NN_SET1(~(ou | ot));
    const long long nA = (long long)~FILE_A, nH = (long long)~FILE_H;
    __m256i A = _mm256_setzero_si256();
#define NN_FILL4(SH, k, m) do {                                              \
        const __m256i s1 = (k), M = (m);                                     \
        const __m256i s2 = _mm256_add_epi64(s1, s1);                         \
        const __m256i s4 = _mm256_add_epi64(s2, s2);                         \
        __m256i g = S, p = NN_AND(E, M);                                     \
        g = NN_OR(g, NN_AND(p, SH(g, s1))); p = NN_AND(p, SH(p, s1));        \
        g = NN_OR(g, NN_AND(p, SH(g, s2))); p = NN_AND(p, SH(p, s2));        \
        g = NN_OR(g, NN_AND(p, SH(g, s4)));                                  \
        A = NN_OR(A, NN_AND(M, SH(g, s1))); } while (0)
    const __m256i k1 = _mm256_setr_epi64x(8, 8, 9, 9);
    const __m256i k2 = _mm256_setr_epi64x(1, 1, 7, 7);
    NN_FILL4(_mm256_sllv_epi64, k1, _mm256_setr_epi64x(-1, -1, nA, nA));
    NN_FILL4(_mm256_srlv_epi64, k1, _mm256_setr_epi64x(-1, -1, nH, nH));
    NN_FILL4(_mm256_sllv_epi64, k2, _mm256_setr_epi64x(nA, nA, nH, nH));
    NN_FILL4(_mm256_srlv_epi64, k2, _mm256_setr_epi64x(nH, nH, nA, nA));
#undef NN_FILL4
    /* knights: one file over then two ranks, two files over then one rank */
    const __m128i nA2 = _mm_set1_epi64x(nA), nH2 = _mm_set1_epi64x(nH);
    const __m128i N = _mm_and_si128(O2, _mm_set1_epi64x((long long)b->knights));
    const __m128i e1 = _mm_and_si128(_mm_slli_epi64(N, 1), nA2);
    const __m128i w1 = _mm_and_si128(_mm_srli_epi64(N, 1), nH2);
    const __m128i e2 = _mm_and_si128(_mm_slli_epi64(e1, 1), nA2);
    const __m128i w2 = _mm_and_si128(_mm_srli_epi64(w1, 1), nH2);
    const __m128i h1 = _mm_or_si128(e1, w1), h2 = _mm_or_si128(e2, w2);
    const __m128i KN = _mm_or_si128(
        _mm_or_si128(_mm_slli_epi64(h1, 16), _mm_srli_epi64(h1, 16)),
        _mm_or_si128(_mm_slli_epi64(h2, 8), _mm_srli_epi64(h2, 8)));
    const uint64_t wp = b->pawns & b->occ[WHITE], bp = b->pawns & b->occ[BLACK];
    const uint64_t wa = ((wp << 9) & ~FILE_A) | ((wp << 7) & ~FILE_H);
    const uint64_t ba = ((bp >> 7) & ~FILE_A) | ((bp >> 9) & ~FILE_H);
    const __m128i P = _mm_set_epi64x((long long)(us == WHITE ? ba : wa),
                                     (long long)(us == WHITE ? wa : ba));
    const __m128i K = _mm_set_epi64x(
        (long long)(kt ? KING_ATT[__builtin_ctzll(kt)] : 0),
        (long long)(ku ? KING_ATT[__builtin_ctzll(ku)] : 0));
    const __m128i a = _mm_or_si128(
        _mm_or_si128(_mm256_castsi256_si128(A), _mm256_extracti128_si256(A, 1)),
        _mm_or_si128(KN, _mm_or_si128(P, K)));
#undef NN_SET1
#undef NN_AND
#undef NN_OR
#define NN_SWAP(v) _mm_shuffle_epi32(v, 0x4E)
#define NN_PAIR(lo, hi) \
    _mm256_inserti128_si256(_mm256_castsi128_si256(lo), hi, 1)
    const __m128i ao = NN_SWAP(a), hit = _mm_and_si128(O2, ao);
    const __m128i mm = _mm_and_si128(O2, _mm_set1_epi64x(
        (long long)(b->knights | b->bishops | b->rooks | b->queens)));
    const __m256i v0 = NN_PAIR(a, _mm_and_si128(a, NN_SWAP(K)));
    const __m256i v1 = NN_PAIR(_mm_and_si128(mm, NN_SWAP(P)),
                               _mm_andnot_si128(a, hit));
    const __m256i v2 = NN_PAIR(
        _mm_andnot_si128(ao, _mm_and_si128(NN_SWAP(O2), a)), hit);
    const __m256i v3 = NN_PAIR(
        _mm_and_si128(_mm_andnot_si128(_mm_set1_epi64x((long long)b->pawns),
                                       O2), P),
        _mm_and_si128(a, _mm_set1_epi64x((long long)NN_CENTER4)));
#undef NN_PAIR
#undef NN_SWAP
#if defined(__AVX512VPOPCNTDQ__) && defined(__AVX512VL__)
#define NN_CNT(v) _mm256_popcnt_epi64(v)
#else
    const __m256i lut = _mm256_setr_epi8(0, 1, 1, 2, 1, 2, 2, 3, 1, 2, 2, 3,
        2, 3, 3, 4, 0, 1, 1, 2, 1, 2, 2, 3, 1, 2, 2, 3, 2, 3, 3, 4);
    const __m256i nib = _mm256_set1_epi8(15);
#define NN_CNT(v) _mm256_sad_epu8(_mm256_add_epi8(                           \
        _mm256_shuffle_epi8(lut, _mm256_and_si256(v, nib)),                  \
        _mm256_shuffle_epi8(lut, _mm256_and_si256(_mm256_srli_epi16(v, 4),   \
                                                  nib))),                    \
        _mm256_setzero_si256())
#endif
    /* counts are at most 64: one byte each, eight per side */
    const __m256i c = _mm256_or_si256(
        _mm256_or_si256(NN_CNT(v0), _mm256_slli_epi64(NN_CNT(v1), 8)),
        _mm256_or_si256(_mm256_slli_epi64(NN_CNT(v2), 16),
                        _mm256_slli_epi64(NN_CNT(v3), 24)));
#undef NN_CNT
    const __m128i c8 = _mm_or_si128(_mm256_castsi256_si128(c),
        _mm_slli_epi64(_mm256_extracti128_si256(c, 1), 32));
    const __m256i t = _mm256_min_epi16(_mm256_mullo_epi16(
        _mm256_cvtepu8_epi16(c8),
        _mm256_setr_epi16(2, 32, 32, 16, 16, 32, 16, 32,
                          2, 32, 32, 16, 16, 32, 16, 32)),
        _mm256_set1_epi16(127));
    return _mm_packus_epi16(_mm256_castsi256_si128(t),
                            _mm256_extracti128_si256(t, 1));
}
static const uint8_t NN_THR_ORDER[8] = {0, 2, 4, 6, 1, 3, 5, 7};

#if defined(__AVX512VNNI__) && defined(__AVX512VL__)
#define NN_DPBUSD _mm256_dpbusd_epi32
#elif defined(__AVXVNNI__)
#define NN_DPBUSD _mm256_dpbusd_avx_epi32
#endif

static inline int32_t nn_i32(const uint8_t* p)
{
    int32_t v;
    memcpy(&v, p, 4);
    return v;
}
/* t = the 16 threat bytes of nn_threat_avx2 */
static inline int nn_net_avx2(const NNAccum* acc, int us, __m128i t)
{
#define NN_LD(p) _mm256_load_si256((const __m256i*)(p))
/* the accumulators are thread-local: not every loader honours 64 bytes there */
#define NN_LDU(p) _mm256_loadu_si256((const __m256i*)(p))
#define NN_BC(p) _mm256_set1_epi32(nn_i32(p))
    const int h = g_net.h, nt = h >> 1;          /* nt: first threat chunk */
    const int8_t* const w = g_net.w23;
    uint8_t x[2 * NN_H_MAX + 32] __attribute__((aligned(64)));
    uint16_t hv[NN_H_MAX / 2 + 16], lt[NN_H_MAX / 2 + 16];
    int nh = 0, nl = 0;
    const __m256i zero = _mm256_setzero_si256(), top = _mm256_set1_epi8(127);
    const int hrow = g_nnx.hr * 32;
    /* clamp to 0..127, pack, and list the chunks that are not all zero */
#define NN_ROW(list, cnt) do {                                               \
        __m256i r = _mm256_min_epu8(top, _mm256_packus_epi16(                \
            NN_LDU(v + i), NN_LDU(v + i + 16)));                             \
        _mm256_store_si256((__m256i*)(x + s * h + i), r);                    \
        unsigned nz = 255u ^ (unsigned)_mm256_movemask_ps(                   \
            _mm256_castsi256_ps(_mm256_cmpeq_epi32(r, zero)));               \
        _mm_storeu_si128((__m128i*)(list + cnt), _mm_add_epi16(              \
            _mm_cvtepu8_epi16(_mm_loadl_epi64(                               \
                (const __m128i*)&g_nn_nz8[nz])),                             \
            _mm_set1_epi16((short)((s * h + i) >> 2))));                     \
        cnt += __builtin_popcount(nz); } while (0)
    for (int s = 0; s < 2; s++) {
        const int16_t* v = acc->v[s ? us ^ 1 : us];
        int i = 0;
        for (; i < hrow; i += 32) NN_ROW(hv, nh);
        for (; i < h; i += 32)    NN_ROW(lt, nl);
    }
#undef NN_ROW
    _mm_store_si128((__m128i*)(x + 2 * h), t);
    _mm_store_si128((__m128i*)(x + 2 * h + 16), _mm_setzero_si128());
    /* the light list is read in fours: pad it with the all-zero chunk */
    lt[nl] = lt[nl + 1] = lt[nl + 2] = (uint16_t)(nt + 4);

    __m256i a0 = zero, a1 = zero;                /* outputs 0-7, 8-15 */
#ifdef NN_DPBUSD
    __m256i c0 = zero, c1 = zero, d0 = zero, d1 = zero, e0 = zero, e1 = zero;
#define NN_Q(A, B, q) do { const size_t _q = (size_t)(q);                    \
        const __m256i X = NN_BC(x + 4 * _q);                                 \
        A = NN_DPBUSD(A, X, NN_LD(w + 64 * _q));                             \
        B = NN_DPBUSD(B, X, NN_LD(w + 64 * _q + 32)); } while (0)
    NN_Q(a0, a1, nt); NN_Q(c0, c1, nt + 1);
    NN_Q(d0, d1, nt + 2); NN_Q(e0, e1, nt + 3);
    for (int i = 0; i < nh; i++) NN_Q(a0, a1, hv[i]);
    for (int i = 0; i < nl; i += 4) {
        NN_Q(a0, a1, lt[i]);     NN_Q(c0, c1, lt[i + 1]);
        NN_Q(d0, d1, lt[i + 2]); NN_Q(e0, e1, lt[i + 3]);
    }
    a0 = _mm256_add_epi32(_mm256_add_epi32(a0, c0), _mm256_add_epi32(d0, e0));
    a1 = _mm256_add_epi32(_mm256_add_epi32(a1, c1), _mm256_add_epi32(d1, e1));
#undef NN_Q
#else
    const __m256i one = _mm256_set1_epi16(1);
#define NN_Q(q) do { const size_t _q = (size_t)(q);                          \
        const __m256i X = NN_BC(x + 4 * _q);                                 \
        a0 = _mm256_add_epi32(a0, _mm256_madd_epi16(one,                     \
            _mm256_maddubs_epi16(X, NN_LD(w + 64 * _q))));                   \
        a1 = _mm256_add_epi32(a1, _mm256_madd_epi16(one,                     \
            _mm256_maddubs_epi16(X, NN_LD(w + 64 * _q + 32)))); } while (0)
    NN_Q(nt); NN_Q(nt + 1); NN_Q(nt + 2); NN_Q(nt + 3);
    for (int i = 0; i < nh; i++) NN_Q(hv[i]);
#undef NN_Q
    for (int i = 0; i < nl; i += 4) {
        const size_t p = lt[i], q = lt[i + 1], r = lt[i + 2], s = lt[i + 3];
        const __m256i P = NN_BC(x + 4 * p), Q = NN_BC(x + 4 * q);
        const __m256i R = NN_BC(x + 4 * r), S = NN_BC(x + 4 * s);
#define NN_M(X, k, o) _mm256_maddubs_epi16(X, NN_LD(w + 64 * (k) + (o)))
#define NN_4(o) _mm256_madd_epi16(one, _mm256_add_epi16(                     \
        _mm256_add_epi16(NN_M(P, p, o), NN_M(Q, q, o)),                      \
        _mm256_add_epi16(NN_M(R, r, o), NN_M(S, s, o))))
        a0 = _mm256_add_epi32(a0, NN_4(0));
        a1 = _mm256_add_epi32(a1, NN_4(32));
#undef NN_4
#undef NN_M
    }
#endif
    /* packs saturates at 32767, far above the cap: max(v,0) >> s capped at
     * 127 equals clamp-then-shift. Both packs work per 128-bit lane; the
     * resulting order of y and z is built into w3 and w4. */
    const __m128i s2 = _mm_cvtsi32_si128(g_net.s2);
    a0 = _mm256_sra_epi32(_mm256_add_epi32(a0, NN_LD(g_nnx.b2)), s2);
    a1 = _mm256_sra_epi32(_mm256_add_epi32(a1, NN_LD(g_nnx.b2 + 8)), s2);
    a0 = _mm256_packs_epi32(a0, a1);
    const __m256i y = _mm256_broadcastsi128_si256(_mm_min_epu8(
        _mm256_castsi256_si128(top), _mm_packus_epi16(
            _mm256_castsi256_si128(a0), _mm256_extracti128_si256(a0, 1))));
    const __m256i y0 = _mm256_shuffle_epi32(y, 0x00);
    const __m256i y1 = _mm256_shuffle_epi32(y, 0x55);
    const __m256i y2 = _mm256_shuffle_epi32(y, 0xAA);
    const __m256i y3 = _mm256_shuffle_epi32(y, 0xFF);
    __m256i z[4];
    for (int k = 0; k < 4; k++) {
        const int8_t* c = g_nnx.w3 + 32 * k;
        __m256i v = NN_LD(g_nnx.b3 + 8 * k);
#ifdef NN_DPBUSD
        v = NN_DPBUSD(v, y0, NN_LD(c));
        v = NN_DPBUSD(v, y1, NN_LD(c + 128));
        v = NN_DPBUSD(v, y2, NN_LD(c + 256));
        v = NN_DPBUSD(v, y3, NN_LD(c + 384));
#else
#define NN_M(X, o) _mm256_madd_epi16(one, _mm256_maddubs_epi16(X, NN_LD(c + (o))))
        v = _mm256_add_epi32(v, _mm256_add_epi32(
            _mm256_add_epi32(NN_M(y0, 0), NN_M(y1, 128)),
            _mm256_add_epi32(NN_M(y2, 256), NN_M(y3, 384))));
#undef NN_M
#endif
        z[k] = _mm256_srai_epi32(v, 6);
    }
    const __m256i u = _mm256_min_epu8(top, _mm256_packus_epi16(
        _mm256_packs_epi32(z[0], z[1]), _mm256_packs_epi32(z[2], z[3])));
    const __m256i o = _mm256_madd_epi16(_mm256_set1_epi16(1),
        _mm256_maddubs_epi16(u, NN_LD(g_nnx.w4)));
    __m128i q = _mm_add_epi32(_mm256_castsi256_si128(o),
                              _mm256_extracti128_si256(o, 1));
    q = _mm_add_epi32(q, _mm_shuffle_epi32(q, 0x4E));
    q = _mm_add_epi32(q, _mm_shuffle_epi32(q, 0xB1));
    const int32_t out = g_net.b4 + _mm_cvtsi128_si32(q);
    return (int)((int64_t)out * 400 / NN_ACT_MAX);   /* trunc division */
#undef NN_BC
#undef NN_LDU
#undef NN_LD
}

/* ---- arming: group the neurons, bound the int16 sums, lay out the weights */
/* seed positions of the sample walk (openings, middlegames, endgames) */
static const char* const NN_SEEDS[16] = {
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w",
    "rnbqk2r/pp2ppb1/2p2npp/P2p4/2PP4/2N2NP1/1P2PP1P/R1BQKB1R b",
    "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b",
    "rnb1kbnr/ppp1pppp/8/4q3/8/2N5/PPPP1PPP/R1BQKBNR w",
    "r1bq1rk1/ppp2ppp/5n2/2bp4/2NPP3/2P5/PP3PPP/RNBQK2R w",
    "r2q1rk1/ppp1ppbp/2np1npB/8/2PP4/2N2P2/PP1Q1PPP/R3KB1R w",
    "rn1q1rk1/1bp1ppbp/p2p1np1/1p6/3PP3/2PB1N2/PP1NQPPP/R1B2RK1 w",
    "rnbqkbnr/pp2pppp/2p5/8/2pP4/4P3/PP3PPP/RNBQKBNR w",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w",
    "2r3k1/1q3pp1/p2bpn1p/1p1n4/3P4/PB3N1P/1P1BQPP1/3R2K1 w",
    "2kr3r/ppp2ppp/2n1b3/2b1P3/8/2P2N2/PP2BPPP/R1B2RK1 b",
    "r2r2k1/pp2ppbp/2n3p1/8/3P4/2P1BN2/P4PPP/1R2R1K1 w",
    "8/5pk1/1p2p1p1/3rP2p/3P1P1P/1R4P1/5K2/8 w",
    "4r1k1/5ppp/p1p5/1p1b4/3P4/P1P2B2/1P3PPP/4R1K1 b",
    "8/2k5/3p4/p2P1p2/P2P1P2/3K4/2N5/4b3 w",
    "3q2k1/p4pp1/1p2p2p/8/3Q4/1P2P1P1/P4P1P/6K1 b"};
static Board nn_seed_board(const char* s)
{
    uint64_t pc[7] = {0}, occ[2] = {0};
    int sq = 56;
    for (; *s && *s != ' '; s++) {
        if (*s == '/') sq -= 16;
        else if (*s >= '1' && *s <= '8') sq += *s - '0';
        else {
            const int c = *s >= 'a' ? BLACK : WHITE, l = *s | 32;
            const int pt = l == 'p' ? PT_PAWN : l == 'n' ? PT_KNIGHT
                         : l == 'b' ? PT_BISHOP : l == 'r' ? PT_ROOK
                         : l == 'q' ? PT_QUEEN : PT_KING;
            pc[pt] |= 1ULL << sq; occ[c] |= 1ULL << sq; sq++;
        }
    }
    return make_board(pc[1], pc[2], pc[3], pc[4], pc[5], pc[6], occ[WHITE],
                      occ[BLACK], s[1] == 'w' ? WHITE : BLACK, -1, 0);
}

/* Order of the hidden neurons: the order is free, because w1, b1 and layer 1
 * are permuted together. (1) Greedy co-zero grouping into fours, on 1,024
 * accumulators from random walks out of the seed positions. Share of zero
 * chunks on 335,164 held-out game accumulators: 37.9% in file order, 49.8%
 * with this sample, 51.1% when trained on real search nodes; so a net needs
 * no preparation step and no table of its own here. (2) The fours with the
 * largest layer-1 weights go first, into the rows that are widened singly.
 * Costs ~10 ms per load. Only the speed depends on the outcome. */
#define NN_SAMP_W 16                    /* 64-bit words of samples per neuron */
static void nn_avx2_order(int16_t* perm)
{
    const int h = g_net.h, ng = h / 4;
    static uint64_t z[NN_H_MAX][NN_SAMP_W];
    memset(z, 0, sizeof z);
    uint64_t seed = 0x9E3779B97F4A7C15ULL;
    uint32_t mv[256];
    for (int s = 0; s < NN_SAMP_W * 64; s += 2) {
        Board b = nn_seed_board(NN_SEEDS[(s >> 1) & 15]);
        for (int k = (int)(splitmix64(&seed) % 80); k > 0; k--) {
            int n = gen_legal(&b, mv);
            if (!n) break;
            Board c = b;
            apply_move(&c, mv[splitmix64(&seed) % (unsigned)n]);
            b = c;
        }
        NNAccum a;
        for (int p = 0; p < 2; p++) {
            nn_acc_refresh_persp(&b, &a, p);
            for (int i = 0; i < h; i++)
                z[i][s >> 6] |= (uint64_t)(a.v[p][i] <= 0) << ((s + p) & 63);
        }
    }
    int16_t grp[NN_H_MAX];
    uint8_t used[NN_H_MAX] = {0};
    for (int g = 0; g < ng; g++) {
        uint64_t cur[NN_SAMP_W];
        memset(cur, 0xFF, sizeof cur);
        for (int k = 0; k < 4; k++) {
            int best = -1, bc = -1;
            for (int j = 0; j < h; j++) {
                if (used[j]) continue;
                int c = 0;
                for (int i = 0; i < NN_SAMP_W; i++)
                    c += __builtin_popcountll(cur[i] & z[j][i]);
                if (c > bc) { bc = c; best = j; }
            }
            used[best] = 1;
            grp[4 * g + k] = (int16_t)best;
            for (int i = 0; i < NN_SAMP_W; i++) cur[i] &= z[best][i];
        }
    }
    /* heaviest group first (largest |int16 lane| it can add), stable */
    int hv[NN_H_MAX / 4], ord[NN_H_MAX / 4];
    for (int g = 0; g < ng; g++) {
        hv[g] = 0; ord[g] = g;
        for (int o = 0; o < 16; o++)
            for (int l = 0; l < 4; l++) {        /* two halves x two lanes */
                const int8_t* r = g_net.w2 + (size_t)o * g_net.in2p
                                + (l >> 1) * h;
                int a = r[grp[4 * g + 2 * (l & 1)]];
                int c = r[grp[4 * g + 2 * (l & 1) + 1]];
                int p = (a > 0 ? a : 0) + (c > 0 ? c : 0);
                int n = (a < 0 ? -a : 0) + (c < 0 ? -c : 0);
                if (p > hv[g]) hv[g] = p;
                if (n > hv[g]) hv[g] = n;
            }
    }
    for (int i = 1; i < ng; i++) {
        int g = ord[i], j = i - 1;
        while (j >= 0 && hv[ord[j]] < hv[g]) { ord[j + 1] = ord[j]; j--; }
        ord[j + 1] = g;
    }
    /* chunk k of a packed 32-byte row holds accumulator entries at[k].. */
    static const uint8_t at[8] = {0, 4, 16, 20, 8, 12, 24, 28};
    for (int g = 0; g < ng; g++)
        for (int k = 0; k < 4; k++)
            perm[(g >> 3) * 32 + at[g & 7] + k] = grp[4 * ord[g] + k];
}

/* g_net is loaded and in file order: reorder it and build the kernel's
 * weights. Any shape but the shipped one, or no memory: w23 stays NULL and
 * nn_tail runs. */
static void nn_avx2_arm(void)
{
    const int h = g_net.h, in2p = g_net.in2p, nt = h >> 1;
    if (g_net.d2 != 16 || g_net.d3 != 32 || g_net.tdim != 16 || (h & 31))
        return;
    int8_t* w = (int8_t*)aligned_alloc(64, (size_t)(nt + 8) * 64);
    if (!w) return;
    memset(w, 0, (size_t)(nt + 8) * 64);         /* chunk nt + 4 stays zero */
    int16_t perm[NN_H_MAX];
    nn_avx2_order(perm);
    for (int f = -1; f < g_net.in_dim; f++) {
        int16_t* r = f < 0 ? g_net.b1 : g_net.w1 + (size_t)f * h;
        int16_t t[NN_H_MAX];
        for (int i = 0; i < h; i++) t[i] = r[perm[i]];
        memcpy(r, t, (size_t)h * sizeof(int16_t));
    }
    for (int o = 0; o < 16; o++) {
        int8_t* r = g_net.w2 + (size_t)o * in2p;
        int8_t t[NN_H_MAX];
        for (int s = 0; s < 2; s++) {
            for (int i = 0; i < h; i++) t[i] = r[s * h + perm[i]];
            memcpy(r + s * h, t, (size_t)h);
        }
        for (int i = 0; i < 2 * h; i++) {        /* packus order per 32 */
            static const uint8_t at[4] = {0, 16, 8, 24};
            w[(i >> 2) * 64 + o * 4 + (i & 3)] =
                r[(i & ~31) + at[(i >> 3) & 3] + (i & 7)];
        }
        for (int i = 0; i < 16; i++)
            w[(nt + (i >> 2)) * 64 + o * 4 + (i & 3)] =
                r[2 * h + (i & 8) + NN_THR_ORDER[i & 7]];
    }
    /* y byte k is output (k & 3) + {0, 8, 4, 12}[k >> 2]; z byte k is output
     * (k & 3) + 8 * ((k >> 2) & 3) + 4 * (k >> 4) */
    static const uint8_t yo[4] = {0, 8, 4, 12};
    for (int k = 0; k < 16; k++)
        for (int j = 0; j < 32; j++)
            g_nnx.w3[(k >> 2) * 128 + j * 4 + (k & 3)] =
                g_net.w3[j * 16 + yo[k >> 2] + (k & 3)];
    for (int k = 0; k < 32; k++)
        g_nnx.w4[k] = g_net.w4[(k & 3) + 8 * ((k >> 2) & 3) + 4 * (k >> 4)];
    memcpy(g_nnx.b2, g_net.b2, sizeof g_nnx.b2);
    memcpy(g_nnx.b3, g_net.b3, sizeof g_nnx.b3);
    for (int m = 0; m < 256; m++) {
        uint8_t e[8] = {0};
        for (int i = 0, c = 0; i < 8; i++) if ((m >> i) & 1) e[c++] = (uint8_t)i;
        memcpy(&g_nn_nz8[m], e, 8);
    }
    /* fewest leading rows such that ANY four chunks behind them fit int16:
     * per lane, the four largest positive and negative contributions */
    int hr = 0;
    for (; hr < h / 32; hr++) {
        int ok = 1;
        for (int l = 0; l < 32 && ok; l++) {
            int top[2][4] = {{0}};
            for (int q = 0; q < nt; q++) {
                if ((q % (h / 4)) / 8 < hr) continue;
                int a = w[q * 64 + 2 * l], c = w[q * 64 + 2 * l + 1];
                int v[2] = {127 * ((a > 0 ? a : 0) + (c > 0 ? c : 0)),
                            127 * ((a < 0 ? -a : 0) + (c < 0 ? -c : 0))};
                for (int s = 0; s < 2; s++)
                    for (int i = 0; i < 4; i++)
                        if (v[s] > top[s][i]) {
                            int x = top[s][i]; top[s][i] = v[s]; v[s] = x;
                        }
            }
            for (int s = 0; s < 2; s++)
                if (top[s][0] + top[s][1] + top[s][2] + top[s][3] > 32767)
                    ok = 0;
        }
        if (ok) break;
    }
    g_nnx.hr = hr;
    g_net.w23 = w;
}
#endif

/* raw quantized net output for the side to move, in centipawns -- NO
 * post-network shaping (cantwin is applied by nn_eval, matching how
 * shaping wraps eval_white today; F5-19 keeps it outside the net). */
static int nn_forward(const Board* b, const NNAccum* a)
{
#ifdef NN_TAIL_NEON
    if (__builtin_expect(g_net.w23 != NULL, 1))
        return nn_net_neon(a, b->turn, nn_threat16(b));
#endif
#ifdef NN_TAIL_AVX2
    if (__builtin_expect(g_net.w23 != NULL, 1))
        return nn_net_avx2(a, b->turn, nn_threat_avx2(b));
#endif
    const int h = g_net.h, tdim = g_net.tdim;
    const int us = b->turn, them = us ^ 1;
    int8_t x[2 * NN_H_MAX + NN_T_MAX + 16] __attribute__((aligned(16)));
    const int16_t* au = a->v[us];
    const int16_t* at = a->v[them];
    for (int i = 0; i < h; i++) {
        int v = au[i];
        x[i] = (int8_t)(v < 0 ? 0 : (v > NN_QA ? NN_QA : v));
        v = at[i];
        x[h + i] = (int8_t)(v < 0 ? 0 : (v > NN_QA ? NN_QA : v));
    }
    if (tdim) {
        uint8_t tw[8], tb[8];
        nn_threat_vec(b, tw, tb);
        const uint8_t* tus = (us == WHITE) ? tw : tb;
        const uint8_t* tth = (us == WHITE) ? tb : tw;
        for (int i = 0; i < 8; i++) {
            x[2 * h + i] = (int8_t)tus[i];
            x[2 * h + 8 + i] = (int8_t)tth[i];
        }
    }
    for (int i = 2 * h + tdim; i < g_net.in2p; i++) x[i] = 0;   /* pads */

    return nn_tail(x);
}

/* the engine's NN static eval: stm-relative, with post-network shaping
 * (cantwin_clamp on the White-POV value, exactly as it wraps eval_white;
 * mop-up/simplify are HCE-internal terms and do NOT apply to the net). */
static int nn_eval(NN_P const Board* b, int ply)
{
    nn_ensure(NN_A ply);
    int v = nn_forward(b, &g_nn_acc[ply]);
    if (g_nn_matscale) {                            /* E-04 */
#ifdef ACC_ADD
        int ph = b->a_ph > 24 ? 24 : (b->a_ph < 0 ? 0 : b->a_ph);
#else
        /* Old Engine/51-54 compile this file too and predate FI-42's Board
         * accumulator (ACC_ADD and a_ph arrive together, in 55). Their
         * drivers never arm E-04, so this branch is dead there; it exists
         * so the snapshots build at all -- E-04 had broken them since
         * 683c2aa. game_phase is in every snapshot. */
        int ph = game_phase(b);
#endif
        v = v * (NN_MS_BASE + ph) / NN_MS_DIV;
    }
    v += g_nn_tempo;                                /* E-05 */
    int w = (b->turn == WHITE) ? v : -v;
    w = cantwin_clamp(b, w);
    return (b->turn == WHITE) ? w : -w;
}

/* ----------------------------- loader ------------------------------------ */
static uint32_t nn_crc32(const uint8_t* p, size_t n)
{
    static uint32_t tab[256];
    static int ready = 0;
    if (!ready) {
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t c = i;
            for (int k = 0; k < 8; k++)
                c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : (c >> 1);
            tab[i] = c;
        }
        ready = 1;
    }
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) c = tab[(c ^ p[i]) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

static uint32_t nn_rd32(const uint8_t* p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint64_t nn_rd64(const uint8_t* p) {
    return (uint64_t)nn_rd32(p) | ((uint64_t)nn_rd32(p + 4) << 32);
}

/* Load a .nnue file (format v1, DESIGN_nnue.md). Returns 0 on success;
 * nonzero error codes are distinct for the host's error message. Loading is
 * a config event like set_tt_bits: never call during a search. */
int nnue_load(const char* path)
{
    FILE* f = fopen(path, "rb");
    if (!f) return 1;
    uint8_t hdr[64];
    if (fread(hdr, 1, 64, f) != 64) { fclose(f); return 2; }
    if (memcmp(hdr, "PYGINNUE", 8) != 0) { fclose(f); return 3; }
    if (nn_rd32(hdr + 8) != 1) { fclose(f); return 4; }      /* version */
    NNUENet n;
    memset(&n, 0, sizeof(n));
    n.feature_set = (int)nn_rd32(hdr + 12);
    n.in_dim = (int)nn_rd32(hdr + 16);
    n.h      = (int)nn_rd32(hdr + 20);
    n.tdim   = (int)nn_rd32(hdr + 24);
    n.kb     = (int)nn_rd32(hdr + 28);
    n.d2     = (int)nn_rd32(hdr + 32);
    n.d3     = (int)nn_rd32(hdr + 36);
    uint32_t qa = nn_rd32(hdr + 40), qb = nn_rd32(hdr + 44),
             ocp = nn_rd32(hdr + 48);
    /* Layer 1 may use a finer weight grid (29.12.2026): the high half of the
     * qb field holds its scale, 0 = the same 64 as the other layers. Older
     * builds refuse such a net at the qb test instead of misreading it. */
    uint32_t qb2 = qb >> 16;
    qb &= 0xFFFF;
    n.s2 = qb2 == 128 ? 7 : 6;
    uint32_t crc = nn_rd32(hdr + 52);
    uint64_t psz = nn_rd64(hdr + 56);
#ifdef NN_PAIRS
    n.has_pairs = n.feature_set == 2;
#endif
    if ((n.feature_set != 0 && n.feature_set != 1 && !n.has_pairs)
        || n.h < 8 || n.h > NN_H_MAX
        || n.tdim < 0 || n.tdim > NN_T_MAX
        || n.d2 < 1 || n.d2 > NN_D2_MAX || n.d3 < 1 || n.d3 > NN_D3_MAX
        || n.kb < 1 || n.kb > 8
        || n.in_dim != n.kb * 768 + (n.has_pairs ? NN_PAIR_DIM : 0)
        || (n.feature_set == 0 && (n.kb != 1 || n.tdim != 0))
        || (n.feature_set >= 1 && (n.kb != 8 || n.tdim != 16))
        || qa != NN_QA || qb != NN_QB || ocp != 400
        || (qb2 != 0 && qb2 != 128)) {
        fclose(f); return 5;
    }
    n.pair_base = n.kb * 768;      /* after the range test: kb is file data */
    n.in2 = 2 * n.h + n.tdim;
    n.in2p = (n.in2 + 15) & ~15;
    n.d2p = (n.d2 + 15) & ~15;
    n.d3p = (n.d3 + 15) & ~15;
    size_t sz_w1 = (size_t)n.in_dim * n.h * 2, sz_b1 = (size_t)n.h * 2;
    size_t sz_w2 = (size_t)n.d2 * n.in2, sz_b2 = (size_t)n.d2 * 4;
    size_t sz_w3 = (size_t)n.d3 * n.d2, sz_b3 = (size_t)n.d3 * 4;
    size_t sz_w4 = (size_t)n.d3, sz_b4 = 4;
    size_t want = sz_w1 + sz_b1 + sz_w2 + sz_b2 + sz_w3 + sz_b3 + sz_w4 + sz_b4;
    if (psz != want) { fclose(f); return 6; }
    uint8_t* buf = (uint8_t*)malloc(want);
    if (!buf) { fclose(f); return 7; }
    if (fread(buf, 1, want, f) != want) { free(buf); fclose(f); return 8; }
    fclose(f);
    if (nn_crc32(buf, want) != crc) { free(buf); return 9; }

    /* w1 is ~3 MiB read at random columns (one per changed feature) on every
     * accumulator update -- the TT's TLB pattern again, so it gets csearch.c's
     * huge-page allocator. Measured +1.4% +/- 1.0% (80 pairs, x86 Linux VM),
     * node-identical; freed with free() like the rest. */
#ifdef NN_HP_ALLOC
    n.w1 = (int16_t*)hp_alloc(sz_w1);
#else
    n.w1 = (int16_t*)malloc(sz_w1);    /* snapshot builds: no hp_alloc */
#endif
    n.b1 = (int16_t*)malloc(sz_b1);
    n.w2 = (int8_t*)calloc((size_t)n.d2 * n.in2p, 1);
    n.b2 = (int32_t*)malloc(sz_b2);
    n.w3 = (int8_t*)calloc((size_t)n.d3 * n.d2p, 1);
    n.b3 = (int32_t*)malloc(sz_b3);
    n.w4 = (int8_t*)calloc((size_t)n.d3p, 1);
    if (!n.w1 || !n.b1 || !n.w2 || !n.b2 || !n.w3 || !n.b3 || !n.w4) {
        free(buf); free(n.w1); free(n.b1); free(n.w2); free(n.b2);
        free(n.w3); free(n.b3); free(n.w4);
        return 7;
    }
    uint8_t* p = buf;
    memcpy(n.w1, p, sz_w1); p += sz_w1;
    memcpy(n.b1, p, sz_b1); p += sz_b1;
    for (int j = 0; j < n.d2; j++) {                 /* zero-padded rows */
        memcpy(n.w2 + (size_t)j * n.in2p, p, (size_t)n.in2); p += n.in2;
    }
    memcpy(n.b2, p, sz_b2); p += sz_b2;
    for (int j = 0; j < n.d3; j++) {
        memcpy(n.w3 + (size_t)j * n.d2p, p, (size_t)n.d2); p += n.d2;
    }
    memcpy(n.b3, p, sz_b3); p += sz_b3;
    memcpy(n.w4, p, sz_w4); p += sz_w4;
    memcpy(&n.b4, p, 4);
    free(buf);

    /* int16-accumulator overflow bound: 32 active features + bias must
     * never wrap (the trainer's weight clips guarantee it; verify). With
     * pawn pairs, up to NN_PAIR_MAX pair rows add on top. */
    int32_t maxw = 0, maxb = 0, maxp = 0;
    for (size_t i = 0; i < (size_t)n.pair_base * n.h; i++) {
        int32_t v = n.w1[i] < 0 ? -n.w1[i] : n.w1[i];
        if (v > maxw) maxw = v;
    }
    for (size_t i = (size_t)n.pair_base * n.h; i < (size_t)n.in_dim * n.h;
         i++) {
        int32_t v = n.w1[i] < 0 ? -n.w1[i] : n.w1[i];
        if (v > maxp) maxp = v;
    }
    for (int i = 0; i < n.h; i++) {
        int32_t v = n.b1[i] < 0 ? -n.b1[i] : n.b1[i];
        if (v > maxb) maxb = v;
    }
    if (33 * maxw + NN_PAIR_MAX * maxp + maxb > 32767) {
        free(n.w1); free(n.b1); free(n.w2); free(n.b2);
        free(n.w3); free(n.b3); free(n.w4);
        return 10;
    }

#ifdef NN_PAIRS
    if (n.has_pairs) nn_pairs_init();
#endif
#ifdef NN_TAIL_NEON
    /* the fast kernel's copy; NULL (odd shape, or no memory) = nn_tail */
    if (n.d2 == 16 && n.d3 == 32 && n.tdim == 16 && (n.h & 15) == 0)
        n.w23 = nn_tail_neon_pack(n.w2, n.in2p, n.w3);
#endif
    /* swap in (free any previous net) */
    free(g_net.w1); free(g_net.b1); free(g_net.w2); free(g_net.b2);
    free(g_net.w3); free(g_net.b3); free(g_net.w4); free(g_net.w23);
    n.loaded = 1;
    g_net = n;
    g_nn_net_gen++;                     /* FINNY: every cached view is stale */
#ifdef NN_TAIL_AVX2
    nn_avx2_arm();                      /* reorders the net just swapped in */
#endif
    return 0;
}

int nnue_ready(void) { return g_net.loaded; }

/* master toggle. Refuses to arm without a loaded net (nn_eval would deref
 * NULL); cengine checks nnue_load's rc first and raises loudly, so the
 * silent-refuse path is belt-and-braces only. */
void set_use_nnue(int v) { g_use_nnue = (v && g_net.loaded) ? 1 : 0; }
int get_use_nnue(void) { return g_use_nnue; }

/* ------------------- oracles for the Python harnesses -------------------- */
/* Raw stm-POV net output (full refresh, no shaping) -- the Phase-4 gate (a)
 * compares this against NNUE/nnue_ref.py's quantized forward, EXACT. */
int nnue_eval_oracle(uint64_t pawns, uint64_t knights, uint64_t bishops,
                     uint64_t rooks, uint64_t queens, uint64_t kings,
                     uint64_t occ_w, uint64_t occ_b,
                     int turn, int ep, uint64_t castling)
{
    if (!g_net.loaded) return -32768;
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    NNAccum a;
    nn_acc_refresh_persp(&b, &a, WHITE);
    nn_acc_refresh_persp(&b, &a, BLACK);
    return nn_forward(&b, &a);
}

/* T16 bytes for the data pipeline (White vec then Black vec, 16 bytes) --
 * nn_threat_vec, the reference. The arm64 fast path computes the same bytes
 * with nn_threat16, a SECOND implementation: change both together. verify_c.py
 * forward compares them through the eval (numpy net on these bytes against
 * the engine's own forward pass, 0 tolerance), and selftest.py runs it. */
void nnue_threats(uint64_t pawns, uint64_t knights, uint64_t bishops,
                  uint64_t rooks, uint64_t queens, uint64_t kings,
                  uint64_t occ_w, uint64_t occ_b,
                  int turn, int ep, uint64_t castling, uint8_t* out16)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    nn_threat_vec(&b, out16, out16 + 8);
}

/* Active feature indices of one perspective (debug/parity aid): fills
 * out[] (<= 32) and returns the count. Requires a loaded net (bucketing
 * depends on the feature set). */
int nnue_features_oracle(uint64_t pawns, uint64_t knights, uint64_t bishops,
                         uint64_t rooks, uint64_t queens, uint64_t kings,
                         uint64_t occ_w, uint64_t occ_b,
                         int turn, int ep, uint64_t castling,
                         int persp, int* out)
{
    if (!g_net.loaded) return -1;
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    int mirror, bucket, cnt = 0;
    nn_view(&b, persp, &mirror, &bucket);
    const uint64_t* bbs[7] = {0, &b.pawns, &b.knights, &b.bishops,
                              &b.rooks, &b.queens, &b.kings};
    for (int c = 0; c < 2; c++)
        for (int pt = 1; pt <= 6; pt++)
            for (uint64_t t = *bbs[pt] & b.occ[c]; t; t &= t - 1)
                out[cnt++] = bucket * 768 + nn_plane(persp, c, pt) * 64
                           + nn_osq(persp, mirror, __builtin_ctzll(t));
#ifdef NN_PAIRS
    if (g_net.has_pairs) {             /* pair rows; out[] must hold 128 */
        uint64_t pw = b.pawns & b.occ[WHITE] & NN_PAWN_RANKS,
                 pb = b.pawns & b.occ[BLACK] & NN_PAWN_RANKS;
        for (uint64_t t = pw | pb; t; t &= t - 1) {
            int s = __builtin_ctzll(t), cs = (pw >> s) & 1 ? WHITE : BLACK;
            int a = nn_pid(persp, mirror, cs, s);
            for (uint64_t u = (pw | pb) & g_nn_adj_files[s]
                              & ~((2ULL << s) - 1); u; u &= u - 1) {
                int s2 = __builtin_ctzll(u), c2 = (pw >> s2) & 1 ? WHITE : BLACK;
                out[cnt++] = g_net.pair_base
                           + g_nn_pair_row[a][nn_pid(persp, mirror, c2, s2)];
            }
        }
    }
#endif
    return cnt;
}

/* Which dot kernel this binary actually compiled. There is no way to tell
 * from the outside otherwise, and the failure mode is silent: a box whose
 * lscpu advertises avx512_vnni still runs the scalar fallback if the build
 * never defined __AVX2__, and the only symptom is a tail that is mysteriously
 * slow. Reporting it turns "why is this 4x slower" into one line. */
const char* nnue_kernel_name(void)
{
#if defined(__ARM_NEON)
#  if defined(__ARM_FEATURE_DOTPROD)
    return "neon+dotprod";
#  else
    return "neon (no dotprod)";
#  endif
#elif defined(__AVX512VNNI__) || defined(__AVXVNNI__)
    return "avx2+vnni";
#elif defined(__AVX2__)
    return "avx2";
#else
    return "SCALAR (no SIMD -- expect ~3x slower tail)";
#endif
}

/* ------------------------- profiling entry point --------------------------
 * Splits one NNUE evaluation into its three costs. Timed INSIDE C on purpose:
 * a ctypes round trip is ~1 us, which is larger than the whole eval, so any
 * measurement taken from Python measures Python.
 *
 * out[0] full nn_forward           (accumulator read + threats + tail)
 * out[1] threat bytes alone        (recomputed per eval, NOT incremental;
 *                                   nn_threat16 on the arm64 fast path)
 * out[2] tail alone                (forward with threats supplied, not built)
 * out[3] nn_refresh alone          (full accumulator rebuild, the king-move cost)
 * out[4] incremental accumulator   (one nn_push, the quiet-move cost)
 * All values are nanoseconds per call. Returns 0, or -1 if no net is loaded.
 *
 * The stages are timed separately rather than derived by subtraction so that
 * a surprising split shows up as a surprising number and not as a negative
 * remainder that has to be explained away.
 */
int nnue_profile(uint64_t pawns, uint64_t knights, uint64_t bishops,
                 uint64_t rooks, uint64_t queens, uint64_t kings,
                 uint64_t occ_w, uint64_t occ_b, int turn, int ep,
                 uint64_t castling, int iters, double* out)
{
    if (!g_net.loaded || iters <= 0) return -1;
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    nn_refresh(&b, 0);
    volatile int sink = 0;
    struct timespec t0, t1;
    #define NN_TIME(stmt, slot)                                              \
        do {                                                                 \
            for (int w = 0; w < iters / 8 + 1; w++) { stmt; }   /* warm */    \
            clock_gettime(CLOCK_MONOTONIC, &t0);                             \
            for (int i = 0; i < iters; i++) { stmt; }                        \
            clock_gettime(CLOCK_MONOTONIC, &t1);                             \
            out[slot] = ((double)(t1.tv_sec - t0.tv_sec) * 1e9 +             \
                         (double)(t1.tv_nsec - t0.tv_nsec)) / (double)iters; \
        } while (0)

    NN_TIME(sink += nn_forward(&b, &g_nn_acc[0]), 0);

    uint8_t tw[8], tb[8];
    NN_TIME(nn_threat_vec(&b, tw, tb); sink += tw[0] + tb[0], 1);

    /* tail only: same work as nn_forward minus the threat rebuild. The
     * threat bytes are computed once and reused, so what remains is the
     * clamp, the concat and the three matmuls. */
    nn_threat_vec(&b, tw, tb);
#ifdef NN_TAIL_NEON
    if (g_net.w23) {                    /* the kernel nn_forward runs */
        const int8x16_t t16 = nn_threat16(&b);
        NN_TIME(sink += vgetq_lane_s8(nn_threat16(&b), 0), 1);
        NN_TIME(sink += nn_net_neon(&g_nn_acc[0], b.turn, t16), 2);
    } else
#endif
#ifdef NN_TAIL_AVX2
    if (g_net.w23) {
        const __m128i t16 = nn_threat_avx2(&b);
        NN_TIME(sink += _mm_cvtsi128_si32(nn_threat_avx2(&b)), 1);
        NN_TIME(sink += nn_net_avx2(&g_nn_acc[0], b.turn, t16), 2);
    } else
#endif
    {
    const int h = g_net.h, tdim = g_net.tdim;
    NN_TIME({
        int8_t x[2 * NN_H_MAX + NN_T_MAX + 16] __attribute__((aligned(16)));
        const int16_t* au = g_nn_acc[0].v[b.turn];
        const int16_t* at = g_nn_acc[0].v[b.turn ^ 1];
        for (int k = 0; k < h; k++) {
            int v = au[k]; x[k] = (int8_t)(v < 0 ? 0 : (v > NN_QA ? NN_QA : v));
            v = at[k];  x[h + k] = (int8_t)(v < 0 ? 0 : (v > NN_QA ? NN_QA : v));
        }
        if (tdim) {
            const uint8_t* tus = (b.turn == WHITE) ? tw : tb;
            const uint8_t* tth = (b.turn == WHITE) ? tb : tw;
            for (int k = 0; k < 8; k++) {
                x[2 * h + k] = (int8_t)tus[k];
                x[2 * h + 8 + k] = (int8_t)tth[k];
            }
        }
        for (int k = 2 * h + tdim; k < g_net.in2p; k++) x[k] = 0;
        sink += nn_tail(x);   /* FI-110: THE tail, not a copy of it */
    }, 2);
    }

    NN_TIME(nn_refresh(&b, 0), 3);

    /* One QUIET PAWN PUSH, so nn_push takes the incremental path rather than
     * the own-king full-refresh path (already timed above as `refresh`).
     * A synthesised move must be a real one: nn_push decodes the mover out
     * of the move word and indexes the feature tables with it, so a zero
     * move means piece type 0 and walks off the front of the table. And it
     * reads g_nn_acc[ply] to write g_nn_acc[ply+1], so it has to start from
     * the slot nn_refresh just filled. */
    out[4] = 0.0;
    {
        const int us = b.turn;
        const uint64_t occ = b.occ[WHITE] | b.occ[BLACK];
        uint64_t mine = b.pawns & b.occ[us];
        int from = -1, to = -1;
        for (uint64_t t = mine; t; t &= t - 1) {
            int f = __builtin_ctzll(t);
            int d = (us == WHITE) ? f + 8 : f - 8;
            if (d < 0 || d > 63) continue;
            if ((occ >> d) & 1ULL) continue;
            if (d / 8 == 0 || d / 8 == 7) continue;      /* skip promotions */
            from = f; to = d; break;
        }
        if (from >= 0) {
            Board c = b;
            c.pawns = (c.pawns & ~(1ULL << from)) | (1ULL << to);
            c.occ[us] = (c.occ[us] & ~(1ULL << from)) | (1ULL << to);
            c.turn = us ^ 1;
            uint32_t m = (uint32_t)from | ((uint32_t)to << 6)
                       | ((uint32_t)PT_PAWN << MV_SHIFT_MOVER);
            NN_TIME(nn_push_apply(NN_A 0, &b, &c, m), 4);
        }
    }

    #undef NN_TIME
    (void)sink;
    return 0;
}

